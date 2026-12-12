"""Skill taxonomy: technology -> domain, substitutable families, aliases. 0 tokens.

Hand-curated and versioned so every match can be explained ('TensorFlow requested, the
candidate used PyTorch: same family'). ESCO would be broader but needs its own phase
validation (AGENTS.md); unknown names still match by exact normalized name. Since
2026-12-04 (user's choice), ESCO labels of the taxonomy skills, from a versioned snapshot,
are recognised as a last-resort alias (app/matching/esco.py).
"""

import re
from typing import Literal

from app.documents.structured import EXTENDED_TECHNOLOGIES
from app.extraction.grounding import norm
from app.matching.esco import esco_aliases

TAXONOMY_VERSION = "skills-v6"  # v6: names written in two words

DOMAINS: dict[str, tuple[str, ...]] = {
    # Root field: 'AI', 'IA', 'Artificial Intelligence' are one skill (2026-12-06).
    "Intelligence artificielle": ("Intelligence artificielle", "AI frameworks"),
    "IA générative & LLM": (
        "IA générative", "LLM", "RAG", "LangChain", "LangGraph", "LlamaIndex", "Ollama",
        "OpenAI", "Hugging Face", "Transformers", "prompt engineering", "agents",
        "systèmes multi-agents", "Mistral", "Llama 3", "Qwen", "fine-tuning", "Gradio",
    ),
    "Recherche & bases vectorielles": (
        "Qdrant", "Pinecone", "Weaviate", "Chroma", "FAISS", "Milvus", "Elasticsearch",
    ),
    "Machine Learning": (
        "Machine Learning", "scikit-learn", "XGBoost", "LightGBM", "pandas", "NumPy",
        "Statistics",
    ),
    "Deep Learning": ("Deep Learning", "PyTorch", "TensorFlow", "Keras"),
    "NLP": ("NLP", "spaCy", "NLTK", "CamemBERT", "BERT", "Whisper"),
    "Vision par ordinateur": ("Computer Vision", "OpenCV", "YOLO"),
    "MLOps": ("MLOps", "MLflow", "Weights & Biases", "DVC", "Kubeflow"),
    "Data engineering": (
        "Data engineering", "Spark", "PySpark", "Kafka", "Airflow", "dbt", "Snowflake",
        "Hadoop", "ETL", "Databricks",
    ),
    "Analyse de données & BI": ("Data analysis", "Power BI", "Tableau", "Excel", "DAX", "Looker"),
    "Bases de données": (
        "SQL", "PostgreSQL", "MySQL", "MongoDB", "Redis", "SQLite", "Oracle", "SQL Server",
        "Cassandra",
    ),
    "Backend": (
        "FastAPI", "Django", "Flask", "Spring Boot", "Node.js", "Express", "REST", "gRPC",
        "Laravel", "PHP", ".NET",
    ),
    "Frontend": (
        "React", "Angular", "Vue.js", "Next.js", "TypeScript", "JavaScript", "HTML", "CSS",
        "Figma", "WordPress",
    ),
    "DevOps & Cloud": (
        "Docker", "Kubernetes", "Helm", "Terraform", "Ansible", "Jenkins", "GitLab CI",
        "GitHub Actions", "AWS", "Azure", "GCP", "Linux", "Git", "Prometheus", "Grafana",
        "CI/CD", "AWS Lambda", "S3",
    ),
    "Cybersécurité": (
        "Cybersécurité", "Splunk", "Wireshark", "SIEM", "CEH", "TCP/IP", "réseaux", "SOC",
        "Burp Suite", "Nmap", "Metasploit", "pentest", "Protection des données",
    ),
    # Testing practice (2026-12-08): 'unit tests' was dropped by the skill judge.
    "Qualité & tests": ("Tests unitaires", "Pytest", "JUnit", "Selenium"),
    "Langages": ("Python", "Java", "Kotlin", "Go", "Rust", "C", "C++", "C#", "Scala", "R"),
}  # fmt: skip

# A requirement naming a whole field ('Deep Learning') is met by practice in that field.
CONCEPTS: dict[str, str] = {
    "Intelligence artificielle": "Intelligence artificielle",
    "Machine Learning": "Machine Learning",
    "Deep Learning": "Deep Learning",
    "NLP": "NLP",
    "Computer Vision": "Vision par ordinateur",
    "MLOps": "MLOps",
    "IA générative": "IA générative & LLM",
    "LLM": "IA générative & LLM",
    "Data engineering": "Data engineering",
    "Data analysis": "Analyse de données & BI",
    "CI/CD": "DevOps & Cloud",
    "Cybersécurité": "Cybersécurité",
}
# Practice in a sub-field counts for its parent field (PyTorch -> Deep Learning -> ML).
PARENT: dict[str, str] = {
    "Machine Learning": "Intelligence artificielle",
    "Deep Learning": "Machine Learning",
    "NLP": "Machine Learning",
    "Vision par ordinateur": "Deep Learning",
    "IA générative & LLM": "NLP",
    "MLOps": "Machine Learning",
}

# Fields close enough that practice in one makes the other quicker to learn (beyond the
# parent chain): a RAG developer has met vector databases, a backend developer SQL.
NEIGHBOURS: frozenset[frozenset[str]] = frozenset(
    frozenset(pair)
    for pair in (
        ("Recherche & bases vectorielles", "IA générative & LLM"),
        ("Data engineering", "Bases de données"),
        ("Data engineering", "Analyse de données & BI"),
        ("Analyse de données & BI", "Bases de données"),
        ("MLOps", "DevOps & Cloud"),
        ("Backend", "Frontend"),
        ("Backend", "Bases de données"),
        ("Backend", "DevOps & Cloud"),
        ("Cybersécurité", "DevOps & Cloud"),
    )
)
ROOT = "Intelligence artificielle"  # sharing only the root is not "close"

# What to revise in a field when one of its tools is new to the candidate (study plan).
DOMAIN_TOPICS: dict[str, str] = {
    "Intelligence artificielle": "les familles de modèles, l'évaluation et les biais",
    "IA générative & LLM": "le prompting, le RAG (découpage, embeddings, recherche), les "
    "agents et l'évaluation des réponses",
    "Recherche & bases vectorielles": "les embeddings, les index ANN (HNSW), le filtrage par "
    "métadonnées et la recherche hybride",
    "Machine Learning": "le pipeline données → modèle, la validation croisée, les métriques "
    "et le surapprentissage",
    "Deep Learning": "les tenseurs, la boucle d'entraînement, les optimiseurs et le transfert "
    "d'apprentissage",
    "NLP": "la tokenisation, les embeddings, les Transformers et les métriques (F1, BLEU)",
    "Vision par ordinateur": "les CNN, l'augmentation de données, la détection et la segmentation",
    "MLOps": "le suivi d'expériences, le registre de modèles, le déploiement et la "
    "surveillance de dérive",
    "Data engineering": "les pipelines ETL/ELT, l'orchestration, le partitionnement et la "
    "qualité des données",
    "Analyse de données & BI": "la modélisation en étoile, les mesures, les KPI et les "
    "tableaux de bord",
    "Bases de données": "la modélisation, les jointures, les index, les transactions et "
    "l'optimisation des requêtes",
    "Backend": "le routage, la validation, l'authentification, les tests et les API REST",
    "Frontend": "les composants, l'état, le routage, l'accessibilité et l'appel d'API",
    "DevOps & Cloud": "les images et conteneurs, la CI/CD, l'infrastructure as code et la "
    "supervision",
    "Cybersécurité": "le modèle OSI/TCP-IP, l'analyse de journaux, les vulnérabilités "
    "courantes (OWASP) et la réponse à incident",
    "Langages": "la syntaxe, les types, la gestion des erreurs et l'écosystème de bibliothèques",
}

# A requirement naming a category of tools ('AI frameworks') is met by any of its members.
# Not a field: pandas is Machine Learning practice, but it is not an AI framework.
CONCEPT_MEMBERS: dict[str, tuple[str, ...]] = {
    "AI frameworks": (
        "PyTorch", "TensorFlow", "Keras", "scikit-learn", "XGBoost", "LightGBM",
        "Hugging Face", "Transformers", "LangChain", "LangGraph", "LlamaIndex", "spaCy",
        "NLTK", "OpenCV", "YOLO",
    ),
}  # fmt: skip

# Interchangeable tools: knowing one makes the other quick to learn (partial credit).
FAMILIES: tuple[tuple[str, ...], ...] = (
    ("PyTorch", "TensorFlow", "Keras"),
    ("Qdrant", "Pinecone", "Weaviate", "Chroma", "FAISS", "Milvus"),
    ("LangChain", "LlamaIndex", "LangGraph"),
    ("AWS", "Azure", "GCP"),
    ("PostgreSQL", "MySQL", "SQL Server", "Oracle", "SQLite"),
    ("MongoDB", "Cassandra"),
    ("React", "Angular", "Vue.js", "Next.js"),
    ("FastAPI", "Django", "Flask"),
    ("Jenkins", "GitLab CI", "GitHub Actions"),
    ("Terraform", "Ansible"),
    ("Power BI", "Tableau", "Looker"),
    ("Airflow", "dbt"),
    ("Spark", "PySpark", "Hadoop", "Databricks"),
    ("Kubernetes", "Helm"),
    ("MLflow", "Weights & Biases", "DVC"),
    ("scikit-learn", "XGBoost", "LightGBM"),
    ("Java", "Kotlin", "Scala"),
    ("JavaScript", "TypeScript"),
    ("Mistral", "Llama 3", "Qwen", "OpenAI"),
    ("Splunk", "SIEM"),
)

ALIASES: dict[str, str] = {
    # Fields written in a word or two by offers (2026-12-06, user report).
    "natural language": "NLP", "langage naturel": "NLP", "nlu": "NLP",
    "natural language understanding": "NLP", "natural language generation": "NLP",
    "security": "Cybersécurité", "securite": "Cybersécurité",
    "information security": "Cybersécurité", "it security": "Cybersécurité",
    "cyber security": "Cybersécurité", "cyber-security": "Cybersécurité",
    "privacy": "Protection des données", "data privacy": "Protection des données",
    "data protection": "Protection des données", "rgpd": "Protection des données",
    "gdpr": "Protection des données", "vie privee": "Protection des données",
    "confidentialite des donnees": "Protection des données",
    "protection des donnees personnelles": "Protection des données",
    "ai": "Intelligence artificielle", "a.i.": "Intelligence artificielle",
    "ia": "Intelligence artificielle", "artificial intelligence": "Intelligence artificielle",
    "intelligence artificielle": "Intelligence artificielle",
    "ai frameworks": "AI frameworks", "ai framework": "AI frameworks",
    "frameworks ia": "AI frameworks", "frameworks d'ia": "AI frameworks",
    "frameworks d'intelligence artificielle": "AI frameworks",
    "ml frameworks": "AI frameworks", "machine learning frameworks": "AI frameworks",
    "deep learning frameworks": "AI frameworks", "ai/ml frameworks": "AI frameworks",
    "ai & ml": "Intelligence artificielle", "ai/ml": "Intelligence artificielle",
    "ia/ml": "Intelligence artificielle",
    "postgres": "PostgreSQL", "k8s": "Kubernetes", "sklearn": "scikit-learn",
    # Names often written in two words in CVs (2026-12-10, LaTeX agent tests).
    "fast api": "FastAPI", "node js": "Node.js", "vue js": "Vue.js", "react js": "React",
    "next js": "Next.js", "tensor flow": "TensorFlow", "py torch": "PyTorch",
    "postgre sql": "PostgreSQL", "my sql": "MySQL", "mongo db": "MongoDB",
    "type script": "TypeScript", "java script": "JavaScript",
    "scikit learn": "scikit-learn", "ml": "Machine Learning",
    "apprentissage automatique": "Machine Learning", "deep-learning": "Deep Learning",
    "apprentissage profond": "Deep Learning", "js": "JavaScript", "ts": "TypeScript",
    "llms": "LLM", "large language models": "LLM", "modeles de langage": "LLM",
    "genai": "IA générative", "gen ai": "IA générative", "generative ai": "IA générative",
    "ia generative": "IA générative", "vision par ordinateur": "Computer Vision",
    "node": "Node.js", "nodejs": "Node.js", "vue": "Vue.js", "reactjs": "React",
    "react.js": "React", "google cloud": "GCP", "amazon web services": "AWS",
    "huggingface": "Hugging Face", "statistiques": "Statistics", "statistics": "Statistics",
    "multi-agents": "systèmes multi-agents", "multi-agent systems": "systèmes multi-agents",
    "systemes multi-agents": "systèmes multi-agents", "agents ia": "agents",
    "traitement automatique du langage": "NLP",
    "natural language processing": "NLP", "ingenierie de prompts": "prompt engineering",
    "prompting": "prompt engineering", "analyse de donnees": "Data analysis",
    "data analysis": "Data analysis", "reseaux tcp/ip": "TCP/IP", "rest api": "REST",
    "api rest": "REST", "apis rest": "REST", "rest apis": "REST", "llama": "Llama 3",
    "gitlab": "GitLab CI", "github": "Git", "ci/cd": "CI/CD", "dbt core": "dbt",
    "securite informatique": "Cybersécurité", "cybersecurite": "Cybersécurité",
    "cybersecurity": "Cybersécurité", "securite des systemes d'information": "Cybersécurité",
    "penetration testing": "pentest", "tests d'intrusion": "pentest",
    "unit tests": "Tests unitaires", "unit testing": "Tests unitaires",
    "tests unitaires": "Tests unitaires", "test unitaire": "Tests unitaires",
    # French <-> English translations and frequent variants (added 2026-12-03).
    "grands modeles de langage": "LLM", "large language model": "LLM",
    "modeles de langage de grande taille": "LLM", "traitement du langage naturel": "NLP",
    "traitement automatique des langues": "NLP",
    "traitement automatique du langage naturel": "NLP", "integration continue": "CI/CD",
    "continuous integration": "CI/CD", "gestion de versions": "Git",
    "controle de version": "Git", "version control": "Git", "conteneurisation": "Docker",
    "containerization": "Docker", "containerisation": "Docker", "golang": "Go",
    "csharp": "C#", "c sharp": "C#", "cpp": "C++", "powerbi": "Power BI", "power-bi": "Power BI",
    "vuejs": "Vue.js", "nextjs": "Next.js", "springboot": "Spring Boot", "mongo": "MongoDB",
    "ms sql": "SQL Server", "amazon s3": "S3", "aws s3": "S3",
    "google cloud platform": "GCP", "microsoft azure": "Azure",
    "hugging face transformers": "Hugging Face", "apprentissage machine": "Machine Learning",
    "ingenierie des donnees": "Data engineering",
    "visualisation de donnees": "Data analysis", "data visualization": "Data analysis",
}  # fmt: skip

# Words an offer lists as "skills" that name no technology and no field: not scored
# ('Engineering', 'Software'). Scoring them only lowered the score (user report).
GENERIC_TERMS = frozenset({
    "engineering", "ingenierie", "development", "developpement", "software", "logiciel",
    "logiciels", "technology", "technologies", "technologie", "tech", "innovation",
    "solutions", "solution", "systems", "systemes", "systeme", "system", "design",
    "conception", "research", "recherche", "it", "informatique", "computer science",
    "digital", "numerique", "programming", "programmation", "coding", "code",
    "best practices", "bonnes pratiques", "architecture", "data", "donnees", "analytics",
    "analysis", "analyse", "science", "sciences", "computing", "applications",
    "application", "products", "produit", "produits", "platform", "plateforme",
    "methodologies", "methodologie", "tools", "outils", "projects", "projets",
})  # fmt: skip
# A name shaped like a product: inner capital IN a word (FastAPI), digit (S3, n8n), symbol
# (.js, C#, +), one acronym (RAG) or a leading one ('LLM Evaluation', 'AWS Lambda'). A
# capital after a space is not one: 'Copilote IA', 'Plateforme Web' are phrases
# (2026-12-07, user report).
_TOOL_SHAPE = re.compile(r"[a-z][A-Z]|\d|[.#+/]|^[A-Z0-9]{2,}$|^[A-Z][A-Z0-9]+\s")
_DEGREE = re.compile(r"^(?:bac|bachelor|master|licence)\s*\+?\s*\d", re.IGNORECASE)

# Spoken languages, French names as the canonical form (CVs and offers mix both).
LANGUAGES: dict[str, str] = {
    "anglais": "anglais", "english": "anglais", "francais": "français", "french": "français",
    "arabe": "arabe", "arabic": "arabe", "allemand": "allemand", "german": "allemand",
    "espagnol": "espagnol", "spanish": "espagnol", "italien": "italien", "italian": "italien",
    "chinois": "chinois", "chinese": "chinois", "japonais": "japonais", "japanese": "japonais",
}  # fmt: skip

_CANONICAL: dict[str, str] = {}
_DOMAIN: dict[str, str] = {}
for _domain, _names in DOMAINS.items():
    for _name in _names:
        _CANONICAL[norm(_name)] = _name
        _DOMAIN.setdefault(_name, _domain)
for _alias, _target in ALIASES.items():
    _CANONICAL.setdefault(norm(_alias), _target)
_FAMILY: dict[str, tuple[str, ...]] = {name: family for family in FAMILIES for name in family}
_KNOWN_TOOLS = {norm(name) for name in EXTENDED_TECHNOLOGIES}


def canonical(name: str) -> str:
    """Taxonomy spelling of a skill, or the name itself (stripped) when unknown."""
    return _CANONICAL.get(norm(name), name.strip())


_PREFIX = re.compile(
    r"^(?:(?:bonnes?|solides?|good|strong|basic)\s+)?"
    r"(?:connaissances?|maitrise|notions?|knowledge|experience|bases|familiarity|"
    r"competences?)\s+(?:en|de|des|du|d'|of|with|in|avec)\s*"
)
_SUFFIX = re.compile(r"\s+(?:skills?|competences?|knowledge|experience)$")
_VERSION = re.compile(r"\s+v?\d+(?:\.\d+)*\+?$")


def normalize_skill(name: str) -> str:
    """One normalized name per skill, whatever the wording or the language.

    'Python 3' -> 'Python'; 'JS' -> 'JavaScript'; 'Traitement automatique du langage' and
    'Natural Language Processing' -> 'NLP'; 'English' -> 'anglais'; 'communication skills'
    -> 'communication'. Unknown names keep their own spelling (no invention).
    """
    value = name.strip()
    key = norm(value)
    if key in LANGUAGES:
        return LANGUAGES[key]
    if key in _CANONICAL:
        return _CANONICAL[key]
    stripped = _SUFFIX.sub("", _PREFIX.sub("", key)).strip()
    unversioned = _VERSION.sub("", stripped).strip()
    for candidate in (stripped, unversioned):
        if candidate in LANGUAGES:
            return LANGUAGES[candidate]
        if candidate in _CANONICAL:
            return _CANONICAL[candidate]
    # Last resort: an ESCO label or synonym of a taxonomy skill (exact, unambiguous).
    for candidate in (key, stripped, unversioned):
        if candidate in esco_aliases():
            return esco_aliases()[candidate]
    if stripped != key and stripped:
        # Keep the original casing: 'communication skills' -> 'communication'.
        words = value.split()
        kept = [w for w in words if norm(w) in stripped.split()]
        return " ".join(kept) or value
    return value


def domain_of(name: str) -> str | None:
    return _DOMAIN.get(canonical(name))


def substitutes(name: str) -> tuple[str, ...]:
    value = canonical(name)
    return tuple(other for other in _FAMILY.get(value, ()) if other != value)


def concept_domain(name: str) -> str | None:
    return CONCEPTS.get(canonical(name))


def concept_members(name: str) -> tuple[str, ...]:
    return CONCEPT_MEMBERS.get(canonical(name), ())


RequirementKind = Literal["technology", "domain", "generic", "unknown"]


def is_known_name(name: str) -> bool:
    """Exactly a skill of the taxonomy or of the shared lexicon (aliases included), with
    no shape guess: what the skill judge never second-guesses."""
    value = canonical(normalize_skill(name))
    if norm(name) in GENERIC_TERMS or norm(value) in GENERIC_TERMS:
        return False
    return (
        value in _DOMAIN
        or norm(value) in _KNOWN_TOOLS
        or value in CONCEPTS
        or value in CONCEPT_MEMBERS
        or value in DOMAINS
    )


def requirement_kind(name: str) -> RequirementKind:
    """What an offer requirement names, to decide whether it is scored:
    domain      a field ('Deep Learning', 'Security', 'AI') or a category ('AI frameworks');
    technology  a taxonomy skill, a known tool, or a product-shaped name ('Snowpark2');
    generic     'Engineering', 'Software': no skill to look for, never scored;
    unknown     a plain phrase the taxonomy does not know: shown, not scored."""
    value = canonical(normalize_skill(name))
    key = norm(name)
    if key in GENERIC_TERMS or norm(value) in GENERIC_TERMS or _DEGREE.match(name.strip()):
        return "generic"
    if value in CONCEPTS or value in CONCEPT_MEMBERS or value in DOMAINS:
        return "domain"
    if value in _DOMAIN or norm(value) in _KNOWN_TOOLS:
        return "technology"
    if _TOOL_SHAPE.search(name.strip()):
        return "technology"
    return "unknown"


def proximity(target: str, practised: str) -> Literal["same", "near"] | None:
    """How close a practised field is to the field of a missing tool.
    same: the same field, or practice in a sub-field of it (PyTorch practised, Keras asked:
    Deep Learning); near: practice in the broader field (Deep Learning for YOLO), a sibling
    field with the same direct parent below the root (Deep Learning and MLOps under Machine
    Learning) or declared neighbours (Backend and databases). Sharing only a distant
    ancestor is not close: YOLO (vision) is not close to LangGraph (LLM)."""
    if target == practised or target in lineage(practised):
        return "same"
    parent = PARENT.get(target)
    siblings = parent is not None and parent != ROOT and parent == PARENT.get(practised)
    if practised in lineage(target) or siblings or frozenset((target, practised)) in NEIGHBOURS:
        return "near"
    return None


def lineage(domain: str) -> list[str]:
    """The domain and its parents: 'Vision par ordinateur' -> [..., 'Deep Learning', 'ML']."""
    chain = [domain]
    while chain[-1] in PARENT:
        chain.append(PARENT[chain[-1]])
    return chain


def spellings(name: str) -> set[str]:
    """Normalized spellings of a canonical skill (itself + aliases), for text search."""
    value = canonical(name)
    found = {norm(value)}
    found |= {norm(alias) for alias, target in ALIASES.items() if target == value}
    return found
