#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Shared HTTP helpers for collectors: retry with exponential backoff + jitter,
Retry-After support, and lightweight download validation.

`sleep` and `rng` are injectable so tests run instantly and deterministically.
"""

import random
import time
from pathlib import Path
from typing import Callable, Optional, Set

import requests

# Transient statuses worth retrying (429 = rate limited; 5xx = server side).
RETRY_STATUS: Set[int] = {429, 500, 502, 503, 504}

# Magic-byte signatures for common image formats.
_IMAGE_MAGIC = (
    b"\xff\xd8\xff",            # JPEG
    b"\x89PNG\r\n\x1a\n",       # PNG
    b"GIF87a", b"GIF89a",       # GIF
    b"BM",                       # BMP
)


class RetryError(Exception):
    """Raised when all retries are exhausted with no usable response."""


def _retry_delay(
    resp: Optional[requests.Response],
    attempt: int,
    base_delay: float,
    max_delay: float,
    rng: random.Random,
) -> float:
    """Seconds to wait before the next attempt.

    Honors a numeric Retry-After header when present, else exponential backoff
    (base * 2**attempt) capped at max_delay, plus up to `base` of jitter.
    """
    if resp is not None:
        retry_after = resp.headers.get("Retry-After")
        if retry_after:
            try:
                return min(float(retry_after), max_delay)
            except (TypeError, ValueError):
                pass
    backoff = min(max_delay, base_delay * (2 ** attempt))
    return backoff + rng.uniform(0.0, base_delay)


def request_with_retry(
    method: str,
    url: str,
    *,
    session: Optional[requests.Session] = None,
    max_retries: int = 4,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    timeout: float = 10.0,
    retry_status: Set[int] = RETRY_STATUS,
    sleep: Callable[[float], None] = time.sleep,
    rng: Optional[random.Random] = None,
    **kwargs,
) -> requests.Response:
    """HTTP request that retries transient failures.

    Retries on connection/timeout errors and on `retry_status` codes, backing
    off between attempts. Total attempts = max_retries + 1.

    Returns the final Response (even if its status is still in retry_status —
    the caller inspects status_code). Raises RetryError only when every attempt
    failed at the network layer (no response object at all).
    """
    sess = session or requests
    rng = rng or random.Random()
    last_exc: Optional[BaseException] = None

    for attempt in range(max_retries + 1):
        resp: Optional[requests.Response] = None
        try:
            resp = sess.request(method, url, timeout=timeout, **kwargs)
        except requests.RequestException as exc:
            last_exc = exc
        else:
            if resp.status_code not in retry_status:
                return resp
            last_exc = RetryError(f"HTTP {resp.status_code}")

        if attempt >= max_retries:
            if resp is not None:
                return resp
            raise RetryError(str(last_exc)) from last_exc

        sleep(_retry_delay(resp, attempt, base_delay, max_delay, rng))

    # Unreachable, but keeps type-checkers happy.
    raise RetryError(str(last_exc))


def looks_like_image(content: bytes, content_type: str = "") -> bool:
    """Heuristic: is `content` a real image (not empty / HTML / JSON error)?"""
    if not content:
        return False
    ct = (content_type or "").lower()
    if ct.startswith("text/") or "html" in ct or "json" in ct:
        return False
    if content[:1] in (b"<", b"{"):  # HTML / JSON error body
        return False
    if ct.startswith("image/"):
        return True
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":  # WEBP
        return True
    return content.startswith(_IMAGE_MAGIC)


def download_file(
    url: str,
    dest: Path,
    *,
    session: Optional[requests.Session] = None,
    validate_image: bool = False,
    sleep: Callable[[float], None] = time.sleep,
    rng: Optional[random.Random] = None,
    timeout: float = 30.0,
    **kwargs,
) -> bool:
    """Download `url` to `dest` with retry. Returns True on success.

    When `validate_image`, the body is rejected (no file written) unless it
    looks like a real image.
    """
    resp = request_with_retry(
        "GET", url, session=session, sleep=sleep, rng=rng, timeout=timeout, **kwargs
    )
    if resp.status_code != 200:
        return False

    content = resp.content
    if validate_image and not looks_like_image(
        content, resp.headers.get("Content-Type", "")
    ):
        return False

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    return True
