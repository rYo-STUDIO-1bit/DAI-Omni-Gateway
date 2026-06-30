#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Hacker News collector.

Searches Hacker News via the keyless Algolia HN Search API and turns each
story into a vault knowledge asset. No API key required; response is JSON.

API: https://hn.algolia.com/api/v1/search?query=...&tags=story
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

HN_API_URL = "https://hn.algolia.com/api/v1/search"
HN_ITEM_URL = "https://news.ycombinator.com/item?id={}"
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


def _map_hit(h: Dict, query: str) -> Dict:
    obj_id = str(h.get("objectID", ""))
    title = (h.get("title") or h.get("story_title") or "").strip()
    ext_url = (h.get("url") or "").strip()
    # Ask HN / text posts carry their body in story_text; otherwise synthesize.
    body = (h.get("story_text") or h.get("comment_text") or "").strip()
    if not body:
        body = (f"{title}. Points {h.get('points', 0)}, "
                f"{h.get('num_comments', 0)} comments, by {h.get('author', '')}."
                + (f" Link: {ext_url}" if ext_url else ""))
    return {
        "id": f"hn_{obj_id}",
        "title": title or f"HN item {obj_id}",
        "source": "hackernews",
        "url": ext_url or HN_ITEM_URL.format(obj_id),
        "hn_url": HN_ITEM_URL.format(obj_id),
        "content": body,
        "tags": [query],
        "points": h.get("points", 0),
        "num_comments": h.get("num_comments", 0),
        "author": h.get("author", ""),
        "created_at": h.get("created_at", ""),
    }


def collect_from_hackernews(query: str, count: int = 10) -> List[Dict]:
    """Search Hacker News stories for `query`, ranked by relevance."""
    print(f"\n[HN] Searching stories for '{query}'...")
    headers = {"User-Agent": "2ndBrainVault/1.0 (knowledge collector)"}

    try:
        resp = request_with_retry(
            "GET", HN_API_URL, headers=headers, timeout=15,
            params={
                "query": query,
                "tags": "story",
                "hitsPerPage": count,
            },
        )
        if resp.status_code != 200:
            print(f"ERROR {resp.status_code}")
            return []

        data = resp.json()
        hits = data.get("hits", []) if isinstance(data, dict) else []
        if not hits:
            print("No results")
            return []

        items = [_map_hit(h, query) for h in hits[:count]]
        time.sleep(0.3)
        print(f"OK Collected {len(items)} stories")
        return items

    except Exception as e:
        print(f"ERROR: {e}")
        return []


def save_as_notes(items: List[Dict], notes_dir: Optional[Path] = None) -> List[str]:
    """Write each story as a Markdown note with frontmatter. Returns paths."""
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
            f"points: {item.get('points', 0)}\n"
            f"tags: [{tags}]\n"
            f"id: {item['id']}\n"
            f"---\n\n"
        )
        path.write_text(frontmatter + content + "\n", encoding="utf-8")
        written.append(str(path))

    print(f"OK Wrote {len(written)} notes to {notes_dir}")
    return written


def save_metadata(items: List[Dict]) -> str:
    filename = f"hackernews_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"OK Metadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Hacker News Collector")
    parser.add_argument("--query", required=True)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--notes", action="store_true")

    args = parser.parse_args()
    items = collect_from_hackernews(args.query, count=args.count)
    if not items:
        print("No stories collected")
        return
    if args.notes:
        save_as_notes(items)
    save_metadata(items)
    print(f"\nOK Done! {len(items)} stories ready")


if __name__ == "__main__":
    main()
