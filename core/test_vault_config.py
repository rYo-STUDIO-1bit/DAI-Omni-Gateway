#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for vault_config — the config loader that replaced the in-code copies of
SYSTEM_MAPPINGS / RATING_RANK. These verify the loader actually reads _system/*.json
(not just that two copies agree, which test_config.py now checks trivially).
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import vault_config as cfg  # noqa: E402


def _raw(name):
    return json.loads((cfg.SYSTEM_DIR / name).read_text(encoding="utf-8"))


def test_system_mappings_loaded_from_json():
    raw = _raw("API-MAPPINGS.json")["systems"]
    assert set(cfg.SYSTEM_MAPPINGS) == set(raw)
    assert cfg.SYSTEM_MAPPINGS, "mappings should not be empty"


def test_system_mappings_only_carry_code_fields():
    # api_endpoint / query_params live in the JSON but must NOT leak into the
    # code view — that's the duplication boundary the loader enforces.
    for spec in cfg.SYSTEM_MAPPINGS.values():
        assert set(spec) <= set(cfg._CODE_FIELDS)
        assert "api_endpoint" not in spec
        assert "query_params" not in spec


def test_system_mappings_values_match_json():
    raw = _raw("API-MAPPINGS.json")["systems"]
    for name, spec in cfg.SYSTEM_MAPPINGS.items():
        assert spec["format"] == raw[name]["format"]
        assert spec["required_fields"] == raw[name]["required_fields"]
        assert spec["data_sources"] == raw[name]["data_sources"]


def test_rating_rank_derived_from_ladder():
    ladder = _raw("SYSTEM-CONFIG.json")["ratings"]["ladder"]
    assert cfg.RATING_RANK == {label: i for i, label in enumerate(ladder)}
    # Ranks strictly increase along the ladder (low -> high).
    assert list(sorted(cfg.RATING_RANK, key=cfg.RATING_RANK.get)) == ladder


def test_default_min_quality_is_valid_rating():
    assert cfg.DEFAULT_MIN_QUALITY in cfg.RATING_RANK


def test_rest_config_loaded():
    raw = _raw("SYSTEM-CONFIG.json")["rest_api"]
    assert cfg.REST_HOST == raw["host"]
    assert cfg.REST_PORT == raw["port"]
    assert cfg.REST_PREFIX == raw["prefix"]


def test_vault_root_resolves_to_repo_root():
    assert cfg.VAULT_ROOT.name == "2nd Brain Brain"
    assert cfg.DB_PATH == cfg.VAULT_ROOT / "_system" / "catalog.sqlite"


def test_missing_file_falls_back_to_defaults(monkeypatch):
    # If a config file can't be read, the loader degrades to safe defaults
    # rather than crashing import.
    monkeypatch.setattr(cfg, "_API_MAPPINGS", {})
    assert cfg._build_system_mappings() == {}
    monkeypatch.setattr(cfg, "_SYSTEM_CONFIG", {})
    assert cfg._build_rating_rank() == {
        label: i for i, label in enumerate(cfg._DEFAULT_LADDER)
    }


def test_load_json_bad_path_returns_empty(monkeypatch):
    assert cfg._load_json("does-not-exist.json") == {}
