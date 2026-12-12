"""Test unitari del parser HTML basati esclusivamente sui fixture locali (nessuna rete)."""

from __future__ import annotations

from pathlib import Path

import pytest

from accordi_bot.models import LineKind
from accordi_bot.parser import ParseError, parse_search_results, parse_song_html

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.html"))


@pytest.mark.parametrize("fixture_path", FIXTURE_FILES, ids=lambda p: p.name)
def test_all_fixtures_parse_cleanly(fixture_path: Path) -> None:
    """Ogni file HTML nella cartella fixtures/ deve essere parsato senza errori."""
    html = fixture_path.read_text(encoding="utf-8")
    song = parse_song_html(html)

    assert song.title.strip() != ""
    assert song.artist.strip() != ""
    assert len(song.blocks) >= 1
    assert len(song.all_content_lines()) > 0


def test_brano1_metadata_and_structure() -> None:
    """Verifica selettori, metadati, sezioni e spazi esatti su fixtures/brano1.html."""
    html = (FIXTURES_DIR / "brano1.html").read_text(encoding="utf-8")
    song = parse_song_html(html)

    assert song.title == "Verbum Panis"
    assert song.artist == "Canti Liturgici"
    assert song.tonalita == "SOL"
    assert song.capo is None
    assert (
        song.url
        == "https://www.accordiespartiti.it/accordi/musica-popolare/canti-liturgici/verbum-panis/"
    )

    lines = song.blocks[0].lines
    # Prima riga: marcatore di sezione "Intro:" trasformato in intestazione
    assert lines[0].kind is LineKind.SECTION_HEADER
    assert lines[0].text == "Intro"

    # Gli spazi iniziali e interni sugli accordi devono essere preservati al 100%
    assert lines[1].kind is LineKind.CONTENT
    assert lines[1].text == "       MIm  RE  MIm  RE "

    # Verifica preservazione delle righe vuote tra strofe
    assert any(line.kind is LineKind.BLANK for line in lines)

    # Verifica che il carattere U+2028 non spezzi la riga e non alteri l'allineamento
    content_lines = song.all_content_lines()
    assert "prima ancora che la terra cominciasse a vivere" in content_lines
    assert "                                           DO    RE" in content_lines
    assert all("\u2028" not in line for line in content_lines)


def test_bracket_sections_capo_and_multiple_blocks() -> None:
    """Verifica riconoscimento marcatori [Sezione], --no-capo e blocchi multipli (testo + tab)."""
    sample_html = """
    <html>
      <body>
        <h1 id="post-title">Canzone Test</h1>
        <div class="post-categories"><span id="category-name">Artista Test</span></div>
        <div class="post-content">
          <h2>Accordi</h2>
          <pre><div class="chiave" name="DO">
Capotasto: 2° tasto

[Strofa 1]
DO        SOL
Prima riga di testo

[Ritornello]
FA     SOL   DO
Seconda riga
</div></pre>
          <h2>Tab Assolo</h2>
          <pre>
e|---0---3---5---|
B|---1---3---5---|
</pre>
        </div>
      </body>
    </html>
    """
    song_with_capo = parse_song_html(sample_html, remove_capo=False)
    assert song_with_capo.capo == "2° tasto"
    assert len(song_with_capo.blocks) == 2
    assert song_with_capo.blocks[0].title == "Accordi"
    assert song_with_capo.blocks[1].title == "Tab Assolo"

    headers = [
        line.text
        for line in song_with_capo.blocks[0].lines
        if line.kind is LineKind.SECTION_HEADER
    ]
    assert headers == ["Strofa 1", "Ritornello"]

    song_no_capo = parse_song_html(sample_html, remove_capo=True)
    assert song_no_capo.capo is None
    assert all("Capotasto" not in line for line in song_no_capo.all_content_lines())


def test_parse_missing_pre_raises() -> None:
    """Una pagina senza <pre> deve sollevare ParseError."""
    html = "<html><body><h1 id='post-title'>Solo Titolo</h1></body></html>"
    with pytest.raises(ParseError):
        parse_song_html(html)


def test_parse_search_results_filters_only_song_pages() -> None:
    """La ricerca deve estrarre solo link a pagine /accordi/ deduplicati."""
    search_html = """
    <html><body>
      <div id="content">
        <div class="post">
          <h2><a href="https://www.accordiespartiti.it/accordi/musica-popolare/canti-liturgici/verbum-panis/">Verbum Panis</a></h2>
          <span id="category-name">Canti Liturgici</span>
        </div>
        <div class="post">
          <h2><a href="https://www.accordiespartiti.it/cat/accordi/canti-liturgici/">Categoria</a></h2>
        </div>
      </div>
    </body></html>
    """
    results = parse_search_results(search_html)
    assert len(results) == 1
    assert results[0].title == "Verbum Panis"
    assert results[0].artist == "Canti Liturgici"
