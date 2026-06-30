#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for retention (quality-driven cleanup). Time is injected."""

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from vault_api import VaultAPI  # noqa: E402
import retention as ret  # noqa: E402

NOW = datetime(2026, 6, 20, 12, 0, 0)


def _ago(days):
    return (NOW - timedelta(days=days)).isoformat()


@pytest.fixture
def api(tmp_path):
    (tmp_path / "_system").mkdir()
    return VaultAPI(vault_root=tmp_path)


def _add(api, aid, rating, days_old, path="p"):
    api.add_asset(aid, path, "image", ["t"], "s", rating=rating,
                  metadata={"rated_at": _ago(days_old)})


# --- due() ------------------------------------------------------------------

def test_due_splits_downgrade_and_delete(api):
    _add(api, "sinnlos_old", "Sinnlos", 40)     # >30 -> delete
    _add(api, "sinnlos_new", "Sinnlos", 10)     # keep
    _add(api, "schlecht_old", "Schlecht", 20)   # >14 -> downgrade
    _add(api, "schlecht_new", "Schlecht", 5)    # keep
    _add(api, "gut", "Gut", 999)                # never
    _add(api, "brauchbar", "Brauchbar", 999)    # never

    plan = ret.due(api, now=NOW)
    assert {d["id"] for d in plan["delete"]} == {"sinnlos_old"}
    assert {d["id"] for d in plan["downgrade"]} == {"schlecht_old"}


def test_due_aggressive_schedule_lowers_thresholds(api):
    _add(api, "s", "Sinnlos", 8)        # >7 under aggressive
    _add(api, "b", "Schlecht", 4)       # >3 under aggressive
    plan = ret.due(api, now=NOW, schedule="aggressive")
    assert {d["id"] for d in plan["delete"]} == {"s"}
    assert {d["id"] for d in plan["downgrade"]} == {"b"}


def test_due_conservative_never_downgrades_schlecht(api):
    _add(api, "b", "Schlecht", 365)
    plan = ret.due(api, now=NOW, schedule="conservative")
    assert plan["downgrade"] == []


def test_due_falls_back_to_created_at(api):
    # no rated_at in metadata -> use created_at (which add_asset sets to ~now,
    # so a fresh Sinnlos is NOT yet due)
    api.add_asset("fresh", "p", "image", ["t"], "s", rating="Sinnlos")
    assert ret.due(api, now=NOW)["delete"] == []


# --- run_cleanup ------------------------------------------------------------

def test_cleanup_dry_run_changes_nothing(api):
    _add(api, "sinnlos_old", "Sinnlos", 40)
    _add(api, "schlecht_old", "Schlecht", 20)
    res = ret.run_cleanup(api, now=NOW, dry_run=True)
    assert res["dry_run"] is True
    assert res["deleted"] == ["sinnlos_old"]
    assert res["downgraded"] == ["schlecht_old"]
    # nothing actually changed
    assert api.get_asset("sinnlos_old") is not None
    assert api.get_asset("schlecht_old")["rating"] == "Schlecht"


def test_cleanup_applies(api, tmp_path, monkeypatch):
    monkeypatch.setattr(ret, "_VAULT_ROOT", tmp_path.resolve())
    f = tmp_path / "assets" / "junk.jpg"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"\xff\xd8\xff" + b"x" * 100)

    _add(api, "sinnlos_old", "Sinnlos", 40, path=str(f))
    _add(api, "schlecht_old", "Schlecht", 20)

    res = ret.run_cleanup(api, now=NOW, dry_run=False)
    assert api.get_asset("sinnlos_old") is None        # deleted
    assert not f.exists()                              # file removed
    assert res["freed_bytes"] == 103
    # schlecht downgraded to sinnlos, clock reset (rated_at ~ now)
    assert api.get_asset("schlecht_old")["rating"] == "Sinnlos"


def test_safe_unlink_refuses_outside_vault(api, tmp_path, monkeypatch):
    monkeypatch.setattr(ret, "_VAULT_ROOT", (tmp_path / "vault").resolve())
    (tmp_path / "vault").mkdir()
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"data")
    assert ret._safe_unlink(str(outside)) == 0
    assert outside.exists()                            # untouched
