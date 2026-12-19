"""The signed-in candidate's own lists, kept on the server so they follow the account:

- applications (« J'ai postulé »): an offer applied to never comes back in a search
  (app/api/search.py adds them to `exclude`) and stays in « Mes candidatures »;
- dismissed offers (« Ne plus afficher »): removed from every later search, restorable;
- imported offers (LinkedIn one-click import);
- the last CV change (what a new CV version changed for the search, app/api/cv.py).

Public offer details only. Bounded: 300 applications, 500 dismissed offers (the oldest is
forgotten), 30 imports (the oldest import goes).
"""

import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.auth.deps import owner
from app.auth.models import Application, DismissedOffer, ImportedOffer
from app.auth.repository import AccountRepository
from app.search.company import RELEVANT, CompanySearchResponse, LastCompanySearch, OtherSubject
from app.search.models import LastSearch, OfferVerdict, SearchHit, SearchResponse
from app.search.profile import CvChange, KeywordChoice

router = APIRouter(prefix="/api/v1/me", tags=["me"])
MAX_APPLICATIONS = 300
MAX_IMPORTS = 30
MAX_DISMISSED = 500


def _accounts(request: Request) -> AccountRepository:
    accounts: AccountRepository = request.app.state.auth.accounts
    return accounts


def excluded_urls(request: Request) -> frozenset[str]:
    """Offer links the account applied to or dismissed (the search never shows them)."""
    accounts, user = _accounts(request), owner(request)
    items = [*accounts.items(user, "applied"), *accounts.items(user, "dismissed")]
    return frozenset(item["url"] for item in items if isinstance(item.get("url"), str))


LISTED_KEPT = 10  # offers found but not analysed yet, kept for the reserve after a reload
ANALYSED_KEPT = 60  # the best analysed offers (the catalogue can score hundreds)


def remember_search(
    accounts: AccountRepository, user: str, cv_id: str, target: int, result: SearchResponse
) -> None:
    """Keep the latest results of the account: the analysed offers and a few relevant ones
    still to analyse (the reserve), never the whole listing."""
    analysed = sorted(
        (hit for hit in result.hits if hit.analysis is not None),
        key=lambda hit: -(hit.analysis.score if hit.analysis and hit.analysis.score else -1),
    )[:ANALYSED_KEPT]
    listed = [hit for hit in result.hits if hit.analysis is None and hit.prefilter > 0]
    kept = result.model_copy(update={"hits": [*analysed, *listed[:LISTED_KEPT]]})
    last = LastSearch(cv_id=cv_id, at=int(time.time() * 1000), target=target, result=kept)
    accounts.put_item(user, "last_search", "last", last.model_dump(mode="json"))


def remember_analysis(
    accounts: AccountRepository,
    user: str,
    cv_id: str,
    url: str,
    analysis: OfferVerdict,
    logo: str | None,
) -> None:
    """A reserve offer analysed after the search: its score joins the kept results, so a
    reload shows exactly what the page showed (measured: one offer was missing otherwise)."""
    kept = _valid(LastSearch, accounts.items(user, "last_search"))
    if not kept or kept[0].cv_id != cv_id:
        return
    last = kept[0]
    hits = [
        hit.model_copy(
            update={"analysis": analysis, "offer": hit.offer.model_copy(update={"logo": logo})}
        )
        if hit.offer.url == url
        else hit
        for hit in last.result.hits
    ]
    if hits == last.result.hits:
        return  # not one of the kept offers
    result = last.result.model_copy(update={"hits": hits})
    payload = last.model_copy(update={"result": result}).model_dump(mode="json")
    accounts.put_item(user, "last_search", "last", payload)


def remember_company(
    accounts: AccountRepository, user: str, cv_id: str, result: CompanySearchResponse
) -> None:
    """The last company search of the account: shown again when the page comes back or is
    reloaded, until the next company search (user's request 2026-12-18)."""
    last = LastCompanySearch(cv_id=cv_id, at=int(time.time() * 1000), result=result)
    accounts.put_item(user, "last_company", "last", last.model_dump(mode="json"))


def remember_company_analysis(
    accounts: AccountRepository,
    user: str,
    cv_id: str,
    offer_url: str,
    analysis: OfferVerdict,
    logo: str | None,
) -> None:
    """A subject analysed on demand from the company results: its score is kept, and it
    joins the relevant subjects when it reaches the threshold."""
    kept = _valid(LastCompanySearch, accounts.items(user, "last_company"))
    if not kept or kept[0].cv_id != cv_id:
        return
    result = kept[0].result
    other = next((o for o in result.others if o.offer.url == offer_url), None)
    if other is None:
        return
    offer = other.offer.model_copy(update={"logo": logo or other.offer.logo})
    score = analysis.score if analysis.assessable else None
    if score is not None and score >= RELEVANT:
        hit = SearchHit(
            rank=0, offer=offer, prefilter=0, query_terms=[], cv_skills=[], analysis=analysis
        )
        relevant = sorted(
            [*result.relevant, hit], key=lambda h: -(h.analysis.score or 0 if h.analysis else 0)
        )
        others = [o for o in result.others if o.offer.url != offer_url]
    else:
        relevant = result.relevant
        others = [
            OtherSubject(offer=offer, domains=o.domains, score=score)
            if o.offer.url == offer_url
            else o
            for o in result.others
        ]
    updated = result.model_copy(update={"relevant": relevant, "others": others})
    payload = kept[0].model_copy(update={"result": updated}).model_dump(mode="json")
    accounts.put_item(user, "last_company", "last", payload)


def keyword_choice(request: Request) -> KeywordChoice | None:
    """The keywords the candidate removed from or added to the spontaneous search."""
    kept = _valid(KeywordChoice, _accounts(request).items(owner(request), "search_keywords"))
    return kept[0] if kept else None


def _valid[
    T: (
        Application,
        CvChange,
        DismissedOffer,
        ImportedOffer,
        KeywordChoice,
        LastSearch,
        LastCompanySearch,
    )
](model: type[T], items: list[dict[str, Any]]) -> list[T]:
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


@router.get("/dismissed", response_model=list[DismissedOffer], summary="Offres masquées")
async def dismissed(request: Request, response: Response) -> list[DismissedOffer]:
    response.headers["Cache-Control"] = "no-store"
    items = await run_in_threadpool(_accounts(request).items, owner(request), "dismissed")
    return _valid(DismissedOffer, items)


@router.put("/dismissed", response_model=DismissedOffer, summary="Ne plus afficher une offre")
async def dismiss(request: Request, offer: DismissedOffer) -> DismissedOffer:
    accounts, user = _accounts(request), owner(request)

    def save() -> DismissedOffer:
        stamped = offer.model_copy(update={"dismissed": int(time.time() * 1000)})
        accounts.put_item(user, "dismissed", stamped.key, stamped.model_dump(mode="json"))
        current = accounts.items(user, "dismissed")  # most recent first
        for oldest in current[MAX_DISMISSED:]:
            accounts.drop_item(user, "dismissed", str(oldest.get("key")))
        return stamped

    return await run_in_threadpool(save)


@router.delete("/dismissed", status_code=204, summary="Réafficher une offre masquée")
async def restore(request: Request, key: str = Query(max_length=600)) -> Response:
    await run_in_threadpool(_accounts(request).drop_item, owner(request), "dismissed", key)
    return Response(status_code=204)


@router.get(
    "/cv-change",
    response_model=CvChange | None,
    summary="Ce que la dernière version du CV a changé pour la recherche",
    description=(
        "Comparaison déterministe avec la version précédente : changement important "
        "(nouvelle recherche) ou léger (mêmes offres, scores recalculés). Termes de recherche "
        "seulement, ni identité ni texte du CV. Les candidatures ne dépendent pas du CV."
    ),
)
async def cv_change(request: Request, response: Response) -> CvChange | None:
    response.headers["Cache-Control"] = "no-store"
    items = await run_in_threadpool(_accounts(request).items, owner(request), "cv_change")
    kept = _valid(CvChange, items)
    return kept[0] if kept else None


@router.get(
    "/last-search",
    response_model=LastSearch | None,
    summary="Derniers résultats de recherche du compte",
    description=(
        "Les offres présentées à la fin de la dernière recherche, avec leur pourcentage de "
        "correspondance : la page les affiche tout de suite au rechargement, pendant qu'une "
        "nouvelle recherche cherche les offres publiées depuis. Remplacés par la recherche "
        "suivante, effacés avec le CV ou le compte."
    ),
)
async def last_search(request: Request, response: Response) -> LastSearch | None:
    response.headers["Cache-Control"] = "no-store"
    items = await run_in_threadpool(_accounts(request).items, owner(request), "last_search")
    kept = _valid(LastSearch, items)
    return kept[0] if kept else None


@router.get(
    "/last-company",
    response_model=LastCompanySearch | None,
    summary="Dernière recherche par société du compte",
    description=(
        "Les sujets de la dernière société recherchée, avec leur pourcentage : la page les "
        "réaffiche après une autre page ou un rechargement. Remplacés par la recherche "
        "suivante, effacés avec le CV ou le compte."
    ),
)
async def last_company(request: Request, response: Response) -> LastCompanySearch | None:
    response.headers["Cache-Control"] = "no-store"
    items = await run_in_threadpool(_accounts(request).items, owner(request), "last_company")
    kept = _valid(LastCompanySearch, items)
    return kept[0] if kept else None


@router.get(
    "/search-keywords",
    response_model=KeywordChoice,
    summary="Mots-clés de la recherche spontanée retirés ou ajoutés",
)
async def search_keywords(request: Request, response: Response) -> KeywordChoice:
    response.headers["Cache-Control"] = "no-store"
    choice = await run_in_threadpool(keyword_choice, request)
    return choice or KeywordChoice()


@router.put(
    "/search-keywords",
    response_model=KeywordChoice,
    summary="Retirer ou ajouter des mots-clés de recherche",
    description=(
        "Les mots retirés ne sont plus cherchés, les mots ajoutés (8 au plus) le sont et "
        "comptent dans le pré-tri. Le choix reste attaché au compte, aussi pour la version "
        "suivante du CV. Un mot ajouté n'est jamais une compétence du CV : le pourcentage de "
        "correspondance reste calculé sur le CV seul."
    ),
)
async def save_search_keywords(request: Request, choice: KeywordChoice) -> KeywordChoice:
    payload = choice.model_dump(mode="json")
    await run_in_threadpool(
        _accounts(request).put_item, owner(request), "search_keywords", "profile", payload
    )
    return choice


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
