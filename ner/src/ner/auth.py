import hmac
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer_scheme = HTTPBearer(auto_error=False)


def make_api_key_verifier(api_key: str) -> Callable[..., None]:
    def verify_api_key(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    ) -> None:
        if not api_key:
            return
        if (
            credentials is None
            or credentials.scheme.lower() != "bearer"
            or not credentials.credentials
            or not hmac.compare_digest(credentials.credentials, api_key)
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    return verify_api_key
