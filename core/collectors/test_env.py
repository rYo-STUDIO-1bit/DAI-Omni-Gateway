#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for collectors/_env.py (stdlib .env loader)."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import _env  # noqa: E402


def _write_env(tmp_path, text):
    p = tmp_path / ".env"
    p.write_text(text, encoding="utf-8")
    return p


def test_parses_basic_pairs(tmp_path, monkeypatch):
    monkeypatch.delenv("FOO", raising=False)
    p = _write_env(tmp_path, "FOO=bar\nBAZ=qux\n")
    out = _env.load_dotenv(p)
    assert out == {"FOO": "bar", "BAZ": "qux"}
    assert os.environ["FOO"] == "bar"


def test_ignores_comments_blanks_and_malformed(tmp_path):
    p = _write_env(tmp_path, "# comment\n\nNOEQUALS\nA=1\n   # indented comment\n")
    assert _env.load_dotenv(p) == {"A": "1"}


def test_strips_matching_quotes(tmp_path):
    p = _write_env(tmp_path, 'A="quoted"\nB=\'single\'\nC=un"even\n')
    out = _env.load_dotenv(p)
    assert out["A"] == "quoted"
    assert out["B"] == "single"
    assert out["C"] == 'un"even'   # unmatched quote left intact


def test_does_not_override_existing_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("FOO", "original")
    p = _write_env(tmp_path, "FOO=fromfile\n")
    _env.load_dotenv(p)
    assert os.environ["FOO"] == "original"


def test_override_true_replaces(tmp_path, monkeypatch):
    monkeypatch.setenv("FOO", "original")
    p = _write_env(tmp_path, "FOO=fromfile\n")
    _env.load_dotenv(p, override=True)
    assert os.environ["FOO"] == "fromfile"


def test_missing_file_is_noop(tmp_path):
    assert _env.load_dotenv(tmp_path / "nope.env") == {}


def test_default_path_is_vault_root():
    # parents[3] of collectors/_env.py == the '2nd Brain Brain' vault root.
    assert _env.DEFAULT_ENV_PATH.name == ".env"
    assert _env.DEFAULT_ENV_PATH.parent.name == "2nd Brain Brain"
