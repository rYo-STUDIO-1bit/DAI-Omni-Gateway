#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for wikipedia_collector. Network mocked; one optional live test."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import wikipedia_collector as wk  # noqa: E402


class FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(wk.time, "sleep", lambda *_: None)


def _router(search_payload, extract_payload, search_status=200):
    """Return a request_with_retry stub that routes by API call type."""
    def stub(method, url, **kw):
        params = kw.get("params", {})
        if params.get("list") == "search":
            return FakeResp(search_payload, status_code=search_status)
        return FakeResp(extract_payload)
    return stub


SEARCH = {"query": {"search": [
    {"title": "Graphic design", "pageid": 12, "snippet": "art of <b>visual</b> comms"},
    {"title": "Typography", "pageid": 34, "snippet": "arranging <i>type</i>"},
]}}
EXTRACTS = {"query": {"pages": {
    "12": {"title": "Graphic design", "pageid": 12, "extract": "Graphic design is a craft."},
    "34": {"title": "Typography", "pageid": 34, "extract": "Typography is the art of type."},
}}}


# --- helpers ---------------------------------------------------------------

def test_strip_html():
    assert wk._strip_html("art of <b>visual</b> comms") == "art of visual comms"


@pytest.mark.parametrize("title,slug", [
    ("Graphic Design", "graphic-design"),
    ("  C++  ", "c"),
    ("", "untitled"),
])
def test_slugify(title, slug):
    assert wk._slugify(title) == slug


# --- collect ---------------------------------------------------------------

def test_collect_maps_fields(monkeypatch):
    monkeypatch.setattr(wk, "request_with_retry", _router(SEARCH, EXTRACTS))
    items = wk.collect_from_wikipedia("design", count=5)
    assert len(items) == 2
    a = items[0]
    assert a["id"] == "wiki_12"
    assert a["title"] == "Graphic design"
    assert a["content"] == "Graphic design is a craft."
    assert a["snippet"] == "art of visual comms"   # html stripped
    assert a["url"].endswith("curid=12")


def test_collect_no_results(monkeypatch):
    monkeypatch.setattr(wk, "request_with_retry",
                        _router({"query": {"search": []}}, {}))
    assert wk.collect_from_wikipedia("zzz", count=3) == []


def test_collect_search_error(monkeypatch):
    monkeypatch.setattr(wk, "request_with_retry",
                        _router(SEARCH, EXTRACTS, search_status=500))
    assert wk.collect_from_wikipedia("design") == []


def test_collect_missing_extract_is_empty_content(monkeypatch):
    monkeypatch.setattr(wk, "request_with_retry",
                        _router(SEARCH, {"query": {"pages": {}}}))
    items = wk.collect_from_wikipedia("design")
    assert all(i["content"] == "" for i in items)


# --- notes -----------------------------------------------------------------

def test_save_as_notes_writes_frontmatter(monkeypatch, tmp_path):
    monkeypatch.setattr(wk, "request_with_retry", _router(SEARCH, EXTRACTS))
    items = wk.collect_from_wikipedia("design")
    paths = wk.save_as_notes(items, notes_dir=tmp_path)
    assert len(paths) == 2
    text = Path(paths[0]).read_text(encoding="utf-8")
    assert text.startswith("---")
    assert "title: Graphic design" in text
    assert "source: wikipedia" in text
    assert "Graphic design is a craft." in text


def test_save_as_notes_skips_empty_content(tmp_path):
    items = [{"title": "Empty", "content": "", "url": "u", "id": "wiki_1",
              "source": "wikipedia", "tags": ["x"]}]
    assert wk.save_as_notes(items, notes_dir=tmp_path) == []


# --- live (real network) ---------------------------------------------------

@pytest.mark.live
def test_live_wikipedia():
    items = wk.collect_from_wikipedia("graphic design", count=2)
    assert len(items) >= 1
    assert items[0]["content"]            # real extract present
    assert items[0]["id"].startswith("wiki_")
