"""Test end-to-end con HTTP mockato dai fixture locali (zero chiamate di rete)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

import accordi_bot.cli as cli_module
from accordi_bot.scraper import AccordiScraper, NotFoundError

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
BRANO1_URL = (
    "https://www.accordiespartiti.it/accordi/musica-popolare/"
    "canti-liturgici/verbum-panis/"
)


def _mock_response(text: str, *, status_code: int = 200, url: str = BRANO1_URL) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.url = url
    resp.apparent_encoding = "utf-8"
    resp.encoding = "utf-8"
    return resp


def test_e2e_pipeline_with_mocked_url(tmp_path: Path) -> None:
    """Pipeline completa --url da fixture reale -> generazione DOCX + PDF."""
    fixture_html = (FIXTURES_DIR / "brano1.html").read_text(encoding="utf-8")

    fake_session = MagicMock()
    fake_session.headers = {}
    fake_session.get.return_value = _mock_response(fixture_html, url=BRANO1_URL)

    scraper = AccordiScraper(
        cache_dir=tmp_path / "cache",
        min_interval_seconds=0.0,
        session=fake_session,
        respect_robots=False,
    )

    out_dir = tmp_path / "output"
    results = cli_module.run_pipeline(
        query=None,
        url=BRANO1_URL,
        output_format="both",
        out_dir=out_dir,
        no_capo=False,
        scraper=scraper,
    )

    assert len(results) == 2
    docx_path = out_dir / "Verbum_Panis_-_Canti_Liturgici.docx"
    pdf_path = out_dir / "Verbum_Panis_-_Canti_Liturgici.pdf"
    assert docx_path.is_file()
    assert pdf_path.is_file()
    assert all(res.warnings == [] for res in results)

    # Verifica che la cache sia stata popolata e riutilizzata alla seconda chiamata
    html_cached, _, from_cache = scraper.fetch_html(BRANO1_URL, use_cache=True)
    assert from_cache is True
    assert "Verbum Panis" in html_cached


def test_e2e_cli_search_unique_match(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test CLI tramite CliRunner con ricerca a match univoco mockata."""
    fixture_html = (FIXTURES_DIR / "brano1.html").read_text(encoding="utf-8")
    search_html = f"""
    <html><body>
      <div id="content">
        <div class="post">
          <h2><a href="{BRANO1_URL}">Verbum Panis</a></h2>
          <span id="category-name">Canti Liturgici</span>
        </div>
      </div>
    </body></html>
    """

    def fake_get(url: str, **kwargs):
        if "?s=" in url:
            return _mock_response(search_html, url=url)
        return _mock_response(fixture_html, url=BRANO1_URL)

    fake_session = MagicMock()
    fake_session.headers = {}
    fake_session.get.side_effect = fake_get

    mocked_scraper = AccordiScraper(
        cache_dir=tmp_path / "cache",
        min_interval_seconds=0.0,
        session=fake_session,
        respect_robots=False,
    )
    monkeypatch.setattr(cli_module, "AccordiScraper", lambda: mocked_scraper)

    runner = CliRunner()
    out_dir = tmp_path / "cli_out"
    res = runner.invoke(
        cli_module.cli,
        ["Verbum Panis", "--format", "both", "--out-dir", str(out_dir)],
    )

    assert res.exit_code == 0, res.output
    assert (out_dir / "Verbum_Panis_-_Canti_Liturgici.docx").is_file()
    assert (out_dir / "Verbum_Panis_-_Canti_Liturgici.pdf").is_file()


def test_scraper_404_raises_not_found(tmp_path: Path) -> None:
    """HTTP 404 deve sollevare NotFoundError con messaggio chiaro."""
    fake_session = MagicMock()
    fake_session.headers = {}
    fake_session.get.return_value = _mock_response("Not Found", status_code=404)

    scraper = AccordiScraper(
        cache_dir=tmp_path / "cache",
        min_interval_seconds=0.0,
        session=fake_session,
        respect_robots=False,
    )

    with pytest.raises(NotFoundError):
        scraper.fetch_html("https://www.accordiespartiti.it/accordi/inesistente/")
