#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MCP server for the 2nd Brain Data Gateway.

Gives Claude / coding agents native tools over the vault: search, ingest
(knowledge + images), list / get / delete assets, stats. Runs in-process
(imports vault_api/pipeline directly) — no HTTP server needed.

Transport: MCP stdio = newline-delimited JSON-RPC 2.0 on stdin/stdout.
Implemented with the stdlib only because the official `mcp` SDK pulls in
`cryptography`, which has no 32-bit Python wheel on this box.

Register it (e.g. in an MCP client config):
    {
      "mcpServers": {
        "2nd-brain": {
          "command": "python",
          "args": ["F:\\\\Coding\\\\2nd Brain Brain\\\\Things\\\\vault-api\\\\mcp_server.py"]
        }
      }
    }
"""

import sys
import json
from pathlib import Path
from typing import Any, Callable, Dict, Optional

_HERE = Path(__file__).parent
for _p in (_HERE, _HERE / "collectors"):
    sp = str(_p)
    if sp not in sys.path:
        sys.path.insert(0, sp)

from vault_api import VaultAPI
import pipeline

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "2nd-brain-data-gateway", "version": "1.0.0"}

# Lazy, swappable API handle (tests inject a temp-DB instance).
_api: Optional[VaultAPI] = None


def get_api() -> VaultAPI:
    global _api
    if _api is None:
        _api = VaultAPI()
    return _api


# --- tool registry ----------------------------------------------------------

TOOLS: Dict[str, Dict[str, Any]] = {}


def tool(name: str, description: str, schema: Dict[str, Any]):
    def deco(fn: Callable[[Dict[str, Any]], Any]):
        TOOLS[name] = {"handler": fn, "description": description, "schema": schema}
        return fn
    return deco


@tool(
    "vault_search",
    "Semantic search over the vault. Returns ranked assets by meaning.",
    {"type": "object",
     "properties": {"query": {"type": "string"},
                    "top_k": {"type": "integer", "default": 5}},
     "required": ["query"]},
)
def _vault_search(args):
    return pipeline.search(get_api(), args["query"], top_k=int(args.get("top_k", 5)))


@tool(
    "vault_ingest",
    "Ingest knowledge from a keyless source (wikipedia, arxiv, hf, hackernews, "
    "gutenberg, rss; for rss the query is the feed URL): collect, save notes, "
    "store as vault assets, and embed.",
    {"type": "object",
     "properties": {"source": {"type": "string", "enum": list(pipeline.SOURCES)},
                    "query": {"type": "string"},
                    "count": {"type": "integer", "default": 5}},
     "required": ["source", "query"]},
)
def _vault_ingest(args):
    return pipeline.ingest(get_api(), args["source"], args["query"],
                           count=int(args.get("count", 5)))


@tool(
    "vault_ingest_images",
    "Collect images from an image source (pixabay/unsplash/pexels/flickr/hf), "
    "download, and index them as vault assets. For 'hf' the query is a Hugging "
    "Face image-dataset id ('huggan/anime-faces') or free text.",
    {"type": "object",
     "properties": {"source": {"type": "string", "enum": list(pipeline.IMAGE_SOURCES)},
                    "query": {"type": "string"},
                    "count": {"type": "integer", "default": 10}},
     "required": ["source", "query"]},
)
def _vault_ingest_images(args):
    return pipeline.ingest_images(get_api(), args["source"], args["query"],
                                  count=int(args.get("count", 10)))


@tool(
    "vault_ingest_videos",
    "Collect videos from a stock source (pixabay/pexels), download, and index "
    "them as vault assets (reachable by text semantic search).",
    {"type": "object",
     "properties": {"source": {"type": "string", "enum": list(pipeline.VIDEO_SOURCES)},
                    "query": {"type": "string"},
                    "count": {"type": "integer", "default": 5}},
     "required": ["source", "query"]},
)
def _vault_ingest_videos(args):
    return pipeline.ingest_videos(get_api(), args["source"], args["query"],
                                  count=int(args.get("count", 5)))


@tool(
    "vault_list_assets",
    "List vault assets newest-first, with optional type filter.",
    {"type": "object",
     "properties": {"limit": {"type": "integer", "default": 20},
                    "type": {"type": "string"}}},
)
def _vault_list_assets(args):
    return get_api().list_assets(limit=int(args.get("limit", 20)),
                                 asset_type=args.get("type"))


@tool(
    "vault_get_asset",
    "Fetch a single asset by id.",
    {"type": "object", "properties": {"asset_id": {"type": "string"}},
     "required": ["asset_id"]},
)
def _vault_get_asset(args):
    asset = get_api().get_asset(args["asset_id"])
    return asset if asset is not None else {"error": "not found", "asset_id": args["asset_id"]}


@tool(
    "vault_delete_asset",
    "Delete an asset by id.",
    {"type": "object", "properties": {"asset_id": {"type": "string"}},
     "required": ["asset_id"]},
)
def _vault_delete_asset(args):
    ok = get_api().delete_asset(args["asset_id"])
    return {"deleted": ok, "asset_id": args["asset_id"]}


@tool(
    "vault_stats",
    "Vault statistics: total assets, rating distribution, system usage.",
    {"type": "object", "properties": {}},
)
def _vault_stats(args):
    return get_api().get_stats()


# --- JSON-RPC handling ------------------------------------------------------

def _result(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def handle_message(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Process one JSON-RPC message; return a response dict, or None for
    notifications (no id / no reply expected)."""
    method = msg.get("method")
    mid = msg.get("id")

    if method == "initialize":
        return _result(mid, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })

    if method == "notifications/initialized":
        return None

    if method == "ping":
        return _result(mid, {})

    if method == "tools/list":
        return _result(mid, {"tools": [
            {"name": name, "description": t["description"], "inputSchema": t["schema"]}
            for name, t in TOOLS.items()
        ]})

    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        if name not in TOOLS:
            return _error(mid, -32602, f"Unknown tool: {name}")
        try:
            result = TOOLS[name]["handler"](args)
            return _result(mid, {
                "content": [{"type": "text",
                             "text": json.dumps(result, ensure_ascii=False, indent=2)}]
            })
        except Exception as e:  # surface as tool error, not transport error
            return _result(mid, {
                "content": [{"type": "text", "text": f"Error: {e}"}],
                "isError": True,
            })

    if mid is not None:
        return _error(mid, -32601, f"Method not found: {method}")
    return None


def main():
    """Read newline-delimited JSON-RPC from stdin, write responses to stdout."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
