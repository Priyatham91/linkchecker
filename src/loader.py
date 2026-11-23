"""Article loader — reads input Excel or CSV files."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, NamedTuple
from urllib.parse import urlparse

import pandas as pd

logger = logging.getLogger(__name__)

# Accepted column name variants (lowercased, spaces→underscore)
_URL_ALIASES = {"article_url", "publish_url", "publishurl", "live_url", "liveurl",
                "url", "link", "page_url", "article_link"}
_HELPCENTER_ALIASES = {"help_center", "helpcenter", "product", "category", "team"}


class Article(NamedTuple):
    help_center: str
    article_url: str


def _is_valid_url(url: str) -> bool:
    try:
        result = urlparse(url)
        return result.scheme in ("http", "https") and bool(result.netloc)
    except Exception:
        return False


def _normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Rename columns to canonical names (article_url, help_center) where possible."""
    mapping = {}
    normalised = {c: c.strip().lower().replace(" ", "_") for c in df.columns}
    df.columns = list(normalised.values())

    url_col = next((c for c in df.columns if c in _URL_ALIASES), None)
    hc_col = next((c for c in df.columns if c in _HELPCENTER_ALIASES), None)

    if url_col and url_col != "article_url":
        mapping[url_col] = "article_url"
    if hc_col and hc_col != "help_center":
        mapping[hc_col] = "help_center"

    if mapping:
        df = df.rename(columns=mapping)
        logger.info("Column mapping applied: %s", mapping)

    return df


def load_articles(file_path: str | Path) -> List[Article]:
    """Load articles from an Excel (.xlsx) or CSV (.csv) file.

    Required column (flexible names): article_url / publish_url / url / link
    Optional column: help_center / product / category  (defaults to filename stem)
    Invalid rows are skipped and logged.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")

    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        df = pd.read_excel(path, dtype=str)
    elif suffix == ".csv":
        df = pd.read_csv(path, dtype=str)
    else:
        raise ValueError(f"Unsupported file type: {suffix}. Use .xlsx or .csv")

    df = _normalise_columns(df)

    if "article_url" not in df.columns:
        raise ValueError(
            f"Could not find a URL column. Expected one of: {sorted(_URL_ALIASES)}. "
            f"Found: {list(df.columns)}"
        )

    # Default help_center to filename stem if column absent
    default_hc = path.stem
    if "help_center" not in df.columns:
        logger.info("No help_center column found — defaulting to '%s'", default_hc)
        df["help_center"] = default_hc

    articles: List[Article] = []
    skipped = 0

    for idx, row in df.iterrows():
        help_center = str(row.get("help_center", default_hc)).strip()
        article_url = str(row.get("article_url", "")).strip()

        if (not help_center or help_center.lower() == "nan"
                or not article_url or article_url.lower() == "nan"):
            logger.warning("Row %d: empty value — skipped.", idx + 2)
            skipped += 1
            continue

        if not _is_valid_url(article_url):
            logger.warning("Row %d: invalid URL '%s' — skipped.", idx + 2, article_url)
            skipped += 1
            continue

        articles.append(Article(help_center=help_center, article_url=article_url))

    logger.info("Loaded %d articles (%d rows skipped) from %s",
                len(articles), skipped, path.name)
    return articles
