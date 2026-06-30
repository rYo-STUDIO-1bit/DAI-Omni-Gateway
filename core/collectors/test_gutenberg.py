#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for gutenberg_collector (Gutendex API). Network mocked + 1 live."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import gutenberg_collector as gb  # noqa: E402


class FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(gb.time, "sleep", lambda *_: None)


def _book(i, authors=True):
    b = {"id": 100 + i, "title": f"Book {i}",
         "subjects": ["Fiction", "Science fiction"],
         "languages": ["en"], "download_count": 1000 * i}
    if authors:
        b["authors"] = [{"name": f"Author {i}"}]
    return b


def test_maps_and_caps(monkeypatch):
    monkeypatch.setattr(gb, "request_with_retry",
                        lambda *a, **k: FakeResp({"results": [_book(i) for i in range(1, 5)]}))
    out = gb.collect_from_gutenberg("scifi", count=2)
    assert len(out) == 2
    assert out[0]["id"] == "gutenberg_101"
    assert out[0]["source"] == "gutenberg"
    assert out[0]["url"] == "https://www.gutenberg.org/ebooks/101"
    assert out[0]["authors"] == ["Author 1"]
    assert "Book 1 by Author 1" in out[0]["content"]
    assert "Science fiction" in out[0]["content"]
    assert out[0]["tags"] == ["scifi"]


def test_content_unknown_author(monkeypatch):
    monkeypatch.setattr(gb, "request_with_retry",
                        lambda *a, **k: FakeResp({"results": [_book(1, authors=False)]}))
    out = gb.collect_from_gutenberg("x", count=1)
    assert "Unknown author" in out[0]["content"]


def test_no_results_empty(monkeypatch):
    monkeypatch.setattr(gb, "request_with_retry", lambda *a, **k: FakeResp({"results": []}))
    assert gb.collect_from_gutenberg("zzz") == []


def test_non_200_empty(monkeypatch):
    monkeypatch.setattr(gb, "request_with_retry",
                        lambda *a, **k: FakeResp({}, status_code=503))
    assert gb.collect_from_gutenberg("x") == []


@pytest.mark.parametrize("title,slug", [("Moby Dick", "moby-dick"), ("", "untitled")])
def test_slugify(title, slug):
    assert gb._slugify(title) == slug


def test_save_as_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(gb, "request_with_retry",
                        lambda *a, **k: FakeResp({"results": [_book(1)]}))
    items = gb.collect_from_gutenberg("x", count=1)
    paths = gb.save_as_notes(items, notes_dir=tmp_path)
    text = Path(paths[0]).read_text(encoding="utf-8")
    assert "source: gutenberg" in text
    assert "authors: Author 1" in text


@pytest.mark.live
def test_live_gutenberg():
    items = gb.collect_from_gutenberg("frankenstein", count=3)
    assert len(items) >= 1
    assert items[0]["id"].startswith("gutenberg_")
    assert items[0]["content"]
