"""Client HTTP per accordiespartiti.it con rate limiting, robots.txt e cache locale."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode, urlparse
from urllib.robotparser import RobotFileParser

import requests

from accordi_bot.models import SearchResult
from accordi_bot.parser import parse_search_results

BASE_URL = "https://www.accordiespartiti.it/"
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "accordi_bot"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36 accordi-bot/1.0"
)


class ScraperError(Exception):
    """Errore generico durante lo scaricamento da accordiespartiti.it."""


class NotFoundError(ScraperError):
    """Errore sollevato quando una pagina risponde con HTTP 404."""


class AccessBlockedError(ScraperError):
    """Errore sollevato quando robots.txt o il server bloccano l'accesso."""


class AccordiScraper:
    """Scarica pagine e risultati di ricerca da accordiespartiti.it.

    Caratteristiche:
    - Rate limiting rigoroso (almeno 1 secondo tra due richieste HTTP reali).
    - Rispetto automatico di `robots.txt`.
    - Cache locale su disco in `~/.cache/accordi_bot/` indicizzata per SHA-256 dell'URL.
    - Gestione esplicita di encoding UTF-8, redirect, 404 e blocchi anti-bot.
    """

    def __init__(
        self,
        *,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        min_interval_seconds: float = 1.0,
        timeout_seconds: float = 15.0,
        user_agent: str = DEFAULT_USER_AGENT,
        session: Optional[requests.Session] = None,
        respect_robots: bool = True,
    ) -> None:
        self.cache_dir = cache_dir
        self.min_interval_seconds = min_interval_seconds
        self.timeout_seconds = timeout_seconds
        self.user_agent = user_agent
        self.respect_robots = respect_robots
        self._last_request_ts: float = 0.0
        self._robots_cache: dict[str, RobotFileParser] = {}

        self.session = session if session is not None else requests.Session()
        self.session.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "it-IT,it;q=0.9,en;q=0.7",
            }
        )

    def _cache_path(self, url: str) -> Path:
        """Restituisce il percorso del file di cache per un determinato URL."""
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self.cache_dir / f"{digest}.html"

    def _read_cache(self, url: str) -> Optional[str]:
        """Legge l'HTML dalla cache locale se presente."""
        path = self._cache_path(url)
        if path.is_file():
            return path.read_text(encoding="utf-8")
        return None

    def _write_cache(self, url: str, html: str) -> None:
        """Salva l'HTML scaricato nella cache locale."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self._cache_path(url)
        path.write_text(html, encoding="utf-8")

    def _wait_rate_limit(self) -> None:
        """Garantisce un intervallo minimo di `min_interval_seconds` tra le richieste."""
        if self._last_request_ts <= 0.0:
            return
        elapsed = time.monotonic() - self._last_request_ts
        remaining = self.min_interval_seconds - elapsed
        if remaining > 0:
            time.sleep(remaining)

    def _check_robots(self, url: str) -> None:
        """Verifica che l'URL sia consentito da `robots.txt` del dominio."""
        if not self.respect_robots:
            return

        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self._robots_cache:
            robots_url = f"{origin}/robots.txt"
            rp = RobotFileParser()
            rp.set_url(robots_url)
            try:
                self._wait_rate_limit()
                resp = self.session.get(robots_url, timeout=self.timeout_seconds)
                self._last_request_ts = time.monotonic()
                if resp.status_code == 200:
                    rp.parse(resp.text.splitlines())
                else:
                    # Se robots.txt non esiste (404), lo standard consente il crawling
                    rp.parse([])
            except requests.RequestException:
                # Non blocchiamo se robots.txt fallisce temporaneamente, ma non aggiriamo nulla
                rp.parse([])
            self._robots_cache[origin] = rp

        if not self._robots_cache[origin].can_fetch(self.user_agent, url):
            raise AccessBlockedError(
                f"Accesso negato da robots.txt per l'URL: {url}"
            )

    def fetch_html(self, url: str, *, use_cache: bool = True) -> tuple[str, str, bool]:
        """Scarica l'HTML di una pagina gestendo cache, rate limit, UTF-8 e errori.

        Args:
            url: URL della pagina da scaricare.
            use_cache: Se True controlla prima la cache locale.

        Returns:
            Tupla `(html, final_url, from_cache)`.

        Raises:
            NotFoundError: Se il server restituisce 404.
            AccessBlockedError: Se bloccato da robots.txt o da HTTP 403/429.
            ScraperError: Per errori di rete o altri codici HTTP non 200.
        """
        if use_cache:
            cached = self._read_cache(url)
            if cached is not None:
                return cached, url, True

        self._check_robots(url)
        self._wait_rate_limit()

        try:
            response = self.session.get(
                url,
                timeout=self.timeout_seconds,
                allow_redirects=True,
            )
            self._last_request_ts = time.monotonic()
        except requests.Timeout as exc:
            raise ScraperError(
                f"Timeout durante la connessione a {url}. Riprova più tardi."
            ) from exc
        except requests.ConnectionError as exc:
            raise ScraperError(
                f"Impossibile raggiungere il sito ({url}). Verifica la connessione."
            ) from exc
        except requests.RequestException as exc:
            raise ScraperError(f"Errore HTTP imprevisto: {exc}") from exc

        if response.status_code == 404:
            raise NotFoundError(f"Pagina non trovata (404): {url}")
        if response.status_code in (403, 429):
            raise AccessBlockedError(
                f"Il sito ha bloccato la richiesta (HTTP {response.status_code}). "
                "Il bot si ferma nel rispetto del sito."
            )
        if response.status_code >= 400:
            raise ScraperError(
                f"Risposta HTTP inattesa ({response.status_code}) per {url}"
            )

        # Forza decodifica UTF-8 se l'header omette o sbaglia il charset
        response.encoding = response.apparent_encoding or "utf-8"
        if response.encoding.lower() in ("iso-8859-1", "latin-1", "ascii"):
            response.encoding = "utf-8"

        html = response.text
        final_url = response.url or url

        if use_cache:
            self._write_cache(url, html)
            if final_url != url:
                self._write_cache(final_url, html)

        return html, final_url, False

    def search(self, query: str) -> list[SearchResult]:
        """Esegue una ricerca su accordiespartiti.it tramite `?s=<query>`.

        Args:
            query: Titolo del brano e/o nome dell'artista.

        Returns:
            Lista di `SearchResult` trovati.
        """
        cleaned_query = query.strip()
        if not cleaned_query:
            return []

        search_url = f"{BASE_URL}?{urlencode({'s': cleaned_query})}"
        html, _, _ = self.fetch_html(search_url, use_cache=False)
        return parse_search_results(html, base_url=BASE_URL)
