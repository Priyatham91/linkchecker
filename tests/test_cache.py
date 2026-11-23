"""Tests for cache.py"""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.cache import URLCache, ValidationResult


def _make_result(cls="OK"):
    return ValidationResult(status_code=200, classification=cls,
                            final_url="https://x.com", response_time_ms=50.0)


def test_cache_miss_claim_returns_none_none():
    c = URLCache()
    result, event = c.claim("https://example.com")
    assert result is None
    assert event is None  # this thread should compute


def test_cache_hit_via_claim():
    c = URLCache()
    r = _make_result("OK")
    c.complete("https://example.com", r)
    result, event = c.claim("https://example.com")
    assert result is r
    assert event is None


def test_get_returns_none_before_complete():
    c = URLCache()
    assert c.get("https://example.com") is None


def test_get_returns_result_after_complete():
    c = URLCache()
    r = _make_result("OK")
    c.complete("https://example.com", r)
    assert c.get("https://example.com") is r


def test_contains():
    c = URLCache()
    c.complete("https://a.com", _make_result())
    assert "https://a.com" in c
    assert "https://b.com" not in c


def test_len():
    c = URLCache()
    c.complete("https://a.com", _make_result("OK"))
    c.complete("https://b.com", _make_result("Broken"))
    assert len(c) == 2


def test_stats():
    c = URLCache()
    c.complete("https://a.com", _make_result("OK"))
    c.complete("https://b.com", _make_result("Broken"))
    c.complete("https://c.com", _make_result("Broken"))
    stats = c.stats()
    assert stats["OK"] == 1
    assert stats["Broken"] == 2


def test_in_flight_second_caller_gets_event():
    """Second claim on a URL that has not yet completed returns an Event."""
    c = URLCache()
    result1, event1 = c.claim("https://example.com")
    assert result1 is None and event1 is None  # first caller owns it

    result2, event2 = c.claim("https://example.com")
    assert result2 is None
    assert event2 is not None  # second caller must wait


def test_in_flight_event_unblocks_on_complete():
    """Threads waiting on an in-flight URL are unblocked when complete() is called."""
    c = URLCache()
    url = "https://example.com"
    expected = _make_result("OK")

    # Simulate first thread claiming
    c.claim(url)

    results = []

    def waiter():
        _, event = c.claim(url)
        event.wait()
        results.append(c.get(url))

    t = threading.Thread(target=waiter)
    t.start()

    # First thread completes
    c.complete(url, expected)
    t.join(timeout=2)

    assert len(results) == 1
    assert results[0] is expected


def test_thread_safety_concurrent_complete():
    c = URLCache()
    errors = []

    def worker(i):
        try:
            url = f"https://url{i}.com"
            _, event = c.claim(url)
            if event is None:
                c.complete(url, _make_result("OK"))
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(100)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(errors) == 0
    assert len(c) == 100
