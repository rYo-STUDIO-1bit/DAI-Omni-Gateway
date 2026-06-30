#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for openlibrary_collector (search.json). Network mocked + 1 live."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import openlibrary_collector as ol  # noqa: E402


class FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(ol.time, "sleep", lambda *_: None)


def _doc(i, authors=True):
    d = {"key": f"/works/OL{i}W", "title": f"Work {i}",
         "subject": ["Fiction", "Adventure"], "first_publish_year": 1900 + i,
         "edition_count": i}
    if authors:
        d["author_name"] = [f"Author {i}"]
    return d


def test_maps_and_caps(monkeypatch):
    monkeypatch.setattr(ol, "request_with_retry",
                        lambda *a, **k: FakeResp({"docs": [_doc(i) for i in range(1, 5)]}))
    out = ol.collect_from_openlibrary("adventure", count=2)
    assert len(out) == 2
    assert out[0]["id"] == "openlibrary_OL1W"
    assert out[0]["source"] == "openlibrary"
    assert out[0]["url"] == "https://openlibrary.org/works/OL1W"
    assert out[0]["authors"] == ["Author 1"]
    assert "Work 1 by Author 1" in out[0]["content"]
    assert "First published 1901" in out[0]["content"]
    assert out[0]["tags"] == ["adventure"]


def test_content_unknown_author(monkeypatch):
    monkeypatch.setattr(ol, "request_with_retry",
                        lambda *a, **k: FakeResp({"docs": [_doc(1, authors=False)]}))
    out = ol.collect_from_openlibrary("x", count=1)
    assert "Unknown author" in out[0]["content"]


def test_no_results_empty(monkeypatch):
    monkeypatch.setattr(ol, "request_with_retry", lambda *a, **k: FakeResp({"docs": []}))
    assert ol.collect_from_openlibrary("zzz") == []


def test_non_200_empty(monkeypatch):
    monkeypatch.setattr(ol, "request_with_retry",
                        lambda *a, **k: FakeResp({}, status_code=503))
    assert ol.collect_from_openlibrary("x") == []


@pytest.mark.parametrize("title,slug", [("The Hobbit", "the-hobbit"), ("", "untitled")])
def test_slugify(title, slug):
    assert ol._slugify(title) == slug


def test_save_as_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(ol, "request_with_retry",
                        lambda *a, **k: FakeResp({"docs": [_doc(1)]}))
    items = ol.collect_from_openlibrary("x", count=1)
    paths = ol.save_as_notes(items, notes_dir=tmp_path)
    text = Path(paths[0]).read_text(encoding="utf-8")
    assert "source: openlibrary" in text
    assert "authors: Author 1" in text


@pytest.mark.live
def test_live_openlibrary():
    items = ol.collect_from_openlibrary("the hobbit", count=3)
    assert len(items) >= 1
    assert items[0]["id"].startswith("openlibrary_")
    assert items[0]["content"]
