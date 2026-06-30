#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for mcp_server (stdlib JSON-RPC MCP server over the gateway)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "collectors"))

from vault_api import VaultAPI  # noqa: E402
import mcp_server as srv  # noqa: E402


@pytest.fixture
def api(tmp_path, monkeypatch):
    (tmp_path / "_system").mkdir()
    a = VaultAPI(vault_root=tmp_path)
    monkeypatch.setattr(srv, "_api", a)        # inject temp DB
    return a


def _req(method, params=None, mid=1):
    msg = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        msg["params"] = params
    return srv.handle_message(msg)


def _call(name, arguments):
    """Invoke a tool via tools/call and return the decoded JSON result."""
    resp = _req("tools/call", {"name": name, "arguments": arguments})
    payload = resp["result"]
    text = payload["content"][0]["text"]
    return payload, json.loads(text) if not payload.get("isError") else text


# --- protocol ---------------------------------------------------------------

def test_initialize():
    r = _req("initialize")["result"]
    assert r["protocolVersion"] == srv.PROTOCOL_VERSION
    assert r["serverInfo"]["name"] == "2nd-brain-data-gateway"
    assert "tools" in r["capabilities"]


def test_initialized_notification_no_reply():
    assert srv.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_ping():
    assert _req("ping")["result"] == {}


def test_tools_list_has_all_tools():
    tools = _req("tools/list")["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == {
        "vault_search", "vault_ingest", "vault_ingest_images", "vault_ingest_videos",
        "vault_list_assets", "vault_get_asset", "vault_delete_asset", "vault_stats",
    }
    # every tool advertises an input schema
    assert all("inputSchema" in t and "description" in t for t in tools)


def test_unknown_method_errors():
    err = _req("does/not/exist")["error"]
    assert err["code"] == -32601


def test_unknown_tool_errors():
    err = _req("tools/call", {"name": "nope", "arguments": {}})["error"]
    assert err["code"] == -32602


def test_tool_handler_exception_is_tool_error():
    # missing required arg -> handler KeyError -> isError, not a transport error
    payload, text = _call("vault_search", {})
    assert payload["isError"] is True
    assert "Error" in text


# --- tools over a temp vault ------------------------------------------------

def test_stats_tool(api):
    _, data = _call("vault_stats", {})
    assert data["total_assets"] == 0


def test_ingest_then_search_and_list(api, tmp_path, monkeypatch):
    import wikipedia_collector as wk
    monkeypatch.setattr(wk, "collect_from_wikipedia", lambda q, count=5, lang="en": [
        {"id": "wiki_1", "title": "Graphic design", "source": "wikipedia",
         "url": "u", "content": "Graphic design is visual communication and layout.",
         "snippet": "", "tags": ["design"], "lang": "en"},
    ])
    monkeypatch.setattr(wk, "NOTES_DIR", tmp_path / "notes")

    _, ing = _call("vault_ingest", {"source": "wikipedia", "query": "design", "count": 3})
    assert ing["ingested"] == 1 and ing["embedded"] == 1

    _, hits = _call("vault_search", {"query": "visual layout", "top_k": 5})
    assert hits[0]["id"] == "wiki_1"

    _, listed = _call("vault_list_assets", {"limit": 10})
    assert listed[0]["id"] == "wiki_1"


def test_get_and_delete_tools(api):
    api.add_asset("a1", "p", "image", ["x"], "manual", rating="Gut")

    _, got = _call("vault_get_asset", {"asset_id": "a1"})
    assert got["id"] == "a1"

    _, missing = _call("vault_get_asset", {"asset_id": "ghost"})
    assert missing["error"] == "not found"

    _, deleted = _call("vault_delete_asset", {"asset_id": "a1"})
    assert deleted == {"deleted": True, "asset_id": "a1"}
    assert api.get_asset("a1") is None


def test_ingest_images_tool(api, monkeypatch):
    import pixabay_collector as pb
    monkeypatch.setattr(pb, "collect_from_pixabay",
                        lambda q, content_type="images", count=10:
                        [{"id": "pixabay_img_1", "url": "u", "tags": ["minimal"],
                          "source": "pixabay", "title": "minimal"}])
    monkeypatch.setattr(pb, "download_items",
                        lambda its, ct: [dict(it, path="/f/x.jpg") for it in its])

    _, stats = _call("vault_ingest_images", {"source": "pixabay", "query": "minimal", "count": 2})
    assert stats["ingested"] == 1
    assert api.query("comfyui", ["minimal"])["data"][0]["id"] == "pixabay_img_1"
