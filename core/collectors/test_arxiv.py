#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for arxiv_collector. XML parse + network mocked; one @live test."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import arxiv_collector as ax  # noqa: E402


class FakeResp:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code
        self.headers = {}


SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2401.12345v1</id>
    <title>Deep   Learning
    for Design</title>
    <summary>  We study deep
    learning methods.  </summary>
    <published>2024-01-20T00:00:00Z</published>
    <author><name>Ada Lovelace</name></author>
    <author><name>Alan Turing</name></author>
    <category term="cs.LG"/>
    <category term="cs.AI"/>
  </entry>
</feed>"""


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(ax.time, "sleep", lambda *_: None)


def test_parse_feed_maps_fields():
    items = ax._parse_feed(SAMPLE)
    assert len(items) == 1
    a = items[0]
    assert a["id"] == "arxiv_2401.12345v1"
    assert a["title"] == "Deep Learning for Design"     # whitespace collapsed
    assert a["content"] == "We study deep learning methods."
    assert a["authors"] == ["Ada Lovelace", "Alan Turing"]
    assert a["categories"] == ["cs.LG", "cs.AI"]


def test_parse_feed_bad_xml_returns_empty():
    assert ax._parse_feed("<not valid") == []


@pytest.mark.parametrize("title,slug", [
    ("Deep Learning", "deep-learning"),
    ("", "untitled"),
])
def test_slugify(title, slug):
    assert ax._slugify(title) == slug


def test_collect_sets_tags(monkeypatch):
    monkeypatch.setattr(ax, "request_with_retry", lambda *a, **k: FakeResp(SAMPLE))
    items = ax.collect_from_arxiv("design", count=5)
    assert len(items) == 1
    assert items[0]["tags"] == ["design"]
    assert items[0]["source"] == "arxiv"


def test_collect_non_200_empty(monkeypatch):
    monkeypatch.setattr(ax, "request_with_retry",
                        lambda *a, **k: FakeResp("", status_code=503))
    assert ax.collect_from_arxiv("design") == []


def test_save_as_notes_writes_and_skips_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(ax, "request_with_retry", lambda *a, **k: FakeResp(SAMPLE))
    items = ax.collect_from_arxiv("design")
    items.append({"id": "arxiv_x", "title": "Empty", "content": "",
                  "source": "arxiv", "url": "u", "authors": [], "tags": ["x"]})
    paths = ax.save_as_notes(items, notes_dir=tmp_path)
    assert len(paths) == 1
    text = Path(paths[0]).read_text(encoding="utf-8")
    assert "source: arxiv" in text
    assert "authors: Ada Lovelace, Alan Turing" in text


@pytest.mark.live
def test_live_arxiv():
    items = ax.collect_from_arxiv("graph neural network", count=2)
    assert len(items) >= 1
    assert items[0]["content"]
    assert items[0]["id"].startswith("arxiv_")
