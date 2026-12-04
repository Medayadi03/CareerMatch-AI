"""Skill taxonomy: technology -> domain, substitutable families, aliases. 0 tokens.

Hand-curated and versioned so every match can be explained ('TensorFlow requested, the
candidate used PyTorch: same family'). ESCO would be broader but needs its own phase
validation (AGENTS.md); unknown names still match by exact normalized name.
"""

import re

from app.extraction.grounding import norm

TAXONOMY_VERSION = "skills-v2"

DOMAINS: dict[str, tuple[str, ...]] = {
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
        "Burp Suite", "Nmap", "Metasploit", "pentest",
    ),
    "Langages": ("Python", "Java", "Kotlin", "Go", "Rust", "C", "C++", "C#", "Scala", "R"),
}  # fmt: skip

# A requirement naming a whole field ('Deep Learning') is met by practice in that field.
CONCEPTS: dict[str, str] = {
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
    "Deep Learning": "Machine Learning",
    "NLP": "Machine Learning",
    "Vision par ordinateur": "Deep Learning",
    "IA générative & LLM": "NLP",
    "MLOps": "Machine Learning",
}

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
    "postgres": "PostgreSQL", "k8s": "Kubernetes", "sklearn": "scikit-learn",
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
