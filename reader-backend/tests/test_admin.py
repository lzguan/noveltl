import asyncio
import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from scripts import manage_admins
from src.admin.auth import (
    DUMMY_PASSWORD_HASH,
    create_admin_token,
    hash_admin_password,
    hash_admin_password_async,
    verify_admin_password,
    verify_admin_password_async,
    verify_admin_token,
)
from src.config import reader_settings
from src.models import ReaderAdmin

ADMIN_USERNAME = "operator"
ADMIN_PASSWORD = "correct-horse-battery-staple"
ADMIN_SECRET = "test-admin-hmac-secret-0123456789"


@pytest.fixture
def configured_admin(
    monkeypatch: pytest.MonkeyPatch,
    create_admin: Callable[[str, str], ReaderAdmin],
) -> ReaderAdmin:
    monkeypatch.setattr(reader_settings, "READER_ADMIN_SECRET", ADMIN_SECRET)
    monkeypatch.setattr(reader_settings, "READER_ADMIN_TOKEN_TTL_SECONDS", 3600)
    return create_admin(ADMIN_USERNAME, ADMIN_PASSWORD)


def _login_headers(
    client: TestClient,
    username: str = ADMIN_USERNAME,
    password: str = ADMIN_PASSWORD,
) -> dict[str, str]:
    resp = client.post(
        "/admin/login",
        json={"username": username, "password": password},
    )
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    assert body["accessToken"]
    assert body["expiresAt"]
    return {"Authorization": f"Bearer {body['accessToken']}"}


def test_password_hashing() -> None:
    stored = hash_admin_password("secret-pw")
    assert stored.startswith("scrypt$")
    assert verify_admin_password("secret-pw", stored) is True
    assert verify_admin_password("wrong-pw", stored) is False
    assert verify_admin_password("secret-pw", "invalid-format") is False
    assert verify_admin_password("secret-pw", "scrypt$not-base64!$also-bad!") is False


@pytest.mark.asyncio
async def test_async_password_hashing_and_dummy_hash() -> None:
    stored = await hash_admin_password_async("async-secret-pw")
    assert stored.startswith("scrypt$")
    assert await verify_admin_password_async("async-secret-pw", stored) is True
    assert await verify_admin_password_async("wrong-pw", stored) is False
    assert await verify_admin_password_async("any-pw", DUMMY_PASSWORD_HASH) is False


@pytest.mark.asyncio
async def test_manage_admins_lifecycle_and_errors(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with async_session_factory() as db:
        alice = await manage_admins.create_admin(db, "alice", "initial-pw")
        assert alice.username == "alice"
        assert alice.token_version == 1
        assert alice.disabled_at is None
        assert verify_admin_password("initial-pw", alice.password_hash) is True

        with pytest.raises(ValueError, match="Admin already exists: alice"):
            await manage_admins.create_admin(db, "alice", "other-pw")

        for invalid_username in (
            "",
            "   ",
            "ab",
            "a" * 65,
            "  alice  ",
            "alice ",
            "alice bob",
            "alice\n",
            "alice\x00",
            "alice!",
        ):
            with pytest.raises(ValueError, match="Invalid username"):
                await manage_admins.create_admin(db, invalid_username, "pw")

        with pytest.raises(ValueError, match="Password must not be empty"):
            await manage_admins.create_admin(db, "admin_1", "")

        admin_1 = await manage_admins.create_admin(db, "admin_1", "admin1-pw")
        ops_bot = await manage_admins.create_admin(db, "ops-bot@example.com", "ops-pw")
        listed = await manage_admins.list_admins(db)
        assert [admin.username for admin in listed] == ["alice", "admin_1", "ops-bot@example.com"]
        assert admin_1.token_version == 1
        assert ops_bot.token_version == 1

        rotated = await manage_admins.set_admin_password(db, "alice", "rotated-pw")
        assert rotated.token_version == 2
        assert verify_admin_password("rotated-pw", rotated.password_hash) is True
        assert verify_admin_password("initial-pw", rotated.password_hash) is False

        disabled = await manage_admins.disable_admin(db, "alice")
        assert disabled.disabled_at is not None
        assert disabled.token_version == 3

        # Disabling an already-disabled admin is idempotent
        disabled_again = await manage_admins.disable_admin(db, "alice")
        assert disabled_again.disabled_at == disabled.disabled_at
        assert disabled_again.token_version == 3

        enabled = await manage_admins.enable_admin(db, "alice")
        assert enabled.disabled_at is None
        assert enabled.token_version == 3

        with pytest.raises(ValueError, match="Admin not found: ghost"):
            await manage_admins.set_admin_password(db, "ghost", "new-pw")
        with pytest.raises(ValueError, match="Admin not found: ghost"):
            await manage_admins.disable_admin(db, "ghost")
        with pytest.raises(ValueError, match="Admin not found: ghost"):
            await manage_admins.enable_admin(db, "ghost")


def test_manage_admins_cli_entrypoint(
    async_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(manage_admins, "AsyncSessionLocal", async_session_factory)

    assert manage_admins.main(["create-admin", "--username", "cli-admin", "--password", "pw1"]) == 0
    out = capsys.readouterr().out
    assert "username=cli-admin" in out
    assert "token_version=1" in out
    assert "pw1" not in out

    # Duplicate fails with exit code 1
    assert manage_admins.main(["create-admin", "--username", "cli-admin", "--password", "pw2"]) == 1
    assert "Admin already exists" in capsys.readouterr().err

    # Interactive prompt mismatch fails before modifying DB
    prompts = iter(["new-pw", "different-pw"])
    monkeypatch.setattr(manage_admins.getpass, "getpass", lambda _prompt: next(prompts))
    assert manage_admins.main(["set-password", "--username", "cli-admin"]) == 1
    assert "Passwords do not match" in capsys.readouterr().err

    # Interactive prompt match rotates password and bumps token_version
    prompts = iter(["new-pw", "new-pw"])
    monkeypatch.setattr(manage_admins.getpass, "getpass", lambda _prompt: next(prompts))
    assert manage_admins.main(["set-password", "--username", "cli-admin"]) == 0
    assert "token_version=2" in capsys.readouterr().out

    assert manage_admins.main(["disable-admin", "--username", "cli-admin"]) == 0
    assert "token_version=3" in capsys.readouterr().out

    assert manage_admins.main(["list-admins"]) == 0
    listed_out = capsys.readouterr().out
    assert "username=cli-admin" in listed_out
    assert "status=disabled" in listed_out
    assert "scrypt$" not in listed_out

    assert manage_admins.main(["enable-admin", "--username", "cli-admin"]) == 0
    assert "enabled" in capsys.readouterr().out


def test_admin_token_verification_and_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reader_settings, "READER_ADMIN_SECRET", ADMIN_SECRET)
    monkeypatch.setattr(reader_settings, "READER_ADMIN_TOKEN_TTL_SECONDS", 3600)
    admin = ReaderAdmin(
        admin_id=uuid.uuid4(),
        username=ADMIN_USERNAME,
        password_hash="scrypt$unused$unused",
        token_version=2,
    )
    token, _ = create_admin_token(admin)
    claims = verify_admin_token(token)
    assert claims is not None
    assert claims.admin_id == admin.admin_id
    assert claims.username == ADMIN_USERNAME
    assert claims.token_version == 2
    assert verify_admin_token(f"{token}tampered") is None
    assert verify_admin_token("malformed") is None
    assert verify_admin_token("café.sig") is None

    # Different secret invalidates token
    monkeypatch.setattr(reader_settings, "READER_ADMIN_SECRET", "different-secret")
    assert verify_admin_token(token) is None

    # Blank secret invalidates token
    monkeypatch.setattr(reader_settings, "READER_ADMIN_SECRET", "   ")
    assert verify_admin_token(token) is None

    # Expired token rejected
    monkeypatch.setattr(reader_settings, "READER_ADMIN_SECRET", ADMIN_SECRET)
    monkeypatch.setattr(reader_settings, "READER_ADMIN_TOKEN_TTL_SECONDS", -10)
    expired_token, _ = create_admin_token(admin)
    assert verify_admin_token(expired_token) is None


def test_admin_unconfigured_returns_503(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    create_admin: Callable[[str, str], ReaderAdmin],
) -> None:
    create_admin(ADMIN_USERNAME, ADMIN_PASSWORD)
    monkeypatch.setattr(reader_settings, "READER_ADMIN_SECRET", "")

    login_resp = client.post("/admin/login", json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD})
    assert login_resp.status_code == 503
    assert login_resp.headers.get("cache-control") == "no-store"

    partners_resp = client.get("/admin/partners")
    assert partners_resp.status_code == 503
    assert partners_resp.headers.get("cache-control") == "no-store"

    monkeypatch.setattr(reader_settings, "READER_ADMIN_SECRET", "   ")
    assert client.post("/admin/login", json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD}).status_code == 503


def test_admin_login_with_zero_admins_returns_401(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reader_settings, "READER_ADMIN_SECRET", ADMIN_SECRET)
    monkeypatch.setattr(reader_settings, "READER_ADMIN_TOKEN_TTL_SECONDS", 3600)

    login_resp = client.post("/admin/login", json={"username": "admin", "password": "pw"})
    assert login_resp.status_code == 401
    assert login_resp.headers.get("cache-control") == "no-store"

    partners_resp = client.get("/admin/partners")
    assert partners_resp.status_code == 401
    assert partners_resp.headers.get("cache-control") == "no-store"


def test_admin_auth_rejects_bad_credentials_and_tokens(
    client: TestClient,
    configured_admin: ReaderAdmin,
) -> None:
    _ = configured_admin

    bad_pw = client.post("/admin/login", json={"username": ADMIN_USERNAME, "password": "wrong"})
    assert bad_pw.status_code == 401
    assert bad_pw.headers.get("cache-control") == "no-store"

    bad_user = client.post("/admin/login", json={"username": "other", "password": ADMIN_PASSWORD})
    assert bad_user.status_code == 401

    padded_user = client.post("/admin/login", json={"username": f" {ADMIN_USERNAME} ", "password": ADMIN_PASSWORD})
    assert padded_user.status_code == 401

    no_auth = client.get("/admin/partners")
    assert no_auth.status_code == 401
    assert no_auth.headers.get("cache-control") == "no-store"

    bad_token = client.get("/admin/partners", headers={"Authorization": "Bearer invalid.token"})
    assert bad_token.status_code == 401
    assert bad_token.headers.get("cache-control") == "no-store"


def test_multi_admin_disable_and_password_rotation_invalidation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    create_admin: Callable[[str, str], ReaderAdmin],
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    monkeypatch.setattr(reader_settings, "READER_ADMIN_SECRET", ADMIN_SECRET)
    monkeypatch.setattr(reader_settings, "READER_ADMIN_TOKEN_TTL_SECONDS", 3600)
    create_admin("operator-a", "pw-a-1")
    create_admin("operator-b", "pw-b-1")

    headers_a1 = _login_headers(client, "operator-a", "pw-a-1")
    headers_b = _login_headers(client, "operator-b", "pw-b-1")
    assert client.get("/admin/partners", headers=headers_a1).status_code == 200
    assert client.get("/admin/partners", headers=headers_b).status_code == 200

    # Password rotation invalidates operator-a's prior token without affecting operator-b
    async def _rotate_a() -> None:
        async with async_session_factory() as db:
            await manage_admins.set_admin_password(db, "operator-a", "pw-a-2")

    asyncio.run(_rotate_a())
    assert client.get("/admin/partners", headers=headers_a1).status_code == 401
    assert client.post("/admin/login", json={"username": "operator-a", "password": "pw-a-1"}).status_code == 401
    assert client.get("/admin/partners", headers=headers_b).status_code == 200

    headers_a2 = _login_headers(client, "operator-a", "pw-a-2")
    assert client.get("/admin/partners", headers=headers_a2).status_code == 200

    # Disabling operator-a invalidates active tokens and blocks login without affecting operator-b
    async def _disable_a() -> None:
        async with async_session_factory() as db:
            await manage_admins.disable_admin(db, "operator-a")

    asyncio.run(_disable_a())
    assert client.get("/admin/partners", headers=headers_a2).status_code == 401
    assert client.post("/admin/login", json={"username": "operator-a", "password": "pw-a-2"}).status_code == 401
    assert client.get("/admin/partners", headers=headers_b).status_code == 200

    # Re-enabling keeps pre-disable tokens invalid, while fresh login succeeds
    async def _enable_a() -> None:
        async with async_session_factory() as db:
            await manage_admins.enable_admin(db, "operator-a")

    asyncio.run(_enable_a())
    assert client.get("/admin/partners", headers=headers_a2).status_code == 401
    headers_a3 = _login_headers(client, "operator-a", "pw-a-2")
    assert client.get("/admin/partners", headers=headers_a3).status_code == 200


def test_admin_partner_key_and_novel_management(
    client: TestClient,
    configured_admin: ReaderAdmin,
) -> None:
    _ = configured_admin
    admin_headers = _login_headers(client)

    # Create partner
    created_partner = client.post("/admin/partners", headers=admin_headers, json={"name": "Studio Alpha"})
    assert created_partner.status_code == 201
    assert created_partner.headers.get("cache-control") == "no-store"
    partner_id = created_partner.json()["partnerId"]
    assert created_partner.json()["name"] == "Studio Alpha"

    # Mint key for partner
    minted = client.post(f"/admin/partners/{partner_id}/keys", headers=admin_headers)
    assert minted.status_code == 201
    assert minted.headers.get("cache-control") == "no-store"
    key_id = minted.json()["keyId"]
    raw_api_key = minted.json()["apiKey"]
    key_prefix = minted.json()["keyPrefix"]
    assert raw_api_key.startswith(key_prefix)

    # Minted key works for ingest and publishes a novel with 2 chapters
    partner_headers = {"Authorization": f"Bearer {raw_api_key}"}
    assert client.get("/ingest/health", headers=partner_headers).status_code == 200

    synced = client.post(
        "/ingest/novels/admin-ext-1/sync",
        headers=partner_headers,
        json={
            "novel": {
                "title": "Managed Novel",
                "author": "Author X",
                "languageCode": "en",
            },
            "upserts": [
                {"chapterNum": 1, "title": "First", "body": "Body 1"},
                {"chapterNum": 2, "title": "Second", "body": "Body 2"},
            ],
        },
    )
    assert synced.status_code == 200
    novel_id = synced.json()["novelId"]

    # List partners includes key summary (without raw apiKey) and novelCount=1
    partners_list = client.get("/admin/partners", headers=admin_headers)
    assert partners_list.status_code == 200
    assert partners_list.headers.get("cache-control") == "no-store"
    partners = partners_list.json()
    assert len(partners) == 1
    assert partners[0]["partnerId"] == partner_id
    assert partners[0]["novelCount"] == 1
    assert len(partners[0]["keys"]) == 1
    assert partners[0]["keys"][0]["keyId"] == key_id
    assert partners[0]["keys"][0]["keyPrefix"] == key_prefix
    assert partners[0]["keys"][0]["revokedAt"] is None
    assert "apiKey" not in partners[0]["keys"][0]

    # Revoke key: ingest immediately returns 401 and partner list shows revokedAt
    revoke_resp = client.delete(f"/admin/keys/{key_id}", headers=admin_headers)
    assert revoke_resp.status_code == 204
    assert revoke_resp.headers.get("cache-control") == "no-store"
    assert client.get("/ingest/health", headers=partner_headers).status_code == 401

    partners_after_revoke = client.get("/admin/partners", headers=admin_headers).json()
    assert partners_after_revoke[0]["keys"][0]["revokedAt"] is not None

    # List novels shows novel metadata, partnerName, chapterCount, and publicUrl
    novels_resp = client.get("/admin/novels", headers=admin_headers)
    assert novels_resp.status_code == 200
    assert novels_resp.headers.get("cache-control") == "no-store"
    novels = novels_resp.json()
    assert len(novels) == 1
    assert novels[0]["novelId"] == novel_id
    assert novels[0]["title"] == "Managed Novel"
    assert novels[0]["author"] == "Author X"
    assert novels[0]["partnerId"] == partner_id
    assert novels[0]["partnerName"] == "Studio Alpha"
    assert novels[0]["chapterCount"] == 2
    assert novels[0]["publicUrl"].endswith(f"/novel/{novel_id}")

    # Delete a single chapter and verify TOC ETag is busted
    toc_before = client.get(f"/novels/{novel_id}/chapters")
    assert toc_before.status_code == 200
    toc_etag_before = toc_before.headers["etag"]

    del_ch = client.delete(f"/admin/novels/{novel_id}/chapters/2", headers=admin_headers)
    assert del_ch.status_code == 204
    assert del_ch.headers.get("cache-control") == "no-store"

    toc_after = client.get(f"/novels/{novel_id}/chapters", headers={"If-None-Match": toc_etag_before})
    assert toc_after.status_code == 200
    assert toc_after.headers["etag"] != toc_etag_before
    assert [c["chapterNum"] for c in toc_after.json()] == [1]

    # Deleting missing chapter returns 404
    assert client.delete(f"/admin/novels/{novel_id}/chapters/2", headers=admin_headers).status_code == 404

    # Delete novel cascades chapters
    del_novel = client.delete(f"/admin/novels/{novel_id}", headers=admin_headers)
    assert del_novel.status_code == 204
    assert client.get(f"/novels/{novel_id}").status_code == 404
    assert client.get(f"/novels/{novel_id}/chapters/1").status_code == 404
    assert client.get("/admin/novels", headers=admin_headers).json() == []

    # 404s for unknown UUIDs
    missing_id = str(uuid.uuid4())
    assert client.post(f"/admin/partners/{missing_id}/keys", headers=admin_headers).status_code == 404
    assert client.delete(f"/admin/keys/{missing_id}", headers=admin_headers).status_code == 404
    assert client.delete(f"/admin/novels/{missing_id}", headers=admin_headers).status_code == 404
