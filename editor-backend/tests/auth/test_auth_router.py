"""Tests for auth router endpoints."""

from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import status
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.auth.config import ALGORITHM, AUTH_COOKIE_NAME, SECRET_KEY
from src.auth.dependencies import get_current_user, require_admin
from src.auth.models import InviteCode, User
from src.auth.utils import create_user_access_token
from src.main import create_app
from test_support.test_data.scenarios import DatabaseScenario


def _auth_headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_user_access_token(user, timedelta(minutes=30))}"}


class TestTokenAndSessionAuth:
    def test_login_sets_httponly_cookie_and_returns_bearer_token(
        self, client: TestClient, sample_scenario: DatabaseScenario
    ):
        client.base_url = "https://testserver"
        response = client.post("/token", data={"username": "admin", "password": "123"})
        assert response.status_code == status.HTTP_200_OK
        token_data = response.json()
        assert "access_token" in token_data
        assert token_data["token_type"] == "bearer"

        set_cookie = response.headers.get("set-cookie", "")
        assert f"{AUTH_COOKIE_NAME}=" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "SameSite=lax" in set_cookie
        assert "Secure" in set_cookie

        # Cookie alone authenticates GET /users/me without an Authorization header.
        me_cookie = client.get("/users/me")
        assert me_cookie.status_code == status.HTTP_200_OK
        assert me_cookie.json()["userName"] == "admin"

        # Bearer header also works with no cookies.
        client.cookies.clear()
        me_bearer = client.get("/users/me", headers={"Authorization": f"Bearer {token_data['access_token']}"})
        assert me_bearer.status_code == status.HTTP_200_OK
        assert me_bearer.json()["userName"] == "admin"

    def test_wrong_password_and_unknown_user_both_return_401(
        self, client: TestClient, sample_scenario: DatabaseScenario
    ):
        wrong_pw = client.post("/token", data={"username": "user", "password": "wrong_password"})
        unknown_user = client.post("/token", data={"username": "no_such_user", "password": "123"})
        assert wrong_pw.status_code == status.HTTP_401_UNAUTHORIZED
        assert unknown_user.status_code == status.HTTP_401_UNAUTHORIZED
        assert wrong_pw.json()["detail"] == unknown_user.json()["detail"]

    def test_logout_bumps_token_version_and_invalidates_existing_tokens(
        self, client: TestClient, sample_scenario: DatabaseScenario, test_db: Session
    ):
        client.base_url = "https://testserver"
        login = client.post("/token", data={"username": "user", "password": "456"})
        assert login.status_code == status.HTTP_200_OK
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        assert client.get("/users/me", headers=headers).status_code == status.HTTP_200_OK

        logout = client.post("/logout")
        assert logout.status_code == status.HTTP_204_NO_CONTENT
        assert f"{AUTH_COOKIE_NAME}=" in logout.headers.get("set-cookie", "")

        # Previously minted Bearer token is now rejected due to token_version bump.
        assert client.get("/users/me", headers=headers).status_code == status.HTTP_401_UNAUTHORIZED
        # Cookie session is also gone.
        assert client.get("/users/me").status_code == status.HTTP_401_UNAUTHORIZED

        user = test_db.execute(select(User).where(User.user_name == "user")).scalar_one()
        assert user.token_version == 2

    def test_token_without_version_or_for_deleted_user_returns_401(
        self, client: TestClient, sample_scenario: DatabaseScenario, test_db: Session
    ):
        user = sample_scenario.users["user"]
        legacy_token = jwt.encode(
            {"sub": str(user.user_id), "exp": datetime.now(UTC) + timedelta(minutes=30)},
            SECRET_KEY,
            algorithm=ALGORITHM,
        )
        assert (
            client.get("/users/me", headers={"Authorization": f"Bearer {legacy_token}"}).status_code
            == status.HTTP_401_UNAUTHORIZED
        )

        valid_headers = _auth_headers(user)
        test_db.delete(user)
        test_db.commit()
        assert client.get("/users/me", headers=valid_headers).status_code == status.HTTP_401_UNAUTHORIZED


class TestInviteCodesAndRegistration:
    def test_non_admin_cannot_manage_invite_codes(self, client: TestClient, sample_scenario: DatabaseScenario):
        headers = _auth_headers(sample_scenario.users["user"])
        assert client.post("/invite-codes", json={}, headers=headers).status_code == status.HTTP_403_FORBIDDEN
        assert client.get("/invite-codes", headers=headers).status_code == status.HTTP_403_FORBIDDEN

    def test_register_consumes_single_use_invite_and_sets_auth_cookie(
        self, client: TestClient, sample_scenario: DatabaseScenario, test_db: Session
    ):
        client.base_url = "https://testserver"
        admin_headers = _auth_headers(sample_scenario.users["admin"])
        minted = client.post("/invite-codes", json={"note": "For Alice", "maxUses": 1}, headers=admin_headers)
        assert minted.status_code == status.HTTP_201_CREATED
        minted_data = minted.json()
        raw_code = minted_data["code"]
        assert raw_code.startswith(minted_data["codePrefix"])

        # Stored hashed in DB, not plaintext.
        stored = test_db.execute(
            select(InviteCode).where(InviteCode.invite_code_id == minted_data["inviteCodeId"])
        ).scalar_one()
        assert stored.code_hash != raw_code

        # Registering with the valid code creates a regular user and sets the auth cookie.
        reg = client.post(
            "/register",
            json={"userName": "alice", "userPassword": "secret", "inviteCode": raw_code},
        )
        assert reg.status_code == status.HTTP_200_OK
        assert reg.json()["userName"] == "alice"
        assert reg.json()["userType"] == "user"
        assert client.get("/users/me").json()["userName"] == "alice"

        # Already-logged-in user cannot call /register.
        while_logged_in = client.post(
            "/register",
            json={"userName": "alice2", "userPassword": "secret", "inviteCode": raw_code},
        )
        assert while_logged_in.status_code == status.HTTP_401_UNAUTHORIZED

        # Stale/invalid auth cookie does not block registering a new account.
        stale_invite = client.post("/invite-codes", json={"maxUses": 1}, headers=admin_headers)
        assert stale_invite.status_code == status.HTTP_201_CREATED
        client.cookies.clear()
        client.cookies.set(AUTH_COOKIE_NAME, "not-a-valid-jwt")
        reg_with_stale_cookie = client.post(
            "/register",
            json={"userName": "carol", "userPassword": "secret", "inviteCode": stale_invite.json()["code"]},
        )
        assert reg_with_stale_cookie.status_code == status.HTTP_200_OK
        assert client.get("/users/me").json()["userName"] == "carol"

        # Exhausted single-use code is rejected after logging out.
        client.cookies.clear()
        reused = client.post(
            "/register",
            json={"userName": "bob", "userPassword": "secret", "inviteCode": raw_code},
        )
        assert reused.status_code == status.HTTP_400_BAD_REQUEST

    def test_duplicate_username_does_not_consume_invite_code(
        self, client: TestClient, sample_scenario: DatabaseScenario
    ):
        admin_headers = _auth_headers(sample_scenario.users["admin"])
        minted = client.post("/invite-codes", json={"maxUses": 1}, headers=admin_headers)
        raw_code = minted.json()["code"]

        dup = client.post(
            "/register",
            json={"userName": "user", "userPassword": "pwd", "inviteCode": raw_code},
        )
        assert dup.status_code == status.HTTP_409_CONFLICT

        # Code is still usable because the transaction rolled back.
        ok = client.post(
            "/register",
            json={"userName": "fresh_user", "userPassword": "pwd", "inviteCode": raw_code},
        )
        assert ok.status_code == status.HTTP_200_OK

    def test_invalid_expired_and_revoked_invite_codes_rejected(
        self, client: TestClient, sample_scenario: DatabaseScenario
    ):
        admin_headers = _auth_headers(sample_scenario.users["admin"])

        # Bogus code
        assert (
            client.post(
                "/register",
                json={"userName": "newbie1", "userPassword": "pwd", "inviteCode": "not-a-real-code"},
            ).status_code
            == status.HTTP_400_BAD_REQUEST
        )

        # Expired code
        expired_resp = client.post(
            "/invite-codes",
            json={"expiresAt": (datetime.now(UTC) - timedelta(minutes=5)).isoformat()},
            headers=admin_headers,
        )
        assert expired_resp.status_code == status.HTTP_201_CREATED
        assert (
            client.post(
                "/register",
                json={"userName": "newbie2", "userPassword": "pwd", "inviteCode": expired_resp.json()["code"]},
            ).status_code
            == status.HTTP_400_BAD_REQUEST
        )

        # Revoked code
        revokable = client.post("/invite-codes", json={"maxUses": 5}, headers=admin_headers)
        assert revokable.status_code == status.HTTP_201_CREATED
        code_id = revokable.json()["inviteCodeId"]
        raw_code = revokable.json()["code"]

        revoked = client.delete(f"/invite-codes/{code_id}", headers=admin_headers)
        assert revoked.status_code == status.HTTP_200_OK
        assert revoked.json()["revokedAt"] is not None

        assert (
            client.post(
                "/register",
                json={"userName": "newbie3", "userPassword": "pwd", "inviteCode": raw_code},
            ).status_code
            == status.HTTP_400_BAD_REQUEST
        )

        listed = client.get("/invite-codes", headers=admin_headers)
        assert listed.status_code == status.HTTP_200_OK
        assert len(listed.json()) == 2


def test_all_non_public_routes_require_authentication() -> None:
    public_routes = {
        ("GET", "/healthz"),
        ("POST", "/token"),
        ("POST", "/logout"),
        ("POST", "/register"),
    }

    def iter_routes(routes: Sequence[object], prefix: str = "") -> Iterator[tuple[str, APIRoute]]:
        for route in routes:
            original_router = getattr(route, "original_router", None)
            if original_router is not None:
                include_context = getattr(route, "include_context", None)
                route_prefix = prefix + getattr(include_context, "prefix", "")
                yield from iter_routes(original_router.routes, route_prefix)
            elif isinstance(route, APIRoute):
                yield prefix + route.path, route

    def has_auth(dependant: Dependant) -> bool:
        if dependant.call in (get_current_user, require_admin):
            return True
        return any(has_auth(sub) for sub in dependant.dependencies)

    app = create_app(enable_docs=False)
    unauthenticated = {
        (method, path)
        for path, route in iter_routes(app.routes)
        if not has_auth(route.dependant)
        for method in (route.methods or ())
    }
    assert unauthenticated == public_routes
