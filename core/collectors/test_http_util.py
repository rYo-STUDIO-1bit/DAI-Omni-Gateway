#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for collectors/http_util.py. No real network; sleep is injected."""

import random
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).parent))
import http_util as hu  # noqa: E402


class FakeResp:
    def __init__(self, status_code=200, headers=None, content=b"ok"):
        self.status_code = status_code
        self.headers = headers or {}
        self.content = content


class FakeSession:
    """Replays a scripted list of outcomes; each is a FakeResp or an Exception."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def request(self, method, url, **kwargs):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def delays():
    """Capture sleep() durations instead of sleeping."""
    captured = []
    return captured, (lambda d: captured.append(d))


def _rng():
    return random.Random(0)  # deterministic jitter


# --- success / no-retry -----------------------------------------------------

def test_success_first_try(delays):
    captured, sleep = delays
    sess = FakeSession([FakeResp(200)])
    r = hu.request_with_retry("GET", "u", session=sess, sleep=sleep, rng=_rng())
    assert r.status_code == 200
    assert sess.calls == 1
    assert captured == []  # never slept


def test_non_retry_status_returned_immediately(delays):
    captured, sleep = delays
    sess = FakeSession([FakeResp(404)])
    r = hu.request_with_retry("GET", "u", session=sess, sleep=sleep, rng=_rng())
    assert r.status_code == 404
    assert sess.calls == 1


# --- retry then succeed -----------------------------------------------------

def test_retries_on_429_then_succeeds(delays):
    captured, sleep = delays
    sess = FakeSession([FakeResp(429), FakeResp(503), FakeResp(200)])
    r = hu.request_with_retry("GET", "u", session=sess, sleep=sleep, rng=_rng())
    assert r.status_code == 200
    assert sess.calls == 3
    assert len(captured) == 2  # slept before each retry


def test_retries_on_network_error_then_succeeds(delays):
    captured, sleep = delays
    sess = FakeSession([requests.ConnectionError("boom"), FakeResp(200)])
    r = hu.request_with_retry("GET", "u", session=sess, sleep=sleep, rng=_rng())
    assert r.status_code == 200
    assert sess.calls == 2


# --- exhaustion -------------------------------------------------------------

def test_exhausted_status_returns_last_response(delays):
    captured, sleep = delays
    sess = FakeSession([FakeResp(503)] * 3)
    r = hu.request_with_retry("GET", "u", session=sess, max_retries=2,
                              sleep=sleep, rng=_rng())
    assert r.status_code == 503
    assert sess.calls == 3          # 1 + 2 retries
    assert len(captured) == 2


def test_exhausted_network_raises(delays):
    captured, sleep = delays
    sess = FakeSession([requests.Timeout("t")] * 3)
    with pytest.raises(hu.RetryError):
        hu.request_with_retry("GET", "u", session=sess, max_retries=2,
                              sleep=sleep, rng=_rng())
    assert sess.calls == 3


# --- backoff + Retry-After --------------------------------------------------

def test_backoff_grows(delays):
    captured, sleep = delays
    sess = FakeSession([FakeResp(500)] * 4)
    hu.request_with_retry("GET", "u", session=sess, max_retries=3,
                          base_delay=1.0, sleep=sleep, rng=random.Random(0))
    # exponential: each subsequent base term doubles -> non-decreasing delays
    assert captured == sorted(captured)
    assert captured[-1] > captured[0]


def test_retry_after_header_respected(delays):
    captured, sleep = delays
    sess = FakeSession([FakeResp(429, headers={"Retry-After": "5"}), FakeResp(200)])
    hu.request_with_retry("GET", "u", session=sess, base_delay=1.0,
                          max_delay=30.0, sleep=sleep, rng=_rng())
    assert captured == [5.0]


def test_retry_after_capped_by_max_delay(delays):
    captured, sleep = delays
    sess = FakeSession([FakeResp(429, headers={"Retry-After": "999"}), FakeResp(200)])
    hu.request_with_retry("GET", "u", session=sess, max_delay=10.0,
                          sleep=sleep, rng=_rng())
    assert captured == [10.0]


# --- validation -------------------------------------------------------------

@pytest.mark.parametrize("content,ct,ok", [
    (b"\xff\xd8\xff\xe0jpeg", "image/jpeg", True),
    (b"\x89PNG\r\n\x1a\n....", "", True),
    (b"RIFF\x00\x00\x00\x00WEBP", "", True),
    (b"", "image/png", False),
    (b"<html>error</html>", "text/html", False),
    (b'{"error":"nope"}', "application/json", False),
    (b"plain text", "text/plain", False),
])
def test_looks_like_image(content, ct, ok):
    assert hu.looks_like_image(content, ct) is ok


def test_download_file_writes_valid(tmp_path, delays):
    captured, sleep = delays
    sess = FakeSession([FakeResp(200, {"Content-Type": "image/png"},
                                 b"\x89PNG\r\n\x1a\nDATA")])
    dest = tmp_path / "sub" / "img.png"
    assert hu.download_file("u", dest, session=sess, validate_image=True,
                            sleep=sleep, rng=_rng()) is True
    assert dest.read_bytes().startswith(b"\x89PNG")


def test_download_file_rejects_html(tmp_path, delays):
    captured, sleep = delays
    sess = FakeSession([FakeResp(200, {"Content-Type": "text/html"},
                                 b"<html>nope</html>")])
    dest = tmp_path / "img.jpg"
    assert hu.download_file("u", dest, session=sess, validate_image=True,
                            sleep=sleep, rng=_rng()) is False
    assert not dest.exists()
