#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for stackexchange_collector (search/advanced). Network mocked + 1 live."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import stackexchange_collector as se  # noqa: E402


class FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(se.time, "sleep", lambda *_: None)


def _q(i, body="<p>Body &amp; text</p>"):
    q = {"question_id": 100 + i, "title": f"How to {i} &quot;x&quot;?",
         "link": f"https://stackoverflow.com/q/{100 + i}",
         "tags": ["python", "pytest"], "score": 10 * i,
         "answer_count": i, "is_answered": True}
    if body is not None:
        q["body"] = body
    return q


def test_maps_and_strips_html(monkeypatch):
    monkeypatch.setattr(se, "request_with_retry",
                        lambda *a, **k: FakeResp({"items": [_q(i) for i in range(1, 5)]}))
    out = se.collect_from_stackexchange("pytest", count=2)
    assert len(out) == 2
    assert out[0]["id"] == "stackexchange_stackoverflow_101"
    assert out[0]["source"] == "stackexchange"
    assert out[0]["url"] == "https://stackoverflow.com/q/101"
    assert out[0]["title"] == 'How to 1 "x"?'          # entities decoded
    assert out[0]["content"] == "Body & text"           # tags stripped, decoded
    assert out[0]["tags"] == ["pytest"]
    assert "python" in out[0]["se_tags"]


def test_content_fallback_without_body(monkeypatch):
    monkeypatch.setattr(se, "request_with_retry",
                        lambda *a, **k: FakeResp({"items": [_q(2, body=None)]}))
    out = se.collect_from_stackexchange("x", count=1)
    assert "Score 20" in out[0]["content"]
    assert "answered" in out[0]["content"]


def test_site_in_id(monkeypatch):
    monkeypatch.setattr(se, "request_with_retry",
                        lambda *a, **k: FakeResp({"items": [_q(1)]}))
    out = se.collect_from_stackexchange("x", count=1, site="serverfault")
    assert out[0]["id"] == "stackexchange_serverfault_101"
    assert out[0]["site"] == "serverfault"


def test_no_results_empty(monkeypatch):
    monkeypatch.setattr(se, "request_with_retry", lambda *a, **k: FakeResp({"items": []}))
    assert se.collect_from_stackexchange("zzz") == []


def test_non_200_empty(monkeypatch):
    monkeypatch.setattr(se, "request_with_retry",
                        lambda *a, **k: FakeResp({}, status_code=503))
    assert se.collect_from_stackexchange("x") == []


@pytest.mark.parametrize("title,slug", [("Foo Bar", "foo-bar"), ("", "untitled")])
def test_slugify(title, slug):
    assert se._slugify(title) == slug


def test_save_as_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(se, "request_with_retry",
                        lambda *a, **k: FakeResp({"items": [_q(1)]}))
    items = se.collect_from_stackexchange("x", count=1)
    paths = se.save_as_notes(items, notes_dir=tmp_path)
    text = Path(paths[0]).read_text(encoding="utf-8")
    assert "source: stackexchange" in text
    assert "Body & text" in text


@pytest.mark.live
def test_live_stackexchange():
    items = se.collect_from_stackexchange("python list comprehension", count=3)
    assert len(items) >= 1
    assert items[0]["id"].startswith("stackexchange_")
    assert items[0]["content"]
