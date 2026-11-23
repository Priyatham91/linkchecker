"""Tests for reporter.py"""

import json
import sys
from pathlib import Path

import openpyxl
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.reporter import LinkRecord, SummaryStats, write_report


def _make_records():
    return [
        LinkRecord(
            help_center="Consumer",
            source_article_url="https://help.example.com/a1",
            source_article_title="Article 1",
            link_text="Click here",
            destination_url="https://help.example.com/missing",
            status_code=404,
            classification="Broken",
            final_url="https://help.example.com/missing",
        ),
        LinkRecord(
            help_center="Recruiter",
            source_article_url="https://help.example.com/a2",
            source_article_title="Article 2",
            link_text="Old page",
            destination_url="https://help.example.com/retired",
            status_code=410,
            classification="Gone",
            final_url="https://help.example.com/retired",
        ),
        LinkRecord(
            help_center="Consumer",
            source_article_url="https://help.example.com/a3",
            source_article_title="Article 3",
            link_text="Moved link",
            destination_url="https://help.example.com/old",
            status_code=200,
            classification="Redirect",
            final_url="https://help.example.com/new",
        ),
        LinkRecord(
            help_center="Consumer",
            source_article_url="https://help.example.com/a4",
            source_article_title="Article 4",
            link_text="Good link",
            destination_url="https://help.example.com/valid",
            status_code=200,
            classification="OK",
            final_url="https://help.example.com/valid",
        ),
    ]


def test_xlsx_created(tmp_path):
    records = _make_records()
    stats = SummaryStats(articles_scanned=4, broken_links=2, start_time="2024-01-01T00:00:00Z")
    write_report(records, stats, tmp_path)
    assert (tmp_path / "broken_links.xlsx").exists()


def test_xlsx_has_expected_sheets(tmp_path):
    write_report(_make_records(), SummaryStats(), tmp_path)
    wb = openpyxl.load_workbook(tmp_path / "broken_links.xlsx")
    assert "Dashboard" in wb.sheetnames
    assert "Fix Now" in wb.sheetnames
    assert "Update Links" in wb.sheetnames
    assert "Needs Review" in wb.sheetnames
    assert "All Issues (Raw)" in wb.sheetnames


def test_fix_now_contains_broken_records(tmp_path):
    write_report(_make_records(), SummaryStats(), tmp_path)
    wb = openpyxl.load_workbook(tmp_path / "broken_links.xlsx")
    ws = wb["Fix Now"]
    # Header row at 4, data starts at 5 — 2 broken records (Broken + Gone)
    data_rows = [row for row in ws.iter_rows(min_row=5, values_only=True) if any(c for c in row)]
    assert len(data_rows) == 2


def test_update_links_contains_redirects(tmp_path):
    write_report(_make_records(), SummaryStats(), tmp_path)
    wb = openpyxl.load_workbook(tmp_path / "broken_links.xlsx")
    ws = wb["Update Links"]
    data_rows = [row for row in ws.iter_rows(min_row=5, values_only=True) if any(c for c in row)]
    assert len(data_rows) == 1


def test_ok_records_not_in_issue_sheets(tmp_path):
    write_report(_make_records(), SummaryStats(), tmp_path)
    wb = openpyxl.load_workbook(tmp_path / "broken_links.xlsx")
    for sheet in ["Fix Now", "Update Links", "Needs Review"]:
        ws = wb[sheet]
        all_values = [str(c.value or "") for row in ws.iter_rows() for c in row]
        assert "Good link" not in all_values


def test_summary_json_created(tmp_path):
    stats = SummaryStats(articles_scanned=10, broken_links=3)
    write_report([], stats, tmp_path)
    json_path = tmp_path / "summary.json"
    assert json_path.exists()
    data = json.loads(json_path.read_text())
    assert data["articles_scanned"] == 10
    assert data["broken_links"] == 3


def test_empty_records_creates_valid_xlsx(tmp_path):
    write_report([], SummaryStats(), tmp_path)
    assert (tmp_path / "broken_links.xlsx").exists()


def test_fix_now_shows_manual_codesearch_link_when_configured(tmp_path):
    records = _make_records()
    records[0].destination_url = "https://help.example.com/help/exampleco/answer/a123456/"
    write_report(records, SummaryStats(), tmp_path,
                 codesearch_base_url="https://codesearch.example.com/results")
    wb = openpyxl.load_workbook(tmp_path / "broken_links.xlsx")
    ws = wb["Fix Now"]
    values = [str(c.value or "") for row in ws.iter_rows(min_row=5) for c in row]
    assert any("search codesearch" in v.lower() for v in values)


def test_fix_now_has_no_codesearch_column_when_not_configured(tmp_path):
    write_report(_make_records(), SummaryStats(), tmp_path, codesearch_base_url="")
    wb = openpyxl.load_workbook(tmp_path / "broken_links.xlsx")
    ws = wb["Fix Now"]
    headers = [c.value for c in next(ws.iter_rows(min_row=4, max_row=4))]
    assert "Search in CodeSearch" not in headers

