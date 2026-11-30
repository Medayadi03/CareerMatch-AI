# Choix et routage des modèles LLM

Statut : **implémenté** (registre, filtres, routeur en cascade, banc d'essai) ;
la table de résultats ci-dessous provient de `experiments/extraction-eval-v1-*.json`.

## 1. Principe : on ne choisit pas « un » modèle, on choisit un ordre de modèles

Chaque appel d'extraction (une section de CV) passe par un `CascadeRouter`
([backend/app/llm/routing.py](../backend/app/llm/routing.py)) :

```
section ──► modèle petit (rapide, peu coûteux) ──► vérification par le code
                                   │ acceptée ? ──► oui : terminé (cas courant)
                                   └─ non (sortie invalide, indisponible,
                                      trop de valeurs absentes de la source)
                                       ──► modèle plus grand ──► vérification
```

Le coût moyen reste proche du petit modèle, tandis que les sections difficiles
bénéficient du grand. Le critère d'acceptation n'est pas l'avis d'un autre LLM :
c'est la vérification déterministe déjà utilisée pour l'ancrage (valeurs trouvées
dans le PDF, entrées non vides). Il ne coûte donc aucun token.

## 2. Méthode de sélection en deux étapes

### Étape A — filtres éliminatoires (avant tout benchmark)

Définis dans [backend/app/llm/registry.py](../backend/app/llm/registry.py) :

| Critère | Raison |
|---|---|
| Exécution locale (Ollama) | Les CV sont des données personnelles : aucun envoi externe sans décision explicite. |
| Raisonnement désactivable (`think=false`) | Un modèle qui produit obligatoirement des tokens de réflexion (deepseek-r1) paie des centaines de tokens invisibles par appel. |
| Sortie contrainte par schéma JSON | Supprime les sorties non analysables et le texte superflu. |
| Tient entièrement en VRAM | Sinon déchargement partiel sur CPU : latence ×3 à ×6 observée. Estimation : poids + 0,4 + 0,08 × milliards de paramètres (calibré sur le 4B : 3,2 Go mesurés). |

Sur la machine de développement (RTX 4050, 6 Go) :

| Modèle | Poids | Estimation totale | Verdict |
|---|---|---|---|
| qwen3:4b-instruct | 2,5 Go | 3,2 Go | candidat principal |
| qwen2.5-coder:7b | 4,7 Go | 5,7 Go | candidat (limite) |
| qwen3:8b | 5,2 Go | 6,3 Go | hors VRAM : seulement en repli |
| deepseek-r1:8b | 5,2 Go | — | exclu (raisonnement obligatoire) |

### Étape B — mesure sur le corpus d'évaluation

`python -m scripts.evaluate_extraction --configs ... --out ...` exécute chaque
configuration sur les CV synthétiques de `datasets/cv-eval-v1/` et mesure :

- **qualité** : précision / rappel / F1 par fait atomique (identité, contacts,
  présentation, entrées et leurs champs, technologies, sous-sections, compétences,
  catégories, langues, certifications) ;
- **coût** : appels, tokens de prompt et de sortie, temps de prefill, latence p50/p95
  par CV, sections escaladées, et taux de cache au second passage.

Règle de décision : **le modèle principal est le moins coûteux dont le F1 est à
moins de 2 points du meilleur** ; le modèle de repli est celui qui corrige le plus
de sections refusées par le principal.

## 3. Techniques de réduction des tokens (toutes implémentées)

| Technique | Où | Effet |
|---|---|---|
| Règles d'abord : contacts, résumé, centres d'intérêt sans LLM | `extractor.RULE_KINDS` | 0 token pour ces sections |
| Un appel par section au lieu d'un appel global | `extractor._process` | petits contextes, échecs isolés, cache par section |
| Prompt système **statique** partagé par tous les appels | `prompts.STATIC_SYSTEM` | préfixe réutilisé par le serveur : prefill 468 ms → ~45 ms (825 tokens) |
| Schéma imposé par décodage contraint, jamais recopié dans le prompt | `gateway.generation_schema` | aucune description de schéma en entrée |
| Le modèle renvoie des valeurs courtes ; descriptions et puces reconstruites par le code | `entries.py` | sortie divisée par ~2 et suppression des boucles |
| Bornes de longueur dans la grammaire | `gateway.GRAMMAR_MAX_LENGTH` | une boucle de répétition coûte au plus 100 caractères |
| Budget de sortie proportionnel à la taille de la section | `prompts.output_budget` | plafond de coût par section |
| Fenêtre de contexte fixe (4096) | `gateway.CONTEXT_BUCKETS` | aucun rechargement du modèle (31 s évités) |
| Cache exact des réponses validées | `cache.ResponseCache` | 0 appel pour une section déjà vue |
| Cascade : grand modèle seulement en cas d'échec vérifié | `routing.CascadeRouter` | coût moyen proche du petit modèle |

## 4. Configuration

```
OLLAMA_MODEL=qwen3:4b-instruct      # modèle principal
LLM_FALLBACK_MODEL=                  # ex. qwen3:8b pour activer la cascade
LLM_PROMPT_STYLE=static              # static | per_task (A/B)
LLM_CACHE_ENTRIES=512                # 0 = sans cache
```

## 5. Limites

- Corpus synthétique de développement : il a servi à mettre au point les règles et
  les prompts. Les scores ne sont pas une précision généralisable à de vrais CV.
- Le comptage de tokens d'Ollama inclut le préfixe mis en cache : la réduction de
  calcul apparaît dans `prefill_ms`, pas dans `prompt_tokens`.
- Les mesures de latence dépendent du GPU et de la charge ; elles sont comparables
  entre configurations d'un même run, pas d'une machine à l'autre.

## 6. Résultats

Campagne 2 : `experiments/extraction-eval-v1-models.json`. Elle porte sur 10 CV et 608 faits
atomiques, avec Ollama 0.32.15 sur une RTX 4050 Laptop (6 Go). Toutes les configurations
utilisent le prompt `sectioned-v5-static` et un contexte de 4096.

| Configuration | F1 | P | R | p50 / CV | p95 / CV | Chargement à froid | Tokens entrée + sortie / CV |
|---|---|---|---|---|---|---|---|
| qwen3:4b-instruct | **0,977** | 0,969 | 0,985 | **17,9 s** | 26,2 s | déjà chargé | 5 968 + 985 |
| qwen2.5-coder:7b | 0,967 | 0,948 | 0,987 | 45,3 s | 58,1 s | 158 s | 5 968 + 997 |
| qwen3:8b | 0,957 | 0,961 | 0,952 | 80,9 s | 133,1 s | 404 s | 5 916 + 950 |
| cascade 4b → 8b | 0,877 | 0,962 | 0,806 | 31,4 s | 1 080 s | 52 s + 190 s | 4 248 + 660 |

Lecture :

- **Le 4B est retenu.** Il obtient le meilleur F1 et il est 2,5 fois plus rapide que le 7B,
  4,5 fois plus rapide que le 8B. Un modèle plus grand n'apporte rien ici, parce que le code
  fait déjà la structure (dates, puces, vérification).
- Le 7B coder est parfait sur `entry_fields` (1,0 contre 0,95 pour le 4B). Il est en revanche
  plus faible sur les technologies (0,82) et les compétences (0,97).
- Le 8B prend plus de place en VRAM. Il approche alors de la limite des 6 Go et ralentit
  (p95 de 133 s). Une section a fini en repli.
- **La cascade échoue pour une raison d'infrastructure, pas de qualité.** Les deux modèles
  ne tiennent pas ensemble en VRAM. Sur cv01 à cv03, chaque appel a provoqué un déchargement
  puis un rechargement, qui ont dépassé le délai de 60 s. Les 18 sections « escaladées » sont
  des erreurs de fournisseur, pas des échecs de vérification, et 0 token a été produit. Sur
  cv04 à cv10, sans escalade, la cascade donne exactement les scores du 4B.
  **Conséquence :** la cascade ne vaut que sur une machine qui garde les deux modèles
  résidents. Sur 6 Go, `LLM_FALLBACK_MODEL` doit rester vide.
- Erreurs restantes du 4B : `technologies` (F1 0,90) et `entry_fields` (0,95, surtout des
  faux positifs de titre et d'organisation).

Le cache exact rejoue le corpus entier en 0,55 s, sans aucun appel au fournisseur.

### Campagne 3 : 4B après les vérifications déterministes des entrées

Fichier : `experiments/extraction-eval-v1-4b-entries-fix2.json`. Même corpus, même modèle,
même prompt. Seul le code de vérification change :

- dates sur la ligne sous le titre ;
- puces coupées recollées ;
- ligne « Technologies : » ;
- titre coupé seulement devant l'organisation ou la date ;
- organisation tronquée complétée par son segment ;
- organisation identique au titre supprimée ;
- lieu contenu dans l'organisation supprimé ;
- technologies nettoyées (« Helm charts » → « Helm », « 40k articles » rejeté).

| Run | F1 | P | R | entry_fields | technologies | p50 / CV |
|---|---|---|---|---|---|---|
| Campagne 2 (avant) | 0,977 | 0,969 | 0,985 | 0,950 | 0,901 | 17,9 s |
| Run intermédiaire (`…-entries-fix.json`) | 0,968 | 0,964 | 0,972 | 0,939 | 0,881 | 21,8 s |
| **Campagne 3** | **0,990** | **0,992** | **0,989** | **1,000** | 0,916 | 22,3 s |

Le run intermédiaire est moins bon pour deux raisons :

- un rechargement du modèle a fait dépasser le délai sur 2 sections de cv01 ;
- la variance de sortie du modèle a donné des organisations tronquées et des technologies
  avec un suffixe. Les règles ajoutées ensuite absorbent ces deux défauts.

La latence varie entre runs avec la charge GPU, sans changement de tokens par CV.

Limite honnête : ces règles ont été mises au point en regardant ce corpus. Le gain sur des
CV jamais vus reste à mesurer avec un corpus de test séparé (prochaine étape). La seule
catégorie encore imparfaite est `technologies` (5 faux positifs, 7 oubliés).
