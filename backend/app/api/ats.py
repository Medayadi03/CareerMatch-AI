"""ATS evaluation of an analysed CV, alone or against an analysed offer (0 LLM token).

POST /api/v1/ats  {cv_id, offer_id?}
"""

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.ats.engine import evaluate_ats
from app.ats.models import AtsReport
from app.auth.deps import owner
from app.extraction.models import LlmExtraction
from app.extraction.store import AnalysisStore
from app.offers.models import OfferExtraction

router = APIRouter(prefix="/api/v1/ats", tags=["ats"])


class AtsRequest(BaseModel):
    cv_id: str = Field(description="`document_id` returned by /cv/extract")
    offer_id: str | None = Field(
        default=None, description="`offer_id` returned by /offers/extract; empty = CV alone"
    )


@router.post(
    "",
    response_model=AtsReport,
    response_model_exclude_none=True,
    summary="Évaluation ATS : lisibilité, mots-clés, critères éliminatoires, orthographe",
    description=(
        "Lit le CV comme un logiciel ATS : texte extractable, mise en page, sections, "
        "contacts, dates ; mots-clés de l'offre trouvés à l'identique, sous une variante ou "
        "absents ; critères éliminatoires (obligatoires, niveau d'études, expérience, "
        "langues), un critère non exigé n'étant jamais un échec ; fautes de langue et "
        "écriture des technologies (« Pytorch » → « PyTorch »). Sans `offer_id` : CV seul. "
        "Aucun appel LLM."
    ),
    responses={404: {"description": "CV ou offre inconnu ou expiré"}},
)
async def ats_route(request: Request, response: Response, body: AtsRequest) -> AtsReport:
    cvs: AnalysisStore[LlmExtraction] = request.app.state.analyses
    offers: AnalysisStore[OfferExtraction] = request.app.state.offers
    cv = cvs.get(body.cv_id, owner(request))
    if cv is None:
        raise HTTPException(
            404, detail={"code": "unknown_cv", "message": "CV inconnu ou expiré : /cv/extract."}
        )
    offer = None
    if body.offer_id:
        stored = offers.get(body.offer_id, owner(request))
        if stored is None:
            raise HTTPException(
                404,
                detail={"code": "unknown_offer", "message": "Offre inconnue : /offers/extract."},
            )
        offer = stored.value.profile
    report = await run_in_threadpool(evaluate_ats, cv.value, list(cv.lines.values()), offer)
    response.headers["Cache-Control"] = "no-store"
    return report
