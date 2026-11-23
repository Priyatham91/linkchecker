"""Tests for loader.py"""

import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.loader import load_articles


def _write_xlsx(tmp_path, rows):
    path = tmp_path / "articles.xlsx"
    df = pd.DataFrame(rows, columns=["help_center", "article_url"])
    df.to_excel(path, index=False)
    return path


def _write_csv(tmp_path, rows):
    path = tmp_path / "articles.csv"
    df = pd.DataFrame(rows, columns=["help_center", "article_url"])
    df.to_csv(path, index=False)
    return path


def test_load_xlsx_valid(tmp_path):
    path = _write_xlsx(tmp_path, [
        ("Consumer", "https://help.example.com/a1"),
        ("Recruiter", "https://help.example.com/a2"),
    ])
    articles = load_articles(path)
    assert len(articles) == 2
    assert articles[0].help_center == "Consumer"
    assert articles[1].article_url == "https://help.example.com/a2"


def test_load_csv_valid(tmp_path):
    path = _write_csv(tmp_path, [
        ("Consumer", "https://help.example.com/a1"),
    ])
    articles = load_articles(path)
    assert len(articles) == 1


def test_skips_invalid_urls(tmp_path):
    path = _write_xlsx(tmp_path, [
        ("Consumer", "not-a-url"),
        ("Consumer", "https://help.example.com/valid"),
    ])
    articles = load_articles(path)
    assert len(articles) == 1


def test_skips_empty_rows(tmp_path):
    path = _write_xlsx(tmp_path, [
        ("", "https://help.example.com/a1"),
        ("Consumer", ""),
        ("Consumer", "https://help.example.com/a2"),
    ])
    articles = load_articles(path)
    assert len(articles) == 1


def test_missing_columns_raises(tmp_path):
    path = tmp_path / "bad.xlsx"
    pd.DataFrame({"title": ["My Article"], "notes": ["some text"]}).to_excel(path, index=False)
    with pytest.raises(ValueError, match="Could not find a URL column"):
        load_articles(path)


def test_unsupported_extension_raises(tmp_path):
    path = tmp_path / "file.json"
    path.write_text("{}")
    with pytest.raises(ValueError, match="Unsupported file type"):
        load_articles(path)


def test_file_not_found():
    with pytest.raises(FileNotFoundError):
        load_articles("/nonexistent/path/articles.xlsx")
