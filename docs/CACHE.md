# Cache multi-niveaux

État au 8 décembre 2026 : **implémenté, non commité** (branche `feat/semantic-matching`).
Choix de l'utilisateur : « Mémoire + Redis, TTL 1 h ».
Complément du 12 décembre 2026 (ADR-047) : l'extraction des offres, qui ne contient aucune
donnée du CV, reste 24 h en mémoire et dans Redis (`OFFER_CACHE_TTL_SECONDS`, 86 400 au plus),
jamais sur disque.

## Niveaux

| Niveau | Où | Durée de vie | Contenu |
|---|---|---|---|
| L1 | mémoire du processus (LRU) | jusqu'au redémarrage ; 1 h max pour les données issues d'un CV | tout |
| L2 | Redis local (réseau Docker `internal`, aucun port publié) | **1 h** (`CACHE_TTL_SECONDS`, 3600 au plus, imposé par la configuration) | réponses LLM, vecteurs |
| L3 | disque, volume `cache_data` | jusqu'au changement de version (espace de noms) | **données publiques seulement** : vecteurs des noms de la taxonomie livrée |

- Lecture : L1, puis L2, puis L3. Un succès en L2 ou L3 est recopié dans les niveaux plus
  rapides.
- Clés : `SHA-256(espace de noms, clé)`. Aucun texte de CV n'apparaît dans une clé Redis ou
  un nom de fichier. Les espaces de noms incluent la version et le modèle (`llm:v1:qwen3:4b-instruct`,
  `emb:v1:bge-m3`), donc changer de modèle n'utilise jamais les anciennes valeurs.
- Valeurs :
  - réponses LLM : JSON déjà validé par Pydantic ;
  - vecteurs : float32 compactés (4 Ko pour 1024 dimensions, au lieu d'environ 20 Ko en
    JSON).
- Confidentialité :
  - les réponses LLM et les passages de CV sont « privés » : L1 et L2 seulement, avec
    expiration ;
  - seul un texte que `is_known_name` reconnaît (nom de la taxonomie ou du lexique livré)
    peut aller sur disque.
- Pannes : une erreur Redis ou disque est comptée, jamais levée. Après une erreur, Redis est
  ignoré pendant 30 s, puis réessayé. L'application continue avec L1 seul.
- Redis : `--maxmemory 256mb --maxmemory-policy volatile-lru`. L'AOF existant
  (`--appendonly yes`) écrit aussi ces clés sur le volume Redis, et elles expirent au bout
  d'une heure.
- Compteurs : `GET /api/v1/health/cache` renvoie les succès par niveau, les absences et les
  erreurs, jamais une clé ni une valeur.

## Code

- `backend/app/cache/tiers.py` : `MemoryTier`, `RedisTier`, `DiskTier`, `TieredCache` ;
- `backend/app/cache/__init__.py` : `backends_from_settings` (un client Redis partagé) ;
- utilisateurs :
  - `app/llm/cache.py` (`ResponseCache`, interface inchangée) ;
  - `app/semantic/embeddings.py` (`OllamaEmbedder`), qui sert aussi le juge de compétences ;
- dépendance ajoutée : `redis==8.2.0` (client officiel, verrouillé dans `uv.lock`). Sans
  `REDIS_URL` (tests, backend local sans Docker), seul L1 est actif.

## Mesures (`scripts/benchmark_quality.py --suite latency`, 8 décembre 2026)

Chaque exécution utilise un préfixe Redis qui lui est propre, pour que la passe « froide »
ne soit jamais servie par une exécution précédente. « Après redémarrage » signifie un cache
mémoire vide avec les mêmes Redis et disque.

| Étape | Froid | L1 mémoire | Après redémarrage |
|---|---|---|---|
| Embeddings d'un CV (10 CV, p50 / p95) | 0,49 s / 3,25 s | 0,0007 s | 0,006 s / 0,016 s (Redis, 100 % de succès) |
| Vecteurs des 143 noms de la taxonomie | 2,44 s | — | 0,016 s (disque, 100 % de succès) |
| Extraction LLM d'une offre (6 offres, p50 / p95) | 9,0 s / 46,7 s | 0,015 s | 0,017 s / 0,24 s (Redis, 100 % de succès) |

Résultats bruts : `experiments/cache-latency-2026-12-08.json`.

## Limites

- Le gain n'existe que pour un contenu **identique** : une offre ou un CV modifié d'un
  seul caractère repasse par le modèle. Les prompts sont stables (style `static`), mais
  aucune normalisation n'est faite avant le calcul de la clé.
- Aucune isolation par utilisateur : le projet est local et mono-utilisateur. Avant un
  usage multi-utilisateur, il faudra préfixer les clés par utilisateur et prévoir la
  suppression à la demande (AGENTS.md).
- Mesures prises sur une seule machine (RTX 4050, VM Docker de 8 Go). Le p95 froid dépend
  du chargement des modèles.
