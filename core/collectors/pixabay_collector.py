#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pixabay Image & Video Collector
Pull free stock images and videos from Pixabay.

Auth: set PIXABAY_KEY in the environment (never hardcode the key).
API docs: https://pixabay.com/api/docs/
"""

import os
import re
import json
import time
from pathlib import Path
from typing import List, Dict, Literal
from datetime import datetime

from http_util import request_with_retry, download_file
from _env import load_dotenv

load_dotenv()  # pick up PIXABAY_KEY from vault-root/.env if present

# Config
PIXABAY_API_KEY = os.getenv("PIXABAY_KEY", "")
PIXABAY_IMG_URL = "https://pixabay.com/api/"
PIXABAY_VID_URL = "https://pixabay.com/api/videos/"
OUTPUT_DIR = Path(__file__).parent.parent / "collections"
# Single source of truth for the assets dir (collectors/ is one level below
# vault-api/, so add the parent to sys.path for standalone runs).
import sys as _sys
_VA = str(Path(__file__).resolve().parent.parent)
if _VA not in _sys.path:
    _sys.path.insert(0, _VA)
from vault_config import ASSET_PATH  # noqa: E402
ASSET_DIR = ASSET_PATH

OUTPUT_DIR.mkdir(exist_ok=True, parents=True)
(ASSET_DIR / "images").mkdir(exist_ok=True, parents=True)
(ASSET_DIR / "videos").mkdir(exist_ok=True, parents=True)

# Pixabay caps per_page at 200 (min 3).
MAX_PER_PAGE = 200


def _smart_title(s: str) -> str:
    """str.title() but it won't capitalize the letter after an apostrophe, so
    "women's" stays "Women's" (not "Women'S") while "4k" still becomes "4K"."""
    return re.sub(r"(?<=\w)'(\w)", lambda m: "'" + m.group(1).lower(), s.title())


def _title_from_tags(tags_str: str, fallback: str) -> str:
    """Pixabay has no title field — build a readable one from the first three
    tags instead of dumping the raw comma blob."""
    parts = [t.strip() for t in tags_str.split(",") if t.strip()]
    if not parts:
        return fallback
    return ", ".join(_smart_title(p) for p in parts[:3])


def _map_image(item: Dict) -> Dict:
    return {
        "id": f"pixabay_img_{item['id']}",
        "title": _title_from_tags(item.get("tags", ""), "Untitled"),
        "source": "pixabay",
        "url": item.get("largeImageURL") or item.get("webformatURL"),
        "thumbnail_url": item.get("previewURL", ""),
        "width": item.get("imageWidth", 0),
        "height": item.get("imageHeight", 0),
        "author": item.get("user", ""),
        "author_url": f"https://pixabay.com/users/{item.get('user', '')}-{item.get('user_id', '')}/",
        "tags": [t.strip() for t in item.get("tags", "").split(",") if t.strip()],
        "page_url": item.get("pageURL", ""),
        "likes": item.get("likes", 0),
    }


def _map_video(item: Dict) -> Dict:
    streams = item.get("videos", {})
    best = streams.get("large") or streams.get("medium") or streams.get("small") or {}
    return {
        "id": f"pixabay_vid_{item['id']}",
        "title": _title_from_tags(item.get("tags", ""), f"Video {item['id']}"),
        "source": "pixabay",
        "url": best.get("url"),
        "thumbnail_url": (streams.get("tiny") or {}).get("url", ""),
        "width": best.get("width", 0),
        "height": best.get("height", 0),
        "duration": item.get("duration", 0),
        "author": item.get("user", ""),
        "tags": [t.strip() for t in item.get("tags", "").split(",") if t.strip()],
        "page_url": item.get("pageURL", ""),
        "video_files": streams,
    }


def collect_from_pixabay(
    query: str = "design",
    content_type: Literal["images", "videos"] = "images",
    count: int = 100,
    per_page: int = MAX_PER_PAGE,
) -> List[Dict]:
    """Collect image/video metadata from Pixabay."""
    if not PIXABAY_API_KEY:
        print("ERROR: PIXABAY_KEY environment variable not set")
        return []

    per_page = max(3, min(per_page, MAX_PER_PAGE))
    base_url = PIXABAY_IMG_URL if content_type == "images" else PIXABAY_VID_URL
    mapper = _map_image if content_type == "images" else _map_video

    items: List[Dict] = []
    pages_needed = (count + per_page - 1) // per_page

    print(f"\n[Pixabay] Collecting {count} {content_type} for '{query}'...")

    for page in range(1, pages_needed + 1):
        print(f"  Page {page}/{pages_needed}...", end=" ", flush=True)

        params = {
            "key": PIXABAY_API_KEY,
            "q": query,
            "page": page,
            "per_page": per_page,
            "safesearch": "true",
        }
        if content_type == "images":
            params["image_type"] = "photo"

        try:
            response = request_with_retry("GET", base_url, params=params, timeout=10)

            if response.status_code != 200:
                print(f"ERROR {response.status_code}")
                break

            results = response.json().get("hits", [])
            if not results:
                print("No more results")
                break

            for item in results:
                items.append(mapper(item))
                if len(items) >= count:
                    break

            print(f"OK({len(results)} items)")

        except Exception as e:
            print(f"ERROR: {e}")
            break

        # Pixabay free tier: 100 requests/minute.
        time.sleep(0.6)

        if len(items) >= count:
            break

    print(f"OKCollected {len(items)} {content_type} from Pixabay")
    return items[:count]


def download_items(items: List[Dict], content_type: str, limit: int = None) -> List[Dict]:
    """Download files locally (retry + image validation via http_util)."""
    if limit:
        items = items[:limit]

    print(f"\n[Pixabay] Downloading {len(items)} {content_type}...")
    asset_subdir = ASSET_DIR / content_type

    for i, item in enumerate(items, 1):
        try:
            print(f"  [{i}/{len(items)}] {item['id'][:30]}...", end=" ", flush=True)

            url = item.get("url")
            if not url:
                print("SKIP: No URL")
                item["path"] = None
                continue

            if content_type == "videos":
                file_ext = "mp4"
            else:
                file_ext = url.split("?")[0].split(".")[-1] or "jpg"

            local_path = asset_subdir / f"{item['id']}.{file_ext}"

            ok = download_file(
                url, local_path,
                validate_image=(content_type == "images"),
                timeout=30,
            )
            if not ok:
                print("ERROR (download failed/invalid)")
                item["path"] = None
                continue

            item["path"] = str(local_path)
            size_mb = local_path.stat().st_size / 1024 / 1024
            print(f"OK({size_mb:.1f} MB)")

            time.sleep(0.3)

        except Exception as e:
            print(f"SKIP: {e}")
            item["path"] = None

    downloaded = [item for item in items if item.get("path")]
    print(f"OKDownloaded {len(downloaded)} {content_type}")
    return downloaded


def save_metadata(items: List[Dict], content_type: str) -> str:
    """Save metadata to JSON."""
    filename = f"pixabay_{content_type}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"OKMetadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Pixabay Collector")
    parser.add_argument("--query", default="design minimal", help="Search query")
    parser.add_argument("--content", choices=["images", "videos"], default="images")
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--download-limit", type=int)

    args = parser.parse_args()

    items = collect_from_pixabay(
        query=args.query, content_type=args.content, count=args.count
    )
    if not items:
        print("No items collected")
        return

    if args.download:
        items = download_items(items, args.content, limit=args.download_limit)

    save_metadata(items, args.content)
    print(f"\nOKDone! {len(items)} {args.content} ready")


if __name__ == "__main__":
    main()
