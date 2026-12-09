"""LinkedIn: a search link the candidate opens, never an automatic read.

LinkedIn's terms forbid automated reading of its pages and AGENTS.md excludes any
unauthorised LinkedIn scraping. User's choice (2026-12-09): the agent builds the search
link (keywords, place, internship level); the candidate imports the offers they like on
the Offer page (text, PDF or capture), where the same analysis applies.
"""

from urllib.parse import urlencode

from app.search.models import LinkedInLink


def search_link(query: str, location: str) -> LinkedInLink:
    keywords = f"stage {query}".strip()
    params = {"keywords": keywords, "location": location, "f_E": "1"}  # 1 = Stage
    return LinkedInLink(
        url="https://www.linkedin.com/jobs/search/?" + urlencode(params),
        note=(
            "Recherche LinkedIn à ouvrir vous-même : CareerMatch ne lit pas LinkedIn "
            "automatiquement (conditions d'utilisation). Collez ou capturez une offre "
            "intéressante dans la page Offre pour la comparer à votre CV."
        ),
    )
