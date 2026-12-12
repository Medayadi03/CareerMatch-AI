"""The signed-in candidate's own lists, kept on the server so they follow the account:

- applications (« J'ai postulé »): an offer applied to never comes back in a search
  (app/api/search.py adds them to `exclude`) and stays in « Mes candidatures »;
- imported offers (LinkedIn one-click import).

Public offer details only. Bounded: 300 applications, 30 imports (the oldest import goes).
"""

import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.auth.deps import owner
from app.auth.models import Application, ImportedOffer
from app.auth.repository import AccountRepository

router = APIRouter(prefix="/api/v1/me", tags=["me"])
MAX_APPLICATIONS = 300
MAX_IMPORTS = 30


def _accounts(request: Request) -> AccountRepository:
    accounts: AccountRepository = request.app.state.auth.accounts
    return accounts


def excluded_urls(request: Request) -> frozenset[str]:
    """Offer links the account applied to (the search never shows them again)."""
    items = _accounts(request).items(owner(request), "applied")
    return frozenset(item["url"] for item in items if isinstance(item.get("url"), str))


def _valid[T: (Application, ImportedOffer)](model: type[T], items: list[dict[str, Any]]) -> list[T]:
    kept: list[T] = []
    for item in items:
        try:
            kept.append(model.model_validate(item))
        except ValueError:
            continue  # a row from an older contract is skipped, never a 500
    return kept


@router.get("/applications", response_model=list[Application], summary="Mes candidatures")
async def applications(request: Request, response: Response) -> list[Application]:
    response.headers["Cache-Control"] = "no-store"
    items = await run_in_threadpool(_accounts(request).items, owner(request), "applied")
    return _valid(Application, items)


@router.put("/applications", response_model=Application, summary="Marquer « J'ai postulé »")
async def mark_applied(request: Request, application: Application) -> Application:
    accounts, user = _accounts(request), owner(request)

    def save() -> Application:
        known = {item.get("key") for item in accounts.items(user, "applied")}
        if application.key not in known and len(known) >= MAX_APPLICATIONS:
            raise HTTPException(
                409, {"code": "too_many", "message": "300 candidatures au plus : retirez-en."}
            )
        stamped = application.model_copy(update={"applied": int(time.time() * 1000)})
        accounts.put_item(user, "applied", stamped.key, stamped.model_dump(mode="json"))
        return stamped

    return await run_in_threadpool(save)


@router.delete("/applications", status_code=204, summary="Retirer une candidature")
async def unmark_applied(request: Request, key: str = Query(max_length=600)) -> Response:
    await run_in_threadpool(_accounts(request).drop_item, owner(request), "applied", key)
    return Response(status_code=204)


@router.get("/imports", response_model=list[ImportedOffer], summary="Offres importées")
async def imports(request: Request, response: Response) -> list[ImportedOffer]:
    response.headers["Cache-Control"] = "no-store"
    items = await run_in_threadpool(_accounts(request).items, owner(request), "imported")
    return _valid(ImportedOffer, items)


@router.put("/imports", response_model=ImportedOffer, summary="Garder une offre importée")
async def keep_import(request: Request, offer: ImportedOffer) -> ImportedOffer:
    accounts, user = _accounts(request), owner(request)

    def save() -> ImportedOffer:
        current = _valid(ImportedOffer, accounts.items(user, "imported"))
        for same in (o for o in current if o.text == offer.text and o.id != offer.id):
            accounts.drop_item(user, "imported", same.id)  # same offer sent twice
        accounts.put_item(user, "imported", offer.id, offer.model_dump(mode="json"))
        kept = [o for o in current if o.text != offer.text and o.id != offer.id]
        for oldest in kept[MAX_IMPORTS - 1 :]:
            accounts.drop_item(user, "imported", oldest.id)
        return offer

    return await run_in_threadpool(save)


@router.delete("/imports", status_code=204, summary="Retirer une offre importée (ou toutes)")
async def drop_import(
    request: Request, offer_id: str | None = Query(default=None, alias="id", max_length=64)
) -> Response:
    accounts, user = _accounts(request), owner(request)

    def drop() -> None:
        ids = [offer_id] if offer_id else [o["id"] for o in accounts.items(user, "imported")]
        for item in ids:
            accounts.drop_item(user, "imported", item)

    await run_in_threadpool(drop)
    return Response(status_code=204)
