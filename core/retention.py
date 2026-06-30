#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Quality-driven retention (see data-catalog/QUALITY-SYSTEM.md).

Rating ladder: Gut > Brauchbar > Schlecht > Sinnlos.
- Gut / Brauchbar : kept forever.
- Schlecht        : after N days -> downgraded to Sinnlos.
- Sinnlos         : after M days -> asset row deleted + file removed.

The clock starts at metadata.rated_at (stamped by VaultAPI.set_rating) and
falls back to created_at for never-rated rows. `now` is injectable so the
cleanup is deterministic in tests.
"""

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any

from vault_api import VaultAPI
from vault_config import VAULT_ROOT

# schedule name -> (schlecht->sinnlos days, sinnlos->delete days).
# None disables that step. "standard" mirrors the doc's monthly cleanup.
SCHEDULES = {
    "standard": (14, 30),
    "aggressive": (3, 7),
    "conservative": (None, 60),
}

_VAULT_ROOT = VAULT_ROOT.resolve()


def _parse(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts)
    except (ValueError, TypeError):
        return None


def _age_days(created_at: Optional[str], metadata_json: Optional[str],
              now: datetime) -> Optional[float]:
    """Days since the asset's current rating took effect (rated_at, else
    created_at). None if no usable timestamp."""
    meta = {}
    if metadata_json:
        try:
            meta = json.loads(metadata_json)
        except (ValueError, TypeError):
            meta = {}
    when = _parse(meta.get("rated_at")) or _parse(created_at)
    if when is None:
        return None
    return (now - when).total_seconds() / 86400.0


def due(api: VaultAPI, now: Optional[datetime] = None,
        schedule: str = "standard") -> Dict[str, List[Dict[str, Any]]]:
    """Report which assets are due, without changing anything.

    Returns {"downgrade": [...], "delete": [...]} with each entry
    {id, rating, age_days}.
    """
    now = now or datetime.now()
    schlecht_days, sinnlos_days = SCHEDULES.get(schedule, SCHEDULES["standard"])

    downgrade: List[Dict[str, Any]] = []
    delete: List[Dict[str, Any]] = []
    with closing(sqlite3.connect(api.db_path)) as conn:
        rows = conn.execute(
            "SELECT id, rating, created_at, metadata FROM assets "
            "WHERE rating IN ('Schlecht', 'Sinnlos')"
        ).fetchall()

    for asset_id, rating, created, meta in rows:
        age = _age_days(created, meta, now)
        if age is None:
            continue
        if rating == "Schlecht" and schlecht_days is not None and age >= schlecht_days:
            downgrade.append({"id": asset_id, "rating": rating, "age_days": round(age, 1)})
        elif rating == "Sinnlos" and sinnlos_days is not None and age >= sinnlos_days:
            delete.append({"id": asset_id, "rating": rating, "age_days": round(age, 1)})
    return {"downgrade": downgrade, "delete": delete}


def _safe_unlink(path: Optional[str]) -> int:
    """Delete a file if it sits inside the vault root. Returns bytes freed."""
    if not path:
        return 0
    p = Path(path)
    try:
        resolved = p.resolve()
    except OSError:
        return 0
    if _VAULT_ROOT not in resolved.parents or not resolved.is_file():
        return 0
    size = resolved.stat().st_size
    try:
        resolved.unlink()
        return size
    except OSError:
        return 0


def run_cleanup(api: VaultAPI, now: Optional[datetime] = None,
                dry_run: bool = True, schedule: str = "standard") -> Dict[str, Any]:
    """Apply the retention policy.

    dry_run=True (default) only reports. When False: Schlecht past the threshold
    is downgraded to Sinnlos (rated_at reset, so its delete clock starts now),
    and Sinnlos past the threshold has its row deleted and file removed.
    """
    now = now or datetime.now()
    plan = due(api, now=now, schedule=schedule)

    result: Dict[str, Any] = {
        "dry_run": dry_run,
        "schedule": schedule,
        "downgraded": [d["id"] for d in plan["downgrade"]],
        "deleted": [d["id"] for d in plan["delete"]],
        "freed_bytes": 0,
    }
    if dry_run:
        return result

    for entry in plan["downgrade"]:
        api.set_rating(entry["id"], "Sinnlos")

    freed = 0
    for entry in plan["delete"]:
        asset = api.get_asset(entry["id"])
        if asset:
            freed += _safe_unlink(asset.get("path"))
        api.delete_asset(entry["id"])
    result["freed_bytes"] = freed
    return result
