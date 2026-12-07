"""Main entry point — orchestrates the full link-checking pipeline.

Pipeline
--------
Phase 1 – Fetch all source articles in parallel.
Phase 2 – Extract links from every fetched article (single-threaded, CPU-only).
Phase 3 – Validate all *unique* destination URLs in parallel.
Phase 4 – Assemble records from cached results and write the report.

Separating fetch from validation means:
- Article workers are never blocked waiting for destination URL checks.
- Destination URL validation has its own dedicated thread pool.
- Global link deduplication happens before any validation starts.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Set

from tqdm import tqdm

sys.path.insert(0, str(Path(__file__).parent))

from src.cache import URLCache, ValidationResult
from src.config import AppConfig, load_config
from src.fetcher import FetchResult, fetch_article
from src.loader import Article, load_articles
from src.parser import ExtractedLink, extract_internal_links
from src.reporter import LinkRecord, SummaryStats, write_report
from src.validator import validate_url

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

def _setup_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "link_checker.log"
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.stream.reconfigure(encoding="utf-8", errors="replace") if hasattr(
        console_handler.stream, "reconfigure") else None
    logging.basicConfig(
        level=logging.INFO,
        format=fmt,
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            console_handler,
        ],
    )


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Internal types
# ---------------------------------------------------------------------------

class _LinkTask(NamedTuple):
    article: Article
    title: str
    link: ExtractedLink


# ---------------------------------------------------------------------------
# Pipeline phases
# ---------------------------------------------------------------------------

def _phase1_fetch(
    articles: List[Article],
    cfg: AppConfig,
    html_dir: Optional[Path] = None,
    on_progress: Optional[Callable] = None,
) -> Dict[Article, FetchResult]:
    """Fetch all source articles in parallel. Returns a map of article -> result.

    If html_dir is set, reads from local HTML files instead of making HTTP requests.
    """
    mode = f"local ({html_dir})" if html_dir else "HTTP"
    logger.info("Article fetch mode: %s", mode)
    results: Dict[Article, FetchResult] = {}

    if on_progress:
        on_progress("phase", {"name": "Fetching articles", "total": len(articles)})

    done = 0
    with ThreadPoolExecutor(max_workers=cfg.max_workers) as executor:
        futures = {
            executor.submit(fetch_article, a.article_url, cfg, html_dir): a
            for a in articles
        }
        desc = "Phase 1/3  Reading local files" if html_dir else "Phase 1/3  Fetching articles"
        with tqdm(total=len(articles), desc=desc, unit="article") as pbar:
            for future in as_completed(futures):
                article = futures[future]
                try:
                    results[article] = future.result()
                except Exception as exc:
                    logger.error("Unhandled error fetching %s: %s", article.article_url, exc)
                    results[article] = FetchResult(
                        url=article.article_url, html=None, title=None,
                        status_code=None, error=str(exc), final_url=article.article_url,
                    )
                done += 1
                if on_progress:
                    on_progress("tick", {"current": done, "total": len(articles)})
                pbar.update(1)

    return results


def _phase2_extract(
    fetch_map: Dict[Article, FetchResult],
    cfg: AppConfig,
    stats: SummaryStats,
) -> List[_LinkTask]:
    """Extract links from all successfully fetched articles."""
    tasks: List[_LinkTask] = []

    for article, fetch_result in fetch_map.items():
        if fetch_result.error or not fetch_result.html:
            stats.articles_with_fetch_errors += 1
            logger.warning("Skipping link extraction for %s: %s",
                           article.article_url, fetch_result.error)
            continue

        # Skip articles that returned a non-200 status — we'd be scraping an
        # error page (e.g. a 404 template) rather than the real article content.
        if fetch_result.status_code and fetch_result.status_code != 200:
            stats.articles_with_fetch_errors += 1
            logger.warning(
                "Source article returned HTTP %s — skipping link extraction: %s",
                fetch_result.status_code, article.article_url,
            )
            continue

        links = extract_internal_links(fetch_result.html, fetch_result.final_url, cfg)
        title = fetch_result.title or article.article_url
        stats.internal_links_found += len(links)
        for link in links:
            tasks.append(_LinkTask(article=article, title=title, link=link))

    return tasks


def _phase3_validate(
    tasks: List[_LinkTask],
    cfg: AppConfig,
    cache: URLCache,
    on_progress: Optional[Callable] = None,
) -> None:
    """Validate every unique destination URL in parallel."""
    unique_urls = list({t.link.absolute_url for t in tasks})
    logger.info("Unique destination URLs to validate: %d", len(unique_urls))

    if on_progress:
        on_progress("phase", {"name": "Validating links", "total": len(unique_urls)})

    done = 0
    with ThreadPoolExecutor(max_workers=cfg.max_workers) as executor:
        futures = {executor.submit(validate_url, url, cfg, cache): url
                   for url in unique_urls}
        with tqdm(total=len(unique_urls), desc="Phase 2/3  Validating links", unit="url") as pbar:
            for future in as_completed(futures):
                url = futures[future]
                try:
                    future.result()
                except Exception as exc:
                    logger.error("Unhandled error validating %s: %s", url, exc)
                done += 1
                if on_progress:
                    on_progress("tick", {"current": done, "total": len(unique_urls)})
                pbar.update(1)


def _phase4_assemble(tasks: List[_LinkTask], cache: URLCache) -> List[LinkRecord]:
    """Build LinkRecord list from cached validation results."""
    records: List[LinkRecord] = []
    for task in tasks:
        result = cache.get(task.link.absolute_url)
        if result is None:
            # Shouldn't happen — log and synthesise an error record
            logger.error("No cached result for %s after validation phase", task.link.absolute_url)
            result = ValidationResult(
                status_code=None, classification="Error",
                final_url=task.link.absolute_url, response_time_ms=0.0,
            )
        records.append(LinkRecord(
            help_center=task.article.help_center,
            source_article_url=task.article.article_url,
            source_article_title=task.title,
            link_text=task.link.link_text,
            destination_url=task.link.absolute_url,
            status_code=result.status_code,
            classification=result.classification,
            final_url=result.final_url,
            target_title=result.page_title,
            link_context=task.link.context,
        ))
    return records


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run(
    input_file: Path,
    config_file: Path,
    output_dir: Path,
    log_dir: Path,
    html_dir: Optional[Path] = None,
    on_progress: Optional[Callable[[str, dict], None]] = None,
) -> SummaryStats:
    _setup_logging(log_dir)

    start_dt = datetime.now(timezone.utc)
    start_ts = time.monotonic()
    logger.info("=== WebSlinger started at %s ===", start_dt.isoformat())
    if html_dir:
        logger.info("Local HTML mode: reading articles from %s", html_dir)

    cfg = load_config(config_file)
    articles = load_articles(input_file)
    logger.info("Articles to scan: %d", len(articles))

    if on_progress:
        on_progress("start", {"total_articles": len(articles)})

    cache = URLCache()
    stats = SummaryStats(
        articles_scanned=len(articles),
        start_time=start_dt.isoformat(),
    )

    # --- Three-phase pipeline ---
    fetch_map = _phase1_fetch(articles, cfg, html_dir, on_progress)
    tasks = _phase2_extract(fetch_map, cfg, stats)
    _phase3_validate(tasks, cfg, cache, on_progress)
    all_records = _phase4_assemble(tasks, cache)

    # --- Tally stats ---
    cache_stats = cache.stats()
    articles_with_issues: Set[str] = {
        r.source_article_url for r in all_records
        if r.classification != "OK"
    }

    stats.unique_links_validated = len(cache)
    stats.broken_links = cache_stats.get("Broken", 0) + cache_stats.get("Gone", 0)
    stats.redirects = cache_stats.get("Redirect", 0)
    stats.login_walls = cache_stats.get("Login Wall", 0)
    stats.timeouts = cache_stats.get("Timeout", 0)
    stats.access_denied = cache_stats.get("Access Denied", 0)
    stats.server_errors = cache_stats.get("Server Error", 0)
    stats.articles_with_issues = len(articles_with_issues)

    known = {"Broken", "Gone", "Redirect", "Login Wall", "Timeout", "Access Denied",
             "Server Error", "OK", "Error", "Rate Limited"}
    stats.extra_classifications = {k: v for k, v in cache_stats.items() if k not in known}

    end_dt = datetime.now(timezone.utc)
    stats.end_time = end_dt.isoformat()
    stats.duration_seconds = round(time.monotonic() - start_ts, 2)

    logger.info(
        "=== Scan complete in %s s | Articles: %d | Links: %d | "
        "Unique validated: %d | Broken: %d | Redirects: %d | "
        "Timeouts: %d | Articles with issues: %d ===",
        stats.duration_seconds, stats.articles_scanned, stats.internal_links_found,
        stats.unique_links_validated, stats.broken_links, stats.redirects,
        stats.timeouts, stats.articles_with_issues,
    )

    write_report(all_records, stats, output_dir, source_file=input_file.name)
    logger.info("Outputs written to: %s", output_dir)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(
        description="WebSlinger \U0001F577\uFE0F  —  Help Center Broken Link Checker",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("-i", "--input", default="input/articles.xlsx",
                        help="Path to articles.xlsx or articles.csv")
    parser.add_argument("-c", "--config", default="config.yaml",
                        help="Path to config.yaml")
    parser.add_argument("-o", "--output", default="output",
                        help="Directory for output files")
    parser.add_argument("--logs", default="logs",
                        help="Directory for log files")
    parser.add_argument(
        "--html-dir", default=None,
        help=(
            "Path to a folder of exported HTML files from your CMS. "
            "When set, articles are read from local files (no HTTP requests). "
            "Files must be named <article-id>.html matching the last URL path segment. "
            "Example: input/html/a543685.html for .../answer/a543685"
        ),
    )
    args = parser.parse_args()

    base = Path(__file__).parent
    html_dir = Path(args.html_dir).resolve() if args.html_dir else None
    run(
        input_file=base / args.input,
        config_file=base / args.config,
        output_dir=base / args.output,
        log_dir=base / args.logs,
        html_dir=html_dir,
    )


if __name__ == "__main__":
    main()
