#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Central Vault API
Single interface for all systems (ComfyUI, Ollama, LMStudio, Hermes, OpenClaw)
"""

import json
from pathlib import Path
from typing import Dict, List, Optional, Any, Union
from datetime import datetime
from contextlib import closing
import sqlite3

# ============================================================================
# CONFIG
# ============================================================================

# All config now lives in _system/*.json and is loaded by vault_config (single
# source of truth — no more in-code copies that drift from the JSON). These are
# re-exported here so existing `from vault_api import VAULT_ROOT, SYSTEM_MAPPINGS,
# RATING_RANK` imports keep working.
#
#   SYSTEM_MAPPINGS  <- _system/API-MAPPINGS.json  (which vault data feeds a system)
#   RATING_RANK      <- _system/SYSTEM-CONFIG.json ratings.ladder (low -> high)
#
# Paths resolve from the file location (repo root = .../2nd Brain Brain), so the
# DB stays shared across CLI / REST / loaders / MCP.
from vault_config import (  # noqa: E402
    VAULT_ROOT,
    DB_PATH,
    ASSET_PATH,
    WIKI_PATH,
    SYSTEM_MAPPINGS,
    RATING_RANK,
    DEFAULT_MIN_QUALITY,
)


def _ratings_at_least(min_quality: str) -> List[str]:
    """Return all rating labels with rank >= min_quality's rank.

    Unknown min_quality falls back to the lowest rank (accept everything).
    """
    threshold = RATING_RANK.get(min_quality, 0)
    return [label for label, rank in RATING_RANK.items() if rank >= threshold]


def _read_text_file(path: str) -> str:
    """Read a text file safely. Returns '' for missing/binary/dir paths."""
    p = Path(path)
    if not p.is_file():
        return ""
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return ""


# ============================================================================
# CORE API
# ============================================================================

class VaultAPI:
    """Central API for all systems"""

    def __init__(self, vault_root: Path = VAULT_ROOT):
        self.vault_root = vault_root
        self.db_path = vault_root / "_system" / "catalog.sqlite"
        self._ensure_db()

    def _ensure_db(self):
        """Ensure database, schema, and indexes exist.

        Idempotent — runs on every init so existing databases also pick up new
        indexes. All statements use IF NOT EXISTS.
        """
        self.db_path.parent.mkdir(exist_ok=True, parents=True)
        with closing(sqlite3.connect(self.db_path)) as conn:
            cursor = conn.cursor()

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS assets (
                    id TEXT PRIMARY KEY,
                    path TEXT,
                    type TEXT,
                    tags TEXT,
                    source TEXT,
                    rating TEXT,
                    embeddings TEXT,
                    metadata TEXT,
                    created_at TIMESTAMP
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS usage_stats (
                    asset_id TEXT,
                    system TEXT,
                    timestamp TIMESTAMP,
                    quality_feedback TEXT,
                    PRIMARY KEY (asset_id, system, timestamp)
                )
            """)

            # Indexes for the common filters (rating IN ..., type =, system =).
            # Tag search is substring LIKE and can't use these.
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_assets_rating ON assets(rating)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_assets_type ON assets(type)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_usage_system ON usage_stats(system)")

            # Migration: separate CLIP image-embedding vector (512-dim, a
            # different space from the text `embeddings` column). SQLite has no
            # ADD COLUMN IF NOT EXISTS, so guard on the schema.
            cols = {row[1] for row in cursor.execute("PRAGMA table_info(assets)")}
            if "image_embeddings" not in cols:
                cursor.execute("ALTER TABLE assets ADD COLUMN image_embeddings TEXT")

            conn.commit()

    def query(
        self,
        system: str,
        query: Union[str, List[str]],
        limit: int = 100,
        min_quality: str = DEFAULT_MIN_QUALITY,
        include_embeddings: bool = False
    ) -> Dict[str, Any]:
        """
        Query vault for specific system

        Args:
            system: "comfyui", "ollama", "lmstudio", "hermes", "openclaw"
            query: Search query (string or tags list)
            limit: Max results
            min_quality: Minimum quality rating
            include_embeddings: Include vectors for semantic search

        Returns:
            System-formatted data
        """

        if system not in SYSTEM_MAPPINGS:
            return {"error": f"Unknown system: {system}"}

        # Acceptable rating labels (rank-based, not lexicographic).
        allowed_ratings = _ratings_at_least(min_quality)
        rating_placeholders = ",".join("?" for _ in allowed_ratings)

        try:
            with closing(sqlite3.connect(self.db_path)) as conn:
                cursor = conn.cursor()

                if isinstance(query, list):
                    # Tag query: every tag must match (AND), quality-filtered.
                    if not query:
                        return {"system": system, "query": query, "count": 0, "data": []}
                    tag_clause = " AND ".join("tags LIKE '%' || ? || '%'" for _ in query)
                    sql = f"""
                        SELECT * FROM assets
                        WHERE ({tag_clause})
                        AND rating IN ({rating_placeholders})
                        LIMIT ?
                    """
                    params = [*query, *allowed_ratings, limit]
                else:
                    # Text query: match path or tags, quality-filtered.
                    # Parentheses around the OR are required so the rating
                    # filter applies to both branches.
                    sql = f"""
                        SELECT * FROM assets
                        WHERE (path LIKE ? OR tags LIKE ?)
                        AND rating IN ({rating_placeholders})
                        LIMIT ?
                    """
                    params = [f"%{query}%", f"%{query}%", *allowed_ratings, limit]

                cursor.execute(sql, params)
                results = cursor.fetchall()

            # Format based on system
            formatted = self._format_for_system(system, results, include_embeddings)

            return {
                "system": system,
                "query": query,
                "count": len(formatted),
                "data": formatted
            }

        except Exception as e:
            return {"error": str(e)}

    def _format_for_system(
        self,
        system: str,
        results: List[tuple],
        include_embeddings: bool
    ) -> List[Dict]:
        """Format results for specific system"""

        formatted = []

        for result in results:
            # SELECT * may include the trailing image_embeddings column; the
            # system formatters don't use it, so slice to the first 9.
            (asset_id, path, asset_type, tags, source, rating,
             embeddings, metadata, created) = result[:9]

            if system == "comfyui":
                formatted.append({
                    "id": asset_id,
                    "path": path,
                    "tags": json.loads(tags) if tags else [],
                    "rating": rating,
                    "source": source
                })

            elif system == "ollama":
                formatted.append({
                    "id": asset_id,
                    "text": _read_text_file(path),
                    "tags": json.loads(tags) if tags else [],
                    "source": source,
                    "embeddings": embeddings if include_embeddings else None
                })

            elif system == "lmstudio":
                formatted.append({
                    "id": asset_id,
                    "context": _read_text_file(path),
                    "tags": json.loads(tags) if tags else [],
                    "source": source
                })

            elif system == "hermes":
                formatted.append({
                    "id": asset_id,
                    "title": asset_id,
                    "content": _read_text_file(path),
                    "tags": json.loads(tags) if tags else [],
                    "source": source,
                    "metadata": json.loads(metadata) if metadata else {}
                })

            elif system == "openclaw":
                formatted.append({
                    "id": asset_id,
                    "embedding": embeddings,
                    "metadata": json.loads(metadata) if metadata else {},
                    "tags": json.loads(tags) if tags else [],
                    "score": None  # Will be filled by similarity search
                })

        return formatted

    def add_asset(
        self,
        asset_id: str,
        path: str,
        asset_type: str,
        tags: List[str],
        source: str,
        rating: str = "Brauchbar",
        embeddings: Optional[str] = None,
        metadata: Optional[Dict] = None
    ) -> bool:
        """Add asset to vault"""

        try:
            with closing(sqlite3.connect(self.db_path)) as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO assets
                    (id, path, type, tags, source, rating, embeddings, metadata, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    asset_id,
                    path,
                    asset_type,
                    json.dumps(tags),
                    source,
                    rating,
                    embeddings,
                    json.dumps(metadata) if metadata else None,
                    datetime.now().isoformat()
                ))
                conn.commit()
            return True

        except Exception as e:
            print(f"Error adding asset: {e}")
            return False

    def rate_asset(
        self,
        asset_id: str,
        system: str,
        quality_feedback: str
    ) -> bool:
        """Record quality feedback from system"""

        try:
            with closing(sqlite3.connect(self.db_path)) as conn:
                conn.execute("""
                    INSERT INTO usage_stats
                    (asset_id, system, timestamp, quality_feedback)
                    VALUES (?, ?, ?, ?)
                """, (
                    asset_id,
                    system,
                    datetime.now().isoformat(),
                    quality_feedback
                ))
                conn.commit()
            return True

        except Exception as e:
            print(f"Error rating asset: {e}")
            return False

    def set_rating(self, asset_id: str, rating: str) -> bool:
        """Set an asset's quality rating (Gut/Brauchbar/Schlecht/Sinnlos) and
        stamp metadata.rated_at = now, which the retention clock reads.

        Returns False for an unknown rating or a missing asset.
        """
        if rating not in RATING_RANK:
            return False
        try:
            with closing(sqlite3.connect(self.db_path)) as conn:
                row = conn.execute(
                    "SELECT metadata FROM assets WHERE id = ?", (asset_id,)
                ).fetchone()
                if row is None:
                    return False
                meta = json.loads(row[0]) if row[0] else {}
                meta["rated_at"] = datetime.now().isoformat()
                conn.execute(
                    "UPDATE assets SET rating = ?, metadata = ? WHERE id = ?",
                    (rating, json.dumps(meta), asset_id),
                )
                conn.commit()
            return True
        except Exception as e:
            print(f"Error setting rating: {e}")
            return False

    def get_stats(self) -> Dict:
        """Get vault statistics"""

        try:
            with closing(sqlite3.connect(self.db_path)) as conn:
                cursor = conn.cursor()

                cursor.execute("SELECT COUNT(*) FROM assets")
                total_assets = cursor.fetchone()[0]

                cursor.execute("""
                    SELECT rating, COUNT(*) FROM assets
                    GROUP BY rating
                """)
                rating_dist = dict(cursor.fetchall())

                cursor.execute("""
                    SELECT system, COUNT(*) FROM usage_stats
                    GROUP BY system
                """)
                system_usage = dict(cursor.fetchall())

            return {
                "total_assets": total_assets,
                "rating_distribution": rating_dist,
                "system_usage": system_usage
            }

        except Exception as e:
            return {"error": str(e)}

    @staticmethod
    def _row_to_dict(row: tuple) -> Dict[str, Any]:
        """Normalize a raw assets row into a dict (tags/metadata decoded).

        Tolerates rows with or without the trailing image_embeddings column so
        callers using SELECT * keep working across the schema migration.
        """
        (asset_id, path, asset_type, tags, source,
         rating, embeddings, metadata, created) = row[:9]
        image_embeddings = row[9] if len(row) > 9 else None
        return {
            "id": asset_id,
            "path": path,
            "type": asset_type,
            "tags": json.loads(tags) if tags else [],
            "source": source,
            "rating": rating,
            "has_embedding": bool(embeddings),
            "has_image_embedding": bool(image_embeddings),
            "metadata": json.loads(metadata) if metadata else {},
            "created_at": created,
        }

    def get_asset(self, asset_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a single asset by id, or None if not found."""
        try:
            with closing(sqlite3.connect(self.db_path)) as conn:
                row = conn.execute(
                    "SELECT * FROM assets WHERE id = ?", (asset_id,)
                ).fetchone()
            return self._row_to_dict(row) if row else None
        except Exception:
            return None

    def list_assets(
        self,
        limit: int = 50,
        offset: int = 0,
        asset_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List assets newest-first, with optional type filter + pagination."""
        try:
            with closing(sqlite3.connect(self.db_path)) as conn:
                if asset_type:
                    rows = conn.execute(
                        "SELECT * FROM assets WHERE type = ? "
                        "ORDER BY created_at DESC LIMIT ? OFFSET ?",
                        (asset_type, limit, offset),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM assets ORDER BY created_at DESC LIMIT ? OFFSET ?",
                        (limit, offset),
                    ).fetchall()
            return [self._row_to_dict(r) for r in rows]
        except Exception:
            return []

    def delete_asset(self, asset_id: str) -> bool:
        """Delete an asset and its usage history. False if it didn't exist."""
        try:
            with closing(sqlite3.connect(self.db_path)) as conn:
                cur = conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
                conn.execute("DELETE FROM usage_stats WHERE asset_id = ?", (asset_id,))
                conn.commit()
                return cur.rowcount > 0
        except Exception as e:
            print(f"Error deleting asset: {e}")
            return False


# ============================================================================
# CLI & REST INTERFACE
# ============================================================================

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Vault API CLI")
    parser.add_argument("--system", required=True, help="Target system")
    parser.add_argument("--query", required=True, help="Search query")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--stats", action="store_true")

    args = parser.parse_args()

    api = VaultAPI()

    if args.stats:
        print(json.dumps(api.get_stats(), indent=2))
    else:
        result = api.query(
            system=args.system,
            query=args.query.split(","),
            limit=args.limit
        )
        print(json.dumps(result, indent=2))
