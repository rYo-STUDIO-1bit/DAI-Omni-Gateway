#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Hugging Face Dataset Search collector.

Searches the HF Hub for DATASETS (not dataset rows) via the keyless Hub API
and turns each hit into a vault knowledge asset. No API key, no `datasets`
library — just an HTTP call.

NOTE: distinct from the legacy Things/data-catalog/collectors/hf_collector.py,
which streams sample rows from a hardcoded dataset list via the `datasets`
package. This one is a searchable gateway source (wired into pipeline as "hf").

API: https://huggingface.co/api/datasets?search=...
"""

import re
import json
import time
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime

from http_util import request_with_retry
from _env import load_dotenv

load_dotenv()

HF_API_URL = "https://huggingface.co/api/datasets"
OUTPUT_DIR = Path(__file__).parent.parent / "collections"
# Notes dir comes from vault_config.WIKI_PATH (single source of truth, now
# under Things/) so the ollama/lmstudio/hermes text-context loaders read the
# exact dir the collectors write. collectors/ sits one level below
# vault-api/; add the parent to sys.path so the import also works standalone.
import sys
_VAULT_API_DIR = str(Path(__file__).resolve().parent.parent)
if _VAULT_API_DIR not in sys.path:
    sys.path.insert(0, _VAULT_API_DIR)
from vault_config import WIKI_PATH  # noqa: E402
NOTES_DIR = WIKI_PATH / "concepts"
OUTPUT_DIR.mkdir(exist_ok=True, parents=True)
NOTES_DIR.mkdir(exist_ok=True, parents=True)

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(title: str) -> str:
    return _SLUG_RE.sub("-", title.lower()).strip("-") or "untitled"


def _map_dataset(d: Dict, query: str) -> Dict:
    ds_id = d.get("id", "")
    hub_tags = [t for t in d.get("tags", []) if t]
    desc = d.get("description") or (d.get("cardData") or {}).get("description") or ""
    desc = desc.strip()
    if not desc:
        desc = (f"Hugging Face dataset '{ds_id}'. "
                f"Downloads {d.get('downloads', 0)}, likes {d.get('likes', 0)}. "
                f"Tags: {', '.join(hub_tags[:10])}.")
    return {
        "id": f"hf_{ds_id}",
        "title": ds_id,
        "source": "huggingface",
        "url": f"https://huggingface.co/datasets/{ds_id}",
        "content": desc,
        "tags": [query],
        "hub_tags": hub_tags,
        "downloads": d.get("downloads", 0),
        "likes": d.get("likes", 0),
    }


def collect_from_hf(query: str, count: int = 10) -> List[Dict]:
    """Search Hugging Face datasets for `query`, ranked by downloads."""
    print(f"\n[HF] Searching datasets for '{query}'...")
    headers = {"User-Agent": "2ndBrainVault/1.0 (dataset search)"}

    try:
        resp = request_with_retry(
            "GET", HF_API_URL, headers=headers, timeout=15,
            params={
                "search": query,
                "limit": count,
                "full": "true",
                "sort": "downloads",
                "direction": -1,
            },
        )
        if resp.status_code != 200:
            print(f"ERROR {resp.status_code}")
            return []

        data = resp.json()
        if not isinstance(data, list) or not data:
            print("No results")
            return []

        items = [_map_dataset(d, query) for d in data[:count]]
        time.sleep(0.3)
        print(f"OK Collected {len(items)} datasets")
        return items

    except Exception as e:
        print(f"ERROR: {e}")
        return []


def save_as_notes(items: List[Dict], notes_dir: Optional[Path] = None) -> List[str]:
    """Write each dataset as a Markdown note with frontmatter. Returns paths."""
    notes_dir = Path(notes_dir) if notes_dir else NOTES_DIR
    notes_dir.mkdir(parents=True, exist_ok=True)

    written = []
    for item in items:
        content = (item.get("content") or "").strip()
        if not content:
            continue
        slug = _slugify(item["title"])
        path = notes_dir / f"{slug}.md"
        tags = ", ".join(item.get("tags", []))
        frontmatter = (
            f"---\n"
            f"title: {item['title']}\n"
            f"source: {item['source']}\n"
            f"url: {item['url']}\n"
            f"downloads: {item.get('downloads', 0)}\n"
            f"tags: [{tags}]\n"
            f"id: {item['id']}\n"
            f"---\n\n"
        )
        path.write_text(frontmatter + content + "\n", encoding="utf-8")
        written.append(str(path))

    print(f"OK Wrote {len(written)} notes to {notes_dir}")
    return written


def save_metadata(items: List[Dict]) -> str:
    filename = f"hf_datasets_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"OK Metadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Hugging Face Dataset Search")
    parser.add_argument("--query", required=True)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--notes", action="store_true")

    args = parser.parse_args()
    items = collect_from_hf(args.query, count=args.count)
    if not items:
        print("No datasets collected")
        return
    if args.notes:
        save_as_notes(items)
    save_metadata(items)
    print(f"\nOK Done! {len(items)} datasets ready")


if __name__ == "__main__":
    main()
