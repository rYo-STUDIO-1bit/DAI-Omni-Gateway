#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Wikipedia Knowledge Collector

Pulls article intro extracts (plain text) into the vault as knowledge notes.
No API key required. Output can be saved as Markdown notes under wiki/concepts/
so the Ollama/LMStudio/Hermes loaders can read them as context.

API: MediaWiki action API (search + extracts).
"""

import os
import re
import json
import time
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime

from http_util import request_with_retry
from _env import load_dotenv

load_dotenv()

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

# Wikipedia requires a descriptive User-Agent; anonymous UAs get blocked.
USER_AGENT = os.getenv(
    "WIKI_USER_AGENT",
    "2ndBrainVault/1.0 (personal knowledge collector; contact: local)",
)
EXTRACT_LIMIT = 20  # MediaWiki caps exlimit at 20 for non-bot clients
_TAG_RE = re.compile(r"<[^>]+>")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _strip_html(text: str) -> str:
    return _TAG_RE.sub("", text or "").strip()


def _slugify(title: str) -> str:
    return _SLUG_RE.sub("-", title.lower()).strip("-") or "untitled"


def collect_from_wikipedia(
    query: str,
    count: int = 10,
    lang: str = "en",
) -> List[Dict]:
    """Search Wikipedia for `query` and return article intro extracts."""
    api = f"https://{lang}.wikipedia.org/w/api.php"
    headers = {"User-Agent": USER_AGENT}

    print(f"\n[Wikipedia] Searching '{query}' ({lang})...")

    try:
        search_resp = request_with_retry(
            "GET", api, headers=headers, timeout=10,
            params={
                "action": "query", "list": "search", "srsearch": query,
                "srlimit": count, "srprop": "snippet", "format": "json",
            },
        )
        if search_resp.status_code != 200:
            print(f"ERROR {search_resp.status_code}")
            return []

        hits = search_resp.json().get("query", {}).get("search", [])
        if not hits:
            print("No results")
            return []

        ids = [str(h["pageid"]) for h in hits]

        # Fetch plain-text intros for the found pages (single batched call).
        extract_resp = request_with_retry(
            "GET", api, headers=headers, timeout=10,
            params={
                "action": "query", "prop": "extracts", "exintro": 1,
                "explaintext": 1, "exlimit": min(len(ids), EXTRACT_LIMIT),
                "pageids": "|".join(ids), "redirects": 1, "format": "json",
            },
        )
        pages = {}
        if extract_resp.status_code == 200:
            pages = extract_resp.json().get("query", {}).get("pages", {})

        items = []
        for h in hits:
            pid = str(h["pageid"])
            page = pages.get(pid, {})
            items.append({
                "id": f"wiki_{pid}",
                "title": h["title"],
                "source": "wikipedia",
                "url": f"https://{lang}.wikipedia.org/?curid={pid}",
                "content": page.get("extract", ""),
                "snippet": _strip_html(h.get("snippet", "")),
                "tags": [query],
                "lang": lang,
            })

        time.sleep(0.3)
        print(f"OK Collected {len(items)} articles")
        return items[:count]

    except Exception as e:
        print(f"ERROR: {e}")
        return []


def save_as_notes(items: List[Dict], notes_dir: Optional[Path] = None) -> List[str]:
    """Write each article as a Markdown note with frontmatter. Returns paths.

    Skips items with no extracted content. Notes land in wiki/concepts/ so the
    text-context loaders pick them up.
    """
    notes_dir = Path(notes_dir) if notes_dir else NOTES_DIR
    notes_dir.mkdir(parents=True, exist_ok=True)

    written = []
    for item in items:
        content = item.get("content", "").strip()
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
            f"tags: [{tags}]\n"
            f"id: {item['id']}\n"
            f"---\n\n"
        )
        path.write_text(frontmatter + content + "\n", encoding="utf-8")
        written.append(str(path))

    print(f"OK Wrote {len(written)} notes to {notes_dir}")
    return written


def save_metadata(items: List[Dict]) -> str:
    filename = f"wikipedia_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"OK Metadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Wikipedia Knowledge Collector")
    parser.add_argument("--query", required=True, help="Search query")
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--lang", default="en")
    parser.add_argument("--notes", action="store_true", help="Write Markdown notes")

    args = parser.parse_args()

    items = collect_from_wikipedia(args.query, count=args.count, lang=args.lang)
    if not items:
        print("No articles collected")
        return

    if args.notes:
        save_as_notes(items)
    save_metadata(items)
    print(f"\nOK Done! {len(items)} articles ready")


if __name__ == "__main__":
    main()
