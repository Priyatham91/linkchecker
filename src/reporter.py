"""Reporter — writes broken_links.xlsx and summary.json.

Excel workbook structure
------------------------
Sheet 1  Dashboard      — KPI overview + per-article issue summary
Sheet 2  Fix Now        — Broken / Gone links (must act)
Sheet 3  Update Links   — Redirects (link URL should be updated)
Sheet 4  Needs Review   — Login walls, timeouts, errors (check manually)
Sheet 5  All Issues     — Raw data for technical reference
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Classification buckets
# ---------------------------------------------------------------------------

BROKEN      = {"Broken", "Gone"}
REDIRECTS   = {"Redirect"}
REVIEW      = {"Login Wall", "Timeout", "Server Error", "Access Denied",
               "Rate Limited", "Error"}

# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------

C = {
    "title_bg":      "1F4E79",  # dark navy
    "title_fg":      "FFFFFF",
    "section_bg":    "D6E4F0",  # light blue
    "section_fg":    "1F4E79",
    "broken_header": "C00000",  # dark red
    "broken_row":    "FFE2E2",  # light red
    "redirect_hdr":  "C55A11",  # dark orange
    "redirect_row":  "FCE4D6",  # light orange
    "review_hdr":    "1F618D",  # dark blue
    "review_row":    "DBEAFE",  # light blue
    "all_hdr":       "404040",  # dark grey
    "all_row_alt":   "F5F5F5",
    "link_fg":       "0563C1",  # blue hyperlink
    "ok_bg":         "E2EFDA",  # light green
    "warn_bg":       "FFF2CC",  # light yellow
    "red_num":       "C00000",
    "orange_num":    "C55A11",
    "blue_num":      "1F618D",
    "green_num":     "375623",
}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class LinkRecord:
    help_center: str
    source_article_url: str
    source_article_title: str
    link_text: str
    destination_url: str
    status_code: Optional[int]
    classification: str
    final_url: str


@dataclass
class SummaryStats:
    articles_scanned: int = 0
    articles_with_fetch_errors: int = 0
    internal_links_found: int = 0
    unique_links_validated: int = 0
    broken_links: int = 0
    redirects: int = 0
    login_walls: int = 0
    timeouts: int = 0
    access_denied: int = 0
    server_errors: int = 0
    articles_with_issues: int = 0
    start_time: str = ""
    end_time: str = ""
    duration_seconds: float = 0.0
    extra_classifications: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Style helpers
# ---------------------------------------------------------------------------

def _fill(hex_color: str) -> PatternFill:
    return PatternFill(fill_type="solid", fgColor=hex_color)


def _font(bold=False, color="000000", size=11, italic=False) -> Font:
    return Font(bold=bold, color=color, size=size, italic=italic)


def _center() -> Alignment:
    return Alignment(horizontal="center", vertical="center", wrap_text=False)


def _left(wrap=False) -> Alignment:
    return Alignment(horizontal="left", vertical="center", wrap_text=wrap)


def _thin_border() -> Border:
    s = Side(style="thin", color="CCCCCC")
    return Border(left=s, right=s, top=s, bottom=s)


def _set_col_widths(ws, widths: Dict[str, int]) -> None:
    for col, width in widths.items():
        ws.column_dimensions[col].width = width


def _write_header_row(ws, row: int, cols: List[str], bg: str) -> None:
    for c, label in enumerate(cols, start=1):
        cell = ws.cell(row=row, column=c, value=label)
        cell.font = _font(bold=True, color="FFFFFF", size=11)
        cell.fill = _fill(bg)
        cell.alignment = _left()
        cell.border = _thin_border()
    ws.row_dimensions[row].height = 22


def _hyperlink_cell(ws, row: int, col: int, text: str, url: str) -> None:
    cell = ws.cell(row=row, column=col, value=text)
    cell.hyperlink = url
    cell.font = _font(color=C["link_fg"])
    cell.alignment = _left(wrap=True)


def _plain_cell(ws, row: int, col: int, value, bg: Optional[str] = None,
                bold=False, wrap=False, color="000000") -> None:
    cell = ws.cell(row=row, column=col, value=value)
    if bg:
        cell.fill = _fill(bg)
    cell.font = _font(bold=bold, color=color)
    cell.alignment = _left(wrap=wrap)
    cell.border = _thin_border()


def _notice(ws, row: int, text: str, ncols: int, bg: str, fg: str) -> None:
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncols)
    cell = ws.cell(row=row, column=1, value=text)
    cell.font = _font(italic=True, color=fg)
    cell.fill = _fill(bg)
    cell.alignment = _left(wrap=True)
    ws.row_dimensions[row].height = 28


# ---------------------------------------------------------------------------
# CodeSearch code-search helpers
# ---------------------------------------------------------------------------

def _codesearch_query(url: str) -> Optional[str]:
    """Return the CodeSearch search query string for a given URL.

    - New alphanumeric IDs  (e.g. a1342134) → '/answer/a1342134'
    - Old numeric IDs       (e.g. 1342134)  → '1342134'
    Returns None when no article ID can be extracted.
    """
    # New format: /a followed by 5+ digits anywhere in the path
    m = re.search(r'/(a\d{5,})(?:[/?#]|$)', url)
    if m:
        aid = m.group(1)
        return f"/answer/{aid}"
    # Old format: a standalone 5+ digit segment
    m = re.search(r'/(\d{5,})(?:[/?#]|$)', url)
    if m:
        return f"/answer/{m.group(1)}"
    return None


def _make_codesearch_url(base: str, query: str) -> str:
    return f"{base}?query={quote(query, safe='')}"


def _codesearch_cell(ws, row: int, col: int, url: str, codesearch_base_url: str, bg: Optional[str] = None) -> None:
    """Write a 'Search in CodeSearch' hyperlink cell, or a dash when no ID is found."""
    query = _codesearch_query(url)
    if query:
        cell = ws.cell(row=row, column=col, value="🔍 Search CodeSearch")
        cell.hyperlink = _make_codesearch_url(codesearch_base_url, query)
        cell.font = _font(color=C["link_fg"])
        cell.alignment = _left()
    else:
        cell = ws.cell(row=row, column=col, value="—")
        cell.font = _font(color="999999")
        cell.alignment = _left()
    if bg:
        cell.fill = _fill(bg)
    cell.border = _thin_border()


# ---------------------------------------------------------------------------
# Dashboard sheet
# ---------------------------------------------------------------------------

def _write_dashboard(
    wb: Workbook,
    stats: SummaryStats,
    broken: List[LinkRecord],
    redirects: List[LinkRecord],
    review: List[LinkRecord],
    source_file: str,
) -> None:
    ws = wb.create_sheet("Dashboard")
    ws.sheet_view.showGridLines = False

    # Title
    ws.merge_cells("A1:G1")
    t = ws.cell(row=1, column=1, value="HELP CENTER LINK CHECKER REPORT")
    t.font = _font(bold=True, color=C["title_fg"], size=16)
    t.fill = _fill(C["title_bg"])
    t.alignment = _center()
    ws.row_dimensions[1].height = 36

    # Sub-title
    ws.merge_cells("A2:G2")
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    sub = ws.cell(row=2, column=1,
                  value=f"Generated: {now}   |   Source: {source_file}   |   Duration: {stats.duration_seconds}s")
    sub.font = _font(color="555555", size=10)
    sub.fill = _fill("F0F4F8")
    sub.alignment = _center()

    # ── Overview section ──
    ws.merge_cells("A4:G4")
    s = ws.cell(row=4, column=1, value="OVERVIEW")
    s.font = _font(bold=True, color=C["section_fg"], size=11)
    s.fill = _fill(C["section_bg"])
    s.alignment = _left()
    ws.row_dimensions[4].height = 20

    overview = [
        ("Articles scanned",       stats.articles_scanned,         ""),
        ("Total links found",      stats.internal_links_found,     ""),
        ("Unique URLs checked",    stats.unique_links_validated,   ""),
        ("Articles with issues",   stats.articles_with_issues,     ""),
    ]
    for i, (label, val, note) in enumerate(overview, start=5):
        ws.cell(row=i, column=1, value=label).font = _font()
        num = ws.cell(row=i, column=2, value=val)
        num.font = _font(bold=True, size=13)
        num.alignment = _center()
        if note:
            ws.cell(row=i, column=3, value=note).font = _font(color="777777", italic=True)
        ws.row_dimensions[i].height = 20

    # ── Findings section ──
    ws.merge_cells("A10:G10")
    s2 = ws.cell(row=10, column=1, value="FINDINGS")
    s2.font = _font(bold=True, color=C["section_fg"], size=11)
    s2.fill = _fill(C["section_bg"])
    s2.alignment = _left()
    ws.row_dimensions[10].height = 20

    findings = [
        ("Broken links (page removed)",  len(broken),    C["red_num"],    "Fix immediately — page no longer exists"),
        ("Redirects (old URL)",          len(redirects), C["orange_num"], "Update the link to the new address"),
        ("Needs review",                 len(review),    C["blue_num"],   "Login-required or unreachable — check manually"),
        ("Working links",
         stats.unique_links_validated - len(broken) - len(redirects) - len(review),
         C["green_num"], "No action needed"),
    ]
    for i, (label, val, num_color, note) in enumerate(findings, start=11):
        ws.cell(row=i, column=1, value=label).font = _font()
        num = ws.cell(row=i, column=2, value=val)
        num.font = _font(bold=True, size=13, color=num_color)
        num.alignment = _center()
        ws.cell(row=i, column=3, value=note).font = _font(color="555555", italic=True)
        ws.row_dimensions[i].height = 20

    # ── Per-article breakdown ──
    ws.merge_cells("A17:G17")
    s3 = ws.cell(row=17, column=1, value="ARTICLES WITH ISSUES")
    s3.font = _font(bold=True, color=C["section_fg"], size=11)
    s3.fill = _fill(C["section_bg"])
    s3.alignment = _left()
    ws.row_dimensions[17].height = 20

    # Build per-article counts
    article_map: Dict[str, Dict] = defaultdict(lambda: {
        "title": "", "url": "", "broken": 0, "redirects": 0, "review": 0,
    })
    for r in broken + redirects + review:
        key = r.source_article_url
        article_map[key]["title"] = r.source_article_title
        article_map[key]["url"]   = r.source_article_url
        if r.classification in BROKEN:
            article_map[key]["broken"] += 1
        elif r.classification in REDIRECTS:
            article_map[key]["redirects"] += 1
        else:
            article_map[key]["review"] += 1

    sorted_articles = sorted(
        article_map.values(),
        key=lambda x: x["broken"] * 100 + x["redirects"] * 10 + x["review"],
        reverse=True,
    )

    # Table headers
    _write_header_row(ws, 18, ["Article", "Broken", "Redirects", "Needs Review", "Total"], C["title_bg"])
    for c in range(5):
        ws.column_dimensions[get_column_letter(c + 1)].width = [42, 10, 12, 14, 8][c]

    for i, art in enumerate(sorted_articles, start=19):
        total = art["broken"] + art["redirects"] + art["review"]
        row_bg = C["broken_row"] if art["broken"] > 0 else (
                 C["redirect_row"] if art["redirects"] > 0 else C["review_row"])
        _hyperlink_cell(ws, i, 1, art["title"] or art["url"], art["url"])
        ws.cell(row=i, column=1).fill = _fill(row_bg)
        ws.cell(row=i, column=1).border = _thin_border()

        for col, (val, col_color) in enumerate([
            (art["broken"],    C["red_num"]    if art["broken"]    else "000000"),
            (art["redirects"], C["orange_num"] if art["redirects"] else "000000"),
            (art["review"],    C["blue_num"]   if art["review"]    else "000000"),
            (total,            "000000"),
        ], start=2):
            cell = ws.cell(row=i, column=col, value=val)
            cell.font = _font(bold=val > 0, color=col_color)
            cell.fill = _fill(row_bg)
            cell.alignment = _center()
            cell.border = _thin_border()
        ws.row_dimensions[i].height = 20

    _set_col_widths(ws, {"A": 42, "B": 10, "C": 12, "D": 14, "E": 8, "F": 20, "G": 40})


# ---------------------------------------------------------------------------
# Issue detail sheets
# ---------------------------------------------------------------------------

_ACTIONS = {
    "Broken":        "Remove or replace — this page no longer exists (404)",
    "Gone":          "Remove or replace — this page was permanently deleted (410)",
    "Redirect":      "Update to the new URL shown in 'Update To'",
    "Login Wall":    "Link redirects to a login page — check if intentional in a public article",
    "Timeout":       "Page did not respond in time — verify the URL manually",
    "Server Error":  "Server returned an error — verify the URL manually",
    "Access Denied": "Access restricted (403) — verify the URL manually",
    "Rate Limited":  "Too many requests (429) — try validating this URL again later",
    "Error":         "Connection failed — verify the URL manually",
}


def _write_fix_now(wb: Workbook, broken: List[LinkRecord], codesearch_base_url: str = "") -> None:
    ws = wb.create_sheet("Fix Now")
    ws.sheet_view.showGridLines = False

    codesearch_on = bool(codesearch_base_url)
    title_end = "F1" if codesearch_on else "E1"
    ws.merge_cells(f"A1:{title_end}")
    t = ws.cell(row=1, column=1, value="FIX NOW — Broken Links")
    t.font = _font(bold=True, color="FFFFFF", size=14)
    t.fill = _fill(C["broken_header"])
    t.alignment = _left()
    ws.row_dimensions[1].height = 32

    _notice(ws, 2,
            "These links point to pages that no longer exist. "
            "Open each article and remove or replace the link.",
            6 if codesearch_on else 5, "FFF0F0", C["broken_header"])

    if not broken:
        ws.merge_cells(f"A4:{'F4' if codesearch_on else 'E4'}")
        ws.cell(row=4, column=1, value="No broken links found.").font = _font(color="375623", bold=True)
        return

    headers = ["Article", "Link Text", "Broken URL", "Action"]
    if codesearch_on:
        headers.append("Search in CodeSearch")
    _write_header_row(ws, 4, headers, C["broken_header"])

    for i, r in enumerate(sorted(broken, key=lambda x: x.source_article_title), start=5):
        bg = C["broken_row"] if i % 2 == 1 else "FFFFFF"
        _hyperlink_cell(ws, i, 1, r.source_article_title or r.source_article_url, r.source_article_url)
        ws.cell(row=i, column=1).fill = _fill(bg)
        ws.cell(row=i, column=1).border = _thin_border()
        _plain_cell(ws, i, 2, r.link_text, bg, wrap=True)
        _hyperlink_cell(ws, i, 3, r.destination_url, r.destination_url)
        ws.cell(row=i, column=3).fill = _fill(bg)
        ws.cell(row=i, column=3).border = _thin_border()
        _plain_cell(ws, i, 4, _ACTIONS.get(r.classification, r.classification), bg, wrap=True)
        if codesearch_on:
            _codesearch_cell(ws, i, 5, r.destination_url, codesearch_base_url, bg)
        ws.row_dimensions[i].height = 36

    ws.freeze_panes = "A5"
    last_col = "E" if codesearch_on else "D"
    ws.auto_filter.ref = f"A4:{last_col}{4 + len(broken)}"
    widths = {"A": 40, "B": 30, "C": 55, "D": 52}
    if codesearch_on:
        widths["E"] = 22
    _set_col_widths(ws, widths)


def _write_update_links(wb: Workbook, redirects: List[LinkRecord]) -> None:
    ws = wb.create_sheet("Update Links")
    ws.sheet_view.showGridLines = False

    ws.merge_cells("A1:E1")
    t = ws.cell(row=1, column=1, value="UPDATE LINKS — Redirects")
    t.font = _font(bold=True, color="FFFFFF", size=14)
    t.fill = _fill(C["redirect_hdr"])
    t.alignment = _left()
    ws.row_dimensions[1].height = 32

    _notice(ws, 2,
            "These links still work but point to old URLs that have been moved. "
            "Update each link in the article to use the new address in the 'Update To' column.",
            5, "FEF0E7", C["redirect_hdr"])

    if not redirects:
        ws.merge_cells("A4:E4")
        ws.cell(row=4, column=1, value="No redirects found.").font = _font(color="375623", bold=True)
        return

    headers = ["Article", "Link Text", "Current URL (old)", "Update To (new URL)"]
    _write_header_row(ws, 4, headers, C["redirect_hdr"])

    for i, r in enumerate(sorted(redirects, key=lambda x: x.source_article_title), start=5):
        bg = C["redirect_row"] if i % 2 == 1 else "FFFFFF"
        _hyperlink_cell(ws, i, 1, r.source_article_title or r.source_article_url, r.source_article_url)
        ws.cell(row=i, column=1).fill = _fill(bg)
        ws.cell(row=i, column=1).border = _thin_border()
        _plain_cell(ws, i, 2, r.link_text, bg, wrap=True)
        _hyperlink_cell(ws, i, 3, r.destination_url, r.destination_url)
        ws.cell(row=i, column=3).fill = _fill(bg)
        ws.cell(row=i, column=3).border = _thin_border()
        _hyperlink_cell(ws, i, 4, r.final_url, r.final_url)
        ws.cell(row=i, column=4).fill = _fill(bg)
        ws.cell(row=i, column=4).border = _thin_border()
        ws.row_dimensions[i].height = 36

    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:D{4 + len(redirects)}"
    _set_col_widths(ws, {"A": 40, "B": 30, "C": 55, "D": 55})


def _write_needs_review(wb: Workbook, review: List[LinkRecord]) -> None:
    ws = wb.create_sheet("Needs Review")
    ws.sheet_view.showGridLines = False

    ws.merge_cells("A1:E1")
    t = ws.cell(row=1, column=1, value="NEEDS REVIEW — Check Manually")
    t.font = _font(bold=True, color="FFFFFF", size=14)
    t.fill = _fill(C["review_hdr"])
    t.alignment = _left()
    ws.row_dimensions[1].height = 32

    _notice(ws, 2,
            "These links could not be verified automatically. "
            "Open each URL in your browser and check whether the link is correct.",
            5, "EBF3FB", C["review_hdr"])

    if not review:
        ws.merge_cells("A4:E4")
        ws.cell(row=4, column=1, value="No items need review.").font = _font(color="375623", bold=True)
        return

    headers = ["Article", "Link Text", "URL", "Issue", "Notes"]
    _write_header_row(ws, 4, headers, C["review_hdr"])

    for i, r in enumerate(sorted(review, key=lambda x: x.classification + x.source_article_title), start=5):
        bg = C["review_row"] if i % 2 == 1 else "FFFFFF"
        _hyperlink_cell(ws, i, 1, r.source_article_title or r.source_article_url, r.source_article_url)
        ws.cell(row=i, column=1).fill = _fill(bg)
        ws.cell(row=i, column=1).border = _thin_border()
        _plain_cell(ws, i, 2, r.link_text, bg, wrap=True)
        _hyperlink_cell(ws, i, 3, r.destination_url, r.destination_url)
        ws.cell(row=i, column=3).fill = _fill(bg)
        ws.cell(row=i, column=3).border = _thin_border()
        _plain_cell(ws, i, 4, r.classification, bg, bold=True, color=C["blue_num"])
        _plain_cell(ws, i, 5, _ACTIONS.get(r.classification, "Verify manually"), bg, wrap=True)
        ws.row_dimensions[i].height = 36

    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:E{4 + len(review)}"
    _set_col_widths(ws, {"A": 40, "B": 30, "C": 55, "D": 18, "E": 52})


def _write_all_issues(wb: Workbook, records: List[LinkRecord]) -> None:
    """Raw data sheet for technical reference."""
    issue_records = [r for r in records if r.classification != "OK"]
    ws = wb.create_sheet("All Issues (Raw)")
    ws.sheet_view.showGridLines = True

    headers = ["Help Center", "Article Title", "Article URL",
               "Link Text", "Destination URL", "Classification",
               "Status Code", "Final URL"]
    _write_header_row(ws, 1, headers, C["all_hdr"])

    for i, r in enumerate(issue_records, start=2):
        bg = C["all_row_alt"] if i % 2 == 0 else "FFFFFF"
        values = [
            r.help_center, r.source_article_title, r.source_article_url,
            r.link_text, r.destination_url, r.classification,
            r.status_code if r.status_code is not None else "", r.final_url,
        ]
        for col, val in enumerate(values, start=1):
            _plain_cell(ws, i, col, val, bg)

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:H{1 + len(issue_records)}"
    _set_col_widths(ws, {"A": 18, "B": 38, "C": 50, "D": 28,
                         "E": 50, "F": 16, "G": 12, "H": 50})


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def write_report(
    records: List[LinkRecord],
    stats: SummaryStats,
    output_dir: Path,
    source_file: str = "",
    codesearch_base_url: str = "",
) -> None:
    """Write broken_links.xlsx and summary.json to output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)

    broken   = [r for r in records if r.classification in BROKEN]
    redirects = [r for r in records if r.classification in REDIRECTS]
    review   = [r for r in records if r.classification in REVIEW]
    total_issues = len(broken) + len(redirects) + len(review)

    wb = Workbook()
    wb.remove(wb.active)  # remove default blank sheet

    _write_dashboard(wb, stats, broken, redirects, review, source_file)
    _write_fix_now(wb, broken, codesearch_base_url)
    _write_update_links(wb, redirects)
    _write_needs_review(wb, review)
    _write_all_issues(wb, records)

    xlsx_path = output_dir / "broken_links.xlsx"
    wb.save(xlsx_path)
    logger.info("Excel report written -> %s (%d total issue rows)", xlsx_path, total_issues)

    # JSON summary
    json_path = output_dir / "summary.json"
    summary_data = {
        "articles_scanned":         stats.articles_scanned,
        "articles_with_fetch_errors": stats.articles_with_fetch_errors,
        "internal_links_found":     stats.internal_links_found,
        "unique_links_validated":   stats.unique_links_validated,
        "broken_links":             stats.broken_links,
        "redirects":                stats.redirects,
        "login_walls":              stats.login_walls,
        "timeouts":                 stats.timeouts,
        "access_denied":            stats.access_denied,
        "server_errors":            stats.server_errors,
        "articles_with_issues":     stats.articles_with_issues,
        "start_time":               stats.start_time,
        "end_time":                 stats.end_time,
        "duration_seconds":         stats.duration_seconds,
    }
    json_path.write_text(json.dumps(summary_data, indent=2), encoding="utf-8")
    logger.info("JSON summary written -> %s", json_path)

