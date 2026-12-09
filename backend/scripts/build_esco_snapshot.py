"""Build the versioned ESCO snapshot of the taxonomy skills (run once, then offline).

Only the TAXONOMY names are sent to the public ESCO API (never a CV or an offer). A
taxonomy skill is linked to an ESCO skill only when its name equals, after
normalisation, the ESCO preferred label (without its parenthesis) or one of its
alternative labels, in English or French. No fuzzy link: a missing link is better than a
wrong one ("Java" must never become "JavaScript").

    python -m scripts.build_esco_snapshot --out app/matching/data/esco-snapshot.json

ESCO is published by the European Commission, reuse authorised with attribution
(Commission Decision 2011/833/EU). Attribution is written into the snapshot.
"""

import argparse
import http.client
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

from app.extraction.grounding import norm
from app.matching.taxonomy import ALIASES, DOMAINS, canonical

API = "https://ec.europa.eu/esco/api"
PAREN = re.compile(r"\s*\([^)]*\)\s*$")
MAX_LABELS = 15


_CACHE: dict[str, dict[str, Any]] = {}


def _get(path: str, **params: str) -> dict[str, Any]:
    url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
    if url in _CACHE:
        return _CACHE[url]
    request = urllib.request.Request(url, headers={"User-Agent": "careermatch-esco-snapshot"})
    for attempt in range(7):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
                data: dict[str, Any] = json.load(response)
            break
        except (OSError, http.client.HTTPException, ValueError):
            if attempt == 6:
                raise
            time.sleep(2**attempt)  # observed: truncated chunked responses (IncompleteRead)
    time.sleep(0.2)  # stay gentle with the public API
    _CACHE[url] = data
    return data


def _labels(resource: dict[str, Any], language: str) -> list[str]:
    preferred = resource.get("preferredLabel", {}).get(language)
    alternatives = resource.get("alternativeLabel", {}).get(language, [])
    return [label for label in [preferred, *alternatives] if label]


def _same(name: str, label: str) -> bool:
    return norm(name) in {norm(label), norm(PAREN.sub("", label))}


def link(name: str, queries: list[str]) -> dict[str, Any] | None:
    for query in queries:
        for language in ("en", "fr"):
            found = _get("search", text=query, language=language, type="skill", limit="5")
            for hit in found.get("_embedded", {}).get("results", []):
                resource = _get("resource/skill", uri=hit["uri"], language="fr")
                labels = _labels(resource, "en") + _labels(resource, "fr")
                if any(_same(q, label) for q in queries for label in labels):
                    return resource
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    names = sorted({name for names in DOMAINS.values() for name in names})
    aliases: dict[str, list[str]] = {}
    for alias, target in ALIASES.items():
        aliases.setdefault(target, []).append(alias)
    concepts: dict[str, Any] = {}
    failed: list[str] = []
    for name in names:
        try:
            resource = link(name, [name, *aliases.get(name, [])[:2]])
        except (OSError, http.client.HTTPException, ValueError) as error:
            failed.append(name)  # network failure after retries: reported, not hidden
            print(f"ERR {name}: {error}", flush=True)
            continue
        if resource is None:
            print(f"-   {name}", flush=True)
            continue
        entry: dict[str, Any] = {
            "uri": resource["uri"],
            "label_en": resource.get("preferredLabel", {}).get("en"),
            "label_fr": resource.get("preferredLabel", {}).get("fr"),
        }
        for language in ("en", "fr"):
            # A label that is another taxonomy skill would create a wrong alias: dropped.
            kept = [
                label
                for label in _labels(resource, language)
                if len(label) <= 60 and canonical(label) in {label.strip(), name}
            ]
            entry[f"labels_{language}"] = list(dict.fromkeys(kept))[:MAX_LABELS]
        concepts[name] = entry
        print(f"ok  {name} -> {entry['label_en']}", flush=True)
    snapshot = {
        "source": "ESCO (European Skills, Competences, Qualifications and Occupations)",
        "attribution": "© European Union, ESCO, https://esco.ec.europa.eu — reuse authorised "
        "(Commission Decision 2011/833/EU).",
        "generated": date.today().isoformat(),
        "method": "exact label or alternative label match only (no fuzzy link)",
        "linked": len(concepts),
        "taxonomy_names": len(names),
        "failed_lookups": failed,
        "concepts": concepts,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(concepts)}/{len(names)} linked -> {args.out}")


if __name__ == "__main__":
    main()
