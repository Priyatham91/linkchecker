"""HTML fetcher — downloads source articles with retry and redirect support.

Local mode
----------
Pass an ``html_dir`` to ``fetch_article()`` to read from a folder of exported
HTML files instead of making HTTP requests.  The tool maps each article URL to
a file using the last path segment of the URL:

    https://help.company.com/article/a543685  →  html_dir/a543685.html

This is the recommended approach when running against a legacy CMS export:
no network required, no bot detection, no login walls.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.config import AppConfig

logger = logging.getLogger(__name__)

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)

# One session per worker thread — reuses connections across article fetches.
_thread_local = threading.local()


@dataclass
class FetchResult:
    url: str
    html: Optional[str]
    title: Optional[str]
    status_code: Optional[int]
    error: Optional[str]
    final_url: str
    source: str = "http"  # "http" | "local"


def _slug(url: str) -> str:
    """Return the last non-empty path segment of a URL, used as filename stem."""
    from urllib.parse import urlparse
    parts = [p for p in urlparse(url).path.split("/") if p]
    return parts[-1] if parts else "index"


def fetch_article_local(url: str, html_dir: Path) -> FetchResult:
    """Read article HTML from a local file instead of making an HTTP request.

    Looks for  html_dir/<slug>.html  where <slug> is the last URL path segment.
    Returns a FetchResult with source="local"; error is set if the file is missing.
    """
    slug = _slug(url)
    candidates = [
        html_dir / f"{slug}.html",
        html_dir / f"{slug}.htm",
        html_dir / slug,           # already has extension
    ]
    for path in candidates:
        if path.exists():
            try:
                html = path.read_text(encoding="utf-8", errors="replace")
                m = _TITLE_RE.search(html)
                title = m.group(1).strip() if m else slug
                logger.debug("Local file read: %s -> %s", url, path.name)
                return FetchResult(
                    url=url, html=html, title=title,
                    status_code=200, error=None, final_url=url, source="local",
                )
            except Exception as exc:
                return FetchResult(url=url, html=None, title=None,
                                   status_code=None, error=str(exc),
                                   final_url=url, source="local")

    error = f"Local file not found (tried: {[str(c) for c in candidates]})"
    logger.warning("Local fetch failed for %s: %s", url, error)
    return FetchResult(url=url, html=None, title=None,
                       status_code=None, error=error, final_url=url, source="local")


def _get_session(cfg: AppConfig) -> requests.Session:
    """Return (or lazily create) the thread-local requests.Session."""
    session = getattr(_thread_local, "fetcher_session", None)
    if session is None:
        retry = Retry(
            total=cfg.retry_attempts,
            backoff_factor=1.0,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=["GET", "HEAD"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        session = requests.Session()
        session.headers.update({"User-Agent": cfg.user_agent})
        if cfg.session_cookie:
            session.headers.update({"Cookie": cfg.session_cookie})
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _thread_local.fetcher_session = session
    return session


def fetch_article(url: str, cfg: AppConfig,
                  html_dir: Optional[Path] = None) -> FetchResult:
    """Fetch a source article — from a local file if html_dir is set, else HTTP.

    Returns a FetchResult; never raises — errors are recorded in .error.
    """
    if html_dir is not None:
        return fetch_article_local(url, html_dir)

    if cfg.request_delay_ms > 0:
        time.sleep(cfg.request_delay_ms / 1000)
    session = _get_session(cfg)
    try:
        response = session.get(url, timeout=cfg.request_timeout, allow_redirects=True)
        html = response.text
        title: Optional[str] = None
        m = _TITLE_RE.search(html)
        if m:
            title = m.group(1).strip()

        return FetchResult(
            url=url, html=html, title=title,
            status_code=response.status_code, error=None,
            final_url=response.url, source="http",
        )
    except requests.exceptions.Timeout:
        logger.warning("Timeout fetching source article: %s", url)
        return FetchResult(url=url, html=None, title=None,
                           status_code=None, error="Timeout", final_url=url)
    except requests.exceptions.ConnectionError as exc:
        logger.warning("Connection error fetching %s: %s", url, exc)
        return FetchResult(url=url, html=None, title=None,
                           status_code=None, error=f"ConnectionError: {exc}", final_url=url)
    except Exception as exc:
        logger.error("Unexpected error fetching %s: %s", url, exc)
        return FetchResult(url=url, html=None, title=None,
                           status_code=None, error=str(exc), final_url=url)
