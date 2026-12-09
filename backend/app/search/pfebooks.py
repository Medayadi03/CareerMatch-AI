"""pfebooks.com through its official WP Job Manager RSS feed (one request per search).

User's choice (2026-12-09): 'Lecture polie limitée'.
- Only the public job feed: https://pfebooks.com/?feed=job_feed&search_keywords=...&
  search_location=...&posts_per_page=N (robots.txt allows it; no account; checked
  2026-12-09). Each item carries title, company, place, category, type and the full HTML
  description: no offer page is fetched one by one.
- At most 1 request per second (process-wide), generic User-Agent, no proxy, no redirect,
  2 MB cap, 20 s timeout; responses cached 1 h (memory, then Redis), never on disk.
- Nothing from the CV is ever sent: only the query and the place.
- Offers are shown with a link to their page, never republished.
- Company logo (user's request 2026-12-09): for the analysed offers only, the offer page
  is read once (same pacing and cache) for its schema.org JobPosting JSON-LD, the data the
  site publishes for search engines; only `hiringOrganization.logo` is kept, and only an
  image uploaded on pfebooks.com that is not the site's own logo. Any failure: no logo.
"""

import html as html_lib
import json
import re
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from threading import Lock
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from app.cache.tiers import MemoryTier, TieredCache
from app.llm.providers import _NoRedirect
from app.search.models import SourceOffer

FEED = "https://pfebooks.com/"
ALLOWED_PAGE = "https://pfebooks.com/stages/"
USER_AGENT = "CareerMatchAI/0.1 (outil etudiant local; lecture du flux RSS public)"
NS = {"job": "https://pfebooks.com", "content": "http://purl.org/rss/1.0/modules/content/"}
LOGO_PREFIX = "https://pfebooks.com/wp-content/uploads/"
JSON_LD = re.compile(
    r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.IGNORECASE | re.DOTALL
)
MAX_BYTES = 2_000_000
MIN_INTERVAL = 1.0
_pace = Lock()
_last = [0.0]


class SourceError(Exception):
    pass


class _Text(HTMLParser):
    """HTML description -> plain lines the offer extractor reads: headings, '- ' bullets."""

    BLOCK = {"p", "div", "h1", "h2", "h3", "h4", "h5", "li", "br", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.current: list[str] = []
        self.bullet = False

    def _flush(self) -> None:
        text = " ".join("".join(self.current).split())
        if text:
            self.lines.append(f"- {text}" if self.bullet else text)
        self.current, self.bullet = [], False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.BLOCK:
            self._flush()
        self.bullet = self.bullet or tag == "li"

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BLOCK:
            self._flush()

    def handle_data(self, data: str) -> None:
        self.current.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    parser._flush()
    return "\n".join(parser.lines)


def feed_url(keywords: str, location: str, count: int) -> str:
    query = {
        "feed": "job_feed",
        "search_keywords": keywords,
        "search_location": location,
        "posts_per_page": count,
    }
    return FEED + "?" + urlencode(query)


def _field(item: ET.Element, name: str) -> str | None:
    value = item.findtext(name, namespaces=NS)
    return html_lib.unescape(value).strip() or None if value else None


def parse_feed(raw: bytes, max_characters: int) -> list[SourceOffer]:
    try:
        root = ET.fromstring(raw)  # noqa: S314 - stdlib parser, no external entities
    except ET.ParseError:
        raise SourceError("pfebooks_malformed_feed") from None
    offers: list[SourceOffer] = []
    for item in root.iter("item"):
        url = (item.findtext("link") or "").strip()
        title = html_lib.unescape(item.findtext("title") or "").strip()
        if not url.startswith(ALLOWED_PAGE) or not title:
            continue  # only offer pages of the site itself
        html = item.findtext("content:encoded", namespaces=NS) or item.findtext("description")
        text = html_to_text(html or "")
        company = _field(item, "job:company")
        place = _field(item, "job:location")
        header = [
            title,
            *(f"{k} : {v}" for k, v in (("Entreprise", company), ("Lieu", place)) if v),
        ]
        types = _field(item, "job:job_type") or ""
        offers.append(
            SourceOffer(
                source="pfebooks",
                url=url,
                title=title,
                company=company,
                location=place,
                category=_field(item, "job:job_category"),
                types=[t.strip() for t in types.split(",") if t.strip()],
                published=item.findtext("pubDate"),
                text=("\n".join(header) + "\n" + text)[:max_characters],
            )
        )
    return offers


def _organisations(node: object) -> list[dict[str, object]]:
    """Every `hiringOrganization` object of the JSON-LD, however it is nested (@graph)."""
    found: list[dict[str, object]] = []
    if isinstance(node, dict):
        organisation = node.get("hiringOrganization")
        if isinstance(organisation, dict):
            found.append(organisation)
        for value in node.values():
            found.extend(_organisations(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_organisations(value))
    return found


def parse_logo(page: str) -> str | None:
    """Company logo URL from the offer page's JobPosting JSON-LD, or None."""
    for block in JSON_LD.findall(page):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for organisation in _organisations(data):
            logo = organisation.get("logo")
            if isinstance(logo, dict):
                logo = logo.get("url")
            if (
                isinstance(logo, str)
                and logo.startswith(LOGO_PREFIX)
                and "pfebooks" not in logo.rsplit("/", 1)[-1].casefold()  # not the site logo
                and re.search(r"\.(png|jpe?g|webp|gif|svg)$", logo, re.IGNORECASE)
            ):
                return logo
    return None


class PfeBooks:
    def __init__(
        self,
        timeout_seconds: float = 20,
        cache: TieredCache | None = None,
        max_characters: int = 20_000,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.cache = cache or TieredCache("src:pfebooks:v1", MemoryTier(64))
        self.max_characters = max_characters

    def _fetch(self, url: str, accept: str = "application/rss+xml") -> bytes:
        with _pace:  # politeness: one request per second at most, whole process
            wait = _last[0] + MIN_INTERVAL - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.monotonic()
        request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
        try:
            with build_opener(ProxyHandler({}), _NoRedirect()).open(
                request, timeout=self.timeout_seconds
            ) as response:
                raw: bytes = response.read(MAX_BYTES + 1)
        except (URLError, OSError):
            raise SourceError("pfebooks_unreachable_or_timeout") from None
        if len(raw) > MAX_BYTES:
            raise SourceError("pfebooks_response_too_large")
        return raw

    def search(
        self, keywords: str, location: str, count: int = 30
    ) -> tuple[list[SourceOffer], bool]:
        """(offers, served_from_cache)."""
        url = feed_url(keywords, location, count)
        raw = self.cache.get(url)
        cached = raw is not None
        if raw is None:
            raw = self._fetch(url)
            self.cache.put(url, raw, public=False)  # third-party content: never on disk
        return parse_feed(raw, self.max_characters), cached

    def logo(self, offer_url: str) -> str | None:
        """The company logo of one offer page (cached 1 h, even when there is none)."""
        if not offer_url.startswith(ALLOWED_PAGE):
            return None
        key = "logo:" + offer_url
        stored = self.cache.get(key)
        if stored is not None:
            return stored.decode() or None
        try:
            page = self._fetch(offer_url, accept="text/html").decode("utf-8", "replace")
        except SourceError:
            return None  # cosmetic: a monogram is shown instead
        found = parse_logo(page)
        self.cache.put(key, (found or "").encode(), public=False)
        return found
