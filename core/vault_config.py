#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Central config loader for the vault backbone.

Single source of truth: the JSON files under `_system/`. This module reads them
once at import and exposes the derived constants the rest of the code used to
hard-code (SYSTEM_MAPPINGS, RATING_RANK, REST host/port, paths). Killing the
duplication means `test_config.py`'s drift guard can't be violated — the code
and the JSON are literally the same data now.

Files:
  _system/API-MAPPINGS.json  -> SYSTEM_MAPPINGS  (which vault data feeds a system)
  _system/SYSTEM-CONFIG.json -> RATING_RANK, REST_*, embeddings, collectors

Paths (VAULT_ROOT etc.) are resolved from this file's location, not the JSON,
so they stay correct regardless of where the repo is checked out.
"""

import json
from pathlib import Path
from typing import Dict, List

# Repo root = .../2nd Brain Brain (this file is at Things/vault-api/vault_config.py).
VAULT_ROOT = Path(__file__).resolve().parent.parent.parent
SYSTEM_DIR = VAULT_ROOT / "_system"
DB_PATH = VAULT_ROOT / "_system" / "catalog.sqlite"
# Downloaded media + collector notes physically live under Things/ (that's where
# the image collectors write and where the existing notes are). DATA_ROOT makes
# that the single canonical location so every surface — collectors, the file
# route, the text-context loaders — agrees on one place. _system/ (DB + config
# JSON) intentionally stays at the repo root.
DATA_ROOT = VAULT_ROOT / "Things"
ASSET_PATH = DATA_ROOT / "assets"
WIKI_PATH = DATA_ROOT / "wiki"

# Defaults used only if a config file is missing/malformed (test_config.py
# guarantees they're present in a real checkout, so these are belt-and-braces).
_DEFAULT_LADDER = ["Sinnlos", "Schlecht", "Brauchbar", "Gut"]
# Code only consumes these three fields; the JSON also carries api_endpoint /
# query_params (for routing/docs), deliberately kept out of the code view.
_CODE_FIELDS = ("data_sources", "format", "required_fields")


def _load_json(name: str) -> Dict:
    try:
        return json.loads((SYSTEM_DIR / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_API_MAPPINGS = _load_json("API-MAPPINGS.json")
_SYSTEM_CONFIG = _load_json("SYSTEM-CONFIG.json")


def _build_system_mappings() -> Dict[str, Dict]:
    systems = _API_MAPPINGS.get("systems", {})
    return {
        name: {k: spec[k] for k in _CODE_FIELDS if k in spec}
        for name, spec in systems.items()
    }


def _build_rating_rank() -> Dict[str, int]:
    ladder: List[str] = (_SYSTEM_CONFIG.get("ratings", {}).get("ladder")
                         or _DEFAULT_LADDER)
    return {label: i for i, label in enumerate(ladder)}


# --- Derived public constants -----------------------------------------------

SYSTEM_MAPPINGS: Dict[str, Dict] = _build_system_mappings()
RATING_RANK: Dict[str, int] = _build_rating_rank()

_ratings_cfg = _SYSTEM_CONFIG.get("ratings", {})
DEFAULT_MIN_QUALITY: str = _ratings_cfg.get("default_min_quality", "Brauchbar")

_rest_cfg = _SYSTEM_CONFIG.get("rest_api", {})
REST_HOST: str = _rest_cfg.get("host", "127.0.0.1")
REST_PORT: int = _rest_cfg.get("port", 8077)
REST_PREFIX: str = _rest_cfg.get("prefix", "/api/v1")

EMBEDDINGS_CONFIG: Dict = _SYSTEM_CONFIG.get("embeddings", {})
COLLECTORS_CONFIG: Dict = _SYSTEM_CONFIG.get("collectors", {})
