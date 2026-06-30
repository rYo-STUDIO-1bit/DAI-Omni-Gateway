#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unsplash Image Collector
Pull design reference images from Unsplash
"""

import os
import json
import time
from pathlib import Path
from typing import List, Dict
from datetime import datetime

from http_util import request_with_retry, download_file
from _env import load_dotenv

load_dotenv()  # pick up UNSPLASH_KEY from vault-root/.env if present

# Config
UNSPLASH_API_KEY = os.getenv("UNSPLASH_KEY", "")
UNSPLASH_API_URL = "https://api.unsplash.com"
OUTPUT_DIR = Path(__file__).parent.parent / "collections"
import sys as _sys
_VA = str(Path(__file__).resolve().parent.parent)
if _VA not in _sys.path:
    _sys.path.insert(0, _VA)
from vault_config import ASSET_PATH  # noqa: E402
ASSET_DIR = ASSET_PATH / "images"

OUTPUT_DIR.mkdir(exist_ok=True, parents=True)
ASSET_DIR.mkdir(exist_ok=True, parents=True)


def collect_from_unsplash(
    query: str = "design",
    count: int = 100,
    per_page: int = 30
) -> List[Dict]:
    """
    Collect images from Unsplash

    Args:
        query: Search query (e.g., "minimal design", "typography")
        count: Total images to collect
        per_page: Images per request (max 30)

    Returns:
        List of image metadata dicts
    """

    if not UNSPLASH_API_KEY:
        print("ERROR: UNSPLASH_KEY environment variable not set")
        return []

    if per_page > 30:
        per_page = 30

    headers = {
        "Authorization": f"Client-ID {UNSPLASH_API_KEY}"
    }

    images = []
    pages_needed = (count + per_page - 1) // per_page

    print(f"\n[Unsplash] Collecting {count} images for '{query}'...")

    for page in range(1, pages_needed + 1):
        print(f"  Page {page}/{pages_needed}...", end=" ", flush=True)

        try:
            response = request_with_retry(
                "GET",
                f"{UNSPLASH_API_URL}/search/photos",
                params={
                    "query": query,
                    "page": page,
                    "per_page": per_page,
                    "order_by": "relevant"
                },
                headers=headers,
                timeout=10
            )

            if response.status_code != 200:
                print(f"ERROR {response.status_code}")
                break

            data = response.json()
            results = data.get("results", [])

            if not results:
                print("No more results")
                break

            for img in results:
                image_data = {
                    "id": f"unsplash_{img['id']}",
                    "title": img.get("description", img.get("alt_description", "Untitled")),
                    "source": "unsplash",
                    "url": img["urls"]["regular"],
                    "thumbnail_url": img["urls"]["thumb"],
                    "width": img["width"],
                    "height": img["height"],
                    "author": img["user"]["name"],
                    "author_url": img["user"]["portfolio_url"],
                    "tags": [query],  # Will be auto-tagged later
                    "color": img.get("color", "#CCCCCC"),
                    "collections": [c["title"] for c in img.get("collections", [])],
                    "likes": img.get("likes", 0),
                }

                images.append(image_data)

                if len(images) >= count:
                    break

            print(f"OK({len(results)} images)")

        except Exception as e:
            print(f"ERROR: {e}")
            break

        # Rate limiting: Unsplash allows 50/hour on free tier
        time.sleep(1.2)

        if len(images) >= count:
            break

    print(f"\nOKCollected {len(images)} images from Unsplash")
    return images[:count]


def download_images(images: List[Dict], limit: int = None) -> List[Dict]:
    """
    Download image files locally

    Args:
        images: List of image metadata
        limit: Max to download

    Returns:
        Updated list with local paths
    """

    if limit:
        images = images[:limit]

    print(f"\n[Unsplash] Downloading {len(images)} images...")

    for i, img in enumerate(images, 1):
        try:
            print(f"  [{i}/{len(images)}] {img['id'][:20]}...", end=" ", flush=True)

            file_ext = img["url"].split("?")[0].split(".")[-1] or "jpg"
            local_path = ASSET_DIR / f"{img['id']}.{file_ext}"

            ok = download_file(img["url"], local_path, validate_image=True, timeout=10)
            if not ok:
                print("ERROR (download failed/invalid)")
                img["path"] = None
                continue

            img["path"] = str(local_path)
            print(f"OK({local_path.stat().st_size} bytes)")

            # Rate limiting
            time.sleep(0.5)

        except Exception as e:
            print(f"SKIP: {e}")
            img["path"] = None

    downloaded = [img for img in images if img.get("path")]
    print(f"OKDownloaded {len(downloaded)} images")
    return downloaded


def save_metadata(images: List[Dict], filename: str = None) -> str:
    """Save metadata to JSON"""

    if filename is None:
        filename = f"unsplash_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"

    filepath = OUTPUT_DIR / filename

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(images, f, indent=2, ensure_ascii=False)

    print(f"OKMetadata saved to {filepath}")
    return str(filepath)


def main():
    """Main collection workflow"""

    import argparse

    parser = argparse.ArgumentParser(description="Unsplash Image Collector")
    parser.add_argument("--query", default="design minimal", help="Search query")
    parser.add_argument("--count", type=int, default=50, help="Images to collect")
    parser.add_argument("--download", action="store_true", help="Download images")
    parser.add_argument("--download-limit", type=int, help="Download only first N")

    args = parser.parse_args()

    # Collect metadata
    images = collect_from_unsplash(
        query=args.query,
        count=args.count
    )

    if not images:
        print("No images collected")
        return

    # Download if requested
    if args.download:
        images = download_images(images, limit=args.download_limit)

    # Save metadata
    save_metadata(images)

    print(f"\nOKDone! {len(images)} images ready")


if __name__ == "__main__":
    main()
