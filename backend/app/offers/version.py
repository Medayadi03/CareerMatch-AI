"""One version for an offer extraction: any change to the method, the prompts, the section
rules, the role agent, the spaCy reading, the learned rules or the schema makes a kept
extraction stale, so it is made again once, then kept (catalogue, PDF subjects; ADR-053)."""

import hashlib
import json

from app.documents.reading import READER_VERSION
from app.offers.learned import learned_version
from app.offers.models import OfferExtraction, OfferProfile
from app.offers.nlp import NLP_VERSION
from app.offers.prompts import PROMPT_VERSION
from app.offers.review import REVIEW_VERSION
from app.offers.roles import PROMPT_VERSION as ROLES_VERSION

# Raise when the deterministic section or verification rules change what is extracted.
RULES_VERSION = "offer-rules-2026-12-18-real-catalogues"


def extraction_version(model: str = "", nlp_model: str = "") -> str:
    method = OfferExtraction.model_fields["method"].default
    schema = OfferProfile.model_fields["schema_version"].default
    payload = {
        "m": method,
        "p": PROMPT_VERSION,
        "r": ROLES_VERSION,
        "rules": RULES_VERSION,
        "reader": READER_VERSION,
        "review": REVIEW_VERSION,
        "learned": learned_version(),
        "nlp": [NLP_VERSION, nlp_model],
        "s": schema,
        "model": model,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]
