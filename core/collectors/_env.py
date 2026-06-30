#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Minimal .env loader (stdlib only — no python-dotenv dependency).

Collectors call load_dotenv() at import so keys in a gitignored .env at the
vault root are available via os.getenv without exporting them each session.
Existing environment variables win unless override=True.
"""

import os
from pathlib import Path
from typing import Dict, Optional, Union

# collectors/_env.py -> parents: [0]=collectors [1]=vault-api [2]=Things [3]=root
DEFAULT_ENV_PATH = Path(__file__).resolve().parents[3] / ".env"


def load_dotenv(
    path: Optional[Union[str, Path]] = None,
    override: bool = False,
) -> Dict[str, str]:
    """Load KEY=VALUE lines from `path` (default: vault-root/.env) into os.environ.

    Ignores blank lines, comments (#), and lines without '='. Strips matching
    surrounding single/double quotes from values. Returns the parsed dict.
    Missing file is a no-op (returns {}).
    """
    path = Path(path) if path is not None else DEFAULT_ENV_PATH
    if not path.is_file():
        return {}

    parsed: Dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        if (len(val) >= 2) and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if not key:
            continue
        parsed[key] = val
        if override or key not in os.environ:
            os.environ[key] = val
    return parsed
