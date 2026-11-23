"""URL validator — checks destination links and classifies results."""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.cache import URLCache, ValidationResult
from src.config import AppConfig

logger = logging.getLogger(__name__)

# One session per worker thread — reuses TCP/TLS connections across requests.
_thread_local = threading.local()

_LOGIN_URL_PATTERNS = ("/login", "/signin", "/sign-in", "cold-join", "uas/login", "/auth/")


def _is_login_wall(final_url: str) -> bool:
    u = final_url.lower()
    return any(p in u for p in _LOGIN_URL_PATTERNS)


def _classify(
    status_code: Optional[int],
    error: Optional[str],
    was_redirected: bool = False,
    final_url: str = "",
) -> str:
    if error == "Timeout":
        return "Timeout"
    if error:
        return "Error"
    if status_code is None:
        return "Error"
    if status_code == 200:
        if was_redirected:
            return "Login Wall" if _is_login_wall(final_url) else "Redirect"
        return "OK"
    if status_code in (301, 302, 303, 307, 308):
        return "Login Wall" if _is_login_wall(final_url) else "Redirect"
    if status_code == 403:
        return "Access Denied"
    if status_code == 404:
        return "Broken"
    if status_code == 410:
        return "Gone"
    if status_code == 429:
        return "Rate Limited"
    if 500 <= status_code < 600:
        return "Server Error"
    return f"HTTP {status_code}"


def _get_session(cfg: AppConfig) -> requests.Session:
    """Return (or lazily create) the thread-local requests.Session."""
    session = getattr(_thread_local, "validator_session", None)
    if session is None:
        retry = Retry(
            total=cfg.retry_attempts,
            backoff_factor=1.5,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=["HEAD", "GET"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        session = requests.Session()
        session.headers.update({"User-Agent": cfg.user_agent})
        if cfg.session_cookie:
            session.headers.update({"Cookie": cfg.session_cookie})
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _thread_local.validator_session = session
    return session


def _do_request(url: str, cfg: AppConfig) -> tuple[Optional[int], str, Optional[str], bool]:
    """Perform HEAD (-> GET fallback) and return (status_code, final_url, error, was_redirected)."""
    session = _get_session(cfg)
    if cfg.request_delay_ms > 0:
        time.sleep(cfg.request_delay_ms / 1000)
    try:
        response = session.head(url, timeout=cfg.request_timeout, allow_redirects=True)
        if response.status_code == 405:
            response = session.get(url, timeout=cfg.request_timeout, allow_redirects=True)
        was_redirected = response.url.rstrip("/") != url.rstrip("/")
        return response.status_code, response.url, None, was_redirected

    except requests.exceptions.Timeout:
        logger.warning("Timeout validating: %s", url)
        return None, url, "Timeout", False

    except requests.exceptions.ConnectionError as exc:
        logger.warning("Connection error validating %s: %s", url, exc)
        return None, url, f"ConnectionError: {exc}", False

    except Exception as exc:
        logger.error("Unexpected error validating %s: %s", url, exc)
        return None, url, str(exc), False


def validate_url(url: str, cfg: AppConfig, cache: URLCache) -> ValidationResult:
    """Validate a single destination URL, using the cache to avoid duplicate requests.

    Thread-safe: if two threads call validate_url() for the same URL simultaneously,
    only one performs the network request; the other waits and reuses the result.
    """
    result, event = cache.claim(url)

    if result is not None:
        # Cache hit
        logger.debug("Cache hit: %s -> %s", url, result.classification)
        return result

    if event is not None:
        # Another thread is computing this URL — wait for it
        logger.debug("Waiting for in-flight validation: %s", url)
        event.wait()
        return cache.get(url)  # type: ignore[return-value]

    # This thread owns the computation
    t0 = time.monotonic()
    status_code, final_url, error, was_redirected = _do_request(url, cfg)
    elapsed_ms = (time.monotonic() - t0) * 1000

    result = ValidationResult(
        status_code=status_code,
        classification=_classify(status_code, error, was_redirected, final_url),
        final_url=final_url,
        response_time_ms=round(elapsed_ms, 1),
    )
    cache.complete(url, result)
    logger.debug("Validated %s -> %s (%s ms)", url, result.classification, result.response_time_ms)
    return result
