#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
REST wrapper around VaultAPI (FastAPI).

Run:
    uvicorn rest_api:app --host 127.0.0.1 --port 8077
    # or: python rest_api.py

Endpoints (prefix /api/v1):
    GET  /                       health check
    GET  /api/trends             tag-frequency design trends (agent-facing, no /v1)
    GET  /api/v1/stats           vault statistics
    GET  /api/v1/{system}        query (q= text OR tags= comma list)
    POST /api/v1/assets          add asset
    POST /api/v1/assets/{id}/rate  record quality feedback

Tests override get_api() to inject a temp-DB VaultAPI, so no live server
or real vault is touched.
"""

from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Any

from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from vault_api import VaultAPI, SYSTEM_MAPPINGS, RATING_RANK
from vault_config import REST_HOST, REST_PORT, VAULT_ROOT

app = FastAPI(title="Data Asset Index", version="1.0.0", description="Local semantic index for vault assets.")

# Local-only tool: allow the dashboard to call the API from any local origin
# (the preview panel, file://, a different port). Without this, cross-origin
# fetches from the dashboard fail.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_DASHBOARD = Path(__file__).parent / "dashboard.html"
_LIBRARY = Path(__file__).parent / "library.html"
_AETHER = Path(__file__).parent / "aether-bg.js"
_VAULT_ROOT_RESOLVED = VAULT_ROOT.resolve()

# Single shared instance for the running server. Tests override get_api.
_default_api: Optional[VaultAPI] = None


def get_api() -> VaultAPI:
    """Dependency: return the process-wide VaultAPI (lazy)."""
    global _default_api
    if _default_api is None:
        _default_api = VaultAPI()
    return _default_api


# --- request models ---------------------------------------------------------

class AssetIn(BaseModel):
    asset_id: str = Field(..., min_length=1)
    path: str
    asset_type: str = "image"
    tags: List[str] = []
    source: str = "unknown"
    rating: str = "Brauchbar"
    embeddings: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class RatingIn(BaseModel):
    system: str
    quality_feedback: str


class QualityIn(BaseModel):
    rating: str = Field(..., description="Gut | Brauchbar | Schlecht | Sinnlos")


class CleanupIn(BaseModel):
    dry_run: bool = True
    schedule: str = "standard"


class IngestIn(BaseModel):
    source: str = "wikipedia"
    query: str = Field(..., min_length=1)
    count: int = Field(5, ge=1, le=50)
    lang: str = "en"
    embed: bool = True
    tags: List[str] = []


class ImageIngestIn(BaseModel):
    source: str = "pixabay"
    query: str = Field(..., min_length=1)
    count: int = Field(10, ge=1, le=100)
    download: bool = True
    embed: bool = True
    tags: List[str] = []


class VideoIngestIn(BaseModel):
    source: str = "pixabay"
    query: str = Field(..., min_length=1)
    count: int = Field(10, ge=1, le=50)
    download: bool = True
    embed: bool = True
    tags: List[str] = []


# --- routes -----------------------------------------------------------------

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard() -> str:
    """Single-page vault UI (stats + ingest + semantic search)."""
    if not _DASHBOARD.is_file():
        raise HTTPException(status_code=404, detail="dashboard.html not found")
    return _DASHBOARD.read_text(encoding="utf-8")


@app.get("/library", response_class=HTMLResponse)
def library() -> str:
    """Visual asset browser: gallery, tag filters, semantic search."""
    if not _LIBRARY.is_file():
        raise HTTPException(status_code=404, detail="library.html not found")
    return _LIBRARY.read_text(encoding="utf-8")


@app.get("/aether-bg.js")
def aether_bg() -> FileResponse:
    """Shared WebGL background shader for the dashboard + library pages."""
    if not _AETHER.is_file():
        raise HTTPException(status_code=404, detail="aether-bg.js not found")
    return FileResponse(_AETHER, media_type="text/javascript")


@app.get("/")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "data-asset-index",
        "systems": list(SYSTEM_MAPPINGS.keys()),
        "ratings": sorted(RATING_RANK, key=RATING_RANK.get),
    }


# Fallback when the vault has no tagged assets yet — same shape the
# hermes-langgraph ingest_node uses as its own offline fallback.
_SEED_TRENDS = [
    {"trend": "glassmorphism", "color": "lapis", "micro_motion": "spring_bounce"},
    {"trend": "brutalist_type", "color": "ember", "micro_motion": "hard_cut"},
    {"trend": "aether_gradients", "color": "gold", "micro_motion": "slow_drift"},
]


@app.get("/api/trends")
def trends_route(
    top_k: int = Query(8, ge=1, le=25),
    sample: int = Query(200, ge=10, le=500),
    api: VaultAPI = Depends(get_api),
) -> List[Dict[str, Any]]:
    """Design-trend signals for generative agents (hermes-langgraph ingest_node).

    Tag frequencies over the newest `sample` vault assets, returned as a plain
    list so consumers can prompt-inject it verbatim. Seed trends when the
    vault is too thin to say anything.
    """
    counts = Counter(
        tag.strip().lower()
        for asset in api.list_assets(limit=sample)
        for tag in (asset.get("tags") or [])
        if isinstance(tag, str) and tag.strip()
    )
    data = [
        {"trend": tag, "count": n, "source": "vault"}
        for tag, n in counts.most_common(top_k)
    ]
    return data or _SEED_TRENDS


@app.get("/api/v1/stats")
def stats(api: VaultAPI = Depends(get_api)) -> Dict[str, Any]:
    result = api.get_stats()
    if "error" in result:
        raise HTTPException(status_code=500, detail=result["error"])
    return result


@app.get("/api/v1/search")
def semantic_search_route(
    q: str = Query(..., min_length=1, description="Free-text semantic query"),
    top_k: int = Query(5, ge=1, le=100),
    min_score: float = Query(0.0, ge=-1.0, le=1.0),
    api: VaultAPI = Depends(get_api),
) -> Dict[str, Any]:
    # Imported lazily so the core REST app has no hard embeddings dependency.
    from embeddings import semantic_search

    hits = semantic_search(api, q, top_k=top_k, min_score=min_score)
    return {"query": q, "count": len(hits), "data": hits}


@app.get("/api/v1/visual")
def visual_search_route(
    q: str = Query(..., min_length=1, description="Text query, matched against image pixels (CLIP)"),
    top_k: int = Query(24, ge=1, le=100),
    min_score: float = Query(0.0, ge=-1.0, le=1.0),
    api: VaultAPI = Depends(get_api),
) -> Dict[str, Any]:
    """Text -> image visual search via CLIP. Empty data if CLIP is unavailable."""
    from embeddings import visual_search, get_clip_embedder

    if get_clip_embedder() is None:
        return {"query": q, "count": 0, "data": [], "clip": False}
    hits = visual_search(api, q, top_k=top_k, min_score=min_score)
    return {"query": q, "count": len(hits), "data": hits, "clip": True}


@app.get("/api/v1/visual/similar/{asset_id}")
def visual_similar_route(
    asset_id: str,
    top_k: int = Query(12, ge=1, le=100),
    api: VaultAPI = Depends(get_api),
) -> Dict[str, Any]:
    """Image -> image: find assets visually similar to an existing image."""
    from embeddings import find_similar_images

    if api.get_asset(asset_id) is None:
        raise HTTPException(status_code=404, detail=f"No such asset: {asset_id}")
    hits = find_similar_images(api, asset_id, top_k=top_k)
    return {"asset_id": asset_id, "count": len(hits), "data": hits}


@app.get("/api/v1/retention")
def retention_route(
    schedule: str = Query("standard"),
    api: VaultAPI = Depends(get_api),
) -> Dict[str, Any]:
    """Preview which assets the retention policy would downgrade/delete."""
    from retention import due

    plan = due(api, schedule=schedule)
    return {
        "schedule": schedule,
        "downgrade_count": len(plan["downgrade"]),
        "delete_count": len(plan["delete"]),
        **plan,
    }


@app.post("/api/v1/cleanup")
def cleanup_route(body: CleanupIn, api: VaultAPI = Depends(get_api)) -> Dict[str, Any]:
    """Run (or dry-run) the retention policy: downgrade stale Schlecht, purge
    stale Sinnlos (+ remove their files)."""
    from retention import run_cleanup

    return run_cleanup(api, dry_run=body.dry_run, schedule=body.schedule)


@app.get("/api/v1/assets")
def list_assets_route(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    asset_type: Optional[str] = Query(None, alias="type"),
    api: VaultAPI = Depends(get_api),
) -> Dict[str, Any]:
    items = api.list_assets(limit=limit, offset=offset, asset_type=asset_type)
    return {"count": len(items), "limit": limit, "offset": offset, "data": items}


@app.get("/api/v1/assets/{asset_id}")
def get_asset_route(asset_id: str, api: VaultAPI = Depends(get_api)) -> Dict[str, Any]:
    asset = api.get_asset(asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail=f"No such asset: {asset_id}")
    return asset


@app.delete("/api/v1/assets/{asset_id}")
def delete_asset_route(asset_id: str, api: VaultAPI = Depends(get_api)) -> Dict[str, Any]:
    if not api.delete_asset(asset_id):
        raise HTTPException(status_code=404, detail=f"No such asset: {asset_id}")
    return {"status": "deleted", "asset_id": asset_id}


@app.get("/api/v1/file/{asset_id}")
def serve_file(asset_id: str, api: VaultAPI = Depends(get_api)) -> FileResponse:
    """Serve an image/video asset's bytes for the library gallery.

    Path-safety: only `image`/`video` assets, only files that resolve inside
    VAULT_ROOT (blocks `..` traversal and absolute paths elsewhere).
    """
    asset = api.get_asset(asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail=f"No such asset: {asset_id}")
    if asset.get("type") not in ("image", "video") or not asset.get("path"):
        raise HTTPException(status_code=404, detail="Asset has no servable file")

    target = Path(asset["path"]).resolve()
    if _VAULT_ROOT_RESOLVED not in target.parents:
        raise HTTPException(status_code=403, detail="File outside vault root")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File missing on disk")
    return FileResponse(target)


@app.get("/api/v1/{system}")
def query(
    system: str,
    q: Optional[str] = Query(None, description="Free-text query (path or tags)"),
    tags: Optional[str] = Query(None, description="Comma-separated tags (all must match)"),
    limit: int = Query(100, ge=1, le=1000),
    min_quality: str = Query("Brauchbar"),
    include_embeddings: bool = False,
    api: VaultAPI = Depends(get_api),
) -> Dict[str, Any]:
    if system not in SYSTEM_MAPPINGS:
        raise HTTPException(status_code=404, detail=f"Unknown system: {system}")
    if not q and not tags:
        raise HTTPException(status_code=400, detail="Provide 'q' or 'tags'")

    query_arg = [t.strip() for t in tags.split(",") if t.strip()] if tags else q

    result = api.query(
        system=system,
        query=query_arg,
        limit=limit,
        min_quality=min_quality,
        include_embeddings=include_embeddings,
    )
    if "error" in result:
        raise HTTPException(status_code=500, detail=result["error"])
    return result


@app.post("/api/v1/assets", status_code=201)
def add_asset(asset: AssetIn, api: VaultAPI = Depends(get_api)) -> Dict[str, Any]:
    ok = api.add_asset(
        asset_id=asset.asset_id,
        path=asset.path,
        asset_type=asset.asset_type,
        tags=asset.tags,
        source=asset.source,
        rating=asset.rating,
        embeddings=asset.embeddings,
        metadata=asset.metadata,
    )
    if not ok:
        raise HTTPException(status_code=500, detail="Failed to add asset")
    return {"status": "created", "asset_id": asset.asset_id}


@app.post("/api/v1/ingest")
def ingest(body: IngestIn, api: VaultAPI = Depends(get_api)) -> Dict[str, Any]:
    """Run the collect -> notes -> vault -> embed pipeline for a source."""
    # Lazy import keeps the core REST app free of the pipeline/collector deps.
    from pipeline import ingest as run_ingest, SOURCES

    if body.source not in SOURCES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported source: {body.source}. Use one of {list(SOURCES)}.",
        )

    stats = run_ingest(
        api, body.source, body.query,
        count=body.count, lang=body.lang, embed=body.embed, tags=body.tags
    )
    return {"source": body.source, **stats}


@app.post("/api/v1/ingest/images")
def ingest_images_route(body: ImageIngestIn, api: VaultAPI = Depends(get_api)) -> Dict[str, Any]:
    """Collect images from a source, download, and index them as vault assets."""
    from pipeline import ingest_images, IMAGE_SOURCES

    if body.source not in IMAGE_SOURCES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported image source: {body.source}. Use one of {list(IMAGE_SOURCES)}.",
        )

    stats = ingest_images(
        api, body.source, body.query,
        count=body.count, download=body.download, embed=body.embed, tags=body.tags
    )
    return {"source": body.source, **stats}


@app.post("/api/v1/ingest/videos")
def ingest_videos_route(body: VideoIngestIn, api: VaultAPI = Depends(get_api)) -> Dict[str, Any]:
    """Collect videos from a source, download, and index them as vault assets."""
    from pipeline import ingest_videos, VIDEO_SOURCES

    if body.source not in VIDEO_SOURCES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported video source: {body.source}. Use one of {list(VIDEO_SOURCES)}.",
        )

    stats = ingest_videos(
        api, body.source, body.query,
        count=body.count, download=body.download, embed=body.embed, tags=body.tags
    )
    return {"source": body.source, **stats}


@app.post("/api/v1/assets/{asset_id}/rate")
def rate_asset(asset_id: str, body: RatingIn, api: VaultAPI = Depends(get_api)) -> Dict[str, Any]:
    ok = api.rate_asset(asset_id, body.system, body.quality_feedback)
    if not ok:
        raise HTTPException(status_code=500, detail="Failed to record rating")
    return {"status": "rated", "asset_id": asset_id}


@app.put("/api/v1/assets/{asset_id}/quality")
def set_quality(asset_id: str, body: QualityIn, api: VaultAPI = Depends(get_api)) -> Dict[str, Any]:
    """Set an asset's quality rating (drives retention). 404 unknown asset,
    400 invalid rating."""
    if body.rating not in RATING_RANK:
        raise HTTPException(status_code=400,
                            detail=f"Invalid rating. Use one of {sorted(RATING_RANK, key=RATING_RANK.get)}")
    if api.get_asset(asset_id) is None:
        raise HTTPException(status_code=404, detail=f"No such asset: {asset_id}")
    if not api.set_rating(asset_id, body.rating):
        raise HTTPException(status_code=500, detail="Failed to set rating")
    return {"status": "rated", "asset_id": asset_id, "rating": body.rating}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=REST_HOST, port=REST_PORT)
