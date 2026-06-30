#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Gutenberg collector.

Searches Project Gutenberg via the keyless Gutendex API and turns each book
into a vault knowledge asset. No API key required; response is JSON.

API: https://gutendex.com/books/?search=...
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

GUTENDEX_API_URL = "https://gutendex.com/books/"
GUTENBERG_BOOK_URL = "https://www.gutenberg.org/ebooks/{}"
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


def _authors(book: Dict) -> List[str]:
    return [(a.get("name") or "").strip()
            for a in book.get("authors", []) if a.get("name")]


def _map_book(book: Dict, query: str) -> Dict:
    book_id = book.get("id", "")
    title = (book.get("title") or "").strip()
    authors = _authors(book)
    subjects = [s for s in book.get("subjects", []) if s][:8]
    downloads = book.get("download_count", 0)
    by = ", ".join(authors) if authors else "Unknown author"
    # Gutendex gives no abstract; synthesize a useful, searchable blurb.
    content = (f"{title} by {by}. "
               f"Subjects: {'; '.join(subjects) if subjects else 'n/a'}. "
               f"Downloads {downloads}.")
    return {
        "id": f"gutenberg_{book_id}",
        "title": title or f"Gutenberg book {book_id}",
        "source": "gutenberg",
        "url": GUTENBERG_BOOK_URL.format(book_id),
        "content": content,
        "authors": authors,
        "subjects": subjects,
        "languages": book.get("languages", []),
        "downloads": downloads,
        "tags": [query],
    }


def collect_from_gutenberg(query: str, count: int = 10) -> List[Dict]:
    """Search Project Gutenberg for `query`, ranked by Gutendex (popularity)."""
    print(f"\n[Gutenberg] Searching books for '{query}'...")
    headers = {"User-Agent": "2ndBrainVault/1.0 (knowledge collector)"}

    try:
        resp = request_with_retry(
            "GET", GUTENDEX_API_URL, headers=headers, timeout=15,
            params={"search": query},
        )
        if resp.status_code != 200:
            print(f"ERROR {resp.status_code}")
            return []

        data = resp.json()
        results = data.get("results", []) if isinstance(data, dict) else []
        if not results:
            print("No results")
            return []

        items = [_map_book(b, query) for b in results[:count]]
        time.sleep(0.3)
        print(f"OK Collected {len(items)} books")
        return items

    except Exception as e:
        print(f"ERROR: {e}")
        return []


def save_as_notes(items: List[Dict], notes_dir: Optional[Path] = None) -> List[str]:
    """Write each book as a Markdown note with frontmatter. Returns paths."""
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
    filename = f"gutenberg_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"OK Metadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Project Gutenberg Collector")
    parser.add_argument("--query", required=True)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--notes", action="store_true")

    args = parser.parse_args()
    items = collect_from_gutenberg(args.query, count=args.count)
    if not items:
        print("No books collected")
        return
    if args.notes:
        save_as_notes(items)
    save_metadata(items)
    print(f"\nOK Done! {len(items)} books ready")


if __name__ == "__main__":
    main()
