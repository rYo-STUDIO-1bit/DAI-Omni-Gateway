#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Flickr Image Collector

Pull Creative-Commons / public images from Flickr search.
Auth: set FLICKR_KEY in the environment or vault-root/.env.
API: https://www.flickr.com/services/api/flickr.photos.search.html
"""

import os
import json
import time
from pathlib import Path
from typing import List, Dict
from datetime import datetime

from http_util import request_with_retry, download_file
from _env import load_dotenv

load_dotenv()

FLICKR_API_KEY = os.getenv("FLICKR_KEY", "")
FLICKR_API_URL = "https://api.flickr.com/services/rest/"
OUTPUT_DIR = Path(__file__).parent.parent / "collections"
import sys as _sys
_VA = str(Path(__file__).resolve().parent.parent)
if _VA not in _sys.path:
    _sys.path.insert(0, _VA)
from vault_config import ASSET_PATH  # noqa: E402
ASSET_DIR = ASSET_PATH / "images"

OUTPUT_DIR.mkdir(exist_ok=True, parents=True)
ASSET_DIR.mkdir(exist_ok=True, parents=True)

MAX_PER_PAGE = 500  # Flickr allows up to 500


def _map_photo(p: Dict) -> Dict:
    # Prefer largest available size url that the extras returned.
    url = p.get("url_o") or p.get("url_l") or p.get("url_c") or p.get("url_m")
    width = p.get("width_o") or p.get("width_l") or p.get("width_c") or p.get("width_m") or 0
    height = p.get("height_o") or p.get("height_l") or p.get("height_c") or p.get("height_m") or 0
    return {
        "id": f"flickr_{p['id']}",
        "title": p.get("title", "Untitled"),
        "source": "flickr",
        "url": url,
        "thumbnail_url": p.get("url_m", ""),
        "width": int(width) if width else 0,
        "height": int(height) if height else 0,
        "author": p.get("ownername", ""),
        "owner": p.get("owner", ""),
        "tags": [t for t in p.get("tags", "").split() if t] or [],
        "page_url": f"https://www.flickr.com/photos/{p.get('owner','')}/{p['id']}",
    }


def collect_from_flickr(
    query: str = "design",
    count: int = 100,
    per_page: int = 100,
    license_filter: str = "1,2,3,4,5,6,9,10",  # Creative Commons licenses
) -> List[Dict]:
    """Search Flickr and return photo metadata."""
    if not FLICKR_API_KEY:
        print("ERROR: FLICKR_KEY environment variable not set")
        return []

    per_page = max(1, min(per_page, MAX_PER_PAGE))
    items: List[Dict] = []
    pages_needed = (count + per_page - 1) // per_page

    print(f"\n[Flickr] Collecting {count} images for '{query}'...")

    for page in range(1, pages_needed + 1):
        print(f"  Page {page}/{pages_needed}...", end=" ", flush=True)

        params = {
            "method": "flickr.photos.search",
            "api_key": FLICKR_API_KEY,
            "text": query,
            "per_page": per_page,
            "page": page,
            "license": license_filter,
            "sort": "relevance",
            "content_type": 1,
            "media": "photos",
            "extras": "url_l,url_o,url_c,url_m,owner_name,tags",
            "format": "json",
            "nojsoncallback": 1,
        }

        try:
            response = request_with_retry("GET", FLICKR_API_URL, params=params, timeout=10)
            if response.status_code != 200:
                print(f"ERROR {response.status_code}")
                break

            data = response.json()
            if data.get("stat") != "ok":
                print(f"API ERROR: {data.get('message', 'unknown')}")
                break

            results = data.get("photos", {}).get("photo", [])
            if not results:
                print("No more results")
                break

            for p in results:
                items.append(_map_photo(p))
                if len(items) >= count:
                    break

            print(f"OK ({len(results)} photos)")

        except Exception as e:
            print(f"ERROR: {e}")
            break

        time.sleep(0.5)
        if len(items) >= count:
            break

    print(f"OK Collected {len(items)} images from Flickr")
    return items[:count]


def download_images(images: List[Dict], limit: int = None) -> List[Dict]:
    """Download photo files locally (retry + image validation)."""
    if limit:
        images = images[:limit]

    print(f"\n[Flickr] Downloading {len(images)} images...")

    for i, img in enumerate(images, 1):
        try:
            print(f"  [{i}/{len(images)}] {img['id'][:24]}...", end=" ", flush=True)

            url = img.get("url")
            if not url:
                print("SKIP: No URL")
                img["path"] = None
                continue

            file_ext = url.split("?")[0].split(".")[-1] or "jpg"
            local_path = ASSET_DIR / f"{img['id']}.{file_ext}"

            ok = download_file(url, local_path, validate_image=True, timeout=30)
            if not ok:
                print("ERROR (download failed/invalid)")
                img["path"] = None
                continue

            img["path"] = str(local_path)
            print(f"OK ({local_path.stat().st_size} bytes)")
            time.sleep(0.3)

        except Exception as e:
            print(f"SKIP: {e}")
            img["path"] = None

    downloaded = [img for img in images if img.get("path")]
    print(f"OK Downloaded {len(downloaded)} images")
    return downloaded


def save_metadata(images: List[Dict]) -> str:
    filename = f"flickr_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(images, f, indent=2, ensure_ascii=False)
    print(f"OK Metadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Flickr Image Collector")
    parser.add_argument("--query", default="design minimal")
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--download-limit", type=int)

    args = parser.parse_args()

    images = collect_from_flickr(args.query, count=args.count)
    if not images:
        print("No images collected")
        return

    if args.download:
        images = download_images(images, limit=args.download_limit)
    save_metadata(images)
    print(f"\nOK Done! {len(images)} images ready")


if __name__ == "__main__":
    main()
