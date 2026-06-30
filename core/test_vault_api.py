#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for vault_api.VaultAPI.

Each test maps to a bug fixed in the 2026-06-15 hardening pass:
  1. SQL precedence (OR/AND) on text query
  2. Quality filter by rank, not lexicographic string compare
  3. Multi-tag query matches ALL tags (AND), not just the first
  4. No connection leaks (exercised implicitly by repeated calls)
  5. Safe file reads (missing/binary paths return "")
  6. Union type hint (smoke: both str and list queries work)
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from vault_api import VaultAPI, _ratings_at_least, _read_text_file  # noqa: E402


@pytest.fixture
def api(tmp_path):
    """Fresh VaultAPI backed by a temp vault root (isolated DB)."""
    (tmp_path / "_system").mkdir()
    return VaultAPI(vault_root=tmp_path)


def _seed(api, txt_dir):
    """Insert a known fixture set. Returns nothing; assets keyed by id."""
    good_file = txt_dir / "good.txt"
    good_file.write_text("minimal typography knowledge", encoding="utf-8")

    api.add_asset("a_good", str(good_file), "image",
                  ["minimal", "typography"], "unsplash", rating="Gut")
    api.add_asset("a_brauchbar", "nonexistent/path.png", "image",
                  ["minimal", "bold"], "pexels", rating="Brauchbar")
    api.add_asset("a_schlecht", "nope.png", "image",
                  ["minimal", "typography"], "hf", rating="Schlecht")
    api.add_asset("a_sinnlos", "nope2.png", "image",
                  ["minimal", "typography"], "hf", rating="Sinnlos")


# --- Bug 2: quality rank ----------------------------------------------------

def test_ratings_at_least_orders_by_rank():
    assert set(_ratings_at_least("Gut")) == {"Gut"}
    assert set(_ratings_at_least("Brauchbar")) == {"Brauchbar", "Gut"}
    assert set(_ratings_at_least("Sinnlos")) == {
        "Sinnlos", "Schlecht", "Brauchbar", "Gut"}


def test_unknown_min_quality_accepts_everything():
    assert set(_ratings_at_least("???")) == set(
        _ratings_at_least("Sinnlos"))


def test_quality_filter_excludes_below_threshold(api, tmp_path):
    _seed(api, tmp_path)
    res = api.query("comfyui", ["minimal"], min_quality="Brauchbar")
    ids = {d["id"] for d in res["data"]}
    # Gut + Brauchbar pass; Schlecht + Sinnlos excluded.
    assert ids == {"a_good", "a_brauchbar"}


def test_quality_filter_gut_only(api, tmp_path):
    _seed(api, tmp_path)
    res = api.query("comfyui", ["minimal"], min_quality="Gut")
    assert {d["id"] for d in res["data"]} == {"a_good"}


# --- Bug 3: multi-tag AND ---------------------------------------------------

def test_multi_tag_requires_all_tags(api, tmp_path):
    _seed(api, tmp_path)
    # Only a_good has BOTH minimal AND typography at >= Brauchbar.
    res = api.query("comfyui", ["minimal", "typography"],
                    min_quality="Brauchbar")
    assert {d["id"] for d in res["data"]} == {"a_good"}


def test_empty_tag_list_returns_nothing(api, tmp_path):
    _seed(api, tmp_path)
    res = api.query("comfyui", [], min_quality="Sinnlos")
    assert res["count"] == 0


# --- Bug 1: text query OR/AND precedence ------------------------------------

def test_text_query_applies_quality_to_both_branches(api, tmp_path):
    _seed(api, tmp_path)
    # "minimal" matches all 4 via tags; quality filter must still cut 2.
    res = api.query("comfyui", "minimal", min_quality="Brauchbar")
    assert {d["id"] for d in res["data"]} == {"a_good", "a_brauchbar"}


def test_text_query_matches_path(api, tmp_path):
    _seed(api, tmp_path)
    res = api.query("comfyui", "good.txt", min_quality="Sinnlos")
    assert {d["id"] for d in res["data"]} == {"a_good"}


# --- Bug 5: safe file reads -------------------------------------------------

def test_read_text_file_missing_returns_empty():
    assert _read_text_file("does/not/exist.txt") == ""


def test_read_text_file_directory_returns_empty(tmp_path):
    assert _read_text_file(str(tmp_path)) == ""


def test_ollama_format_reads_existing_file(api, tmp_path):
    _seed(api, tmp_path)
    res = api.query("ollama", ["minimal", "typography"], min_quality="Gut")
    assert res["data"][0]["text"] == "minimal typography knowledge"


def test_ollama_format_missing_file_is_empty(api, tmp_path):
    _seed(api, tmp_path)
    res = api.query("ollama", ["bold"], min_quality="Brauchbar")
    assert res["data"][0]["text"] == ""


# --- Bug 6 + general contract ----------------------------------------------

def test_unknown_system_errors(api):
    assert "error" in api.query("nope", "x")


def test_rate_and_stats_roundtrip(api, tmp_path):
    _seed(api, tmp_path)
    assert api.rate_asset("a_good", "comfyui", "looks great") is True
    stats = api.get_stats()
    assert stats["total_assets"] == 4
    assert stats["rating_distribution"]["Gut"] == 1
    assert stats["system_usage"]["comfyui"] == 1


def test_limit_is_respected(api, tmp_path):
    _seed(api, tmp_path)
    res = api.query("comfyui", ["minimal"], min_quality="Sinnlos", limit=2)
    assert res["count"] == 2


# --- CRUD: get / list / delete ---------------------------------------------

def test_get_asset_returns_dict_or_none(api, tmp_path):
    _seed(api, tmp_path)
    a = api.get_asset("a_good")
    assert a is not None
    assert a["id"] == "a_good" and a["rating"] == "Gut"
    assert a["tags"] == ["minimal", "typography"]
    assert api.get_asset("nope") is None


def test_list_assets_and_type_filter(api, tmp_path):
    _seed(api, tmp_path)                          # 4 assets, all type "image"
    api.add_asset("note1", "n.md", "knowledge", ["x"], "wikipedia", rating="Gut")
    assert len(api.list_assets(limit=50)) == 5
    notes = api.list_assets(asset_type="knowledge")
    assert [a["id"] for a in notes] == ["note1"]
    assert len(api.list_assets(asset_type="image")) == 4


def test_list_assets_pagination(api, tmp_path):
    _seed(api, tmp_path)
    page1 = api.list_assets(limit=2, offset=0)
    page2 = api.list_assets(limit=2, offset=2)
    assert len(page1) == 2 and len(page2) == 2
    assert {a["id"] for a in page1}.isdisjoint({a["id"] for a in page2})


def test_delete_asset_removes_row_and_usage(api, tmp_path):
    _seed(api, tmp_path)
    api.rate_asset("a_good", "comfyui", "ok")
    assert api.delete_asset("a_good") is True
    assert api.get_asset("a_good") is None
    assert api.delete_asset("a_good") is False    # already gone
    # usage_stats for it cleared
    stats = api.get_stats()
    assert "comfyui" not in stats["system_usage"]


def test_indexes_created(api, tmp_path):
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(api.db_path)) as conn:
        names = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
    assert {"idx_assets_rating", "idx_assets_type", "idx_usage_system"} <= names


def test_set_rating_updates_and_stamps(api):
    api.add_asset("x", "p", "image", ["t"], "s", rating="Brauchbar")
    assert api.set_rating("x", "Sinnlos") is True
    a = api.get_asset("x")
    assert a["rating"] == "Sinnlos"
    assert "rated_at" in a["metadata"]          # retention clock stamped


def test_set_rating_rejects_unknown_rating(api):
    api.add_asset("x", "p", "image", ["t"], "s", rating="Gut")
    assert api.set_rating("x", "Amazing") is False
    assert api.get_asset("x")["rating"] == "Gut"   # unchanged


def test_set_rating_missing_asset_false(api):
    assert api.set_rating("ghost", "Gut") is False
