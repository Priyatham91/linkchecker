"""Thread-safe URL validation result cache with in-flight deduplication.

Design
------
The cache prevents duplicate network requests for the same destination URL even
when many worker threads discover that URL simultaneously (TOCTOU-safe).

Protocol
--------
1. Thread calls ``claim(url)``.
   - Returns ``(result, None)``  → already cached; use the result directly.
   - Returns ``(None, event)``   → another thread is computing; wait on event.
   - Returns ``(None, None)``    → this thread claimed it; compute then call ``complete()``.
2. After computing, the owner calls ``complete(url, result)`` which stores the
   result and unblocks all waiters.
3. On error the owner must still call ``complete(url, error_result)`` so waiters
   are never left hanging.
"""

from __future__ import annotations

import threading
from typing import Dict, Optional, Tuple


class ValidationResult:
    __slots__ = ("status_code", "classification", "final_url", "response_time_ms", "page_title")

    def __init__(
        self,
        status_code: Optional[int],
        classification: str,
        final_url: str,
        response_time_ms: float,
        page_title: Optional[str] = None,
    ) -> None:
        self.status_code = status_code
        self.classification = classification
        self.final_url = final_url
        self.response_time_ms = response_time_ms
        self.page_title = page_title

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"ValidationResult(status={self.status_code}, "
            f"classification={self.classification!r}, "
            f"final_url={self.final_url!r})"
        )


class URLCache:
    """Stores ValidationResult objects keyed by URL.

    Prevents duplicate network requests: if thread A is already fetching URL X
    and thread B asks for X, B waits for A's result instead of firing a second
    request.
    """

    def __init__(self) -> None:
        self._store: Dict[str, ValidationResult] = {}
        self._in_flight: Dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Primary API for validators
    # ------------------------------------------------------------------

    def claim(self, url: str) -> Tuple[Optional[ValidationResult], Optional[threading.Event]]:
        """Atomically check cache and claim the right to compute a URL.

        Returns
        -------
        (result, None)   — cache hit; use result, no work needed.
        (None, event)    — another thread owns it; call event.wait() then
                           re-read with get().
        (None, None)     — this thread now owns it; compute and call complete().
        """
        with self._lock:
            if url in self._store:
                return self._store[url], None
            if url in self._in_flight:
                return None, self._in_flight[url]
            # Claim ownership
            event = threading.Event()
            self._in_flight[url] = event
            return None, None

    def complete(self, url: str, result: ValidationResult) -> None:
        """Store result and unblock all threads waiting on this URL."""
        with self._lock:
            self._store[url] = result
            event = self._in_flight.pop(url, None)
        if event:
            event.set()

    def get(self, url: str) -> Optional[ValidationResult]:
        """Simple read — returns None if not yet cached."""
        with self._lock:
            return self._store.get(url)

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    def __contains__(self, url: str) -> bool:
        with self._lock:
            return url in self._store

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)

    def stats(self) -> Dict[str, int]:
        """Return a breakdown of cached result classifications."""
        with self._lock:
            counts: Dict[str, int] = {}
            for r in self._store.values():
                counts[r.classification] = counts.get(r.classification, 0) + 1
        return counts
