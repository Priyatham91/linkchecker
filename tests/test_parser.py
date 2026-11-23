"""Tests for parser.py"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.config import AppConfig
from src.parser import extract_internal_links

CFG = AppConfig(internal_domains=["help.example.com", "learn.example.com"])

BASE = "https://help.example.com/article1"


def test_extracts_internal_links():
    html = '<a href="/article2">Article 2</a>'
    links = extract_internal_links(html, BASE, CFG)
    assert len(links) == 1
    assert links[0].absolute_url == "https://help.example.com/article2"
    assert links[0].link_text == "Article 2"


def test_ignores_external_links():
    html = '<a href="https://external.com/page">Ext</a>'
    links = extract_internal_links(html, BASE, CFG)
    assert links == []


def test_ignores_mailto():
    html = '<a href="mailto:user@example.com">Email</a>'
    links = extract_internal_links(html, BASE, CFG)
    assert links == []


def test_ignores_tel():
    html = '<a href="tel:+1234567890">Call</a>'
    links = extract_internal_links(html, BASE, CFG)
    assert links == []


def test_ignores_javascript():
    html = '<a href="javascript:void(0)">Click</a>'
    links = extract_internal_links(html, BASE, CFG)
    assert links == []


def test_ignores_fragment_only():
    html = '<a href="#section1">Jump</a>'
    links = extract_internal_links(html, BASE, CFG)
    assert links == []


def test_strips_fragment_from_absolute_url():
    html = '<a href="/article3#section">Read more</a>'
    links = extract_internal_links(html, BASE, CFG)
    assert len(links) == 1
    assert "#" not in links[0].absolute_url


def test_deduplicates_links():
    html = '<a href="/dup">A</a><a href="/dup">B</a>'
    links = extract_internal_links(html, BASE, CFG)
    assert len(links) == 1


def test_multiple_internal_domains():
    html = (
        '<a href="https://help.example.com/a1">A1</a>'
        '<a href="https://learn.example.com/a2">A2</a>'
    )
    links = extract_internal_links(html, BASE, CFG)
    assert len(links) == 2


def test_scopes_to_article_tag():
    """Links inside <article> are extracted; links only in <nav>/<footer> are ignored."""
    html = """
    <nav><a href="/nav-link">Nav</a></nav>
    <article><a href="/article-link">Article</a></article>
    <footer><a href="/footer-link">Footer</a></footer>
    """
    links = extract_internal_links(html, BASE, CFG)
    urls = [l.absolute_url for l in links]
    assert "https://help.example.com/article-link" in urls
    assert "https://help.example.com/nav-link" not in urls
    assert "https://help.example.com/footer-link" not in urls


def test_falls_back_to_main_when_no_article():
    """Falls back to <main> when no <article> tag exists."""
    html = """
    <nav><a href="/nav-link">Nav</a></nav>
    <main><a href="/main-link">Main</a></main>
    <footer><a href="/footer-link">Footer</a></footer>
    """
    links = extract_internal_links(html, BASE, CFG)
    urls = [l.absolute_url for l in links]
    assert "https://help.example.com/main-link" in urls
    assert "https://help.example.com/nav-link" not in urls
    assert "https://help.example.com/footer-link" not in urls


def test_falls_back_to_full_document_when_no_article_or_main():
    """Falls back to full document when neither <article> nor <main> exists."""
    html = '<div><a href="/any-link">Any</a></div>'
    links = extract_internal_links(html, BASE, CFG)
    assert any(l.absolute_url == "https://help.example.com/any-link" for l in links)


