import asyncio
import uuid
from datetime import timedelta

import pytest
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from src.auth.models import User
from src.auth.utils import create_user_access_token
from src.requests.cache import CacheEntry, redis_cache
from src.requests.decorators import attl_cache, serialize_response_model
from test_support.test_data.scenarios import DatabaseScenario


def _auth_headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_user_access_token(user, timedelta(minutes=30))}"}


class SampleResponse(BaseModel):
    value: int


class AliasedResponse(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    snake_case_value: int


class SpyCache:
    def __init__(self) -> None:
        self.store: dict[tuple[uuid.UUID, uuid.UUID], CacheEntry] = {}

    async def aget(self, user_id: uuid.UUID, key: uuid.UUID) -> CacheEntry | None:
        return self.store.get((user_id, key))

    async def aset(self, user_id: uuid.UUID, key: uuid.UUID, value: CacheEntry, expire: int) -> None:
        self.store[(user_id, key)] = value

    async def ainsert(self, user_id: uuid.UUID, key: uuid.UUID, value: CacheEntry, expire: int) -> bool:
        scoped_key = (user_id, key)
        if scoped_key in self.store:
            return False
        self.store[scoped_key] = value
        return True


class TestRequestsRouter:
    def test_get_cached_result_requires_authentication(self, client: TestClient) -> None:
        response = client.get(f"/cached/{uuid.uuid4()}")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_get_cached_result_returns_404_when_missing(
        self, client: TestClient, sample_scenario: DatabaseScenario
    ) -> None:
        response = client.get(f"/cached/{uuid.uuid4()}", headers=_auth_headers(sample_scenario.users["user"]))
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["detail"] == "Cached result not found."

    def test_get_cached_result_is_scoped_to_authenticated_user(
        self, client: TestClient, sample_scenario: DatabaseScenario
    ) -> None:
        owner = sample_scenario.users["user"]
        other = sample_scenario.users["admin"]
        cached_id = uuid.uuid4()
        expected: CacheEntry = {
            "status": "success",
            "status_code": 200,
            "response": {"value": 3},
            "error": None,
        }
        asyncio.run(redis_cache.aset(owner.user_id, cached_id, expected, expire=60))

        owner_response = client.get(f"/cached/{cached_id}", headers=_auth_headers(owner))
        assert owner_response.status_code == status.HTTP_200_OK
        assert owner_response.json() == expected

        other_response = client.get(f"/cached/{cached_id}", headers=_auth_headers(other))
        assert other_response.status_code == status.HTTP_404_NOT_FOUND
        assert other_response.json()["detail"] == "Cached result not found."

    def test_create_label_group_route_records_result(
        self, client: TestClient, sample_scenario: DatabaseScenario
    ) -> None:
        request_key = uuid.uuid4()
        actor = sample_scenario.users["user"]

        response = client.post(
            "/label-groups",
            params={"requestKey": str(request_key)},
            json={
                "novelId": str(sample_scenario.novels["novel_2"].novel_id),
                "labelGroupName": "Request Cache Group",
            },
            headers=_auth_headers(actor),
        )

        assert response.status_code == status.HTTP_200_OK

        cached_response = client.get(f"/cached/{request_key}", headers=_auth_headers(actor))
        assert cached_response.status_code == status.HTTP_200_OK
        assert cached_response.json()["status"] == "success"
        assert cached_response.json()["status_code"] == status.HTTP_200_OK
        assert cached_response.json()["response"]["labelGroupName"] == "Request Cache Group"
        assert cached_response.json()["error"] is None

        other_cached = client.get(f"/cached/{request_key}", headers=_auth_headers(sample_scenario.users["admin"]))
        assert other_cached.status_code == status.HTTP_404_NOT_FOUND

    def test_create_label_group_route_records_failure(
        self, client: TestClient, sample_scenario: DatabaseScenario
    ) -> None:
        request_key = uuid.uuid4()
        actor = sample_scenario.users["user"]

        response = client.post(
            "/label-groups",
            params={"requestKey": str(request_key)},
            json={
                "novelId": str(uuid.uuid4()),
                "labelGroupName": "Request Cache Group",
            },
            headers=_auth_headers(actor),
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        cached_response = client.get(f"/cached/{request_key}", headers=_auth_headers(actor))
        assert cached_response.status_code == status.HTTP_200_OK
        assert cached_response.json()["status"] == "failure"
        assert cached_response.json()["status_code"] == status.HTTP_404_NOT_FOUND
        assert cached_response.json()["response"] is None
        assert cached_response.json()["error"] == {
            "detail": "Novel associated with this label group not found.",
            "cacheConflict": False,
        }

    def test_update_chapter_content_route_records_result(
        self,
        client: TestClient,
        editing_scenario: DatabaseScenario,
    ) -> None:
        request_key = uuid.uuid4()
        actor = editing_scenario.users["owner"]
        chapter = editing_scenario.chapters["chapter"]
        chapter_content = editing_scenario.contents["content_v1"]

        response = client.patch(
            f"/chapters/{chapter.chapter_id}/content",
            params={"requestKey": str(request_key)},
            json={
                "chapterContentId": str(chapter_content.chapter_content_id),
                "textOps": [{"op": "insert", "start": 0, "text": "Dear "}],
            },
            headers=_auth_headers(actor),
        )

        assert response.status_code == status.HTTP_200_OK
        response_body = response.json()
        assert response_body["chapterContentVersion"] == 2
        assert response_body["chapterContentId"] != str(chapter_content.chapter_content_id)
        assert len(response_body["labelDataIdMap"]) == 2

        cached_response = client.get(f"/cached/{request_key}", headers=_auth_headers(actor))
        assert cached_response.status_code == status.HTTP_200_OK
        cached_body = cached_response.json()
        assert cached_body["status"] == "success"
        assert cached_body["status_code"] == status.HTTP_200_OK
        assert cached_body["error"] is None
        assert cached_body["response"] == {
            "chapterContentId": response_body["chapterContentId"],
            "chapterContentVersion": response_body["chapterContentVersion"],
            "labelDataIdMap": {old_id: new_id for old_id, new_id in response_body["labelDataIdMap"].items()},
        }

    def test_update_chapter_content_route_rejects_duplicate_request_key(
        self,
        client: TestClient,
        editing_scenario: DatabaseScenario,
    ) -> None:
        request_key = uuid.uuid4()
        actor = editing_scenario.users["owner"]
        chapter = editing_scenario.chapters["chapter"]
        chapter_content = editing_scenario.contents["content_v1"]
        payload = {
            "chapterContentId": str(chapter_content.chapter_content_id),
            "textOps": [{"op": "insert", "start": 0, "text": "Dear "}],
        }

        first_response = client.patch(
            f"/chapters/{chapter.chapter_id}/content",
            params={"requestKey": str(request_key)},
            json=payload,
            headers=_auth_headers(actor),
        )
        duplicate_response = client.patch(
            f"/chapters/{chapter.chapter_id}/content",
            params={"requestKey": str(request_key)},
            json=payload,
            headers=_auth_headers(actor),
        )

        assert first_response.status_code == status.HTTP_200_OK
        assert duplicate_response.status_code == status.HTTP_409_CONFLICT
        assert duplicate_response.json()["detail"]["cacheConflict"] is True

    def test_update_chapter_content_route_records_stale_content_failure(
        self,
        client: TestClient,
        editing_scenario: DatabaseScenario,
    ) -> None:
        first_request_key = uuid.uuid4()
        stale_request_key = uuid.uuid4()
        actor = editing_scenario.users["owner"]
        chapter = editing_scenario.chapters["chapter"]
        chapter_content = editing_scenario.contents["content_v1"]
        payload = {
            "chapterContentId": str(chapter_content.chapter_content_id),
            "textOps": [{"op": "insert", "start": 0, "text": "Dear "}],
        }

        first_response = client.patch(
            f"/chapters/{chapter.chapter_id}/content",
            params={"requestKey": str(first_request_key)},
            json=payload,
            headers=_auth_headers(actor),
        )
        stale_response = client.patch(
            f"/chapters/{chapter.chapter_id}/content",
            params={"requestKey": str(stale_request_key)},
            json=payload,
            headers=_auth_headers(actor),
        )

        assert first_response.status_code == status.HTTP_200_OK
        assert stale_response.status_code == status.HTTP_409_CONFLICT
        assert stale_response.json()["detail"]["cacheConflict"] is False

        cached_response = client.get(f"/cached/{stale_request_key}", headers=_auth_headers(actor))
        assert cached_response.status_code == status.HTTP_200_OK
        assert cached_response.json()["status"] == "failure"
        assert cached_response.json()["status_code"] == status.HTTP_409_CONFLICT
        assert cached_response.json()["response"] is None
        assert cached_response.json()["error"] == {
            "detail": "Chapter content is outdated. Please refresh and try again.",
            "cacheConflict": False,
        }


class TestRequestDecorators:
    def test_serialize_response_model_uses_response_aliases(self) -> None:
        serializer = serialize_response_model(AliasedResponse)

        assert serializer(AliasedResponse(snake_case_value=5)) == {"snakeCaseValue": 5}

    @pytest.mark.asyncio
    async def test_attl_cache_records_success(self) -> None:
        cache = SpyCache()
        request_key = uuid.uuid4()
        actor = User(user_id=uuid.uuid4(), user_name="alice", user_hashed_password="x")

        @attl_cache(cache=cache, ttl=60, success_code=200, serialize_ret=lambda result: result.model_dump())
        async def create_value(value: int, current_user: User, request_key: uuid.UUID | None = None) -> SampleResponse:
            del current_user
            return SampleResponse(value=value)

        result = await create_value(11, current_user=actor, request_key=request_key)

        assert result == SampleResponse(value=11)
        assert cache.store[(actor.user_id, request_key)] == {
            "status": "success",
            "status_code": 200,
            "response": {"value": 11},
            "error": None,
        }

    @pytest.mark.asyncio
    async def test_attl_cache_isolates_same_request_key_across_users(self) -> None:
        cache = SpyCache()
        request_key = uuid.uuid4()
        alice = User(user_id=uuid.uuid4(), user_name="alice", user_hashed_password="x")
        bob = User(user_id=uuid.uuid4(), user_name="bob", user_hashed_password="x")

        @attl_cache(cache=cache, ttl=60, success_code=200, serialize_ret=lambda result: result.model_dump())
        async def create_value(value: int, current_user: User, request_key: uuid.UUID | None = None) -> SampleResponse:
            del current_user
            return SampleResponse(value=value)

        await create_value(1, current_user=alice, request_key=request_key)
        await create_value(2, current_user=bob, request_key=request_key)

        assert cache.store[(alice.user_id, request_key)]["response"] == {"value": 1}
        assert cache.store[(bob.user_id, request_key)]["response"] == {"value": 2}

    @pytest.mark.asyncio
    async def test_attl_cache_records_http_failure(self) -> None:
        cache = SpyCache()
        request_key = uuid.uuid4()
        actor = User(user_id=uuid.uuid4(), user_name="alice", user_hashed_password="x")

        @attl_cache(cache=cache, ttl=60, success_code=200, serialize_ret=lambda result: result.model_dump())
        async def fail(current_user: User, request_key: uuid.UUID | None = None) -> SampleResponse:
            del current_user
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="boom",
            )

        with pytest.raises(HTTPException):
            await fail(current_user=actor, request_key=request_key)

        assert cache.store[(actor.user_id, request_key)] == {
            "status": "failure",
            "status_code": status.HTTP_409_CONFLICT,
            "response": None,
            "error": {"detail": "boom", "cacheConflict": False},
        }
