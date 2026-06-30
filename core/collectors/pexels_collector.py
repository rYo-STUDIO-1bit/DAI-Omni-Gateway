#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pexels Image & Video Collector
Pull free stock images and videos from Pexels
"""

import os
import json
import time
from pathlib import Path
from typing import List, Dict, Literal
from datetime import datetime

from http_util import request_with_retry, download_file
from _env import load_dotenv

load_dotenv()  # pick up PEXELS_KEY from vault-root/.env if present

# Config
PEXELS_API_KEY = os.getenv("PEXELS_KEY", "")
PEXELS_API_URL = "https://api.pexels.com/v1"
OUTPUT_DIR = Path(__file__).parent.parent / "collections"
import sys as _sys
_VA = str(Path(__file__).resolve().parent.parent)
if _VA not in _sys.path:
    _sys.path.insert(0, _VA)
from vault_config import ASSET_PATH  # noqa: E402
ASSET_DIR = ASSET_PATH

OUTPUT_DIR.mkdir(exist_ok=True, parents=True)
(ASSET_DIR / "images").mkdir(exist_ok=True, parents=True)
(ASSET_DIR / "videos").mkdir(exist_ok=True, parents=True)


def collect_from_pexels(
    query: str = "design",
    content_type: Literal["images", "videos"] = "images",
    count: int = 100,
    per_page: int = 80
) -> List[Dict]:
    """
    Collect from Pexels

    Args:
        query: Search query
        content_type: "images" or "videos"
        count: Total items to collect
        per_page: Per request (max 80)

    Returns:
        List of metadata dicts
    """

    if not PEXELS_API_KEY:
        print("ERROR: PEXELS_KEY environment variable not set")
        return []

    if per_page > 80:
        per_page = 80

    headers = {
        "Authorization": PEXELS_API_KEY
    }

    items = []
    pages_needed = (count + per_page - 1) // per_page
    endpoint = "search" if content_type == "images" else "videos"

    print(f"\n[Pexels] Collecting {count} {content_type} for '{query}'...")

    for page in range(1, pages_needed + 1):
        print(f"  Page {page}/{pages_needed}...", end=" ", flush=True)

        try:
            response = request_with_retry(
                "GET",
                f"{PEXELS_API_URL}/{endpoint}",
                params={
                    "query": query,
                    "page": page,
                    "per_page": per_page,
                },
                headers=headers,
                timeout=10
            )

            if response.status_code != 200:
                print(f"ERROR {response.status_code}")
                break

            data = response.json()
            results = data.get("media" if content_type == "videos" else "photos", [])

            if not results:
                print("No more results")
                break

            for item in results:
                if content_type == "images":
                    item_data = {
                        "id": f"pexels_img_{item['id']}",
                        "title": item.get("alt", "Untitled"),
                        "source": "pexels",
                        "url": item["src"]["original"],
                        "thumbnail_url": item["src"]["small"],
                        "width": item["width"],
                        "height": item["height"],
                        "photographer": item["photographer"],
                        "photographer_url": item["photographer_url"],
                        "tags": [query],
                    }

                else:  # videos
                    # Get video URL (prefer HD)
                    video_files = item.get("video_files", [])
                    video_url = video_files[0]["link"] if video_files else None

                    item_data = {
                        "id": f"pexels_vid_{item['id']}",
                        "title": f"Video {item['id']}",
                        "source": "pexels",
                        "url": video_url,
                        "thumbnail_url": item.get("image", ""),
                        "width": item.get("width", 0),
                        "height": item.get("height", 0),
                        "duration": item.get("duration", 0),
                        "photographer": item["photographer"],
                        "photographer_url": item["photographer_url"],
                        "tags": [query],
                        "video_files": video_files,
                    }

                items.append(item_data)

                if len(items) >= count:
                    break

            print(f"OK({len(results)} items)")

        except Exception as e:
            print(f"ERROR: {e}")
            break

        # Pexels allows 200/hour on free tier
        time.sleep(0.5)

        if len(items) >= count:
            break

    print(f"OKCollected {len(items)} {content_type} from Pexels")
    return items[:count]


def download_items(items: List[Dict], content_type: str, limit: int = None) -> List[Dict]:
    """Download files locally"""

    if limit:
        items = items[:limit]

    print(f"\n[Pexels] Downloading {len(items)} {content_type}...")
    asset_subdir = ASSET_DIR / content_type

    for i, item in enumerate(items, 1):
        try:
            print(f"  [{i}/{len(items)}] {item['id'][:30]}...", end=" ", flush=True)

            url = item.get("url")
            if not url:
                print("SKIP: No URL")
                continue

            # Determine file extension
            if content_type == "videos":
                file_ext = "mp4"  # Pexels videos are usually mp4
            else:
                file_ext = url.split("?")[0].split(".")[-1] or "jpg"

            local_path = asset_subdir / f"{item['id']}.{file_ext}"

            # Validate magic bytes for images only; videos skip image check.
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
    """Save metadata"""

    filename = f"pexels_{content_type}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)

    print(f"OKMetadata saved to {filepath}")
    return str(filepath)


def main():
    """Main workflow"""

    import argparse

    parser = argparse.ArgumentParser(description="Pexels Collector")
    parser.add_argument("--query", default="design motion", help="Search query")
    parser.add_argument("--content", choices=["images", "videos"], default="images")
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--download-limit", type=int)

    args = parser.parse_args()

    items = collect_from_pexels(
        query=args.query,
        content_type=args.content,
        count=args.count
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
