"""Tests for validator.py — uses mocked requests."""

import sys
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.cache import URLCache, ValidationResult
from src.config import AppConfig
from src.validator import validate_url

CFG = AppConfig(request_timeout=5, retry_attempts=1, user_agent="TestBot/1.0")


def _mock_response(status_code, final_url=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.url = final_url or "https://help.example.com/page"
    return resp


def test_ok_200():
    cache = URLCache()
    url = "https://help.example.com/ok"
    with patch("src.validator._get_session") as mock_session_fn:
        session = MagicMock()
        session.head.return_value = _mock_response(200, final_url=url)
        mock_session_fn.return_value = session

        result = validate_url(url, CFG, cache)
        assert result.classification == "OK"
        assert result.status_code == 200


def test_broken_404():
    cache = URLCache()
    with patch("src.validator._get_session") as mock_session_fn:
        session = MagicMock()
        session.head.return_value = _mock_response(404)
        mock_session_fn.return_value = session

        result = validate_url("https://help.example.com/missing", CFG, cache)
        assert result.classification == "Broken"


def test_gone_410():
    cache = URLCache()
    with patch("src.validator._get_session") as mock_session_fn:
        session = MagicMock()
        session.head.return_value = _mock_response(410)
        mock_session_fn.return_value = session

        result = validate_url("https://help.example.com/retired", CFG, cache)
        assert result.classification == "Gone"


def test_timeout():
    import requests
    cache = URLCache()
    with patch("src.validator._get_session") as mock_session_fn:
        session = MagicMock()
        session.head.side_effect = requests.exceptions.Timeout()
        mock_session_fn.return_value = session

        result = validate_url("https://help.example.com/slow", CFG, cache)
        assert result.classification == "Timeout"
        assert result.status_code is None


def test_cache_reuse():
    """URL is only validated once even if called from multiple threads."""
    cache = URLCache()
    url = "https://help.example.com/cached"
    call_count = 0

    def mock_head(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        return _mock_response(200, final_url=url)

    with patch("src.validator._get_session") as mock_session_fn:
        session = MagicMock()
        session.head.side_effect = mock_head
        mock_session_fn.return_value = session

        results = []
        threads = [
            threading.Thread(target=lambda: results.append(validate_url(url, CFG, cache)))
            for _ in range(10)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert call_count == 1
    assert all(r.classification == "OK" for r in results)


def test_head_405_falls_back_to_get():
    cache = URLCache()
    url = "https://help.example.com/no-head"
    with patch("src.validator._get_session") as mock_session_fn:
        session = MagicMock()
        session.head.return_value = _mock_response(405, final_url=url)
        session.get.return_value = _mock_response(200, final_url=url)
        mock_session_fn.return_value = session

        result = validate_url(url, CFG, cache)
        assert result.classification == "OK"
        session.get.assert_called_once()


def test_redirect_detected_when_final_url_differs():
    cache = URLCache()
    with patch("src.validator._get_session") as mock_session_fn:
        session = MagicMock()
        resp = _mock_response(200, final_url="https://help.example.com/new-page/")
        session.head.return_value = resp
        mock_session_fn.return_value = session

        result = validate_url("https://help.example.com/old-page", CFG, cache)
        assert result.classification == "Redirect"
        assert result.final_url == "https://help.example.com/new-page/"


def test_no_redirect_when_url_unchanged():
    cache = URLCache()
    with patch("src.validator._get_session") as mock_session_fn:
        session = MagicMock()
        resp = _mock_response(200, final_url="https://help.example.com/page")
        session.head.return_value = resp
        mock_session_fn.return_value = session

        result = validate_url("https://help.example.com/page", CFG, cache)
        assert result.classification == "OK"


