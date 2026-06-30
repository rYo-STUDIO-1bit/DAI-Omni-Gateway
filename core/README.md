# 2nd Brain Data Gateway

A personal knowledge & asset backbone. It pulls content from the open web, stores
it in a single SQLite catalog, embeds it for meaning-based retrieval, and serves
it to your local AI systems (ComfyUI, Ollama, LM Studio, Hermes, OpenClaw) and to
Claude / coding agents.

> Internal module and directory names stay `vault-api` / `vault_api.py`.
> **"2nd Brain Data Gateway"** is the product name (user-facing surfaces only).
> For the full engineering status and verification log, see
> [`_system/STATUS.md`](../../_system/STATUS.md).

---

## What it does

```
collect (web)  ->  store (SQLite)  ->  embed  ->  retrieve by meaning
```

One catalog, four ways to drive it:

| Surface | Entry point | Use it for |
|---|---|---|
| **REST API** | `rest_api.py` (`:8077`) | any HTTP client, Swagger at `/docs` |
| **MCP server** | `mcp_server.py` (stdio) | native vault tools for Claude / agents |
| **CLI** | `pipeline.py`, `vault_api.py` | scripted ingest + search |
| **Dashboard** | `/dashboard` | browser UI: stats, ingest, search |

Plus Python loaders under `../integrations/` that hand vault data to ComfyUI,
Ollama, LM Studio, Hermes, and OpenClaw in each system's expected shape.

---

## Quick start

```bash
# from this directory: Things/vault-api/
pip install -r requirements.txt        # fastapi, uvicorn, requests, numpy, pytest

# REST API + dashboard + Swagger
python rest_api.py                     # http://127.0.0.1:8077  (/dashboard, /docs)

# CLI: collect -> ingest -> embed
python pipeline.py ingest --source wikipedia --query "graphic design" --count 5
python pipeline.py search --query "type and layout"

# MCP server (or let .mcp.json auto-start it)
python mcp_server.py
```

The SQLite catalog is created on first use at `_system/catalog.sqlite` (repo root)
and shared by every surface.

---

## Knowledge sources (all keyless)

Each plugs into the pipeline as a `--source` value. RSS is special: its `query`
argument is the **feed URL**, not a search term.

| Source | `--source` | API |
|---|---|---|
| Wikipedia | `wikipedia` | MediaWiki search + extracts |
| arXiv | `arxiv` | arXiv Atom API |
| Hugging Face datasets | `hf` | HF Hub dataset search |
| Hacker News | `hackernews` | Algolia HN search |
| Project Gutenberg | `gutenberg` | Gutendex |
| RSS / Atom | `rss` | any feed URL (`--query <feed-url>`) |
| Wikidata | `wikidata` | `wbsearchentities` |
| Open Library | `openlibrary` | Open Library search |
| Stack Exchange | `stackexchange` | Stack Exchange search (`--site`, default stackoverflow) |

```bash
python pipeline.py ingest --source hackernews --query "rust programming" --count 5
python pipeline.py ingest --source rss --query "https://hnrss.org/frontpage"
python pipeline.py ingest --source stackexchange --query "python asyncio"
```

## Image sources

`pixabay` works with a free key in `.env`; `unsplash`, `pexels`, and `flickr`
need their own keys in `.env`. They download files and index them as `image`
assets so ComfyUI can find them by tag and by semantic search.

```bash
python pipeline.py images --source pixabay --query "minimal texture" --count 10
```

---

## Adding a new knowledge source

The collectors follow one shape. To add a source:

1. Create `collectors/<name>_collector.py` exposing:
   - `collect_from_<name>(query, count=...) -> list[dict]`
     (each dict has at least `id`, `title`, `source`, `url`, `content`, `tags`)
   - `save_as_notes(items, notes_dir=None) -> list[str]`
   - `_slugify(title) -> str`
   - Use `http_util.request_with_retry` for the HTTP call (retry + backoff).
2. Register it in `pipeline.py`: add the name to `SOURCES` and a branch in
   `_load_source`.
3. Add `collectors/test_<name>.py` (mock the network, plus one `@pytest.mark.live`).

REST `POST /api/v1/ingest` and the MCP `vault_ingest` tool read their allowed
sources from `pipeline.SOURCES`, so a new source is reachable everywhere for free.

---

## Configuration

Config lives in `_system/` as JSON and is loaded once by `vault_config.py`
(single source of truth — no in-code copies that can drift):

- **`SYSTEM-CONFIG.json`** — rating ladder, REST host/port, embeddings backend,
  collector env-keys.
- **`API-MAPPINGS.json`** — which vault data feeds each system (`SYSTEM_MAPPINGS`).

API keys load from a gitignored `.env` at the repo root (see
`collectors/_env.py`). `test_config.py` and `test_vault_config.py` guard against
config drift.

---

## Testing

```bash
# from the repo root (forward slashes; a trailing backslash breaks the quote)
python -m pytest "F:/Coding/2nd Brain Brain/Things"            # hermetic, no network
python -m pytest "F:/Coding/2nd Brain Brain/Things" -m live    # real API calls
```

Hermetic tests mock all network I/O and run in seconds. Live tests (deselected by
default) hit the real APIs.

---

## Data model

```
assets:        id (PK), path, type, tags (JSON), source, rating,
               embeddings (JSON vector), metadata (JSON), created_at
usage_stats:   asset_id, system, timestamp, quality_feedback
```

Rating ladder (low -> high): `Sinnlos < Schlecht < Brauchbar < Gut`.

---

## Gotchas

- **32-bit Python 3.11** on the dev box → no `torch` / `sentence-transformers` /
  `cryptography` wheels. Embeddings fall back to a dependency-free
  `HashingEmbedder`; `embeddings.get_embedder()` auto-swaps in the real model on a
  64-bit interpreter with zero code change.
- **Windows console is cp1252** → the code never prints non-ASCII.
- **Embedder change:** vectors stored before 2026-06-15 mix poorly with new
  queries (tokenizer changed); re-ingest or `reindex_all` to refresh.
- See [`_system/STATUS.md`](../../_system/STATUS.md) for the full list and the
  external-only blockers (real embeddings model, ComfyUI smoke test, image keys).
