"""FastAPI dependency: who is calling. Every business route requires it (app/main.py).

The browser sends the HttpOnly session cookie; the MCP server sends
`Authorization: Bearer <personal token>`. Without a valid one: 401, and the site shows the
sign-in window. With accounts off (tests only, AUTH_REQUIRED=false), a fixed local user.
"""

from datetime import UTC, datetime

from fastapi import HTTPException, Request

from app.auth.models import User
from app.auth.service import AuthService
from app.extraction.store import LOCAL_OWNER

COOKIE = "cm_session"
LOCAL_USER = User(
    id=LOCAL_OWNER,
    email="local@careermatch.invalid",
    name=None,
    created_at=datetime(2026, 1, 1, tzinfo=UTC),
)


def presented_token(request: Request) -> str:
    authorization = request.headers.get("authorization", "")
    if authorization[:7].lower() == "bearer ":
        return authorization[7:].strip()
    return request.cookies.get(COOKIE, "")


def current_user(request: Request) -> User:
    if not request.app.state.settings.auth_required:
        user = LOCAL_USER
    else:
        service: AuthService = request.app.state.auth
        token = presented_token(request)
        found = service.lookup(token) if token else None
        if found is None:
            raise HTTPException(
                status_code=401,
                detail={"code": "not_authenticated", "message": "Connectez-vous pour continuer."},
                headers={"WWW-Authenticate": "Bearer"},
            )
        user = found
    request.state.user = user
    return user


def owner(request: Request) -> str:
    """The calling account's id, set by `current_user` (a router dependency)."""
    user: User = request.state.user
    return user.id
