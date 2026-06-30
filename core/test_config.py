#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Config + path-resolution guards.

These pin two things that silently rot otherwise:
  1. _system/*.json stays in sync with vault_api's in-code SYSTEM_MAPPINGS.
  2. VAULT_ROOT resolves to the real vault root (the one holding assets/, wiki/,
     _system/) — the bug fixed on 2026-06-15 where it pointed at Things/.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from vault_api import VAULT_ROOT, SYSTEM_MAPPINGS, RATING_RANK  # noqa: E402
from vault_config import ASSET_PATH, WIKI_PATH  # noqa: E402

SYSTEM_DIR = VAULT_ROOT / "_system"


def test_vault_root_points_at_real_vault():
    # The canonical data dirs (now under Things/) and _system/ must exist, and
    # the root must be the real vault.
    assert ASSET_PATH.is_dir()
    assert WIKI_PATH.is_dir()
    assert (VAULT_ROOT / "_system").is_dir()
    assert VAULT_ROOT.name == "2nd Brain Brain"
    # data dirs live under the vault root.
    assert VAULT_ROOT in ASSET_PATH.parents
    assert VAULT_ROOT in WIKI_PATH.parents


def test_expected_asset_subdirs_exist():
    for sub in ("images", "videos", "textures", "prompts", "embeddings"):
        assert (ASSET_PATH / sub).is_dir(), f"missing assets/{sub}"


def test_config_files_present_and_parse():
    for name in ("SYSTEM-CONFIG.json", "API-MAPPINGS.json"):
        p = SYSTEM_DIR / name
        assert p.is_file(), f"missing {name}"
        json.loads(p.read_text(encoding="utf-8"))  # raises if malformed


def test_api_mappings_keys_match_code():
    mappings = json.loads((SYSTEM_DIR / "API-MAPPINGS.json").read_text("utf-8"))
    assert set(mappings["systems"]) == set(SYSTEM_MAPPINGS)


def test_api_mappings_core_fields_match_code():
    mappings = json.loads((SYSTEM_DIR / "API-MAPPINGS.json").read_text("utf-8"))["systems"]
    for system, code_def in SYSTEM_MAPPINGS.items():
        json_def = mappings[system]
        assert json_def["format"] == code_def["format"], system
        assert json_def["required_fields"] == code_def["required_fields"], system


def test_system_config_rating_ladder_matches_code():
    cfg = json.loads((SYSTEM_DIR / "SYSTEM-CONFIG.json").read_text("utf-8"))
    ladder = cfg["ratings"]["ladder"]
    # Low -> high, and identical to the code's rank ordering.
    assert ladder == sorted(RATING_RANK, key=RATING_RANK.get)


def test_system_config_default_min_quality_valid():
    cfg = json.loads((SYSTEM_DIR / "SYSTEM-CONFIG.json").read_text("utf-8"))
    assert cfg["ratings"]["default_min_quality"] in RATING_RANK
