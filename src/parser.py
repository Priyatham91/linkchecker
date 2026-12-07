"""HTML parser — extracts and filters internal hyperlinks."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from src.config import AppConfig

logger = logging.getLogger(__name__)

IGNORED_SCHEMES = {"mailto", "tel", "javascript"}


@dataclass
class ExtractedLink:
    link_text: str
    raw_href: str
    absolute_url: str
    context: str = ""


def _find_content_root(soup: BeautifulSoup) -> Tag:
    """Return the narrowest semantic content container available.

    Precedence:  <article>  →  <main>  →  entire document
    This avoids scraping navigation menus, headers, and footers.
    """
    return soup.find("article") or soup.find("main") or soup


def extract_internal_links(
    html: str,
    base_url: str,
    cfg: AppConfig,
) -> List[ExtractedLink]:
    """Parse *html* and return internal links found inside the article content.

    Scoped to <article> (or <main>, or full document as a last resort) so that
    navigation and footer links are excluded.

    Filters out:
    - mailto:, tel:, javascript: schemes
    - Pure fragment anchors (#...)
    - Links whose hostname is not in cfg.internal_domains
    """
    soup = BeautifulSoup(html, "lxml")
    root = _find_content_root(soup)
    scope = "article" if soup.find("article") else ("main" if soup.find("main") else "document")
    logger.debug("Link extraction scoped to <%s> for %s", scope, base_url)

    seen: set[str] = set()
    links: List[ExtractedLink] = []

    for tag in root.find_all("a", href=True):
        raw_href: str = tag["href"].strip()

        if not raw_href or raw_href.startswith("#"):
            continue

        parsed_raw = urlparse(raw_href)
        if parsed_raw.scheme in IGNORED_SCHEMES:
            continue

        absolute = urljoin(base_url, raw_href)

        # Strip fragment — we validate the page, not the anchor position
        parsed_abs = urlparse(absolute)
        clean_url = parsed_abs._replace(fragment="").geturl()

        if not cfg.is_internal(parsed_abs.hostname or ""):
            continue

        if clean_url in seen:
            continue
        seen.add(clean_url)

        link_text = tag.get_text(separator=" ", strip=True) or raw_href
        links.append(ExtractedLink(
            link_text=link_text,
            raw_href=raw_href,
            absolute_url=clean_url,
            context=(tag.find_parent(["p", "li", "td", "th"]).get_text(" ", strip=True)[:500] if tag.find_parent(["p", "li", "td", "th"]) else link_text),
        ))

    logger.debug("Extracted %d unique internal links from %s", len(links), base_url)
    return links
