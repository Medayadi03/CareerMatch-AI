# Matching sémantique (3.2)

Couche ajoutée **au-dessus** du matching déterministe. Elle cherche dans le CV les passages qui
parlent de chaque exigence de l'offre, même avec d'autres mots, et explique son classement.
**Elle ne modifie ni le score ni le verdict** : pas de double comptage, aucun point ajouté sans
explication. Une similarité n'est pas une maîtrise (AGENTS.md).

Tout est local : embeddings `bge-m3` via Ollama (`/api/embed`), 0 token LLM. Le CV n'est envoyé
à aucun service externe. Seuls les noms de la taxonomie sont envoyés à l'API ESCO, une fois, au
moment de construire le snapshot.

## État de la checklist

| Étape | État | Où |
|---|---|---|
| 1. Normalisation ESCO + alias | Implémenté | `app/matching/esco.py`, snapshot `app/matching/data/esco-snapshot.json` |
| 2. Embeddings | Implémenté (bge-m3 local) | `app/semantic/embeddings.py` |
| 3. Matching sémantique | Implémenté | `app/semantic/engine.py`, `POST /api/v1/semantic` |
| 4. BM25 + Dense | Implémenté (fusion RRF, k = 60) | `app/semantic/bm25.py`, `retrieval.py` |
| 5. Reranking | Implémenté, déterministe et expliqué (choix de l'utilisateur) | `retrieval.py` |
| 6. Compétences transférables | Implémenté, taxonomie seulement | `engine.py` |
| 7. Preuves dans le CV | Implémenté | `PassageHit` (passage, lignes sources, raisons) |

Dans le site : la carte « Matching sémantique » s'affiche sur la page Offre, et la carte
« Rechercher dans mon CV par le sens » sur la page CV (`POST /api/v1/semantic/search`).

## ESCO

- Le snapshot est construit par `scripts/build_esco_snapshot.py`. Il n'accepte que les
  correspondances exactes de libellé. Résultat du 6 décembre 2026 : 31 noms reliés sur 136,
  0 erreur réseau.
- Chaque concept reçoit une relation, calculée au chargement :
  - **équivalent** : le libellé préféré, une fois la précision entre parenthèses retirée, est la
    compétence elle-même ou son acronyme (NLP ↔ natural language processing). Dans ce cas
    seulement, les libellés ESCO élargissent la recherche et servent d'alias ;
  - **plus large** : le nom n'a correspondu qu'à un libellé alternatif d'un concept plus large
    (Git → « tools for software configuration management », HTML, Oracle, Data analysis,
    ETL). Le concept est affiché « (plus large) » pour le contexte, mais il n'élargit jamais
    la recherche.
- Les précisions entre parenthèses (« Python (programmation informatique) ») sont retirées
  avant la recherche. Avant ce correctif, le mot « informatique » faisait remonter
  « Cycle ingénieur en informatique industrielle » comme preuve de Machine Learning.
- Homonymes exclus après lecture du snapshot (`HOMONYMS`) : Transformers (= machines
  électriques dans ESCO) et Spark (= SPARK, le langage dérivé d'Ada). Le fichier versionné reste
  la réponse brute de l'API.
- Attribution : © European Union, ESCO, réutilisation autorisée (décision 2011/833/UE).

## Recherche hybride, reranking et pertinence

1. Le CV est découpé en passages : une puce, une description, une ligne de technologies, une
   compétence, une certification. Chaque passage garde sa référence et ses lignes sources.
2. BM25 (k1 1,5, b 0,75) classe les passages par mots communs avec la requête et ses synonymes
   (taxonomie et ESCO équivalent). Une requête qui nomme un domaine (« Backend ») est aussi
   classée par les outils de ce domaine et de ses sous-domaines dans la taxonomie (FastAPI,
   Django…). Ces outils servent **au classement seulement** : ils ne donnent ni bonus
   lexical ni pertinence `mots`, et la raison est écrite (« outil du domaine écrit :
   FastAPI ») (8 décembre 2026).
3. Dense : similarité cosinus des embeddings bge-m3.
4. Fusion RRF : `1/(60 + rang BM25) + 1/(60 + rang dense)`.
5. Reranking expliqué :
   - score de base : la fusion RRF divisée par son maximum ;
   - bonus : +0,10 pour un passage d'expérience, de projet ou d'association, +0,05 pour une
     certification, +0,10 quand les mots de la requête sont écrits tels quels ;
   - total divisé par son maximum (1,20), donc entre 0 et 1, **sans plafond**. Jusqu'au
     7 décembre, le score était plafonné à 1 : l'entrée « PyTorch » de la liste de
     compétences (RRF 1,0 + mots) était alors à égalité avec le projet qui utilise PyTorch, et
     l'égalité était départagée par le cosinus en faveur de la liste. Le bonus « pratique »
     n'avait donc aucun effet (corrigé le 8 décembre 2026).
   Ce score est **relatif** : il sert à classer et ne prouve rien. Le site l'affiche en
   détail sous le nom « Rang relatif ».
6. **Pertinence absolue**, la seule utilisée pour afficher une preuve :
   - `mots` : tous les mots de la requête, ou d'un de ses synonymes, sont présents dans le
     passage ;
   - `sens` : cosinus ≥ 0,50, **sur une phrase écrite seulement**. Les listes de noms
     (compétences, ligne de technologies, titre et organisation, certifications) sont exclues,
     parce que la similarité nom contre nom n'est pas fiable sur bge-m3 ;
   - sinon le passage n'est pas pertinent. La recherche libre n'affiche que les passages
     pertinents et dit « aucun passage pertinent » quand il n'y en a pas.

## Statuts d'une exigence

- `confirme` : le matching déterministe l'a trouvée. Le passage affiché est pris parmi les
  entrées du CV que le matching a citées, en préférant celui qui écrit le terme. Ce n'est
  jamais simplement le premier résultat de la recherche.
- `preuve_possible` : le matching n'a rien trouvé, mais un passage est pertinent. Il est
  affiché « à vérifier » et n'est jamais compté dans le score.
- `aucune_preuve` : aucun passage pertinent.

Compétences transférables : seulement les substituts de la taxonomie que le matching a utilisés
(LangGraph → LangChain, « même famille », pas équivalent). La version qui comparait les noms
par embeddings a été retirée : elle proposait « Kubernetes transférable pour Machine Learning »
(cosinus 0,72).

## Calibration (mesurée, petit jeu synthétique)

`PYTHONPATH=. python scripts/calibrate_semantic.py` (Ollama local, bge-m3) donne, le
6 décembre 2026 :

| Paires | Liées | Non liées |
|---|---|---|
| Requête ↔ phrase du CV | 0,416 à 0,645 | 0,357 à 0,451 |
| Nom ↔ nom | 0,373 à 0,734 | 0,479 à 0,721 |

- Avec le seuil de 0,50 sur les phrases, 5 paires liées sur 7 sont retenues et aucune paire non
  liée. NLP ↔ « chatbot RAG » (0,416) et MLOps ↔ « déploiement MLflow » (0,446) sont manquées.
- Les noms seuls ne sont pas séparables, c'est pourquoi ils sont exclus du critère `sens`.
- Ces chiffres portent sur 12 phrases et 8 paires de noms. Ils bornent le seuil, ils ne
  mesurent pas une précision générale.

Résultat live (CV et offre synthétiques, 11 passages) :
- 7 exigences confirmées, 0 preuve possible, 8 sans preuve, en environ 1,7 s ;
- la recherche « Kubernetes » trouve « K8s » (0,967) ;
- les recherches « comptabilité », « travail en équipe » et « vision par ordinateur »
  renvoient « aucun passage pertinent », ce qui est correct puisque le CV n'en parle pas.

## Qualité du retrieval (benchmark, 8 décembre 2026)

`scripts/benchmark_quality.py --suite retrieval` : 10 CV synthétiques (cv-eval-v1), profils
construits sans LLM, 121 requêtes. Une entrée de pratique est pertinente quand elle liste la
technologie. Familles de requêtes : nom exact, alias de la taxonomie, domaine. Métriques sur
les entrées distinctes.

| Classement de production | R@1 | R@3 | MRR | nDCG@5 |
|---|---|---|---|---|
| Référence (score plafonné) | 0,537 | 0,959 | 0,749 | 0,811 |
| Sans plafond | 0,860 | 0,975 | 0,917 | 0,935 |
| + outils du domaine | **0,917** | **0,992** | **0,955** | **0,967** |

Détail par famille (version finale) :
- nom exact : R@1 0,986, contre 0,563 avant ;
- alias : R@1 0,950, contre 0,550 ;
- domaine : R@1 0,733, contre 0,467.

Résultats bruts : `experiments/retrieval-2026-12-08.json` (référence :
`experiments/quality-baseline-2026-12-08.json`).

**Prudence** : la pertinence du jeu est construite à partir de la taxonomie, et
l'expansion par les outils du domaine utilise cette même taxonomie. Le gain en domaine est
donc en partie mécanique. Le gain dû à la suppression du plafond, lui, ne dépend pas de
cette construction. Le dense seul reste faible en domaine (MRR 0,316), ce qui confirme que
les noms de domaine seuls se comparent mal par embeddings.

## Limites connues

- Seuils mesurés sur peu d'exemples, à recalibrer sur un corpus synthétique plus large.
- Couverture ESCO faible (31 sur 136) : beaucoup d'outils récents (LangChain, Qdrant, MLflow)
  ne sont pas dans ESCO.
- Pour une exigence `confirme` trouvée « via le domaine », le passage affiché vient de l'entrée
  citée par le matching, même si sa pertinence est faible.
- Le premier appel charge bge-m3 (environ 60 s). Les appels suivants prennent environ 2 s.
  `OLLAMA_MAX_LOADED_MODELS=2` garde qwen3 et bge-m3 chargés ensemble.
