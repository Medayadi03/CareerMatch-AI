"""Accounts API: /api/v1/auth/... (docs/AUTH.md).

Public: signup, login, logout. Everything else needs a session. The session token travels
only in an HttpOnly, SameSite=Strict cookie (JavaScript cannot read it, other sites cannot
send it); the response body never contains it. Per-address rate limits on top of the
per-account lockout (app/auth/service.py).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from app.auth.deps import COOKIE, current_user, presented_token
from app.auth.models import AccountDeletion, Credentials, Me, PersonalToken, SignUp, User
from app.auth.service import AuthError, AuthService, Session
from app.extraction.store import AnalysisStore
from app.security.limits import RateLimiter

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
SignedIn = Annotated[User, Depends(current_user)]


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def limiters() -> dict[str, RateLimiter]:
    """Per application (app.state.limits): 10 sign-ins / 5 min, 5 sign-ups / hour, by address."""
    return {"login": RateLimiter(10, 300), "signup": RateLimiter(5, 3600)}


def _limit(name: str, request: Request) -> None:
    limiter: RateLimiter = request.app.state.limits[name]
    key = _client(request)
    if not limiter.allow(key):
        raise HTTPException(
            status_code=429,
            detail={"code": "too_many_attempts", "message": "Trop d'essais : patientez."},
            headers={"Retry-After": str(limiter.retry_after(key))},
        )


def _http(error: AuthError) -> HTTPException:
    return HTTPException(error.status, {"code": error.code, "message": error.message})


def _me(request: Request, user: User) -> Me:
    store: AnalysisStore[object] = request.app.state.analyses
    return Me(user=user, cv_id=store.latest(user.id))


def _set_cookie(request: Request, response: Response, session: Session) -> None:
    settings = request.app.state.settings
    response.set_cookie(
        COOKIE,
        session.token,
        # Remembered: the cookie lives as long as the server session. Otherwise it is a
        # browser-session cookie, and the server session still ends after session_hours.
        max_age=settings.remember_days * 86400 if session.persistent else None,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


def _clear_cookie(request: Request, response: Response) -> None:
    settings = request.app.state.settings
    response.delete_cookie(
        COOKIE, path="/", httponly=True, secure=settings.cookie_secure, samesite="strict"
    )


@router.post("/signup", response_model=Me, status_code=201, summary="Créer un compte")
async def signup(request: Request, response: Response, form: SignUp) -> Me:
    _limit("signup", request)
    service: AuthService = request.app.state.auth
    try:
        session = await run_in_threadpool(service.signup, form)  # Argon2: off the event loop
    except AuthError as error:
        raise _http(error) from None
    _set_cookie(request, response, session)
    response.headers["Cache-Control"] = "no-store"
    return Me(user=session.user, cv_id=None)


@router.post("/login", response_model=Me, summary="Se connecter")
async def login(request: Request, response: Response, form: Credentials) -> Me:
    _limit("login", request)
    service: AuthService = request.app.state.auth
    try:
        session = await run_in_threadpool(service.login, form)
    except AuthError as error:
        raise _http(error) from None
    _set_cookie(request, response, session)
    response.headers["Cache-Control"] = "no-store"
    return await run_in_threadpool(_me, request, session.user)


@router.post("/logout", status_code=204, summary="Se déconnecter (la session est supprimée)")
async def logout(request: Request) -> Response:
    service: AuthService = request.app.state.auth
    await run_in_threadpool(service.logout, request.cookies.get(COOKIE, ""))
    response = Response(status_code=204)
    _clear_cookie(request, response)
    return response


@router.get("/me", response_model=Me, summary="Compte connecté et son CV actuel")
async def me(request: Request, response: Response, user: SignedIn) -> Me:
    response.headers["Cache-Control"] = "no-store"
    return await run_in_threadpool(_me, request, user)


@router.post(
    "/token",
    response_model=PersonalToken,
    summary="Jeton personnel pour le serveur MCP (affiché une seule fois, 90 jours)",
)
async def personal_token(request: Request, response: Response, user: SignedIn) -> PersonalToken:
    if request.cookies.get(COOKIE, "") != presented_token(request):
        raise HTTPException(
            403, {"code": "session_required", "message": "Connectez-vous sur le site."}
        )
    service: AuthService = request.app.state.auth
    session = await run_in_threadpool(service.personal_token, user)
    response.headers["Cache-Control"] = "no-store"
    return PersonalToken(token=session.token, expires_at=session.expires_at)


@router.delete(
    "/account",
    status_code=204,
    summary="Supprimer mon compte et toutes mes données (CV, candidatures, imports)",
)
async def delete_account(request: Request, form: AccountDeletion, user: SignedIn) -> Response:
    _limit("login", request)  # the password check must not become a guessing oracle
    service: AuthService = request.app.state.auth
    try:
        await run_in_threadpool(service.check_password, user, form.password)
    except AuthError as error:
        raise _http(error) from None
    state = request.app.state
    for store in (state.analyses, state.offers, state.matches):  # CV first: no orphan left
        await run_in_threadpool(store.delete_owner, user.id)
    await run_in_threadpool(service.delete_account, user)
    response = Response(status_code=204)
    _clear_cookie(request, response)
    return response
