#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for rss_collector (RSS 2.0 + Atom). Network mocked + 1 live."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import rss_collector as rss  # noqa: E402


class FakeResp:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code
        self.headers = {}


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(rss.time, "sleep", lambda *_: None)


RSS_SAMPLE = """<?xml version="1.0"?>
<rss version="2.0">
  <channel>
    <title>Example Feed</title>
    <item>
      <title>First Post</title>
      <link>https://ex.com/1</link>
      <description>&lt;p&gt;Hello &lt;b&gt;world&lt;/b&gt;&lt;/p&gt;</description>
      <guid>https://ex.com/1</guid>
      <pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Empty Body</title>
      <link>https://ex.com/2</link>
      <description></description>
    </item>
  </channel>
</rss>"""

ATOM_SAMPLE = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom Feed</title>
  <entry>
    <title>Atom Entry</title>
    <link rel="alternate" href="https://ex.com/atom1"/>
    <link rel="edit" href="https://ex.com/edit"/>
    <id>tag:ex.com,2024:1</id>
    <summary>Atom &amp; summary text</summary>
    <updated>2024-01-01T00:00:00Z</updated>
  </entry>
</feed>"""


def test_parse_rss_strips_html():
    items = rss._parse_feed(RSS_SAMPLE)
    assert len(items) == 2
    a = items[0]
    assert a["title"] == "First Post"
    assert a["url"] == "https://ex.com/1"
    assert a["content"] == "Hello world"        # tags stripped, entities decoded
    assert a["id"] == "rss_https-ex-com-1"


def test_parse_atom_prefers_alternate_link():
    items = rss._parse_feed(ATOM_SAMPLE)
    assert len(items) == 1
    a = items[0]
    assert a["title"] == "Atom Entry"
    assert a["url"] == "https://ex.com/atom1"    # rel=alternate, not rel=edit
    assert a["content"] == "Atom & summary text"


def test_parse_bad_xml_returns_empty():
    assert rss._parse_feed("<not valid") == []


def test_collect_sets_host_tag(monkeypatch):
    monkeypatch.setattr(rss, "request_with_retry", lambda *a, **k: FakeResp(RSS_SAMPLE))
    items = rss.collect_from_rss("https://ex.com/feed.xml", count=10)
    assert items[0]["tags"] == ["ex.com"]
    assert items[0]["source"] == "rss"


def test_collect_respects_count(monkeypatch):
    monkeypatch.setattr(rss, "request_with_retry", lambda *a, **k: FakeResp(RSS_SAMPLE))
    items = rss.collect_from_rss("https://ex.com/feed.xml", count=1)
    assert len(items) == 1


def test_collect_non_200_empty(monkeypatch):
    monkeypatch.setattr(rss, "request_with_retry",
                        lambda *a, **k: FakeResp("", status_code=503))
    assert rss.collect_from_rss("https://ex.com/feed.xml") == []


def test_save_as_notes_skips_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(rss, "request_with_retry", lambda *a, **k: FakeResp(RSS_SAMPLE))
    items = rss.collect_from_rss("https://ex.com/feed.xml")
    paths = rss.save_as_notes(items, notes_dir=tmp_path)
    assert len(paths) == 1                       # empty-body item skipped
    text = Path(paths[0]).read_text(encoding="utf-8")
    assert "source: rss" in text


@pytest.mark.live
def test_live_rss():
    items = rss.collect_from_rss("https://hnrss.org/frontpage", count=3)
    assert len(items) >= 1
    assert items[0]["id"].startswith("rss_")
    assert items[0]["url"]
