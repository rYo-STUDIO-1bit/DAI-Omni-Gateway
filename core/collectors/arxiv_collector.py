#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
arXiv Paper Collector

Pull paper abstracts from the arXiv API into the vault as knowledge notes.
No API key required. Response is Atom XML, parsed with the stdlib.

API: http://export.arxiv.org/api/query
"""

import re
import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime

from http_util import request_with_retry
from _env import load_dotenv

load_dotenv()

ARXIV_API_URL = "http://export.arxiv.org/api/query"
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

_NS = {"a": "http://www.w3.org/2005/Atom"}
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(title: str) -> str:
    return _SLUG_RE.sub("-", title.lower()).strip("-") or "untitled"


def _text(node, tag: str) -> str:
    el = node.find(f"a:{tag}", _NS)
    return (el.text or "").strip() if el is not None and el.text else ""


def _parse_feed(xml_text: str) -> List[Dict]:
    """Parse an arXiv Atom feed into normalized item dicts."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    items = []
    for entry in root.findall("a:entry", _NS):
        id_url = _text(entry, "id")
        short_id = id_url.split("/abs/")[-1] if "/abs/" in id_url else id_url
        authors = [
            (a.find("a:name", _NS).text or "").strip()
            for a in entry.findall("a:author", _NS)
            if a.find("a:name", _NS) is not None
        ]
        categories = [
            c.get("term") for c in entry.findall("a:category", _NS) if c.get("term")
        ]
        items.append({
            "id": f"arxiv_{short_id}",
            "title": " ".join(_text(entry, "title").split()),
            "source": "arxiv",
            "url": id_url,
            "content": " ".join(_text(entry, "summary").split()),
            "authors": authors,
            "published": _text(entry, "published"),
            "categories": categories,
            "tags": [],  # set by collect_from_arxiv to the query
        })
    return items


def collect_from_arxiv(query: str, count: int = 10) -> List[Dict]:
    """Search arXiv for `query` and return paper abstracts."""
    print(f"\n[arXiv] Searching '{query}'...")
    headers = {"User-Agent": "2ndBrainVault/1.0 (knowledge collector)"}

    try:
        resp = request_with_retry(
            "GET", ARXIV_API_URL, headers=headers, timeout=15,
            params={
                "search_query": f"all:{query}",
                "start": 0,
                "max_results": count,
            },
        )
        if resp.status_code != 200:
            print(f"ERROR {resp.status_code}")
            return []

        items = _parse_feed(resp.text)
        for item in items:
            item["tags"] = [query]

        time.sleep(0.3)
        print(f"OK Collected {len(items)} papers")
        return items[:count]

    except Exception as e:
        print(f"ERROR: {e}")
        return []


def save_as_notes(items: List[Dict], notes_dir: Optional[Path] = None) -> List[str]:
    """Write each paper as a Markdown note with frontmatter. Returns paths."""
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
    filename = f"arxiv_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"OK Metadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="arXiv Paper Collector")
    parser.add_argument("--query", required=True)
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--notes", action="store_true")

    args = parser.parse_args()
    items = collect_from_arxiv(args.query, count=args.count)
    if not items:
        print("No papers collected")
        return
    if args.notes:
        save_as_notes(items)
    save_metadata(items)
    print(f"\nOK Done! {len(items)} papers ready")


if __name__ == "__main__":
    main()
