#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for wikidata_collector (wbsearchentities). Network mocked + 1 live."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import wikidata_collector as wd  # noqa: E402


class FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(wd.time, "sleep", lambda *_: None)


def _ent(i, desc=True):
    e = {"id": f"Q{i}", "label": f"Entity {i}"}
    if desc:
        e["description"] = f"description {i}"
    return e


def test_maps_and_caps(monkeypatch):
    monkeypatch.setattr(wd, "request_with_retry",
                        lambda *a, **k: FakeResp({"search": [_ent(i) for i in range(1, 5)]}))
    out = wd.collect_from_wikidata("scientist", count=2)
    assert len(out) == 2
    assert out[0]["id"] == "wikidata_Q1"
    assert out[0]["source"] == "wikidata"
    assert out[0]["url"] == "https://www.wikidata.org/wiki/Q1"
    assert out[0]["content"] == "Entity 1: description 1."
    assert out[0]["tags"] == ["scientist"]


def test_content_fallback_without_description(monkeypatch):
    monkeypatch.setattr(wd, "request_with_retry",
                        lambda *a, **k: FakeResp({"search": [_ent(1, desc=False)]}))
    out = wd.collect_from_wikidata("x", count=1)
    assert "Wikidata entity Q1" in out[0]["content"]


def test_no_results_empty(monkeypatch):
    monkeypatch.setattr(wd, "request_with_retry", lambda *a, **k: FakeResp({"search": []}))
    assert wd.collect_from_wikidata("zzz") == []


def test_non_200_empty(monkeypatch):
    monkeypatch.setattr(wd, "request_with_retry",
                        lambda *a, **k: FakeResp({}, status_code=503))
    assert wd.collect_from_wikidata("x") == []


@pytest.mark.parametrize("title,slug", [("Marie Curie", "marie-curie"), ("", "untitled")])
def test_slugify(title, slug):
    assert wd._slugify(title) == slug


def test_save_as_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(wd, "request_with_retry",
                        lambda *a, **k: FakeResp({"search": [_ent(1)]}))
    items = wd.collect_from_wikidata("x", count=1)
    paths = wd.save_as_notes(items, notes_dir=tmp_path)
    text = Path(paths[0]).read_text(encoding="utf-8")
    assert "source: wikidata" in text
    assert "description 1" in text


@pytest.mark.live
def test_live_wikidata():
    items = wd.collect_from_wikidata("Ada Lovelace", count=3)
    assert len(items) >= 1
    assert items[0]["id"].startswith("wikidata_Q")
    assert items[0]["content"]
