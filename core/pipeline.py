#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Vault ingest pipeline — ties the pieces into one flow:

    collect  ->  save notes  ->  add to vault  ->  embed  ->  search

Currently wires the Wikipedia collector (no API key) end to end. Other
collectors plug in the same way (collect -> add_asset -> embed).

CLI:
    python pipeline.py ingest --query "graphic design" --count 5
    python pipeline.py search --query "type and layout"
"""

import os
import sys
from pathlib import Path
from typing import Dict, List, Optional

# Make sibling modules + the collectors package importable when run directly.
_HERE = Path(__file__).parent
for _p in (_HERE, _HERE / "collectors"):
    sp = str(_p)
    if sp not in sys.path:
        sys.path.insert(0, sp)

from vault_api import VaultAPI
import embeddings as emb

# Keyless knowledge sources usable end to end. Each entry resolves the
# collector lazily so importing pipeline doesn't drag in every collector.
SOURCES = ("wikipedia", "arxiv", "hf", "hackernews", "gutenberg", "rss",
           "wikidata", "openlibrary", "stackexchange")


def _load_source(source: str):
    """Return (collect_fn, save_notes_fn, slugify_fn, notes_dir) for a source.

    `notes_dir` is the collector's default note directory so `ingest()` can
    record exactly where each note was written into the asset's DB `path`.
    """
    if source == "wikipedia":
        import wikipedia_collector as m
        return m.collect_from_wikipedia, m.save_as_notes, m._slugify, m.NOTES_DIR
    if source == "arxiv":
        import arxiv_collector as m
        return m.collect_from_arxiv, m.save_as_notes, m._slugify, m.NOTES_DIR
    if source == "hf":
        import hf_collector as m
        return m.collect_from_hf, m.save_as_notes, m._slugify, m.NOTES_DIR
    if source == "hackernews":
        import hackernews_collector as m
        return m.collect_from_hackernews, m.save_as_notes, m._slugify, m.NOTES_DIR
    if source == "gutenberg":
        import gutenberg_collector as m
        return m.collect_from_gutenberg, m.save_as_notes, m._slugify, m.NOTES_DIR
    if source == "rss":
        import rss_collector as m
        return m.collect_from_rss, m.save_as_notes, m._slugify, m.NOTES_DIR
    if source == "wikidata":
        import wikidata_collector as m
        return m.collect_from_wikidata, m.save_as_notes, m._slugify, m.NOTES_DIR
    if source == "openlibrary":
        import openlibrary_collector as m
        return m.collect_from_openlibrary, m.save_as_notes, m._slugify, m.NOTES_DIR
    if source == "stackexchange":
        import stackexchange_collector as m
        return m.collect_from_stackexchange, m.save_as_notes, m._slugify, m.NOTES_DIR
    raise ValueError(f"Unsupported source: {source}")


def _ingest_items(
    api: VaultAPI,
    items: List[Dict],
    slugify,
    embed: bool,
    notes_dir: Optional[Path],
    embedder,
) -> Dict[str, int]:
    """Add items as vault assets and (optionally) embed them."""
    embedder = embedder or emb.get_embedder()
    ingested = embedded = 0

    for item in items:
        content = (item.get("content") or "").strip()
        if not content:
            continue

        asset_id = item["id"]
        note_path = ""
        if notes_dir is not None:
            note_path = str(Path(notes_dir) / f"{slugify(item['title'])}.md")

        ok = api.add_asset(
            asset_id=asset_id,
            path=note_path,
            asset_type="knowledge",
            tags=item.get("tags", []),
            source=item.get("source", ""),
            rating="Gut",
            metadata={"url": item.get("url", ""), "title": item.get("title", "")},
        )
        if not ok:
            continue
        ingested += 1

        if embed and emb.embed_and_store(api, asset_id, content, embedder=embedder):
            embedded += 1

    return {"collected": len(items), "ingested": ingested, "embedded": embedded}


def ingest(
    api: VaultAPI,
    source: str,
    query: str,
    count: int = 5,
    lang: str = "en",
    embed: bool = True,
    notes_dir: Optional[Path] = None,
    embedder=None,
    tags: List[str] = None,
) -> Dict[str, int]:
    """Collect from `source`, store as notes + vault assets, embed them.

    Returns {"collected", "ingested", "embedded"}.
    """
    collect_fn, save_notes_fn, slugify, default_notes_dir = _load_source(source)

    # Wikipedia takes a lang arg; arXiv does not.
    items = (collect_fn(query, count=count, lang=lang)
             if source == "wikipedia"
             else collect_fn(query, count=count))
    if not items:
        return {"collected": 0, "ingested": 0, "embedded": 0}

    # Default to the collector's own note dir (the canonical wiki/concepts) so
    # REST/MCP/dashboard ingests also save a readable .md AND the asset's DB
    # `path` points at it (otherwise the note is written but never linked).
    effective_notes_dir = notes_dir if notes_dir is not None else default_notes_dir

    # Merge user tags BEFORE writing notes so the .md frontmatter and the DB
    # asset stay in sync (dict.fromkeys dedupes but preserves order).
    if tags:
        for item in items:
            item["tags"] = list(dict.fromkeys(item.get("tags", []) + tags))

    save_notes_fn(items, notes_dir=effective_notes_dir)
    return _ingest_items(api, items, slugify, embed, effective_notes_dir, embedder)


def ingest_wikipedia(
    api: VaultAPI,
    query: str,
    count: int = 5,
    lang: str = "en",
    embed: bool = True,
    notes_dir: Optional[Path] = None,
    embedder=None,
) -> Dict[str, int]:
    """Back-compat wrapper around ingest(source="wikipedia")."""
    return ingest(api, "wikipedia", query, count=count, lang=lang,
                  embed=embed, notes_dir=notes_dir, embedder=embedder)


# --- image ingest -----------------------------------------------------------

IMAGE_SOURCES = ("unsplash", "pexels", "pixabay", "flickr", "hf")


def _load_image_source(source: str):
    """Return (collect_fn(query,count)->items, download_fn(items)->items).

    Normalizes the collectors' differing signatures behind one interface.
    """
    if source == "unsplash":
        import unsplash_collector as m
        return (lambda q, c: m.collect_from_unsplash(q, count=c),
                lambda items: m.download_images(items))
    if source == "pexels":
        import pexels_collector as m
        return (lambda q, c: m.collect_from_pexels(q, content_type="images", count=c),
                lambda items: m.download_items(items, "images"))
    if source == "pixabay":
        import pixabay_collector as m
        return (lambda q, c: m.collect_from_pixabay(q, content_type="images", count=c),
                lambda items: m.download_items(items, "images"))
    if source == "flickr":
        import flickr_collector as m
        return (lambda q, c: m.collect_from_flickr(q, count=c),
                lambda items: m.download_images(items))
    if source == "hf":
        # keyless: query is an HF image-dataset id or free text
        import hf_images_collector as m
        return (lambda q, c: m.collect_from_hf_images(q, count=c),
                lambda items: m.download_items(items, "images"))
    raise ValueError(f"Unsupported image source: {source}")


# Only the stock-media sources expose video (both need an API key).
VIDEO_SOURCES = ("pixabay", "pexels")


def _load_video_source(source: str):
    """Return (collect_fn(query,count)->items, download_fn(items)->items) for
    video collection."""
    if source == "pixabay":
        import pixabay_collector as m
        return (lambda q, c: m.collect_from_pixabay(q, content_type="videos", count=c),
                lambda items: m.download_items(items, "videos"))
    if source == "pexels":
        import pexels_collector as m
        return (lambda q, c: m.collect_from_pexels(q, content_type="videos", count=c),
                lambda items: m.download_items(items, "videos"))
    raise ValueError(f"Unsupported video source: {source}")


def ingest_images(
    api: VaultAPI,
    source: str,
    query: str,
    count: int = 10,
    download: bool = True,
    embed: bool = True,
    embedder=None,
    tags: List[str] = None,
) -> Dict[str, int]:
    """Collect images, (optionally) download them, and index as vault assets.

    Images get an asset row of type "image" so the ComfyUI loader can find them
    via api.query("comfyui", tags). The embedding (when enabled) is built from
    the title + tags so the image is also reachable via semantic search.

    When download=True, only successfully downloaded images (with a local path)
    are indexed. Returns {"collected","downloaded","ingested","embedded"}.
    """
    collect_fn, download_fn = _load_image_source(source)

    items = collect_fn(query, count)
    if not items:
        return {"collected": 0, "downloaded": 0, "ingested": 0, "embedded": 0}

    downloaded = 0
    if download:
        items = download_fn(items)
        downloaded = sum(1 for it in items if it.get("path"))

    embedder = embedder or emb.get_embedder()
    # CLIP is optional: None on 32-bit / no torch. Loaded once for the batch.
    clip_embedder = emb.get_clip_embedder() if embed else None
    ingested = embedded = clip_embedded = 0

    for item in items:
        path = item.get("path") or ""
        if download and not path:
            continue  # download failed -> don't index a missing file

        # Keep the photo's own tags AND the collection query, so the image is
        # retrievable both by its real tags and by the term it was fetched with.
        item_tags = list(item.get("tags", []))
        if query not in item_tags:
            item_tags.append(query)
        if tags:
            item_tags.extend(tags)
        item_tags = list(set(item_tags))

        ok = api.add_asset(
            asset_id=item["id"],
            path=path,
            asset_type="image",
            tags=item_tags,
            source=item.get("source", source),
            rating="Brauchbar",
            metadata={
                "url": item.get("url", ""),
                "title": item.get("title", ""),
                "width": item.get("width", 0),
                "height": item.get("height", 0),
                "author": item.get("author", ""),
            },
        )
        if not ok:
            continue
        ingested += 1

        if embed:
            text = f"{item.get('title', '')} {' '.join(item_tags)}".strip()
            if text and emb.embed_and_store(api, item["id"], text, embedder=embedder):
                embedded += 1
            # CLIP visual vector from the actual pixels (needs a local file).
            if clip_embedder is not None and path:
                if emb.clip_embed_and_store(api, item["id"], path, embedder=clip_embedder):
                    clip_embedded += 1

    return {"collected": len(items), "downloaded": downloaded,
            "ingested": ingested, "embedded": embedded,
            "clip_embedded": clip_embedded}


def ingest_videos(
    api: VaultAPI,
    source: str,
    query: str,
    count: int = 10,
    download: bool = True,
    embed: bool = True,
    embedder=None,
    tags: List[str] = None,
) -> Dict[str, int]:
    """Collect videos, (optionally) download them, index as type='video' assets.

    Videos are reachable by text semantic search on title+tags (no CLIP — that
    is a still-image model). Returns {collected, downloaded, ingested, embedded}.
    """
    collect_fn, download_fn = _load_video_source(source)

    items = collect_fn(query, count)
    if not items:
        return {"collected": 0, "downloaded": 0, "ingested": 0, "embedded": 0}

    downloaded = 0
    if download:
        items = download_fn(items)
        downloaded = sum(1 for it in items if it.get("path"))

    embedder = embedder or emb.get_embedder()
    ingested = embedded = 0

    for item in items:
        path = item.get("path") or ""
        if download and not path:
            continue

        item_tags = list(item.get("tags", []))
        if query not in item_tags:
            item_tags.append(query)
        if tags:
            item_tags.extend(tags)
        item_tags = list(set(item_tags))

        ok = api.add_asset(
            asset_id=item["id"],
            path=path,
            asset_type="video",
            tags=item_tags,
            source=item.get("source", source),
            rating="Brauchbar",
            metadata={
                "url": item.get("url", ""),
                "title": item.get("title", ""),
                "width": item.get("width", 0),
                "height": item.get("height", 0),
                "duration": item.get("duration", 0),
                "author": item.get("author", ""),
            },
        )
        if not ok:
            continue
        ingested += 1

        if embed:
            text = f"{item.get('title', '')} {' '.join(item_tags)}".strip()
            if text and emb.embed_and_store(api, item["id"], text, embedder=embedder):
                embedded += 1

    return {"collected": len(items), "downloaded": downloaded,
            "ingested": ingested, "embedded": embedded}


def search(
    api: VaultAPI,
    query: str,
    top_k: int = 5,
    embedder=None,
) -> List[Dict]:
    """Semantic search over embedded vault assets."""
    return emb.semantic_search(api, query, top_k=top_k, embedder=embedder)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Vault ingest pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)

    ing = sub.add_parser("ingest", help="Collect + ingest + embed")
    ing.add_argument("--source", default="wikipedia", choices=list(SOURCES))
    ing.add_argument("--query", required=True)
    ing.add_argument("--count", type=int, default=5)
    ing.add_argument("--lang", default="en")

    img = sub.add_parser("images", help="Collect + download + index images")
    img.add_argument("--source", default="pixabay", choices=list(IMAGE_SOURCES))
    img.add_argument("--query", required=True)
    img.add_argument("--count", type=int, default=10)
    img.add_argument("--no-download", action="store_true",
                     help="Index metadata only, don't download files")

    vid = sub.add_parser("videos", help="Collect + download + index videos")
    vid.add_argument("--source", default="pixabay", choices=list(VIDEO_SOURCES))
    vid.add_argument("--query", required=True)
    vid.add_argument("--count", type=int, default=10)
    vid.add_argument("--no-download", action="store_true",
                     help="Index metadata only, don't download files")

    srch = sub.add_parser("search", help="Semantic search the vault")
    srch.add_argument("--query", required=True)
    srch.add_argument("--top-k", type=int, default=5)

    args = parser.parse_args()
    api = VaultAPI()

    if args.cmd == "ingest":
        stats = ingest(api, args.source, args.query, count=args.count, lang=args.lang)
        print(f"\nIngest: collected={stats['collected']} "
              f"ingested={stats['ingested']} embedded={stats['embedded']}")
    elif args.cmd == "images":
        stats = ingest_images(api, args.source, args.query, count=args.count,
                              download=not args.no_download)
        print(f"\nImages: collected={stats['collected']} "
              f"downloaded={stats['downloaded']} ingested={stats['ingested']} "
              f"embedded={stats['embedded']}")
    elif args.cmd == "videos":
        stats = ingest_videos(api, args.source, args.query, count=args.count,
                              download=not args.no_download)
        print(f"\nVideos: collected={stats['collected']} "
              f"downloaded={stats['downloaded']} ingested={stats['ingested']} "
              f"embedded={stats['embedded']}")
    elif args.cmd == "search":
        hits = search(api, args.query, top_k=args.top_k)
        print(f"\n{len(hits)} hits for '{args.query}':")
        for h in hits:
            print(f"  {h['score']:.3f}  {h['id']}  {h['tags']}")


if __name__ == "__main__":
    main()
