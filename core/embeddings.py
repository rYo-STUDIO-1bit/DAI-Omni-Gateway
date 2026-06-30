#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Embeddings pipeline + semantic search for the vault.

Backend is pluggable:
  - SentenceTransformerEmbedder : real model, used when `sentence-transformers`
    is importable (needs 64-bit Python + torch — NOT available on this 32-bit
    interpreter, so it auto-falls back).
  - HashingEmbedder : dependency-free feature-hashing embedder. Deterministic,
    no model download, good enough for term-overlap similarity. Default fallback.

Vectors are stored as a JSON float list in the existing `assets.embeddings`
TEXT column, so no schema change is needed. Search is pure-Python cosine over
all embedded rows — fine for the current scale; swap for sqlite-vec / a vector
DB when rows climb past ~100K.
"""

import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import List, Optional, Dict, Any, Protocol

from vault_api import VaultAPI

EMBED_DIM = 256
_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Common English function words that carry little topical signal. Dropping them
# sharpens cosine ranking (they otherwise inflate similarity between unrelated
# texts). Kept deliberately small — content words stay.
_STOPWORDS = frozenset("""
a an the and or but if then else of to in on for with as by at from into over
is are was were be been being am do does did have has had this that these those
it its it's they them their we us our you your he she his her i me my not no
nor so than too very can will just about up down out off again more most some
such only own same other which who whom what when where why how all any each
""".split())


# --- embedder backends ------------------------------------------------------

class Embedder(Protocol):
    dim: int
    name: str

    def embed(self, text: str) -> List[float]: ...
    def embed_batch(self, texts: List[str]) -> List[List[float]]: ...


def _tokenize(text: str) -> List[str]:
    """Lowercase word tokens, minus stopwords and single chars."""
    return [t for t in _TOKEN_RE.findall(text.lower())
            if len(t) > 1 and t not in _STOPWORDS]


def _l2_normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        return vec
    return [x / norm for x in vec]


class HashingEmbedder:
    """Feature-hashing (a.k.a. hashing trick) bag-of-words embedder.

    Each token is hashed to a bucket index and a sign; counts accumulate into a
    fixed-dim vector that is then L2-normalized. No external dependencies,
    fully deterministic across runs (uses a stable hash, not Python's salted
    builtin ``hash``).
    """

    name = "hashing"

    def __init__(self, dim: int = EMBED_DIM):
        self.dim = dim

    @staticmethod
    def _stable_hash(token: str) -> int:
        h = 2166136261
        for ch in token.encode("utf-8"):
            h = (h ^ ch) * 16777619 & 0xFFFFFFFF
        return h

    def embed(self, text: str) -> List[float]:
        vec = [0.0] * self.dim
        # Sublinear term frequency: a word repeated 10x shouldn't dominate a
        # word seen once by 10x. weight = 1 + log(count).
        for tok, count in Counter(_tokenize(text)).items():
            h = self._stable_hash(tok)
            idx = h % self.dim
            sign = 1.0 if (h >> 31) & 1 else -1.0
            vec[idx] += sign * (1.0 + math.log(count))
        return _l2_normalize(vec)

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return [self.embed(t) for t in texts]


class SentenceTransformerEmbedder:
    """Real model backend. Lazy-imports sentence-transformers."""

    name = "sentence-transformers"

    def __init__(self, model_name: str = "all-MiniLM-L6-v2"):
        from sentence_transformers import SentenceTransformer  # noqa: WPS433

        self.model = SentenceTransformer(model_name)
        # method renamed in newer sentence-transformers; prefer the new name.
        get_dim = getattr(self.model, "get_embedding_dimension", None) \
            or self.model.get_sentence_embedding_dimension
        self.dim = get_dim()
        self.model_name = model_name

    def embed(self, text: str) -> List[float]:
        return self.model.encode(text, normalize_embeddings=True).tolist()

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return self.model.encode(texts, normalize_embeddings=True).tolist()


def get_embedder(prefer_model: bool = True, dim: int = EMBED_DIM) -> Embedder:
    """Return best available embedder.

    Tries sentence-transformers when ``prefer_model``; falls back to the
    dependency-free HashingEmbedder (the only option on 32-bit Python).
    """
    if prefer_model:
        try:
            return SentenceTransformerEmbedder()
        except Exception:
            pass
    return HashingEmbedder(dim=dim)


# --- similarity -------------------------------------------------------------

def cosine(a: List[float], b: List[float]) -> float:
    """Cosine similarity. Assumes equal length; 0.0 if either is zero-vector."""
    if len(a) != len(b):
        raise ValueError(f"dim mismatch: {len(a)} vs {len(b)}")
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


# --- storage + search -------------------------------------------------------

def embed_and_store(
    api: VaultAPI,
    asset_id: str,
    text: str,
    embedder: Optional[Embedder] = None,
) -> bool:
    """Compute the embedding for `text` and store it on an existing asset row.

    Returns False if the asset_id does not exist.
    """
    embedder = embedder or get_embedder()
    vector = embedder.embed(text)
    with closing(sqlite3.connect(api.db_path)) as conn:
        cur = conn.execute(
            "UPDATE assets SET embeddings = ? WHERE id = ?",
            (json.dumps(vector), asset_id),
        )
        conn.commit()
        return cur.rowcount > 0


def _clean_tags(tags: List[str]) -> List[str]:
    """Split comma-joined tags, trim, dedupe case-insensitively."""
    out, seen = [], set()
    for raw in tags or []:
        for t in str(raw).split(","):
            t = t.strip()
            if t and t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
    return out


def asset_text(asset_type: str, path: str, tags_json: str, metadata_json: str) -> str:
    """Build the text signal to embed for an asset.

    Text/knowledge assets prefer their note file content. Image assets (and any
    row whose file is not readable text) fall back to ``title + tags`` — never
    the raw bytes of a binary file, which would poison the vector.
    """
    from vault_api import _read_text_file

    tags = json.loads(tags_json) if tags_json else []
    meta = json.loads(metadata_json) if metadata_json else {}

    if asset_type != "image" and path:
        body = _read_text_file(path)
        if body:
            return body

    parts = []
    if meta.get("title"):
        parts.append(str(meta["title"]))
    parts.extend(_clean_tags(tags))
    return " ".join(parts).strip()


def reindex_all(
    api: VaultAPI,
    embedder: Optional[Embedder] = None,
    text_field: str = "path",
) -> int:
    """(Re)embed every asset from a clean text signal (see ``asset_text``).

    Text assets use their note file when readable; image assets use
    ``title + tags`` so a binary file is never embedded as text. Returns the
    count embedded.
    """
    embedder = embedder or get_embedder()
    with closing(sqlite3.connect(api.db_path)) as conn:
        rows = conn.execute(
            "SELECT id, type, path, tags, metadata FROM assets"
        ).fetchall()
        n = 0
        for asset_id, asset_type, path, tags, metadata in rows:
            text = asset_text(asset_type, path, tags, metadata) or asset_id
            conn.execute(
                "UPDATE assets SET embeddings = ? WHERE id = ?",
                (json.dumps(embedder.embed(text)), asset_id),
            )
            n += 1
        conn.commit()
    return n


def semantic_search(
    api: VaultAPI,
    query_text: str,
    top_k: int = 5,
    embedder: Optional[Embedder] = None,
    min_score: float = 0.0,
) -> List[Dict[str, Any]]:
    """Rank embedded assets by cosine similarity to `query_text`.

    Only rows with a stored embedding participate. Returns descending by score:
    [{id, score, tags, path, source, rating}, ...]
    """
    embedder = embedder or get_embedder()
    qvec = embedder.embed(query_text)

    with closing(sqlite3.connect(api.db_path)) as conn:
        rows = conn.execute(
            "SELECT id, path, tags, source, rating, embeddings "
            "FROM assets WHERE embeddings IS NOT NULL"
        ).fetchall()

    scored: List[Dict[str, Any]] = []
    for asset_id, path, tags, source, rating, emb in rows:
        try:
            vec = json.loads(emb)
        except (TypeError, json.JSONDecodeError):
            continue
        if len(vec) != len(qvec):
            continue  # embedded with a different backend/dim; skip
        score = cosine(qvec, vec)
        if score < min_score:
            continue
        scored.append({
            "id": asset_id,
            "score": score,
            "tags": json.loads(tags) if tags else [],
            "path": path,
            "source": source,
            "rating": rating,
        })

    scored.sort(key=lambda d: d["score"], reverse=True)
    return scored[:top_k]


# --- CLIP visual embeddings -------------------------------------------------
# CLIP maps images AND text into ONE shared 512-dim space, so a text query and
# an image can be compared directly. Stored in the separate `image_embeddings`
# column (different space + dim from the text `embeddings` column above).

class ClipEmbedder:
    """CLIP backend (image + text in one space). Lazy-imports its deps."""

    name = "clip-ViT-B-32"

    def __init__(self, model_name: str = "clip-ViT-B-32"):
        from sentence_transformers import SentenceTransformer  # noqa: WPS433

        self.model = SentenceTransformer(model_name)
        get_dim = getattr(self.model, "get_embedding_dimension", None) \
            or self.model.get_sentence_embedding_dimension
        self.dim = get_dim()
        self.model_name = model_name

    def embed_text(self, text: str) -> List[float]:
        return self.model.encode(text, normalize_embeddings=True).tolist()

    def embed_image(self, path: str) -> List[float]:
        from PIL import Image  # noqa: WPS433

        with Image.open(path) as im:
            return self.model.encode(im.convert("RGB"),
                                     normalize_embeddings=True).tolist()


def get_clip_embedder() -> Optional[Embedder]:
    """Return a CLIP embedder, or None when unavailable (no torch/PIL/model —
    e.g. the 32-bit interpreter). Callers treat None as 'visual search off'."""
    try:
        return ClipEmbedder()
    except Exception:
        return None


def clip_embed_and_store(
    api: VaultAPI,
    asset_id: str,
    image_path: str,
    embedder: Optional[ClipEmbedder] = None,
) -> bool:
    """Compute + store the CLIP image vector for an asset. False if it can't
    (no embedder, unreadable image, or unknown asset)."""
    embedder = embedder or get_clip_embedder()
    if embedder is None:
        return False
    try:
        vec = embedder.embed_image(image_path)
    except Exception:
        return False
    with closing(sqlite3.connect(api.db_path)) as conn:
        cur = conn.execute(
            "UPDATE assets SET image_embeddings = ? WHERE id = ?",
            (json.dumps(vec), asset_id),
        )
        conn.commit()
        return cur.rowcount > 0


def _rank_image_vectors(
    api: VaultAPI,
    qvec: List[float],
    top_k: int,
    exclude_id: Optional[str] = None,
    min_score: float = 0.0,
) -> List[Dict[str, Any]]:
    """Cosine-rank every asset with a stored CLIP vector against qvec."""
    with closing(sqlite3.connect(api.db_path)) as conn:
        rows = conn.execute(
            "SELECT id, path, tags, source, rating, image_embeddings "
            "FROM assets WHERE image_embeddings IS NOT NULL"
        ).fetchall()

    scored: List[Dict[str, Any]] = []
    for asset_id, path, tags, source, rating, emb in rows:
        if asset_id == exclude_id:
            continue
        try:
            vec = json.loads(emb)
        except (TypeError, json.JSONDecodeError):
            continue
        if len(vec) != len(qvec):
            continue
        score = cosine(qvec, vec)
        if score < min_score:
            continue
        scored.append({
            "id": asset_id, "score": score,
            "tags": json.loads(tags) if tags else [],
            "path": path, "source": source, "rating": rating,
        })
    scored.sort(key=lambda d: d["score"], reverse=True)
    return scored[:top_k]


def visual_search(
    api: VaultAPI,
    query_text: str,
    top_k: int = 24,
    embedder: Optional[ClipEmbedder] = None,
    min_score: float = 0.0,
) -> List[Dict[str, Any]]:
    """Rank images by CLIP similarity to a TEXT query (text->image search)."""
    embedder = embedder or get_clip_embedder()
    if embedder is None:
        return []
    qvec = embedder.embed_text(query_text)
    return _rank_image_vectors(api, qvec, top_k, min_score=min_score)


def find_similar_images(
    api: VaultAPI,
    asset_id: str,
    top_k: int = 12,
) -> List[Dict[str, Any]]:
    """Rank images visually similar to an existing image asset (image->image).

    Uses the asset's already-stored CLIP vector, so no model load is needed.
    """
    with closing(sqlite3.connect(api.db_path)) as conn:
        row = conn.execute(
            "SELECT image_embeddings FROM assets WHERE id = ?", (asset_id,)
        ).fetchone()
    if not row or not row[0]:
        return []
    try:
        qvec = json.loads(row[0])
    except (TypeError, json.JSONDecodeError):
        return []
    return _rank_image_vectors(api, qvec, top_k, exclude_id=asset_id)


def clip_reindex_images(
    api: VaultAPI,
    embedder: Optional[ClipEmbedder] = None,
) -> int:
    """(Re)compute CLIP vectors for every image asset with a file on disk."""
    embedder = embedder or get_clip_embedder()
    if embedder is None:
        return 0
    with closing(sqlite3.connect(api.db_path)) as conn:
        rows = conn.execute(
            "SELECT id, path FROM assets WHERE type = 'image'"
        ).fetchall()
    n = 0
    for asset_id, path in rows:
        if path and clip_embed_and_store(api, asset_id, path, embedder=embedder):
            n += 1
    return n
