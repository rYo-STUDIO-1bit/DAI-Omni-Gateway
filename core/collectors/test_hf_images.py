#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for hf_images_collector (HF image-dataset pull). Network mocked + live."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import hf_images_collector as hfi  # noqa: E402


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(hfi.time, "sleep", lambda *_: None)


def _features(img_cols=("image",), classlabel=None):
    feats = [{"name": c, "type": {"_type": "Image"}} for c in img_cols]
    if classlabel:
        feats.append({"name": "label",
                      "type": {"_type": "ClassLabel", "names": classlabel}})
    return feats


def _rows(n, img_cols=("image",), start=0, label=None):
    rows = []
    for i in range(start, start + n):
        row = {c: {"src": f"https://ds.hf/{c}/{i}.jpg", "width": 64, "height": 64}
               for c in img_cols}
        if label is not None:
            row["label"] = label
        rows.append({"row_idx": i, "row": row})
    return rows


def _router(mapping):
    """Return a _get_json stand-in that dispatches on a substring of the URL."""
    def fake(url, params=None):
        for key, val in mapping.items():
            if key in url:
                return val(params) if callable(val) else val
        return None
    return fake


# --- resolution -------------------------------------------------------------

def test_direct_dataset_id_used_verbatim(monkeypatch):
    monkeypatch.setattr(hfi, "_get_json", _router({}))   # no search call expected
    assert hfi._resolve_dataset("huggan/anime-faces") == "huggan/anime-faces"


def test_free_text_picks_first_loadable_image_dataset(monkeypatch):
    def gj(url, params=None):
        if "api/datasets" in url:
            return [{"id": "org/text-only"}, {"id": "org/pics"}]
        if "/splits" in url:
            ds = params["dataset"]
            return {"splits": [{"dataset": ds, "config": "default", "split": "train"}]}
        if "/first-rows" in url:
            # text-only has no Image column; pics does
            if params["dataset"] == "org/pics":
                return {"features": _features()}
            return {"features": [{"name": "text", "type": {"_type": "Value"}}]}
        return None
    monkeypatch.setattr(hfi, "_get_json", gj)
    assert hfi._resolve_dataset("some photos") == "org/pics"


# --- collect ----------------------------------------------------------------

def _collect_router(features, total, img_cols=("image",), label=None):
    def gj(url, params=None):
        if "/splits" in url:
            return {"splits": [{"dataset": params["dataset"],
                                "config": "default", "split": "train"}]}
        if "/first-rows" in url:
            return {"features": features}
        if "/rows" in url:
            off, length = params["offset"], params["length"]
            remaining = max(0, total - off)
            n = min(length, remaining)
            return {"rows": _rows(n, img_cols, start=off, label=label),
                    "num_rows_total": total}
        return None
    return gj


def test_collect_builds_image_items_with_tags(monkeypatch):
    feats = _features(classlabel=["pikachu", "bulbasaur"])
    monkeypatch.setattr(hfi, "_get_json",
                        _collect_router(feats, total=10, label=1))
    out = hfi.collect_from_hf_images("huggan/poke", count=3)
    assert len(out) == 3
    assert out[0]["id"] == "hf_huggan-poke_0"
    assert out[0]["source"] == "huggingface"
    assert out[0]["url"] == "https://ds.hf/image/0.jpg"
    assert "huggan" in out[0]["tags"] and "poke" in out[0]["tags"]
    assert "bulbasaur" in out[0]["tags"]          # ClassLabel name mapped


def test_collect_pages_until_count(monkeypatch):
    monkeypatch.setattr(hfi, "_get_json", _collect_router(_features(), total=250))
    out = hfi.collect_from_hf_images("org/big", count=120)
    assert len(out) == 120                        # spans >1 page (cap 100/req)
    assert len({i["id"] for i in out}) == 120     # unique ids across pages


def test_collect_stops_at_dataset_end(monkeypatch):
    monkeypatch.setattr(hfi, "_get_json", _collect_router(_features(), total=4))
    out = hfi.collect_from_hf_images("org/tiny", count=50)
    assert len(out) == 4                          # only 4 rows exist


def test_multiple_image_columns_suffixed(monkeypatch):
    feats = _features(img_cols=("before", "after"))
    monkeypatch.setattr(hfi, "_get_json",
                        _collect_router(feats, total=5, img_cols=("before", "after")))
    out = hfi.collect_from_hf_images("org/pairs", count=4)
    ids = {i["id"] for i in out}
    assert "hf_org-pairs_0_before" in ids and "hf_org-pairs_0_after" in ids


def test_no_image_column_returns_empty(monkeypatch):
    feats = [{"name": "text", "type": {"_type": "Value"}}]
    monkeypatch.setattr(hfi, "_get_json", _collect_router(feats, total=10))
    assert hfi.collect_from_hf_images("org/textds", count=5) == []


def test_unresolvable_query_returns_empty(monkeypatch):
    monkeypatch.setattr(hfi, "_get_json", lambda *a, **k: None)
    assert hfi.collect_from_hf_images("nonsense zzz", count=5) == []


# --- download ---------------------------------------------------------------

def test_download_items_sets_paths(monkeypatch, tmp_path):
    monkeypatch.setattr(hfi, "ASSET_DIR", tmp_path)
    (tmp_path / "images").mkdir()
    calls = []

    def fake_dl(url, path, validate_image=True, timeout=30):
        calls.append((url, str(path)))
        Path(path).write_bytes(b"\xff\xd8\xffok")
        return True
    monkeypatch.setattr(hfi, "download_file", fake_dl)

    items = [{"id": "hf_x_0", "url": "https://ds.hf/image/0.jpg?Expires=1&Signature=z"}]
    out = hfi.download_items(items, "images")
    assert out[0]["path"].endswith("hf_x_0.jpg")  # signed query stripped for ext
    assert Path(out[0]["path"]).exists()


def test_download_skips_failed(monkeypatch, tmp_path):
    monkeypatch.setattr(hfi, "ASSET_DIR", tmp_path)
    (tmp_path / "images").mkdir()
    monkeypatch.setattr(hfi, "download_file", lambda *a, **k: False)
    items = [{"id": "hf_x_0", "url": "https://ds.hf/0.jpg"}]
    assert hfi.download_items(items, "images") == []


@pytest.mark.live
def test_live_hf_images():
    items = hfi.collect_from_hf_images("huggan/few-shot-pokemon", count=3)
    assert len(items) >= 1
    assert items[0]["url"].startswith("http")
    assert items[0]["source"] == "huggingface"
    assert items[0]["tags"]
