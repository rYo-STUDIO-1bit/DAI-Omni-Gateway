#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for hackernews_collector (Algolia HN search). Network mocked + 1 live."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import hackernews_collector as hn  # noqa: E402


class FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(hn.time, "sleep", lambda *_: None)


def _hit(i, story_text=None, url="https://ex.com/a"):
    h = {"objectID": str(1000 + i), "title": f"Story {i}", "url": url,
         "author": "pg", "points": 10 * i, "num_comments": i,
         "created_at": "2024-01-01T00:00:00Z"}
    if story_text is not None:
        h["story_text"] = story_text
    return h


def test_maps_and_caps(monkeypatch):
    monkeypatch.setattr(hn, "request_with_retry",
                        lambda *a, **k: FakeResp({"hits": [_hit(i) for i in range(1, 5)]}))
    out = hn.collect_from_hackernews("python", count=2)
    assert len(out) == 2
    assert out[0]["id"] == "hn_1001"
    assert out[0]["source"] == "hackernews"
    assert out[0]["url"] == "https://ex.com/a"
    assert out[0]["hn_url"] == "https://news.ycombinator.com/item?id=1001"
    assert out[0]["tags"] == ["python"]


def test_story_text_used_as_content(monkeypatch):
    monkeypatch.setattr(hn, "request_with_retry",
                        lambda *a, **k: FakeResp({"hits": [_hit(1, story_text="Ask HN body")]}))
    out = hn.collect_from_hackernews("ask", count=1)
    assert out[0]["content"] == "Ask HN body"


def test_content_synthesized_without_body(monkeypatch):
    monkeypatch.setattr(hn, "request_with_retry",
                        lambda *a, **k: FakeResp({"hits": [_hit(2)]}))
    out = hn.collect_from_hackernews("x", count=1)
    assert "Points 20" in out[0]["content"]
    assert "by pg" in out[0]["content"]


def test_no_results_empty(monkeypatch):
    monkeypatch.setattr(hn, "request_with_retry", lambda *a, **k: FakeResp({"hits": []}))
    assert hn.collect_from_hackernews("zzz") == []


def test_non_200_empty(monkeypatch):
    monkeypatch.setattr(hn, "request_with_retry",
                        lambda *a, **k: FakeResp({}, status_code=503))
    assert hn.collect_from_hackernews("x") == []


@pytest.mark.parametrize("title,slug", [("Show HN: Foo", "show-hn-foo"), ("", "untitled")])
def test_slugify(title, slug):
    assert hn._slugify(title) == slug


def test_save_as_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(hn, "request_with_retry",
                        lambda *a, **k: FakeResp({"hits": [_hit(1, story_text="body here")]}))
    items = hn.collect_from_hackernews("x", count=1)
    paths = hn.save_as_notes(items, notes_dir=tmp_path)
    text = Path(paths[0]).read_text(encoding="utf-8")
    assert "source: hackernews" in text
    assert "body here" in text


@pytest.mark.live
def test_live_hackernews():
    items = hn.collect_from_hackernews("python", count=3)
    assert len(items) >= 1
    assert items[0]["id"].startswith("hn_")
    assert items[0]["content"]
