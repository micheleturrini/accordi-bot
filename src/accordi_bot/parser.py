"""Parser HTML per pagine di accordiespartiti.it.

=============================================================================
DOCUMENTAZIONE DEI SELETTORI (ricavati dal fixture reale `fixtures/brano1.html`)
=============================================================================
Tutti i selettori sono stati verificati sul DOM reale di `fixtures/brano1.html`
("Verbum Panis" - "Canti Liturgici"):

1. Titolo del brano: `h1#post-title`
   - Contiene il titolo del brano ("Verbum Panis"), ma può includere tag
     pubblicitari annidati (es. `<span class="ezoic-adpicker-ad">` e
     `<span data-ez-ph-id="600">`). Per ottenere il titolo pulito si rimuovono
     i nodi `span`/`script`/`style` da una copia o si estraggono solo i nodi
     testuali diretti.

2. Artista / Categoria: `div.post-categories span#category-name`
   - Contiene l'artista o la categoria musicale ("Canti Liturgici"). Confermato
     anche dal codice JavaScript nativo della pagina che legge
     `document.getElementById("category-name").textContent`.
   - Fallback: `<title>` nel formato `"TITOLO Accordi ... - Artista"`.

3. Blocco accordi e testo: `div.post-content pre`
   - Il sito inserisce accordi e testo dentro `<pre>` (che in HTML/CSS usa
     `white-space: pre` e font monospaziato). Gli spazi orizzontali sono
     SIGNIFICATIVI: non va MAI usato `.get_text(strip=True)` e non vanno mai
     collassati gli spazi.
   - Se una pagina contiene più `<pre>` dentro `div.post-content` (es. accordi
     + tab), ciascun `<pre>` viene trattato come `SongBlock` distinto, usando
     eventualmente l'intestazione `<h2>`/`<h3>` immediatamente precedente come
     titolo di sezione.

4. Tonalità: `div.chiave[name]` dentro `<pre>`
   - Nel fixture il testo dentro `<pre>` è racchiuso in
     `<div class="chiave" name="SOL">`. L'attributo `name` riporta la tonalità
     originale del brano ("SOL").

5. URL canonico: `link[rel="canonical"]`
   - Usato come URL di origine quando il parser viene invocato senza URL
     esplicito (es. su file HTML locali o fixture).

6. Capotasto:
   - Non presente in `fixtures/brano1.html` (su accordiespartiti.it i brani
     raramente includono indicazioni di capotasto). Non vengono quindi
     inventati selettori DOM; viene invece riconosciuta in modo prudente
     un'eventuale riga testuale iniziale del `<pre>` del tipo
     `Capo: ...` / `Capotasto ...` per supportare l'estrazione e `--no-capo`.

7. Carattere Unicode `\\u2028` (Line Separator):
   - In `fixtures/brano1.html` il testo dentro `<pre>` contiene diversi
     caratteri `\\u2028` in mezzo a singole righe di testo i cui accordi
     sovrastanti sono allineati su una sola riga. Usare `str.splitlines()`
     spezzerebbe erroneamente quelle righe distruggendo l'allineamento.
   - Per questo il parser normalizza solo `\\r\\n` e `\\r` in `\\n`, rimuove
     `\\u2028` e `\\u2029` (senza toccare alcun carattere di spazio ASCII) e
     suddivide esclusivamente su `'\\n'`.
=============================================================================
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

from accordi_bot.models import LineKind, SearchResult, Song, SongBlock, SongLine


class ParseError(Exception):
    """Errore sollevato quando una pagina HTML non può essere interpretata."""


# Marcatori di sezione riconosciuti:
# - Con parentesi quadre: [Intro], [Strofa 1], [Ritornello], [Bridge], [Assolo], [Outro], ...
# - Con due punti finali (come "Intro:" in fixtures/brano1.html)
_SECTION_KEYWORDS = (
    r"intro(?:duzione)?|strofa|verso|verse|ritornello|rit\.?|chorus|"
    r"pre[-\s]?ritornello|pre[-\s]?chorus|bridge|ponte|assolo|solo|"
    r"strumentale|instrumental|interludio|interlude|outro|finale|coda|"
    r"special|ripresa|tab(?:latura)?"
)

_BRACKET_SECTION_RE = re.compile(
    rf"^\s*\[\s*({_SECTION_KEYWORDS})(?:\s+[0-9a-zA-Z°.\-]+)*\s*\]\s*:?\s*$",
    re.IGNORECASE,
)

_COLON_SECTION_RE = re.compile(
    rf"^\s*({_SECTION_KEYWORDS})(?:\s+\d+)?\s*:\s*$",
    re.IGNORECASE,
)

_CAPO_LINE_RE = re.compile(
    r"^\s*(?:capo(?:tasto)?)\s*(?::|al|su|tasto)?\s*(.+?)\s*$",
    re.IGNORECASE,
)


def _extract_title(soup: BeautifulSoup) -> str:
    """Estrae il titolo del brano da `h1#post-title` ignorando tag pubblicitari."""
    h1 = soup.select_one("h1#post-title")
    if h1 is not None:
        direct_parts = [
            str(node) for node in h1.children if isinstance(node, NavigableString)
        ]
        title = " ".join("".join(direct_parts).split()).strip()
        if title:
            return title

        # Fallback: rimuove elementi annidati non testuali come span/script/style
        clone = BeautifulSoup(str(h1), "lxml").find("h1")
        if clone is not None:
            for unwanted in clone.find_all(["span", "script", "style", "ins"]):
                unwanted.decompose()
            title = " ".join(clone.get_text().split()).strip()
            if title:
                return title

    # Fallback sul tag <title>
    if soup.title and soup.title.string:
        raw_title = soup.title.string.strip()
        raw_title = re.split(r"\s+Accordi\b", raw_title, maxsplit=1, flags=re.IGNORECASE)[0]
        if raw_title.strip():
            return raw_title.strip()

    raise ParseError("Impossibile individuare il titolo del brano (selettore h1#post-title assente).")


def _extract_artist(soup: BeautifulSoup) -> str:
    """Estrae l'artista/categoria da `div.post-categories span#category-name`."""
    cat_span = soup.select_one("div.post-categories span#category-name")
    if cat_span is not None:
        artist = " ".join(cat_span.get_text().split()).strip()
        if artist:
            return artist

    # Fallback dal tag <title> ("... - Artista")
    if soup.title and soup.title.string and "-" in soup.title.string:
        candidate = soup.title.string.rsplit("-", 1)[-1].strip()
        if candidate:
            return candidate

    return "Artista sconosciuto"


def _extract_canonical_url(soup: BeautifulSoup) -> str:
    """Estrae l'URL canonico dalla pagina se presente."""
    link = soup.find("link", rel="canonical")
    if isinstance(link, Tag):
        href = link.get("href")
        if isinstance(href, str) and href.strip():
            return href.strip()
    return ""


def _extract_tonalita(pre_tag: Tag) -> Optional[str]:
    """Estrae la tonalità dall'attributo `name` di `div.chiave` dentro `<pre>`."""
    chiave = pre_tag.find("div", class_="chiave")
    if isinstance(chiave, Tag):
        name_attr = chiave.get("name")
        if isinstance(name_attr, str) and name_attr.strip():
            return name_attr.strip()
    return None


def _detect_section_header(line: str) -> Optional[str]:
    """Riconosce un marcatore di sezione e restituisce l'etichetta pulita."""
    stripped = line.strip()
    if not stripped:
        return None

    if _BRACKET_SECTION_RE.match(stripped):
        label = stripped.strip("[] :").strip()
        return label

    if _COLON_SECTION_RE.match(stripped):
        label = stripped.rstrip(":").strip()
        return label

    return None


def _detect_block_title(pre_tag: Tag, block_index: int, total_blocks: int) -> Optional[str]:
    """Ricava il titolo di un blocco quando la pagina contiene più `<pre>`."""
    if total_blocks <= 1:
        return None

    # Cerca un eventuale heading precedente fratello (h2, h3, h4)
    prev = pre_tag.find_previous_sibling(["h2", "h3", "h4"])
    if isinstance(prev, Tag):
        heading = " ".join(prev.get_text().split()).strip()
        if heading:
            return heading

    return "Accordi" if block_index == 0 else f"Sezione {block_index + 1}"


def _parse_pre_lines(
    raw_text: str,
    *,
    remove_capo: bool = False,
) -> tuple[list[SongLine], Optional[str]]:
    """Converte il testo grezzo di `<pre>` in righe strutturate preservando gli spazi.

    IMPORTANTE: non usa `splitlines()` (che spezzerebbe `\\u2028`) e non applica
    mai `strip()` alle righe di accordi/testo.
    """
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    # Rimuove solo separatori di linea/paragrafo Unicode spuri (U+2028/U+2029)
    # presenti nel fixture senza alterare alcuno spazio ASCII.
    normalized = normalized.replace("\u2028", "").replace("\u2029", "")

    raw_lines = normalized.split("\n")

    # Rimuove eventuali righe completamente vuote solo all'inizio e alla fine del blocco
    while raw_lines and raw_lines[0] == "":
        raw_lines.pop(0)
    while raw_lines and raw_lines[-1] == "":
        raw_lines.pop()

    detected_capo: Optional[str] = None
    parsed_lines: list[SongLine] = []

    for idx, raw_line in enumerate(raw_lines):
        # Verifica eventuale riga di capotasto nelle prime 5 righe del blocco
        if idx < 5 and detected_capo is None:
            capo_match = _CAPO_LINE_RE.match(raw_line)
            if capo_match:
                detected_capo = capo_match.group(1).strip()
                if remove_capo:
                    continue

        if raw_line == "" or raw_line.strip() == "":
            # Preserva la riga vuota tra strofe
            parsed_lines.append(SongLine(text="", kind=LineKind.BLANK, raw_text=raw_line))
            continue

        section_label = _detect_section_header(raw_line)
        if section_label is not None:
            parsed_lines.append(
                SongLine(
                    text=section_label,
                    kind=LineKind.SECTION_HEADER,
                    raw_text=raw_line,
                )
            )
            continue

        # Riga di accordi o testo: preserva ESATTAMENTE la sequenza di caratteri e spazi
        parsed_lines.append(
            SongLine(
                text=raw_line,
                kind=LineKind.CONTENT,
                raw_text=raw_line,
            )
        )

    return parsed_lines, detected_capo


def parse_song_html(
    html: str,
    url: str = "",
    *,
    remove_capo: bool = False,
) -> Song:
    """Esegue il parsing completo di una pagina brano di accordiespartiti.it.

    Args:
        html: Contenuto HTML UTF-8 della pagina del brano.
        url: URL di origine della pagina (se vuoto usa `link[rel="canonical"]`).
        remove_capo: Se True rimuove l'indicazione di capotasto dai metadati e
            dal testo estratto.

    Returns:
        Oggetto `Song` popolato con metadati e blocchi musicali.

    Raises:
        ParseError: Se mancano titolo o blocco `<pre>` degli accordi.
    """
    soup = BeautifulSoup(html, "lxml")

    title = _extract_title(soup)
    artist = _extract_artist(soup)
    resolved_url = url.strip() or _extract_canonical_url(soup)

    pre_tags = soup.select("div.post-content pre")
    if not pre_tags:
        # Fallback prudente se in qualche pagina il container esterno variasse
        pre_tags = soup.find_all("pre")

    if not pre_tags:
        raise ParseError(
            "Nessun blocco accordi (<pre>) trovato nella pagina HTML."
        )

    tonalita: Optional[str] = None
    capo: Optional[str] = None
    blocks: list[SongBlock] = []

    for idx, pre_tag in enumerate(pre_tags):
        if tonalita is None:
            tonalita = _extract_tonalita(pre_tag)

        # Estrae il testo grezzo SENZA strip per preservare tutti gli spazi
        raw_text = pre_tag.get_text()
        lines, block_capo = _parse_pre_lines(raw_text, remove_capo=remove_capo)

        if capo is None and block_capo is not None:
            capo = block_capo

        if lines:
            block_title = _detect_block_title(pre_tag, idx, len(pre_tags))
            blocks.append(SongBlock(title=block_title, lines=lines))

    if not blocks:
        raise ParseError("Il blocco <pre> degli accordi è vuoto.")

    song = Song(
        title=title,
        artist=artist,
        url=resolved_url,
        tonalita=tonalita,
        capo=None if remove_capo else capo,
        blocks=blocks,
    )
    return song


def parse_search_results(
    html: str,
    base_url: str = "https://www.accordiespartiti.it/",
) -> list[SearchResult]:
    """Estrae i risultati di ricerca dalla pagina `?s=<query>` di accordiespartiti.it.

    Args:
        html: HTML della pagina dei risultati di ricerca WordPress.
        base_url: URL base per risolvere eventuali link relativi.

    Returns:
        Lista deduplicata di `SearchResult` trovati nella pagina.
    """
    soup = BeautifulSoup(html, "lxml")
    results: list[SearchResult] = []
    seen_urls: set[str] = set()

    # Selettori tipici dei risultati di ricerca WordPress sul tema del sito
    candidates = soup.select(
        "div.post h2 a, div.post h1 a, article h2 a, .search-results a, div#content a"
    )

    for anchor in candidates:
        href = anchor.get("href")
        if not isinstance(href, str) or not href.strip():
            continue

        full_url = urljoin(base_url, href.strip())
        parsed = urlparse(full_url)

        # Mantieni solo pagine di accordi effettive sul dominio del sito
        if "accordiespartiti.it" not in parsed.netloc:
            continue
        if "/accordi/" not in parsed.path:
            continue
        if "/cat/" in parsed.path or "/tag/" in parsed.path:
            continue
        if full_url in seen_urls:
            continue

        link_text = " ".join(anchor.get_text().split()).strip()
        if not link_text:
            continue

        # Prova a ricavare l'artista se presente nel contenitore del risultato
        artist = ""
        parent_post = anchor.find_parent(["div", "article"])
        if isinstance(parent_post, Tag):
            cat_el = parent_post.select_one("span#category-name, .post-categories a")
            if isinstance(cat_el, Tag):
                artist = " ".join(cat_el.get_text().split()).strip()

        seen_urls.add(full_url)
        results.append(SearchResult(title=link_text, url=full_url, artist=artist))

    return results
