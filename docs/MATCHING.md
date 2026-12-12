# Comparaison CV ↔ offre et évaluation « recruteur senior »

Implémenté le 2 décembre 2026. Phase 3 validée par l'étudiant, qui a proposé la stratégie :
domaines de l'offre → domaines du candidat → usage des technologies dans ses projets.

## La stratégie retenue, et ce qui a été changé pour consommer moins de tokens

La stratégie est conservée telle quelle :

1. les domaines de l'offre ;
2. les domaines où le candidat a travaillé, avec ce qui est commun ;
3. l'usage réel des technologies dans les expériences et les projets.

Un seul point change : **les étapes 1 à 3 sont faites par le code, pas par le LLM.** Le LLM
n'écrit que l'avis du recruteur, en **un seul appel**, sur une fiche de faits numérotés
(F1, F2…) : environ 670 tokens d'entrée au lieu de plusieurs milliers pour le CV et l'offre
entiers.

| Étape | Qui | Tokens |
|---|---|---|
| Offre → exigences (obligatoire, facultatif, cité) | règles + 4B (OFFER_EXTRACTION.md) | déjà payés |
| Exigence → domaine, famille d'outils, alias | taxonomie versionnée (`skills-v2`) | 0 |
| Preuve dans le CV : pratiqué (expérience, projet), déclaré (compétences), étudié (formation), en apprentissage | code | 0 |
| Couverture, alignement des domaines, score, verdict | code | 0 |
| Avis : synthèse, points forts, lacunes, conseils, questions d'entretien | 1 appel LLM sur les faits | environ 670 + 640 |

Pourquoi c'est aussi plus **solide** :

- un score calculé par le code est reproductible et explicable ; un LLM varie d'un appel à
  l'autre (variance observée sur le CV) ;
- le modèle ne voit ni le nom du candidat ni le texte brut, seulement des faits vérifiés.

## Couverture d'une exigence (`app/matching/matcher.py`)

| État | Exemple | Crédit |
|---|---|---|
| pratiqué | Docker cité dans un projet ou une expérience | 1,0 |
| pratiqué via le domaine | l'offre demande « Deep Learning » ; PyTorch est utilisé en stage | 0,8 |
| déclaré / étudié | seulement dans les compétences, ou un cours de la formation | 0,6 |
| outil proche | TensorFlow demandé, PyTorch utilisé (même famille) | 0,7 (0,4 si seulement déclaré) — ADR-042 |
| adaptable | l'outil demandé n'est jamais utilisé, mais des outils du même domaine sont pratiqués (YOLO demandé, un projet de vision par ordinateur réalisé) ; idée de l'utilisateur du 6 décembre 2026 | 0,35 (0,2 si domaine proche) |
| certifié | seulement dans une certification ou un cours en ligne (« Deep Learning with PyTorch », DataCamp). Preuve légère, choix de l'utilisateur du 6 décembre 2026 ; jamais cumulée avec une preuve plus forte | 0,4 |
| en apprentissage | « Kubernetes (en cours) » | 0,3 |
| absent | | 0 |

Taxonomie `skills-v3` (6 décembre 2026) :
- domaine racine **Intelligence artificielle**. « AI », « IA », « Artificial Intelligence »
  et « intelligence artificielle » désignent la même compétence. La chaîne de domaines va
  de Vision par ordinateur à Deep Learning, puis Machine Learning, puis Intelligence
  artificielle : un projet PyTorch prouve donc « AI » ;
- concept **AI frameworks** (« frameworks d'IA », « ML frameworks »…) : il est satisfait par
  l'un de ses outils (PyTorch, TensorFlow, Keras, scikit-learn, Hugging Face, LangChain…).
  Un outil seulement déclaré donne « déclaré » ;
- une rubrique de compétences portant le nom d'un domaine connu (« Artificial Intelligence:
  … », « AI Frameworks: … ») déclare aussi ce domaine ;
- « ai » n'est jamais lu après une apostrophe : le « j'ai » français n'est pas de l'IA.

Les noms sont normalisés par la taxonomie : « k8s » = Kubernetes, « sklearn » =
scikit-learn, « sécurité informatique » = Cybersécurité. Les noms inconnus de la taxonomie se
comparent par nom exact normalisé. ESCO serait plus large, mais demande une validation de phase
distincte (AGENTS.md).

## Capacité d'adaptation et plan d'action (6 décembre 2026, skills-v5)

Quand une technologie demandée n'est pas prouvée par le CV, on regarde si le candidat a
pratiqué son domaine.

- **Même domaine**, ou un de ses sous-domaines : statut « adaptable », crédit 0,35.
- **Domaine proche**, crédit 0,2. Trois cas comptent :
  - le domaine parent direct (Deep Learning pratiqué, YOLO demandé) ;
  - un domaine frère, c'est-à-dire avec le même parent direct hors racine (Deep Learning et
    MLOps) ;
  - deux domaines déclarés voisins (`NEIGHBOURS` : RAG et bases vectorielles, backend et
    bases de données…).
  Avoir seulement un ancêtre lointain en commun ne compte pas : YOLO n'est pas proche de
  LangGraph.
- **Bases** : seuls les outils pratiqués (projets, expériences) servent de base, les outils
  d'une famille d'abord. Un domaine pratiqué ne sert de base que s'il n'y a aucun outil.
- **Ordre des crédits** : outil proche de la même famille pratiqué (0,7) > déclaré (0,6) >
  outil proche seulement déclaré = certifié (0,4) > adaptable
  (0,35) > adaptable proche (0,2). Pas de cumul.
- **Score d'adaptation** = Σ poids × a / Σ poids sur les technologies non prouvées, avec
  a = 1 pour un outil de la même famille ou le même domaine, 0,5 pour un domaine proche et
  0 sinon. Il est affiché à part et n'est ni une maîtrise ni une probabilité d'embauche.
- **Plan d'action**, généré par code, au plus 6 technologies :
  - un mini-projet : refaire le projet de base avec Z (même domaine), ou ajouter Z au projet
    de base (domaine proche) ;
  - les notions à réviser dans le domaine (`DOMAIN_TOPICS`) ;
  - une phrase d'entretien honnête : « n'écrivez pas Z comme compétence avant de l'avoir
    utilisé ».
  Les deux premiers plans des technologies obligatoires rejoignent les recommandations.

## Score

Formule « domaine d'abord », choisie par l'utilisateur le 6 décembre 2026 (taxonomie
skills-v4, ADR-025).

- **Ce qui est noté** : seulement les technologies et les domaines.
  - Les termes génériques (« Engineering », « Software », « Development », « Design »…) sont
    listés à part et ne sont jamais notés.
  - Un terme inconnu, ni technologie ni domaine (« Stakeholder management »), est affiché
    « non évalué » et reste hors du score. Un nom qui a la forme d'un produit (majuscule
    interne, chiffre, `.js`, `#`, `+`, sigle) reste traité comme une technologie.
  - Les mots de domaine sont compris : « Natural language » = NLP, « Security » =
    Cybersécurité, « Privacy » = Protection des données (RGPD).
  - Une offre sans technologie ni domaine affiche « non évaluable » au lieu d'un pourcentage.
- **Domaine principal** : c'est le domaine du projet de l'offre. Chaque exigence ajoute son
  poids à son domaine et à tous les domaines parents (LangChain → IA générative → NLP →
  Machine Learning → Intelligence artificielle). Un domaine nommé dans le titre ajoute un poids
  d'exigence obligatoire. En cas d'égalité, le domaine le plus précis l'emporte. Les exigences
  du domaine principal, ou de l'un de ses sous-domaines, comptent ×1,5.
- **Score des exigences** = Σ poids × crédit / Σ poids, avec les poids obligatoire 3,
  facultatif 1, cité 0,5, multipliés par 1,5 dans le domaine principal. Chaque exigence compte
  une seule fois. Les langues sont comparées en
  niveau CECRL (« courant » ≥ B2).
- **Alignement des domaines** = part pondérée des domaines de l'offre où le candidat a pratiqué
  (1) ou déclaré (0,5) des compétences. C'est l'idée « domaines compatibles » de la stratégie.
  Sans ce terme, le CV cybersécurité (stage SOC, Splunk pratiqué) n'obtenait que 9/100 sur une
  offre SOC.
- **Score = 65/25 exigences / alignement des domaines, rapportés à 100 (72 % / 28 %).**
  Historique : 80/20, puis 40 % domaines + 60 % exigences (6 décembre 2026), puis
  65/25/10 avec 10 % d'« objectifs » (7 décembre 2026).
- **Objectifs retirés (9 décembre 2026, décision de l'utilisateur)** : les missions d'une
  offre décrivent le travail du stage, pas ce que le CV doit déjà prouver. Retrouver leurs
  mots dans un projet mesurait surtout une ressemblance de vocabulaire (« appel d'offres »
  trouvé dans un projet sans rapport). Les missions restent affichées dans « Ce que demande
  l'offre », à titre d'information, et ne sont pas notées.
- **Bonus (≤ 5 points)** : un terme affiché mais non noté (hors taxonomie, ex. « n8n »)
  présent dans le CV ajoute un petit bonus (pratiqué = plein crédit, seulement déclaré =
  moitié, pondéré par l'importance). Absent, il ne retire rien. Les technologies « à
  confirmer » d'une image (VLM seul) n'en donnent jamais.
- Dans le test unitaire de référence (offre sans objectifs) : 76 avec 40/60, **74** avec
  65/25, et le verdict repasse de « fort » à « bon ». Aucune recalibration des seuils.
- Effet mesuré sur un exemple (offre synthétique « AI Engineer » avec Privacy, Security et
  Engineering, CV synthétique IA) : environ 42 avec l'ancienne formule, 50 avec la nouvelle.
  Dans le test unitaire de référence : 72 avant, 76 après, et le verdict passe de « bon » à
  « fort ». Ces deux exemples ne constituent pas une évaluation sur un corpus.
- Verdict par seuils (fort ≥ 75, bon ≥ 55, partiel ≥ 35, faible). Il est plafonné à
  « partiel » si moins de la moitié des obligatoires est couverte.
- Le savoir-être n'est pas noté, car un CV ne le prouve pas. Il devient une question
  d'entretien.
- L'expérience (mois cumulés, chevauchements fusionnés) et la formation sont des faits montrés
  au recruteur, pas des termes du score.
- **Ce n'est pas une probabilité d'embauche.**

## Avis du recruteur senior : vérifié avant d'être montré (`recruiter.py`)

Le modèle reçoit la fiche de faits, le score et le verdict calculés, et la consigne d'expliquer
sans rien changer. Chaque point doit citer ses faits. Le code rejette un point dans trois cas :

| Rejet | Exemple observé |
|---|---|
| `unknown_fact` | cite F99, qui n'existe pas |
| `unsupported_mention` | nomme un outil absent de toute la fiche (« Spark », « Whisper ») |
| `contradicts_facts` | « absence de projet intégrant Docker » alors que Docker est pratiqué |

Nommer l'outil proche d'une compétence manquante reste permis (« Mistral absent, outil
proche : Llama 3 »). Si l'appel échoue, un avis déterministe tiré des mêmes faits est renvoyé
(`status: fallback`).

Leçons de mise au point, toutes mesurées :

- Le motif regex `^F\d+$` dans le schéma fait échouer le compilateur de grammaire d'Ollama
  (HTTP 400).
- Une borne de longueur supérieure à 200 caractères est retirée de la grammaire. Le modèle écrit
  alors plus long que la validation n'accepte (1 441 tokens perdus).
- `maxItems` n'est pas imposé par la grammaire. Les listes sont donc tronquées par le code, au
  lieu d'être rejetées.

## Recruteur senior connecté à l'ATS v2 (étape 10, 4 décembre 2026)

Avant le 4 décembre, l'avis ne voyait que le matcher. Il reçoit maintenant aussi le
**filtre ATS v2** et les **signaux du recruteur senior** (MATCHING_SPEC §3.3). Tout est
calculé par le code ; le modèle explique seulement, toujours en un seul appel
(`recruiter-v3`).

Ordre dans `POST /api/v1/match` :

1. matching (couverture, domaines, score), inchangé ;
2. ATS v2 sur le même CV et la même offre (0 token) : éligibilité, mots-clés, preuves ;
3. signaux senior (`app/matching/senior.py`, 0 token), construits sur les preuves de l'ATS
   et non sur une nouvelle extraction ;
4. un appel LLM sur la fiche de faits, puis vérification.

### Signaux du recruteur senior

| Signal | Règle | Exemple |
|---|---|---|
| Pertinence | compétences de l'offre que l'ATS a trouvées dans cette expérience ou ce projet | `experience[0]` : Kubernetes, FastAPI |
| Contribution | verbe au participe, à l'infinitif ou à la 1re personne (« j'ai », « conçu », « développé », « built ») ; un nom comme « Développement d'un… » décrit le projet sans dire le rôle de la personne | « j'ai » |
| Profondeur | déploiement, tests, CI/CD, évaluation | déploiement, tests |
| Résultats | chiffre lié à un effet (%, ms, utilisateurs, F1…) | « 40 % » |
| Cohérence | compétences techniques déclarées mais jamais utilisées dans une expérience ou un projet. Le savoir-être et les langues sont exclus, car un texte de projet ne les montre pas | Docker |
| Écriture | terme écrit autrement que dans l'offre, qu'un ATS littéral peut manquer | « Kubernetes (offre : K8s) » |
| Liens vérifiables | GitHub, portfolio, LinkedIn | GitHub |

Un signal absent veut dire « non écrit », jamais « non fait ». Dans l'avis, il devient un
conseil de rédaction, pas une lacune de compétence.

### Ce que reçoit le modèle

- `ÉLIGIBILITÉ ATS` dans l'en-tête ;
- un fait par critère bloquant applicable (niveau d'études, expérience, langues). Avec
  l'ATS, ces faits remplacent ceux du matcher sur l'expérience et la formation : **une
  seule source par fait** ;
- les contraintes à confirmer, marquées non bloquantes ;
- les mots-clés de l'ATS (obligatoires trouvés, scores littéral et normalisé) et le nombre
  de fautes ;
- au plus 4 faits `[preuve]`, un par expérience ou projet pertinent, avec sa contribution,
  sa profondeur et ses résultats ;
- la cohérence et les liens.

### Vérifications ajoutées

| Rejet | Règle |
|---|---|
| `contradicts_eligibility` | « le candidat est éligible » alors que l'ATS dit `non_eligible`, ou « pas éligible » alors qu'il ne le dit pas. Seul l'adjectif compte : « son éligibilité dépend du diplôme » n'est pas une affirmation |

- Le statut d'éligibilité de l'avis (`review.eligibility`) est **recopié par le code**,
  jamais écrit par le modèle.
- L'avis de repli l'indique aussi.
- Quand le matcher et l'ATS ne sont pas d'accord sur une compétence (pratiquée selon l'un,
  non trouvée par l'autre), le désaccord est affiché dans `warnings` et
  `senior.disagreements`, sans être résolu en silence.

## API

- `POST /api/v1/match` : `{cv_id, offer_id, review?, language?}`. Les identifiants viennent de
  `/cv/extract` et `/offers/extract`, sans nouvelle extraction. La réponse contient le score et
  ses deux composantes, le verdict, la couverture des obligatoires et des facultatives, les
  domaines, l'état de chaque exigence avec sa preuve, les langues, l'expérience, la formation,
  l'avis et des `warnings` si une extraction était incomplète. Depuis l'étape 10, la réponse
  contient aussi `ats` (éligibilité, raison, scores littéral et normalisé, obligatoires
  trouvés, lisibilité) et `senior` (signaux ci-dessus).
- `GET /api/v1/match/{id}/details` : rapport complet, rapport ATS v2 complet, signaux, fiche
  de faits envoyée au modèle, trace de l'appel et phrases rejetées.

## Mesures

`experiments/match-eval-v1-4b.json` : 5 CV synthétiques × 5 offres synthétiques, avec
qwen3:4b-instruct en local. L'attendu a été fixé avant l'exécution : chaque CV doit obtenir son
meilleur score sur son offre « naturelle ».

| Mesure | Résultat |
|---|---|
| Bonne offre classée première | 4 CV sur 5 |
| Score moyen du couple attendu / des autres couples | 54,4 / 23,2 |
| Points de l'avis conservés après vérification | 90,7 % (24 rejetés : 11 outils non justifiés, 7 contradictions, 6 faits inconnus) |
| Avis complets | 22 sur 25 (3 avis de repli : le serveur Ollama s'est arrêté pendant la campagne, sortie 255) |
| Coût moyen d'un avis | 668 tokens d'entrée + 639 de sortie, 20 s |

Le cas manqué est expliqué, et les règles n'ont pas été retouchées pour le « réussir ». Le CV
« ML » (cv06) ne contient Python nulle part et comporte un stage de data analyst (Tableau, SQL
Server). L'offre IA exige Python, absent ; l'offre analyste demande SQL (pratiqué) et Power BI
(outil proche : Tableau). Son classement 69 contre 64 est donc défendable.

Limites :

- 25 couples synthétiques seulement ; la taxonomie a été écrite par nous ;
- aucune évaluation humaine de la qualité des conseils pour l'instant ;
- l'arrêt du conteneur Ollama sous charge reste à investiguer (mémoire du conteneur).

## Autres méthodes possibles, et pourquoi elles ne sont pas le premier choix

| Méthode | Principe | Pourquoi pas maintenant |
|---|---|---|
| Tout donner au LLM (CV + offre → score + avis) | un gros prompt | 5 à 10 fois plus de tokens, score non reproductible, hallucinations difficiles à détecter |
| Embeddings (similarité sémantique) | vecteurs des compétences ou des textes, cosinus | utile pour les compétences hors taxonomie, mais similarité n'est pas maîtrise (AGENTS.md) ; à ajouter en repli pour les noms inconnus, avec Qdrant déjà présent dans Compose |
| ESCO / O*NET | taxonomie officielle de compétences et de métiers | plus large que notre taxonomie ; validation de phase requise, intégration plus lourde |
| LLM-juge en plusieurs appels | un appel par exigence | précis mais coûteux (N appels) ; réservé aux cas ambigus, via le routage |

Évolution recommandée : embeddings seulement pour les compétences inconnues de la taxonomie,
marquées « proche (similarité) », au plus 0,3 de crédit. Les agents (phase 4) appelleront ces
fonctions comme outils.

## Taxonomie skills-v6 (10 décembre 2026)

Écritures en deux mots reconnues (« Fast API », « Node JS », « Vue JS », « React JS », « Next JS »,
« Tensor Flow », « Py Torch », « Postgre SQL », « My SQL », « Mongo DB », « Type Script »,
« Java Script »). L'ATS les classe comme variante d'écriture. Outil proche : voir ADR-042.
