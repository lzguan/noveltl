from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from src.config import reader_settings
from src.models import ReaderAdmin, ReaderPartner, ReaderPartnerKey
from src.ratelimit import SlidingWindowRateLimiter

ADMIN_USERNAME = "ratelimit-admin"
ADMIN_PASSWORD = "ratelimit-secret-password"
ADMIN_SECRET = "ratelimit-admin-hmac-secret-1234567890"


def test_sliding_window_rate_limiter_enforces_limit_and_recovers() -> None:
    now = 100.0
    limiter = SlidingWindowRateLimiter(window_seconds=60.0, clock=lambda: now)

    assert limiter.check_and_record("client-a", 2) is None
    now = 110.0
    assert limiter.check_and_record("client-a", 2) is None

    now = 120.0
    retry_after = limiter.check_and_record("client-a", 2)
    assert retry_after == 40
    # Independent key is unaffected
    assert limiter.check_and_record("client-b", 2) is None

    # After the first hit expires at 160.0, client-a is allowed again
    now = 160.0
    assert limiter.check_and_record("client-a", 2) is None

    # limit <= 0 disables rate limiting
    assert limiter.check_and_record("client-a", 0) is None


def test_feedback_endpoint_rate_limit_keyed_by_client_hash(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    create_partner_with_key: Callable[[str], tuple[ReaderPartner, ReaderPartnerKey, str]],
) -> None:
    monkeypatch.setattr(reader_settings, "READER_FEEDBACK_RATE_LIMIT_PER_MINUTE", 2)
    _, _, raw_key = create_partner_with_key("Rate Limit Studio")
    sync_resp = client.post(
        "/ingest/novels/rl-ext-1/sync",
        headers={"Authorization": f"Bearer {raw_key}"},
        json={
            "novel": {"title": "Rate Limit Novel", "languageCode": "en"},
            "upserts": [{"chapterNum": 1, "title": "Ch 1", "body": "Hello world."}],
        },
    )
    assert sync_resp.status_code == 200
    novel_id = str(sync_resp.json()["novelId"])

    headers_a = {"X-Forwarded-For": "203.0.113.10", "User-Agent": "ReaderA/1.0"}
    headers_b = {"X-Forwarded-For": "203.0.113.11", "User-Agent": "ReaderA/1.0"}

    for _ in range(2):
        ok = client.post(
            f"/novels/{novel_id}/chapters/1/feedback",
            json={"kind": "reaction", "emoji": "love"},
            headers=headers_a,
        )
        assert ok.status_code == 201

    blocked = client.post(
        f"/novels/{novel_id}/chapters/1/feedback",
        json={"kind": "reaction", "emoji": "funny"},
        headers=headers_a,
    )
    assert blocked.status_code == 429
    assert blocked.headers.get("cache-control") == "no-store"
    retry_after = blocked.headers.get("retry-after")
    assert retry_after is not None and int(retry_after) >= 1

    # Different client_hash still succeeds
    other = client.post(
        f"/novels/{novel_id}/chapters/1/feedback",
        json={"kind": "reaction", "emoji": "love"},
        headers=headers_b,
    )
    assert other.status_code == 201


def test_admin_login_rate_limit_keyed_by_client_ip(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    create_admin: Callable[[str, str], ReaderAdmin],
) -> None:
    create_admin(ADMIN_USERNAME, ADMIN_PASSWORD)
    monkeypatch.setattr(reader_settings, "READER_ADMIN_SECRET", ADMIN_SECRET)
    monkeypatch.setattr(reader_settings, "READER_LOGIN_RATE_LIMIT_PER_MINUTE", 2)

    for _ in range(2):
        resp = client.post(
            "/admin/login",
            json={"username": ADMIN_USERNAME, "password": "wrong-password"},
            headers={"X-Forwarded-For": "198.51.100.20"},
        )
        assert resp.status_code == 401

    blocked = client.post(
        "/admin/login",
        json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        headers={"X-Forwarded-For": "198.51.100.20"},
    )
    assert blocked.status_code == 429
    assert blocked.headers.get("cache-control") == "no-store"
    retry_after = blocked.headers.get("retry-after")
    assert retry_after is not None and int(retry_after) >= 1

    # Different client IP is not blocked
    other_ip = client.post(
        "/admin/login",
        json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        headers={"X-Forwarded-For": "198.51.100.21"},
    )
    assert other_ip.status_code == 200
