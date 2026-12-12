"""HTTP hardening: security headers on every response, and a same-origin check (CSRF).

- Security headers (OWASP Secure Headers): a strict Content-Security-Policy for the
  site served by this container (scripts from this origin only; company logos are the
  only external images), no framing (clickjacking), no MIME sniffing, no referrer sent
  to other sites, no camera/micro/geolocation.
- Same-origin check: a state-changing request (POST, PUT, PATCH, DELETE) that carries the
  session cookie must come from this site or an allowed development origin. With the
  SameSite=Strict cookie, this blocks cross-site request forgery. Requests authenticated
  by a bearer token (MCP) carry no cookie and are not concerned.

Pure ASGI middlewares: they do not buffer streamed responses (NDJSON search).
"""

from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https:; connect-src 'self'; font-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
HEADERS = [
    (b"content-security-policy", CSP.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
]
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
# Swagger UI and ReDoc load their scripts from a CDN: same headers, without the CSP.
DOCS = {"/docs", "/redoc", "/docs/oauth2-redirect"}


class SecurityHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        added = HEADERS[1:] if scope["path"] in DOCS else HEADERS

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                present = {name.lower() for name, _ in message.get("headers", [])}
                message["headers"] = [
                    *message.get("headers", []),
                    *((n, v) for n, v in added if n not in present),
                ]
            await send(message)

        await self.app(scope, receive, with_headers)


def _origin(value: str) -> str | None:
    parts = urlsplit(value)
    return f"{parts.scheme}://{parts.netloc}".lower() if parts.scheme and parts.netloc else None


class SameOriginCheck:
    def __init__(self, app: ASGIApp, cookie: str, allowed: Iterable[str]) -> None:
        self.app = app
        self.cookie = cookie.encode()
        self.allowed = {o.lower().rstrip("/") for o in allowed}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in UNSAFE and self._refused(scope):
            body = b'{"detail":{"code":"cross_site_request","message":"Origine refus\\u00e9e."}}'
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [(b"content-type", b"application/json"), *HEADERS],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)

    def _refused(self, scope: Scope) -> bool:
        headers = {name.lower(): value for name, value in scope["headers"]}
        if self.cookie + b"=" not in headers.get(b"cookie", b""):
            return False  # no session cookie: nothing to forge
        source = headers.get(b"origin") or headers.get(b"referer")
        if source is None:
            return False  # same-origin requests from older browsers; SameSite still applies
        origin = _origin(source.decode("latin-1"))
        host = headers.get(b"host", b"").decode("latin-1").lower()
        own = {f"http://{host}", f"https://{host}"}
        return origin is None or origin not in own | self.allowed
