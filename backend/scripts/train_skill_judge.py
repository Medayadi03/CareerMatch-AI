"""Train the skill judge (app/matching/skill_judge.py) on synthetic labelled terms.

Held out: every term of datasets/skill-eval-v1 is removed from the training data (exact
and normalized), so the benchmark measures generalisation, not memory.
- positives: technologies and fields of the taxonomy, the shared lexicon and their
  aliases ('k8s');
- negatives, generated: frequent French/English words and word pairs, job-ad boilerplate,
  practical footers ('Durée 4 mois'), cities, generic terms, and OCR garbage made by
  corrupting words and names the way a blurred capture does.
Model: logistic regression (scikit-learn), C chosen by 5-fold cross-validation; the
threshold maximises F1 on out-of-fold probabilities of the TRAINING data. Output: plain
JSON weights (no pickle) in app/matching/data/skill-judge-v1.json.

Run where bge-m3 is reachable, with the train group installed (see docs/SKILL_JUDGE.md).
"""

import argparse
import hashlib
import json
import random
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_predict

from app.ats.spelling import canonical_technologies
from app.core.config import Settings
from app.extraction.grounding import norm
from app.matching.skill_judge import SHAPE_FEATURES, WEIGHTS, embedding_text, features
from app.matching.taxonomy import ALIASES, CONCEPTS, DOMAINS, GENERIC_TERMS
from app.semantic.embeddings import OllamaEmbedder

ROOT = Path(__file__).resolve().parents[2]
SEED = 20261208

BOILERPLATE = [
    "cadre de travail agréable", "forte croissance", "grands comptes", "clients finaux",
    "cahier des charges", "mise en production", "retours utilisateurs", "feuille de route",
    "réunions hebdomadaires", "tickets de support", "outils internes",
    "nouvelles fonctionnalités", "bonnes pratiques", "travail collaboratif",
    "relation client", "service client", "chiffre d'affaires", "offre commerciale",
    "équipe produit", "partenaires stratégiques", "tableau de suivi des ventes",
    "documents contractuels", "suivi des commandes", "gestion des réclamations",
    "rapport mensuel", "présentation client", "compte rendu", "plan d'action",
    "dossier de candidature", "lettre de motivation", "période d'essai", "tickets restaurant",
    "mutuelle d'entreprise", "prime annuelle", "horaires flexibles", "locaux modernes",
    "startup en pleine croissance", "acteur majeur", "leader du marché", "secteur bancaire",
    "great team", "fast-paced environment", "competitive salary", "growth opportunities",
    "key stakeholders", "business needs", "weekly meetings", "end users", "user feedback",
    "sales pipeline", "customer success", "job description", "hiring process", "fun culture",
]  # fmt: skip
# Real tools and fields outside the taxonomy (any overlap with the evaluation set is
# removed by code): what a technology or a field looks like beyond our lexicon.
EXTRA_TOOLS = [
    'Elixir',
    'Erlang',
    'Haskell',
    'Scala',
    'Clojure',
    'Julia',
    'MATLAB',
    'Fortran',
    'COBOL',
    'Perl',
    'Lua',
    'Groovy',
    'F#',
    'OCaml',
    'Zig',
    'Nim',
    'Solidity',
    'VHDL',
    'Verilog',
    'PowerShell',
    'Svelte',
    'SvelteKit',
    'Nuxt',
    'Remix',
    'Astro',
    'Gatsby',
    'Ember.js',
    'jQuery',
    'Bootstrap',
    'Tailwind CSS',
    'Sass',
    'Webpack',
    'Vite',
    'Rollup',
    'esbuild',
    'Babel',
    'Redux',
    'MobX',
    'Zustand',
    'RxJS',
    'GraphQL',
    'Apollo',
    'tRPC',
    'Express',
    'NestJS',
    'Fastify',
    'Koa',
    'Django REST Framework',
    'SQLAlchemy',
    'Alembic',
    'Celery',
    'RabbitMQ',
    'ActiveMQ',
    'NATS',
    'ZeroMQ',
    'Apache Pulsar',
    'Kinesis',
    'DynamoDB',
    'Aurora',
    'Redshift',
    'Athena',
    'AWS Glue',
    'SageMaker',
    'Bedrock',
    'CloudFormation',
    'CloudWatch',
    'EC2',
    'ECS',
    'EKS',
    'Fargate',
    'Route 53',
    'CloudFront',
    'BigQuery',
    'Dataflow',
    'Dataproc',
    'Pub/Sub',
    'Vertex AI',
    'Cloud Run',
    'Firestore',
    'Cosmos DB',
    'Azure Functions',
    'Azure DevOps',
    'Synapse',
    'Databricks',
    'Delta Lake',
    'Apache Iceberg',
    'Trino',
    'Presto',
    'Hive',
    'HBase',
    'Cassandra',
    'ScyllaDB',
    'CouchDB',
    'Couchbase',
    'Neo4j',
    'ArangoDB',
    'InfluxDB',
    'TimescaleDB',
    'MariaDB',
    'CockroachDB',
    'Memcached',
    'Elasticsearch',
    'OpenSearch',
    'Solr',
    'Meilisearch',
    'Typesense',
    'Chroma',
    'Milvus',
    'pgvector',
    'Jupyter',
    'JupyterLab',
    'NumPy',
    'SciPy',
    'Matplotlib',
    'Seaborn',
    'Plotly',
    'Bokeh',
    'Statsmodels',
    'SymPy',
    'NLTK',
    'Gensim',
    'SentenceTransformers',
    'JAX',
    'Flax',
    'MXNet',
    'Caffe',
    'CatBoost',
    'Optuna',
    'Ray',
    'Dask',
    'Horovod',
    'DeepSpeed',
    'ONNX',
    'TensorRT',
    'OpenVINO',
    'Detectron2',
    'MMDetection',
    'Ultralytics',
    'Albumentations',
    'Kornia',
    'Open3D',
    'ROS',
    'ROS 2',
    'Gazebo',
    'Arduino',
    'Raspberry Pi',
    'STM32',
    'FreeRTOS',
    'Zephyr',
    'Yocto',
    'Qt',
    'GTK',
    'Electron',
    'Tauri',
    'Unreal Engine',
    'Godot',
    'Blender',
    'Selenium',
    'Cypress',
    'Playwright',
    'Puppeteer',
    'JUnit',
    'TestNG',
    'Mockito',
    'pytest',
    'Postman',
    'SoapUI',
    'JMeter',
    'Gatling',
    'Locust',
    'SonarQube',
    'Checkmarx',
    'Snyk',
    'Trivy',
    'OWASP ZAP',
    'Metasploit',
    'Hydra',
    'John the Ripper',
    'Hashcat',
    'Aircrack-ng',
    'Kali Linux',
    'Ghidra',
    'IDA Pro',
    'Radare2',
    'Volatility',
    'Suricata',
    'Zeek',
    'OSSEC',
    'Wazuh',
    'QRadar',
    'Microsoft Sentinel',
    'CrowdStrike',
    'Nessus',
    'OpenVAS',
    'HashiCorp Vault',
    'Consul',
    'Nomad',
    'Packer',
    'Vagrant',
    'Pulumi',
    'Chef',
    'Puppet',
    'SaltStack',
    'Tekton',
    'Spinnaker',
    'Flux',
    'Istio',
    'Linkerd',
    'Envoy',
    'Traefik',
    'Nginx',
    'Apache HTTP Server',
    'HAProxy',
    'Caddy',
    'Tomcat',
    'WildFly',
    'Grafana',
    'Loki',
    'Jaeger',
    'Zipkin',
    'OpenTelemetry',
    'Datadog',
    'New Relic',
    'Sentry',
    'PagerDuty',
    'Kibana',
    'Logstash',
    'Fluentd',
    'Metabase',
    'Apache Superset',
    'Looker',
    'Qlik Sense',
    'SSIS',
    'SSRS',
    'Informatica',
    'Alteryx',
    'KNIME',
    'RapidMiner',
    'Dataiku',
    'SAS',
    'SPSS',
    'Stata',
    'VBA',
    'Google Sheets',
    'Jira',
    'Confluence',
    'GitHub',
    'Bitbucket',
    'Mercurial',
    'SVN',
    'Sketch',
    'Adobe XD',
    'Photoshop',
    'Illustrator',
    'Android Studio',
    'Xcode',
    'SwiftUI',
    'UIKit',
    'Swift',
    'Objective-C',
    'Ionic',
    'Capacitor',
    'Cordova',
    'Xamarin',
    '.NET',
    'ASP.NET Core',
    'Entity Framework',
    'Blazor',
    'WPF',
    'Spring Security',
    'Hibernate',
    'Quarkus',
    'Micronaut',
    'Maven',
    'Gradle',
    'npm',
    'Yarn',
    'pnpm',
    'Poetry',
    'Conda',
    'Docker Swarm',
    'Podman',
    'containerd',
    'OpenShift',
    'Rancher',
    'k3s',
    'Minikube',
    'kubectl',
    'Kustomize',
    'Argo Workflows',
    'Kubeflow',
    'DVC',
    'Weights & Biases',
    'ClearML',
    'BentoML',
    'Seldon Core',
    'KServe',
    'Triton Inference Server',
    'LangSmith',
    'Haystack',
    'AutoGen',
    'CrewAI',
    'Semantic Kernel',
    'OpenAI API',
    'Gemini API',
    'Mistral',
    'Llama',
    'Stable Diffusion',
    'ComfyUI',
    'llama.cpp',
    'LoRA',
    'QLoRA',
    'PEFT',
    'Odoo',
    'SAP S/4HANA',
    'HubSpot',
    'Shopify',
    'Magento',
    'PrestaShop',
    'Drupal',
    'Joomla',
    'Strapi',
    'Contentful',
    'Auth0',
    'Okta',
    'OAuth 2.0',
    'OpenID Connect',
    'JWT',
    'SAML',
    'LDAP',
    'Active Directory',
    'Kerberos',
    'WireGuard',
    'OpenVPN',
    'pfSense',
    'Fortinet',
    'MikroTik',
    'BGP',
    'MPLS',
    'SD-WAN',
    'VoIP',
    'MQTT',
    'OPC UA',
    'LoRaWAN',
    'Zigbee',
    'CAN bus',
    'AUTOSAR',
    'Simulink',
    'LabVIEW',
    'SolidWorks',
    'AutoCAD',
    'CATIA',
    'ANSYS',
    'COMSOL',
    'QGIS',
    'ArcGIS',
    'PostGIS',
    'GDAL',
]  # fmt: skip
EXTRA_FIELDS = [
    "data engineering",
    "traitement du signal",
    "robotique",
    "systèmes embarqués",
    "cloud computing",
    "DevOps",
    "big data",
    "Internet des objets",
    "blockchain",
    "vision par ordinateur",
    "apprentissage par renforcement",
    "séries temporelles",
    "recherche opérationnelle",
    "UX design",
    "test logiciel",
    "architecture microservices",
    "sécurité réseau",
    "analyse de données",
    "data visualization",
    "bases de données",
    "programmation orientée objet",
    "génie logiciel",
    "intégration continue",
    "déploiement continu",
    "gestion de configuration",
    "traitement d'images",
    "reconnaissance vocale",
    "IA générative",
    "apprentissage automatique",
    "apprentissage profond",
    "science des données",
    "ingénierie des données",
    "sécurité applicative",
    "forensic",
    "réponse à incident",
    "threat intelligence",
    "data governance",
    "data quality",
    "business intelligence",
    "web scraping",
    "développement mobile",
    "développement web",
    "front-end",
    "back-end",
    "full stack",
    "systèmes distribués",
    "calcul haute performance",
    "compilation",
    "cryptographie",
    "natural language processing",
    "reinforcement learning",
    "time series forecasting",
    "recommender systems",
    "anomaly detection",
    "object detection",
    "image segmentation",
    "speech recognition",
    "information retrieval",
    "knowledge graphs",
    "edge computing",
]
# Vague 'tech' words: they talk about technology without naming a skill.
META_HEADS = [
    "outils",
    "langages",
    "frameworks",
    "solutions",
    "environnements",
    "plateformes",
    "méthodes",
    "technologies",
    "applications",
    "systèmes",
    "tools",
    "languages",
    "solutions",
    "platforms",
    "systems",
    "methods",
    "fundamentals",
    "skills",
    "notions",
]
META_TAILS = [
    "de test",
    "de script",
    "modernes",
    "logicielles",
    "cloud",
    "récents",
    "internes",
    "de gestion",
    "numériques",
    "innovants",
    "development",
    "modern",
    "internal",
    "basic",
    "web",
    "de base",
    "techniques",
    "informatiques",
    "digital",
    "new",
]
DOCUMENTS = [
    "rapport technique",
    "documentation utilisateur",
    "manuel d'utilisation",
    "fiche technique",
    "cahier de recette",
    "note de synthèse",
    "user guide",
    "final report",
    "project report",
    "source files",
    "slides de présentation",
    "procès-verbal",
    "dossier technique",
]
CONDITIONS = [
    "permis de conduire",
    "véhicule personnel",
    "mobilité internationale",
    "disponibilité immédiate",
    "work permit",
    "visa de travail",
    "driver's license",
    "nationalité tunisienne",
    "lettre de recommandation",
    "casier judiciaire",
    "temps plein",
    "temps partiel",
    "travail en horaires décalés",
    "déplacements fréquents",
    "full-time",
    "part-time",
    "remote work",
    "hybrid work",
    "on-site",
    "relocation",
    "assurance maladie",
]
CITIES = ["Tunis", "Sfax", "Sousse", "Paris", "Lyon", "Montréal", "Casablanca", "Ariana", "Nabeul"]
FOOTER_TEMPLATES = [
    "Durée {n} mois",
    "{n} stagiaires",
    "Profils {n} stagiaires",
    "Bac+{n}",
    "{n} postes",
    "Démarrage {m}",
    "Stage de {n} mois",
    "Télétravail {n} jours",
    "Rémunération {n}00 DT",
]
MONTHS = ["janvier", "février", "mars", "avril", "septembre", "octobre"]
GLYPHS = "rnmuvwcleoaiItfjhbdpq1lI0O5S8B)»(|.;-"


def positives() -> set[str]:
    names = {n for values in DOMAINS.values() for n in values}
    names |= set(canonical_technologies().values()) | set(DOMAINS) | set(CONCEPTS)
    names |= {alias for alias, target in ALIASES.items() if target in names and len(alias) > 1}
    names |= set(EXTRA_TOOLS) | set(EXTRA_FIELDS)
    return {n for n in names if norm(n) not in GENERIC_TERMS}


def _vocabulary(rng: random.Random, positive_keys: set[str]) -> list[str]:
    from spellchecker import SpellChecker

    words: list[str] = []
    for language in ("fr", "en"):
        counts = SpellChecker(language=language).word_frequency.dictionary
        frequent = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6000]
        words += [
            w for w, _ in frequent if len(w) >= 4 and w.isalpha() and norm(w) not in positive_keys
        ]
    rng.shuffle(words)
    return words


def _corrupt(word: str, rng: random.Random) -> str:
    chars = list(word)
    for _ in range(rng.randint(2, 4)):
        op = rng.random()
        position = rng.randrange(len(chars)) if chars else 0
        if op < 0.45 and chars:
            chars[position] = rng.choice(GLYPHS)
        elif op < 0.7:
            chars.insert(position, rng.choice(GLYPHS))
        elif chars and len(chars) > 3:
            del chars[position]
    garbled = "".join(chars)
    return garbled + rng.choice(["", "", ")", "»", " pies", " Veh"])


def negatives(rng: random.Random, positive_keys: set[str]) -> set[str]:
    vocabulary = _vocabulary(rng, positive_keys)
    found: set[str] = set(BOILERPLATE) | set(CITIES) | set(GENERIC_TERMS)
    found |= set(DOCUMENTS) | set(CONDITIONS)
    found |= {f"{head} {tail}" for head in META_HEADS for tail in META_TAILS}
    found |= set(vocabulary[:450])
    for i in range(450):
        a, b = vocabulary[2 * i + 800], vocabulary[2 * i + 801]
        found.add(rng.choice([f"{a} de {b}", f"{a} des {b}", f"{a} {b}", f"{a} du {b}"]))
    for template in FOOTER_TEMPLATES:
        for n in range(2, 13):
            found.add(template.format(n=n, m=rng.choice(MONTHS)))
    tools = sorted(positive_keys)
    for i in range(350):
        source = vocabulary[2000 + i] if i % 2 else rng.choice(tools)
        if len(source) >= 4:
            garbled = _corrupt(source, rng)
            found.add(garbled.capitalize() if i % 3 == 0 else garbled)
    return {t for t in found if norm(t) not in positive_keys and t.strip()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "datasets")
    parser.add_argument("--out", type=Path, default=WEIGHTS)
    parser.add_argument("--url", default=None)
    args = parser.parse_args()
    rng = random.Random(SEED)
    held_out_terms = json.loads(
        (args.data / "skill-eval-v1" / "terms.json").read_text(encoding="utf-8")
    )["terms"]
    held_out = {norm(t["term"]) for t in held_out_terms}
    pos = sorted(t for t in positives() if norm(t) not in held_out)
    pos_keys = {norm(t) for t in positives()}
    neg = sorted(t for t in negatives(rng, pos_keys) if norm(t) not in held_out)
    terms, labels = pos + neg, [1] * len(pos) + [0] * len(neg)
    settings = Settings()
    embedder = OllamaEmbedder(args.url or settings.ollama_url, settings.embedding_model, 300)
    vectors = embedder.embed([embedding_text(t) for t in terms])
    x = np.array([features(t, v) for t, v in zip(terms, vectors, strict=True)])
    y = np.array(labels)
    folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=SEED)
    best: tuple[float, float] | None = None
    for c in (0.1, 0.3, 1.0, 3.0, 10.0):
        model = LogisticRegression(C=c, class_weight="balanced", max_iter=3000)
        oof = cross_val_predict(model, x, y, cv=folds, method="predict_proba")[:, 1]
        score = _best_threshold(oof, y)[1]
        print(f"C={c}: F1 hors-pli {score:.3f}")
        if best is None or score > best[1]:
            best = (c, score)
    assert best is not None
    model = LogisticRegression(C=best[0], class_weight="balanced", max_iter=3000)
    oof = cross_val_predict(model, x, y, cv=folds, method="predict_proba")[:, 1]
    threshold, f1 = _best_threshold(oof, y)
    model.fit(x, y)
    digest = hashlib.sha256(
        "\n".join(f"{t}\t{y_}" for t, y_ in zip(terms, labels, strict=True)).encode()
    ).hexdigest()
    payload: dict[str, Any] = {
        "version": "skill-judge-v1",
        "embedding_model": settings.embedding_model,
        "features": ["bge-m3 x1024", *SHAPE_FEATURES],
        "coef": [round(float(c), 6) for c in model.coef_[0]],
        "intercept": round(float(model.intercept_[0]), 6),
        "threshold": round(threshold, 4),
        "training": {
            "positives": len(pos), "negatives": len(neg), "C": best[0], "seed": SEED,
            "oof_f1": round(f1, 4), "held_out": "datasets/skill-eval-v1 (excluded)",
            "data_sha256": digest,
        },
    }  # fmt: skip
    args.out.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    print(f"{len(pos)} positifs, {len(neg)} négatifs, C={best[0]}, seuil {threshold:.3f}, "
          f"F1 hors-pli {f1:.3f} -> {args.out}")  # fmt: skip


def _best_threshold(probabilities: Any, labels: Any) -> tuple[float, float]:
    best = (0.5, 0.0)
    for threshold in np.arange(0.2, 0.9, 0.01):
        predicted = probabilities >= threshold
        tp = float(np.sum(predicted & (labels == 1)))
        fp = float(np.sum(predicted & (labels == 0)))
        fn = float(np.sum(~predicted & (labels == 1)))
        f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
        if f1 > best[1]:
            best = (float(threshold), f1)
    return best


if __name__ == "__main__":
    main()
