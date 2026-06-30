#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Open Library collector.

Searches Open Library via the keyless search API and turns each work into a
vault knowledge asset. No API key required; JSON.

API: https://openlibrary.org/search.json?q=...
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

OPENLIBRARY_API_URL = "https://openlibrary.org/search.json"
OPENLIBRARY_WORK_URL = "https://openlibrary.org{}"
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


def _work_key(doc: Dict) -> str:
    """The /works/OL...W key, reduced to its bare OL id for a stable asset id."""
    key = (doc.get("key") or "").strip()
    return key.rsplit("/", 1)[-1] if key else ""


def _map_doc(doc: Dict, query: str) -> Dict:
    key = (doc.get("key") or "").strip()
    title = (doc.get("title") or "").strip()
    authors = [a for a in doc.get("author_name", []) if a]
    subjects = [s for s in doc.get("subject", []) if s][:8]
    year = doc.get("first_publish_year")
    by = ", ".join(authors) if authors else "Unknown author"
    content = (f"{title} by {by}."
               + (f" First published {year}." if year else "")
               + (f" Subjects: {'; '.join(subjects)}." if subjects else ""))
    return {
        "id": f"openlibrary_{_work_key(doc)}",
        "title": title or "untitled",
        "source": "openlibrary",
        "url": OPENLIBRARY_WORK_URL.format(key) if key else "https://openlibrary.org",
        "content": content,
        "authors": authors,
        "subjects": subjects,
        "first_publish_year": year,
        "edition_count": doc.get("edition_count", 0),
        "tags": [query],
    }


def collect_from_openlibrary(query: str, count: int = 10) -> List[Dict]:
    """Search Open Library for `query`, ranked by Open Library relevance."""
    print(f"\n[OpenLibrary] Searching works for '{query}'...")
    headers = {"User-Agent": "2ndBrainVault/1.0 (knowledge collector)"}

    try:
        resp = request_with_retry(
            "GET", OPENLIBRARY_API_URL, headers=headers, timeout=15,
            params={"q": query, "limit": count},
        )
        if resp.status_code != 200:
            print(f"ERROR {resp.status_code}")
            return []

        data = resp.json()
        docs = data.get("docs", []) if isinstance(data, dict) else []
        if not docs:
            print("No results")
            return []

        items = [_map_doc(d, query) for d in docs[:count]]
        time.sleep(0.3)
        print(f"OK Collected {len(items)} works")
        return items

    except Exception as e:
        print(f"ERROR: {e}")
        return []


def save_as_notes(items: List[Dict], notes_dir: Optional[Path] = None) -> List[str]:
    """Write each work as a Markdown note with frontmatter. Returns paths."""
    notes_dir = Path(notes_dir) if notes_dir else NOTES_DIR
    notes_dir.mkdir(parents=True, exist_ok=True)

    written = []
    for item in items:
        content = (item.get("content") or "").strip()
        if not content:
            continue
        slug = _slugify(item["title"])
        path = notes_dir / f"{slug}.md"
        authors = ", ".join(item.get("authors", []))
        tags = ", ".join(item.get("tags", []))
        frontmatter = (
            f"---\n"
            f"title: {item['title']}\n"
            f"source: {item['source']}\n"
            f"url: {item['url']}\n"
            f"authors: {authors}\n"
            f"tags: [{tags}]\n"
            f"id: {item['id']}\n"
            f"---\n\n"
        )
        path.write_text(frontmatter + content + "\n", encoding="utf-8")
        written.append(str(path))

    print(f"OK Wrote {len(written)} notes to {notes_dir}")
    return written


def save_metadata(items: List[Dict]) -> str:
    filename = f"openlibrary_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"OK Metadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Open Library Collector")
    parser.add_argument("--query", required=True)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--notes", action="store_true")

    args = parser.parse_args()
    items = collect_from_openlibrary(args.query, count=args.count)
    if not items:
        print("No works collected")
        return
    if args.notes:
        save_as_notes(items)
    save_metadata(items)
    print(f"\nOK Done! {len(items)} works ready")


if __name__ == "__main__":
    main()
