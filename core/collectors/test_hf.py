#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for hf_collector (Hugging Face dataset search). Network mocked + 1 live."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import hf_collector as hf  # noqa: E402


class FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(hf.time, "sleep", lambda *_: None)


def _ds(i, desc=True):
    d = {"id": f"org/ds{i}", "author": "org", "downloads": 100 * i, "likes": i,
         "tags": ["task_categories:text-classification", "language:en"]}
    if desc:
        d["description"] = f"Dataset {i} for benchmarking."
    return d


def test_maps_and_caps(monkeypatch):
    monkeypatch.setattr(hf, "request_with_retry",
                        lambda *a, **k: FakeResp([_ds(i) for i in range(1, 5)]))
    out = hf.collect_from_hf("classification", count=2)
    assert len(out) == 2
    assert out[0]["id"] == "hf_org/ds1"
    assert out[0]["source"] == "huggingface"
    assert out[0]["url"] == "https://huggingface.co/datasets/org/ds1"
    assert out[0]["content"] == "Dataset 1 for benchmarking."
    assert out[0]["tags"] == ["classification"]       # query tag for retrieval
    assert "language:en" in out[0]["hub_tags"]         # hub tags preserved


def test_content_fallback_without_description(monkeypatch):
    monkeypatch.setattr(hf, "request_with_retry",
                        lambda *a, **k: FakeResp([_ds(1, desc=False)]))
    out = hf.collect_from_hf("x", count=1)
    assert "Hugging Face dataset 'org/ds1'" in out[0]["content"]
    assert "Downloads 100" in out[0]["content"]


def test_no_results_empty(monkeypatch):
    monkeypatch.setattr(hf, "request_with_retry", lambda *a, **k: FakeResp([]))
    assert hf.collect_from_hf("zzz") == []


def test_non_200_empty(monkeypatch):
    monkeypatch.setattr(hf, "request_with_retry",
                        lambda *a, **k: FakeResp([], status_code=503))
    assert hf.collect_from_hf("x") == []


@pytest.mark.parametrize("title,slug", [("org/My-Set", "org-my-set"), ("", "untitled")])
def test_slugify(title, slug):
    assert hf._slugify(title) == slug


def test_save_as_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(hf, "request_with_retry",
                        lambda *a, **k: FakeResp([_ds(1)]))
    items = hf.collect_from_hf("x", count=1)
    paths = hf.save_as_notes(items, notes_dir=tmp_path)
    text = Path(paths[0]).read_text(encoding="utf-8")
    assert "source: huggingface" in text
    assert "Dataset 1 for benchmarking." in text


@pytest.mark.live
def test_live_hf():
    items = hf.collect_from_hf("sentiment", count=3)
    assert len(items) >= 1
    assert items[0]["id"].startswith("hf_")
    assert items[0]["content"]
