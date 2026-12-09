"""The built student site, served on / by the API container.

Cache headers (2026-12-08): without any, browsers kept an old index.html by heuristic
freshness and loaded the previous bundle after an update (seen in the browser check).
- index.html and other pages: `no-cache` (always revalidated with the ETag);
- /assets/*: Vite names them by content hash, so they never change: cached one year.
"""

from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

IMMUTABLE = "public, max-age=31536000, immutable"


class SiteFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in {200, 304}:
            normalized = path.replace("\\", "/")  # Starlette uses os.sep (Windows: '\')
            hashed = normalized.startswith("assets/") and normalized != "assets/"
            response.headers["Cache-Control"] = IMMUTABLE if hashed else "no-cache"
        return response
