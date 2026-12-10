"""keejob.com internships: the public search pages, then each offer's JobPosting data.

User's request (2026-12-10): more internship offers than pfebooks.com alone, by reading
other sites. Checked on 2026-12-10:
- robots.txt (`User-agent: *`) allows /offres-emploi/ (search and offer pages); it
  disallows accounts, favourites, apply pages, `paginate_by=` and `professions=`, which
  are never requested here;
- the terms of use (https://www.keejob.com/terms-of-use/) do not forbid reading;
- no RSS feed. Each offer page publishes schema.org JobPosting JSON-LD, the data the site
  provides for search engines: title, company, place, dates, contract type, description.

Rules, the same as pfebooks.com:
- at most 1 request per second to keejob.com (process-wide), generic User-Agent, no
  proxy, no redirect followed, 2 MB per response, 20 s timeout;
- the internship pool (searches 'stage' and 'pfe', 3 pages each at most, 40 offers at
  most) is read at most once per hour: cached in memory and Redis, never on disk;
- nothing from the CV is sent; offers are never republished, the original link is shown;
- only offer pages of keejob.com are fetched; expired offers (validThrough) are skipped;
- the company logo comes from the search page, only when hosted on keejob.com/media/.
"""

import html as html_lib
import json
import re
import time
from datetime import date
from threading import Lock
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from app.cache.tiers import MemoryTier, TieredCache
from app.llm.providers import _NoRedirect
from app.search.models import SourceOffer
from app.search.pfebooks import USER_AGENT, SourceError, html_to_text

SITE = "https://www.keejob.com"
LISTING = SITE + "/offres-emploi/"
LOGO_PREFIX = SITE + "/media/"
POOL_QUERIES = ("stage", "pfe")
MAX_PAGES = 3
MAX_OFFERS = 40
MAX_BYTES = 2_000_000
MIN_INTERVAL = 1.0
ARTICLE = re.compile(r"<article\b.*?</article>", re.IGNORECASE | re.DOTALL)
OFFER_LINK = re.compile(r'href="(/offres-emploi/\d+/[^"?#]+/)')
LOGO = re.compile(r'<img[^>]+src="(/media/[^"]+\.(?:png|jpe?g|webp|gif))"', re.IGNORECASE)
NEXT_PAGE = re.compile(r'href="\?keywords=[^"&]*&(?:amp;)?page=(\d+)"')
JSON_LD = re.compile(
    r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.IGNORECASE | re.DOTALL
)
INTERNSHIP = re.compile(r"\b(stage|stagiaire|pfe|internship|intern)\b", re.IGNORECASE)
_pace = Lock()
_last = [0.0]


def listing_url(query: str, page: int = 1) -> str:
    params: dict[str, str | int] = {"keywords": query}
    if page > 1:
        params["page"] = page
    return LISTING + "?" + urlencode(params)


def parse_listing(page: str) -> tuple[list[tuple[str, str | None]], bool]:
    """([(offer URL, logo URL or None)], has a next page) from one search page."""
    found: list[tuple[str, str | None]] = []
    for article in ARTICLE.findall(page):
        link = OFFER_LINK.search(article)
        if not link:
            continue
        logo = LOGO.search(article)
        url = SITE + link.group(1)
        if all(url != known for known, _ in found):
            found.append((url, SITE + logo.group(1) if logo else None))
    return found, bool(NEXT_PAGE.search(page))


def _posting(page: str) -> dict[str, object] | None:
    for block in JSON_LD.findall(page):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else data.get("@graph", [data]):
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return None


def _text(value: object) -> str | None:
    return html_lib.unescape(value).strip() or None if isinstance(value, str) else None


def parse_offer(
    page: str, url: str, logo: str | None, max_characters: int, today: date
) -> SourceOffer | None:
    """The offer from its JobPosting JSON-LD; None if absent, expired or not an internship."""
    posting = _posting(page)
    if posting is None:
        return None
    title = _text(posting.get("title"))
    if not title:
        return None
    until = _text(posting.get("validThrough"))
    if until and until[:10] < today.isoformat():
        return None
    kind = posting.get("employmentType")
    kinds = [kind] if isinstance(kind, str) else kind if isinstance(kind, list) else []
    if "INTERN" not in kinds and not INTERNSHIP.search(title):
        return None  # the pool is for internships and PFE only
    organisation = posting.get("hiringOrganization")
    company = _text(organisation.get("name")) if isinstance(organisation, dict) else None
    place = posting.get("jobLocation")
    if isinstance(place, list):
        place = place[0] if place else None
    address = place.get("address") if isinstance(place, dict) else None
    location = None
    if isinstance(address, dict):
        parts = [_text(address.get(k)) for k in ("addressLocality", "addressRegion")]
        location = ", ".join(dict.fromkeys(p for p in parts if p)) or None
    header = [title, *(f"{k} : {v}" for k, v in (("Entreprise", company), ("Lieu", location)) if v)]
    description = html_to_text(_text(posting.get("description")) or "")
    return SourceOffer(
        source="keejob",
        url=url,
        title=title,
        company=company,
        location=location,
        types=["Stage"] if "INTERN" in kinds else [],
        published=_text(posting.get("datePosted")),
        text=("\n".join(header) + "\n" + description)[:max_characters],
        logo=logo if logo and logo.startswith(LOGO_PREFIX) else None,
    )


class Keejob:
    name = "keejob.com"

    def __init__(
        self,
        timeout_seconds: float = 20,
        cache: TieredCache | None = None,
        max_characters: int = 20_000,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.cache = cache or TieredCache("src:keejob:v1", MemoryTier(16))
        self.max_characters = max_characters

    def _fetch(self, url: str) -> str:
        if not url.startswith(LISTING):
            raise SourceError("keejob_unexpected_url")
        with _pace:  # politeness: one request per second at most, whole process
            wait = _last[0] + MIN_INTERVAL - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.monotonic()
        request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
        try:
            with build_opener(ProxyHandler({}), _NoRedirect()).open(
                request, timeout=self.timeout_seconds
            ) as response:
                raw: bytes = response.read(MAX_BYTES + 1)
        except (URLError, OSError):
            raise SourceError("keejob_unreachable_or_timeout") from None
        if len(raw) > MAX_BYTES:
            raise SourceError("keejob_response_too_large")
        return raw.decode("utf-8", "replace")

    def _links(self) -> list[tuple[str, str | None]]:
        links: dict[str, str | None] = {}
        for query in POOL_QUERIES:
            for page in range(1, MAX_PAGES + 1):
                try:
                    found, more = parse_listing(self._fetch(listing_url(query, page)))
                except SourceError:
                    if page == 1 and not links:
                        raise  # the site is down: reported, pfebooks.com still answers
                    break
                for url, logo in found:
                    links.setdefault(url, logo)
                if not more or len(links) >= MAX_OFFERS:
                    break
        return list(links.items())[:MAX_OFFERS]

    def pool(self, today: date | None = None) -> tuple[list[SourceOffer], bool]:
        """(current internship offers of keejob.com, served_from_cache)."""
        stored = self.cache.get("pool")
        if stored is not None:
            return [SourceOffer.model_validate(o) for o in json.loads(stored)], True
        offers: list[SourceOffer] = []
        day = today or date.today()
        for url, logo in self._links():
            try:
                offer = parse_offer(self._fetch(url), url, logo, self.max_characters, day)
            except SourceError:
                continue  # one unreachable page does not stop the others
            if offer is not None:
                offers.append(offer)
        raw = json.dumps([o.model_dump(mode="json") for o in offers]).encode()
        self.cache.put("pool", raw, public=False)  # third-party content: never on disk
        return offers, False
