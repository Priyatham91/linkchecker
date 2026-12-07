"""Configuration loader for WebSlinger — the Help Center Link Checker."""

from __future__ import annotations

import logging
from http.cookies import SimpleCookie
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import yaml

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.yaml"


@dataclass
class AppConfig:
    internal_domains: List[str] = field(default_factory=list)
    max_workers: int = 10
    request_timeout: int = 10
    retry_attempts: int = 2
    request_delay_ms: int = 0
    user_agent: str = "WebSlinger/1.0"
    session_cookie: Optional[str] = field(default=None, repr=False)

    def apply_session_cookie(self, session) -> None:
        if not self.session_cookie: return
        parsed = SimpleCookie()
        parsed.load(self.session_cookie)
        for domain in self.internal_domains:
            for name, morsel in parsed.items():
                session.cookies.set(name, morsel.value, domain=domain, path="/")

    def is_internal(self, hostname: str) -> bool:
        """Return True if *hostname* matches any configured internal domain."""
        hostname = hostname.lower().lstrip("www.")
        return any(hostname == d.lower() or hostname.endswith("." + d.lower())
                   for d in self.internal_domains)


def load_config(path: Path | str = DEFAULT_CONFIG_PATH) -> AppConfig:
    """Load configuration from a YAML file.

    Falls back to defaults if the file is missing or a key is absent.
    """
    path = Path(path)
    if not path.exists():
        logger.warning("Config file not found at %s — using defaults.", path)
        return AppConfig()

    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}

    cfg = AppConfig(
        internal_domains=[str(d) for d in raw.get("internal_domains", [])],
        max_workers=int(raw.get("max_workers", 10)),
        request_timeout=int(raw.get("request_timeout", 10)),
        retry_attempts=int(raw.get("retry_attempts", 2)),
        request_delay_ms=int(raw.get("request_delay_ms", 0)),
        user_agent=str(raw.get("user_agent", "WebSlinger/1.0")),
        session_cookie=raw.get("session_cookie") or None,
    )
    logger.debug("Config loaded from %s: %s", path, cfg)
    return cfg
