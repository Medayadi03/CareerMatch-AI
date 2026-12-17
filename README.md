# CareerMatch AI

Comprendre les exigences d’un poste, identifier ses compétences à renforcer et construire un parcours de progression personnalisé.

CareerMatch AI est une application en développement qui vise à rapprocher le profil d’un candidat des besoins du marché de l’emploi. À partir d’un CV et d’une offre, elle proposera une analyse explicable des correspondances, des lacunes et des prochaines étapes d’apprentissage.

> **Étape actuelle : phase 1 — profil CV structuré avec preuves.**
> Parsing, contrôle qualité et profil avec preuves sont disponibles via CLI et FastAPI. Un mode hybride ajoute le NER spaCy et l’interprétation locale par Ollama ; sa précision sémantique reste à évaluer sur un corpus annoté.
>
> **Validation du 29 novembre : partielle.** Le pipeline étudie désormais la disposition,
> construit une hiérarchie rubrique → entrée → détails, puis extrait le profil.
> 12/13 cas synthétiques par règles et 3/3 sondes sémantiques avec le modèle local
> disponible passent après corrections.
> Ces petits jeux de développement ne mesurent pas la précision sur des CV réels.
> Voir les [résultats et limites](docs/EVALUATION.md) avant de passer au matching.
>
> Vue d'ensemble des technologies, pipelines et agents : [rapport technique](docs/RAPPORT_TECHNIQUE.md).

> **30 novembre : hiérarchie sémantique révisable implémentée.** Le mode hybride
> expose un profil consolidé, le profil initial et les décisions de résolution.
> Le modèle peut réviser les regroupements faibles ; les conflits non résolus
> restent visibles. Les nouvelles sondes et leurs limites sont dans EVALUATION.md.

## Objectif

Aider les étudiants, jeunes diplômés et ingénieurs à répondre à trois questions :

- Quelles exigences du poste mon CV permet-il de justifier ?
- Quelles compétences dois-je développer ou mieux démontrer ?
- Quels projets et apprentissages peuvent m’aider à progresser ?

Le projet est conçu pour accompagner le candidat dans son développement professionnel. Chaque correspondance devra être reliée à des éléments vérifiables de son CV.

## Avancement

| Étape | État |
| --- | --- |
| Initialisation du monorepo et de l’environnement Docker | Réalisée |
| Extraction du texte des PDF, par page et par bloc | CLI et upload FastAPI/Swagger |
| Contrôle qualité et extraction structurée | Baseline par règles : passages de rubriques et mentions, revue requise |
| Profil JSON : identité, contacts, formation, expérience, projets et associations | Extraction locale heuristique avec sources ; champs ambigus à revoir |
| Normalisation des compétences avec ESCO | Planifiée |
| Recherche lexicale BM25 et recherche sémantique | Planifiées |
| Matching et score de compatibilité explicable | Planifiés |
| Analyse du marché et recommandations personnalisées | Planifiées |

**Disponible aujourd’hui :** une API FastAPI avec endpoints de santé et upload PDF, une page React affichant l’état de connexion, un pipeline documentaire local et un environnement Docker Compose. Le backend dispose de 125 tests réussis lors de la dernière validation documentée.

Le parser produit du JSON contenant les pages, le texte, les coordonnées, les liens et les références de source. L’option `--analyze` ajoute la qualité, les passages structurés et un `profile` typé ; `--hybrid` ajoute les propositions de spaCy/Ollama et `--output` permet un export local explicite. Une mention de technologie ne constitue pas une preuve de maîtrise. L’OCR et l’import depuis l’interface React restent à développer ; les relations proposées par le LLM nécessitent une revue.

**Une commande depuis `backend`**, avec l'environnement installé et le dossier `.runtime` existant :

```powershell
uv run --locked python -m app.documents "C:\chemin\cv.pdf" --analyze --output ../.runtime/analyse.json
```

La disposition, les colonnes, les rubriques, les entrées et le profil sont analysés
automatiquement. `structure.sections` est la vue hiérarchique ; les `passages`
conservent les preuves ligne par ligne. Le fichier de sortie doit être inexistant.

Pour la révision sémantique, avec Ollama démarré et le modèle indiqué déjà installé :

```powershell
uv run --locked python -m app.documents "C:\chemin\cv.pdf" --hybrid --model qwen3:4b-instruct --output ../.runtime/analyse-semantique.json
```

Une seule commande exécute ordre des lignes → proposition sémantique → résolution
des désaccords → profil. `structure.layout.pages[].ordered_text` suit la lecture
par colonne ; `profile` et `structure` sont les résultats consolidés. Les champs
`baseline_profile` / `baseline_structure` permettent la comparaison et
`hybrid.decisions` explique les décisions. Aucun téléchargement automatique de modèle.

## Fonctionnalités prévues

- **CV et offre d’emploi :** extraire les informations du candidat et les exigences du poste.
- **Matching explicable :** retrouver les passages justificatifs et distinguer les exigences démontrées, partielles ou non démontrées.
- **Analyse des écarts :** calculer un score déterministe et configurable, en affichant séparément les exigences obligatoires non satisfaites.
- **Veille du marché :** agréger les compétences demandées à partir de sources autorisées.
- **Roadmap personnalisée :** proposer des apprentissages, projets et ressources sur 30, 60 ou 90 jours.
- **Amélioration du CV et rapport :** suggérer des reformulations fondées sur les faits et produire un rapport exportable.

## Architecture et technologies

Le projet utilise un **monorepo modulaire**, avec un frontend et un backend. Les composants IA seront ajoutés progressivement selon les besoins.

| Couche | Technologies | Usage actuel |
| --- | --- | --- |
| Backend | Python 3.12, FastAPI, Pydantic | API et contrats de données |
| Parsing documentaire | PyMuPDF | Extraction locale du texte et de sa provenance |
| Frontend | React, TypeScript, Vite | Page de statut de connexion |
| Données | PostgreSQL, Qdrant, Redis | PostgreSQL : CV analysé conservé jusqu’à remplacement ou suppression (ADR-036) ; Redis : cache 1 h ; Qdrant provisionné, non utilisé |
| Qualité | Pytest, Ruff, mypy, ESLint, TypeScript | Tests et vérifications statiques |
| Environnement | uv, npm, Docker Compose, GitHub Actions | Dépendances verrouillées, environnement local et workflow CI configuré |

**MCP :** serveur `app.mcp_server` (outils de recherche de stage pour un assistant IA, transport stdio) ; voir [docs/MCP.md](docs/MCP.md). Aucun appel LLM n’est nécessaire au parsing actuel.

## Principes de conception

- **Traçabilité :** conserver la source et les passages qui justifient les résultats.
- **Fiabilité :** ne jamais inventer une compétence, une expérience ou un diplôme.
- **Explicabilité :** distinguer une similarité de texte d’une preuve de maîtrise ; le score ne représentera pas une probabilité de recrutement.
- **Confidentialité :** limiter les données conservées ou transmises ; le parser actuel fonctionne localement.
- **Efficacité mesurée :** établir une baseline avant d’ajouter du cache, du parallélisme ou des modèles plus complexes.
- **Développement progressif :** tester chaque brique et documenter les choix techniques.

## Essayer le projet

**Tester un PDF via Swagger :** ouvrir http://127.0.0.1:8000/docs après lancement du backend, se connecter d’abord avec `POST /api/v1/auth/signup` ou `/login` (le cookie de session est alors envoyé par Swagger), puis sélectionner `POST /api/v1/documents/analyze`, cliquer sur **Try it out**, choisir un fichier, puis **Execute**. Voir le [guide de test PDF](docs/TEST_PDF_API.md) pour interpréter le JSON et les limites.

Prérequis : Python 3.12, uv 0.9.11, Node.js ≥ 22.12 et npm. Docker Desktop avec moteur Linux est nécessaire pour les services conteneurisés.

### Tester le parsing PDF

Depuis la racine du dépôt :

```powershell
cd backend
uv sync --locked
uv run --locked python scripts/create_sample_cv.py
uv run --locked python -m app.documents ../.runtime/cv-synthetique.pdf
```

Le générateur crée un document synthétique de deux pages et refuse d’écraser un fichier existant. Le parser affiche son résultat en JSON. Aucun compte fournisseur IA n’est requis.

### Lancer l’application locale

Depuis la racine, créer `.env` à partir de `.env.example` s’il n’existe pas, puis remplacer la valeur de démonstration de `POSTGRES_PASSWORD` par un mot de passe local.

```powershell
docker compose up --build -d --wait
```

Le site est servi par le même conteneur : **http://127.0.0.1:8000**.

Pour modifier l'interface avec rechargement instantané, dans un autre terminal, depuis la racine :

```powershell
cd frontend
npm ci
npm run dev
```

- Site dans Docker : http://127.0.0.1:8000 ; interface en développement Vite : http://127.0.0.1:5173
- Documentation API : http://127.0.0.1:8000/docs
- Santé du backend : http://127.0.0.1:8000/api/v1/health/ready

L’interface permet de déposer un CV, de le comparer à une offre et de préparer une recherche d’offres (voir docs/PROGRESS.md). Les bases ne publient aucun port sur l’hôte. L’application reste destinée au développement local. Un compte est obligatoire avant toute fonction (inscription, connexion, « se souvenir de moi », données conservées par compte) ; voir [docs/AUTH.md](docs/AUTH.md).

Pour arrêter les conteneurs en conservant leurs volumes : `docker compose down`.

### Vérifier avant de pousser

```powershell
.\scripts\check.ps1                 # backend, frontend et compose, comme la CI
.\scripts\check.ps1 -Only backend   # un seul groupe (backend, frontend, compose)
.\scripts\check.ps1 -Clean          # réinstalle le frontend avec npm ci, comme la CI
```

Le script lance les mêmes commandes que `.github/workflows/ci.yml` et affiche un résumé. Il
renvoie le code 1 si une étape échoue. Sans `uv`, il utilise `backend\.venv` et ne vérifie
pas `uv.lock` ; installez `uv` pour reproduire la CI à l'identique.

## Organisation du dépôt

```text
backend/          API, parsing documentaire et tests
frontend/         Interface React et TypeScript
infrastructure/   Configuration complémentaire Docker
datasets/         Conventions pour les données synthétiques
experiments/      Futurs benchmarks reproductibles
docs/             Architecture, décisions et suivi du projet
.github/workflows/ Vérifications CI
scripts/          Vérification locale identique à la CI (check.ps1)
```

## Documentation

- [Guide de développement et dépannage](docs/DEVELOPMENT.md)
- [Comprendre et tester le parsing PDF](docs/PDF_PARSING.md)
- [Atelier : qualité, extraction structurée et mesures](docs/DOCUMENT_PIPELINE.md)
- [Profil CV, schéma JSON et approche NLP](docs/RESUME_PROFILE.md)
- [Extraction hybride : fonctionnement, modèle local et tests](docs/HYBRID_EXTRACTION.md)
- [Spécification fonctionnelle](docs/PROJECT_SPEC.md)
- [Architecture](docs/ARCHITECTURE.md) et [décisions techniques](docs/DECISIONS.md)
- [Roadmap](docs/ROADMAP.md) et [état détaillé de l’avancement](docs/PROGRESS.md)
- [Stack technique](docs/TECH_STACK.md) et [stratégie d’évaluation](docs/EVALUATION.md)
- [Agent d’amélioration du CV LaTeX](docs/CV_LATEX.md) (modèle conservé, propositions acceptées une à une, aucune compétence inventée)
- [Comptes et sécurité](docs/AUTH.md) (connexion obligatoire, sessions, Argon2id, CSRF, CSP, limites, garde anti-injection de prompt)
- [Documents de sujets PDF](docs/SUBJECT_DOCUMENTS.md) (catalogue ou sujet d’entreprise : plan, sujets, pourcentage gardé par sujet)
- [Serveur MCP](docs/MCP.md) (protocole, architecture, outils, sécurité, branchement d’un assistant)
- [Agent de recherche de stage](docs/INTERNSHIP_SEARCH.md) (PFE Books RSS, lecture du CV, nombre d’offres au choix, import LinkedIn en un clic, LangGraph)
- [Juge de compétences](docs/SKILL_JUDGE.md), [cache multi-niveaux](docs/CACHE.md) et [matching sémantique / retrieval](docs/SEMANTIC_MATCHING.md)

---

Projet de portfolio et de fin d’études, construit progressivement autour du Data Engineering, du RAG et de l’ingénierie des systèmes IA.
