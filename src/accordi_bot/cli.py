"""Interfaccia a riga di comando (Click + Rich) per accordi-bot."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn
from rich.prompt import IntPrompt
from rich.table import Table

from accordi_bot import __version__
from accordi_bot.models import SearchResult, Song
from accordi_bot.parser import ParseError, parse_song_html
from accordi_bot.renderers import RenderResult, render_docx, render_pdf
from accordi_bot.scraper import (
    AccessBlockedError,
    AccordiScraper,
    NotFoundError,
    ScraperError,
)
from accordi_bot.transposer import (
    TransposeError,
    compute_semitones_between_keys,
    parse_key,
    should_use_flats_for_key,
    transpose_song,
)

console = Console()


def sanitize_filename(name: str) -> str:
    """Converte titolo e artista in un nome file sicuro per tutti i sistemi operativi."""
    cleaned = re.sub(r'[\\/:*?"<>|]+', "", name)
    cleaned = re.sub(r"\s+", "_", cleaned.strip())
    return cleaned or "brano"


def build_output_stem(song: Song) -> str:
    """Genera il nome base del file di output a partire da titolo, artista ed eventuale trasposizione."""
    if song.artist and song.artist != "Artista sconosciuto":
        base = sanitize_filename(f"{song.title} - {song.artist}")
    else:
        base = sanitize_filename(song.title)

    if song.transpose_semitones != 0:
        if song.tonalita:
            suffix = sanitize_filename(song.tonalita)
        else:
            sign = "+" if song.transpose_semitones > 0 else ""
            suffix = f"{sign}{song.transpose_semitones}"
        return f"{base}_({suffix})"
    return base


def _select_search_result(results: list[SearchResult]) -> SearchResult:
    """Mostra i risultati di ricerca in tabella e chiede all'utente quale scegliere."""
    if len(results) == 1:
        chosen = results[0]
        console.print(
            f"[green]Match univoco trovato:[/green] [bold]{chosen.title}[/bold] "
            f"({chosen.url})"
        )
        return chosen

    table = Table(title="Risultati trovati su accordiespartiti.it", show_lines=False)
    table.add_column("#", style="cyan", justify="right", width=4)
    table.add_column("Brano", style="bold")
    table.add_column("Artista / Categoria", style="italic")
    table.add_column("URL", style="dim")

    for idx, res in enumerate(results, start=1):
        table.add_row(str(idx), res.title, res.artist or "-", res.url)

    console.print(table)

    while True:
        choice = IntPrompt.ask(
            f"Seleziona il numero del brano (1-{len(results)})",
            default=1,
            console=console,
        )
        if 1 <= choice <= len(results):
            return results[choice - 1]
        console.print(
            f"[yellow]Scelta non valida: inserisci un numero tra 1 e {len(results)}.[/yellow]"
        )


def run_pipeline(
    *,
    query: Optional[str],
    url: Optional[str],
    output_format: str,
    out_dir: Path,
    no_capo: bool,
    no_cache: bool = False,
    transpose: Optional[int] = None,
    to_key: Optional[str] = None,
    scraper: Optional[AccordiScraper] = None,
) -> list[RenderResult]:
    """Esegue l'intera pipeline: ricerca/download, parsing, trasposizione e generazione DOCX/PDF."""
    if transpose is not None and to_key is not None:
        raise TransposeError(
            "Usa solo una delle due opzioni: --transpose oppure --to-key."
        )

    client = scraper if scraper is not None else AccordiScraper()
    target_url = url

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        console=console,
        transient=True,
    ) as progress:
        if not target_url:
            assert query is not None
            search_task = progress.add_task(
                f"Ricerca di '{query}' su accordiespartiti.it...", total=1
            )
            results = client.search(query)
            progress.advance(search_task)

            if not results:
                raise NotFoundError(
                    f"Nessun brano trovato su accordiespartiti.it per la ricerca: '{query}'."
                )

            progress.stop()
            selected = _select_search_result(results)
            target_url = selected.url
            progress.start()

        download_task = progress.add_task("Scaricamento pagina accordi...", total=1)
        html, final_url, from_cache = client.fetch_html(
            target_url, use_cache=not no_cache
        )
        progress.advance(download_task)

        parse_task = progress.add_task("Analisi accordi e struttura musicale...", total=1)
        song = parse_song_html(html, url=final_url, remove_capo=no_capo)
        if no_capo:
            song = song.without_capo()
        progress.advance(parse_task)

        if to_key is not None:
            if not song.tonalita:
                raise TransposeError(
                    "Impossibile usare --to-key: la pagina non indica la tonalità originale. "
                    "Usa --transpose <semitoni>."
                )
            semitones = compute_semitones_between_keys(song.tonalita, to_key)
            target_pc, target_minor, _ = parse_key(to_key)
            prefer_flats = (
                True
                if "b" in to_key
                else False
                if "#" in to_key
                else should_use_flats_for_key(target_pc, is_minor=target_minor)
            )
            song = transpose_song(song, semitones, prefer_flats=prefer_flats)
        elif transpose is not None and transpose != 0:
            song = transpose_song(song, transpose)

        stem = build_output_stem(song)
        formats_to_render = (
            ["docx", "pdf"] if output_format == "both" else [output_format]
        )
        render_task = progress.add_task(
            "Generazione documenti stampabili...", total=len(formats_to_render)
        )

        render_results: list[RenderResult] = []
        for fmt in formats_to_render:
            if fmt == "docx":
                res = render_docx(song, out_dir / f"{stem}.docx")
            else:
                res = render_pdf(song, out_dir / f"{stem}.pdf")
            render_results.append(res)
            progress.advance(render_task)

    # Riepilogo finale
    source_note = "cache locale" if from_cache else "download live"
    info_lines = [
        f"[bold]{song.title}[/bold] — [italic]{song.artist}[/italic]",
        f"Tonalità: [cyan]{song.tonalita or 'n/d'}[/cyan]  |  "
        f"Capotasto: [cyan]{song.capo or 'nessuno'}[/cyan]  |  "
        f"Sorgente: [dim]{source_note}[/dim]",
    ]
    console.print(Panel("\n".join(info_lines), title="accordi-bot", border_style="green"))

    for res in render_results:
        col_label = "2 colonne" if res.columns == 2 else "1 colonna"
        page_label = "1 pagina" if res.page_count == 1 else f"{res.page_count} pagine"
        console.print(
            f"[green]✔ Generato:[/green] [bold]{res.output_path}[/bold] "
            f"[dim](font {res.font_size_pt:.1f}pt, {col_label}, {page_label}, "
            f"max {res.max_line_chars} car./riga)[/dim]"
        )
        for warning in res.warnings:
            console.print(f"[yellow]⚠ {warning}[/yellow]")

    return render_results


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, "-v", "--version", prog_name="accordi-bot")
@click.argument("query", required=False)
@click.option(
    "--url",
    type=str,
    default=None,
    help="URL diretto di una pagina brano su accordiespartiti.it (opzionale: puoi anche incollarlo direttamente come argomento).",
)
@click.option(
    "-f",
    "--format",
    "output_format",
    type=click.Choice(["docx", "pdf", "both"], case_sensitive=False),
    default="both",
    show_default=True,
    help="Formato di esportazione desiderato.",
)
@click.option(
    "-o",
    "--out-dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=Path("./output"),
    show_default=True,
    help="Cartella di destinazione dei file generati.",
)
@click.option(
    "--no-capo",
    is_flag=True,
    default=False,
    help="Rimuove l'eventuale indicazione di capotasto dal documento.",
)
@click.option(
    "--no-cache",
    is_flag=True,
    default=False,
    help="Ignora la cache locale e riscarica la pagina dal sito.",
)
@click.option(
    "-t",
    "--transpose",
    type=int,
    default=None,
    help="Traspone gli accordi di N semitoni (es. +2, -3).",
)
@click.option(
    "-k",
    "--to-key",
    type=str,
    default=None,
    help="Traspone gli accordi alla tonalità desiderata (es. FA, LA, MIm, SIb).",
)
def cli(
    query: Optional[str],
    url: Optional[str],
    output_format: str,
    out_dir: Path,
    no_capo: bool,
    no_cache: bool,
    transpose: Optional[int],
    to_key: Optional[str],
) -> None:
    """Scarica accordi da accordiespartiti.it e genera DOCX/PDF in 1 facciata (100% locale, senza AI).

    \b
    Esempi rapidi:
      accordi "Emozioni Battisti"
      accordi https://www.accordiespartiti.it/accordi/italiani/battisti-lucio/emozioni-2/
      accordi "Emozioni Battisti" -f pdf -k FA
      accordi "Verbum Panis" -t +2 -o ~/Scrivania
    """
    if not query and not url:
        console.print(
            "[red]Errore:[/red] passa il titolo di un brano oppure un URL di accordiespartiti.it.\n"
            "Esempio: [bold]accordi \"Emozioni Battisti\"[/bold]"
        )
        sys.exit(2)

    # Se l'utente ha passato direttamente un URL come argomento posizionale, lo riconosce automaticamente
    if query and not url and query.strip().startswith(("http://", "https://")):
        url = query.strip()
        query = None

    try:
        run_pipeline(
            query=query,
            url=url,
            output_format=output_format.lower(),
            out_dir=out_dir,
            no_capo=no_capo,
            no_cache=no_cache,
            transpose=transpose,
            to_key=to_key,
        )
    except TransposeError as exc:
        console.print(f"[red]✖ Errore di trasposizione:[/red] {exc}")
        sys.exit(2)
    except NotFoundError as exc:
        console.print(f"[red]✖ Non trovato:[/red] {exc}")
        sys.exit(1)
    except AccessBlockedError as exc:
        console.print(f"[red]✖ Accesso bloccato:[/red] {exc}")
        sys.exit(1)
    except ScraperError as exc:
        console.print(f"[red]✖ Errore di rete:[/red] {exc}")
        sys.exit(1)
    except ParseError as exc:
        console.print(f"[red]✖ Errore di parsing:[/red] {exc}")
        sys.exit(1)
    except KeyboardInterrupt:
        console.print("\n[yellow]Operazione annullata dall'utente.[/yellow]")
        sys.exit(130)
