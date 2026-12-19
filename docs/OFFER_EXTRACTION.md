# Analyse d'une offre : exigences obligatoires et facultatives

Implémenté le 1er décembre 2026. C'est le point de départ du parcours CV + offre → preuves +
lacunes + score.

## Pourquoi commencer par l'offre (et pas par LinkedIn + agents)

- **Le cœur commun d'abord.** Les deux parcours envisagés finissent par « analyser l'offre puis
  la comparer au CV ». La recherche d'offres par agents (LangGraph + MCP) n'est qu'une
  *source* d'offres. Sans analyse d'offre ni comparaison, un agent n'aurait rien d'utile à
  faire du résultat.
- **Une étape mesurable.** On peut écrire des offres synthétiques et leurs réponses attendues,
  puis mesurer. Un agent qui navigue sur le web n'est pas reproductible.
- **Règles du projet.**
  - Le scraping de LinkedIn est interdit (AGENTS.md, et conditions d'utilisation de LinkedIn).
  - La roadmap place « extraction CV/offre » (phase 2) et « matching » (phase 3) avant
    « LangGraph » (phase 4) et « MCP + source marché autorisée » (phase 5).
  - Plus tard, les agents utiliseront ces fonctions comme outils, avec une source légale
    (API d'emploi officielle ou offre collée par l'étudiant).

## Parcours

Pipeline commun (`extract_offer`), le même pour le texte collé, le PDF, la capture (OCR), la
recherche d'offres et les sujets d'un catalogue (état du 18 décembre 2026) :

```
texte collé | PDF | capture (OCR) | offre trouvée | sujet de catalogue
  → lignes (ids o-l1… ou p1-l1…)
  1. lecteur en 4 étapes (ADR-054, déterministe) : page → ligne → lignes recollées → pages
  2. sections par règles + vocabulaire des fiches ; agent de rôles (LLM local) seulement
     pour un intitulé inconnu (ADR-052)
  3. 1 appel « header » + 1 appel « requirements » par section utile (Qwen3 4B local)
  4. vérification par le code : chaque valeur doit exister dans le texte, sinon rejet tracé ;
     spaCy (fr_core_news_sm + EntityRuler) : nom d'outil ou verbe/mot courant, titre qui
     n'est pas l'entreprise (ADR-053)
  5. force de l'exigence décidée par le code d'après les mots de l'offre ; filets
     déterministes (lexique, alias, pile technique)
  6. agent vérificateur (LLM local) + discussion avec l'extracteur, chaque remarque
     contrôlée par le code (ADR-055)
  → résultat clair + détails (rejets, lignes recollées, rôles, remarques retenues)
```

Les sections « Qui sommes-nous », « Avantages » et « Informations » ne coûtent aucun appel
d'extraction d'exigences. Le bloc de titre n'est lu pour les exigences que si l'offre n'a aucune
section. Sinon, « Stage PFE » ou « Sfax » deviendraient des compétences (cas observé).

## Obligatoire, facultatif ou simplement cité : décidé par le code

Le code applique ces règles dans l'ordre (`app/offers/sections.py::strength_of`) :

1. Une indication juste après le nom : « React (obligatoire) », « TypeScript (souhaité) ».
2. Une indication dans le même segment de liste : « français et arabe obligatoires, anglais
   souhaité ».
3. Une indication dans la même proposition : « Docker, Kubernetes serait un plus ».
4. Un libellé en ligne : « Compétences appréciées : Python, DAX ».
5. La rubrique :
   - « Profil recherché » → obligatoire ;
   - « Atouts » → facultatif ;
   - « Missions » → cité (outil du poste, pas une exigence déclarée).
6. Hors de ces rubriques, une formule de niveau (« vous maîtrisez », « strong ») → obligatoire.
   Sous « Atouts », « Bonne maîtrise de Kubernetes » reste facultatif.

L'avis du modèle ne compte que si aucune de ces règles ne s'applique. Une compétence nommée sur
plusieurs lignes prend l'énoncé le plus fort, par exemple « Python appréciés » et « Maîtrise de
Python » donnent obligatoire. Chaque exigence garde sa raison (`reason`) et sa ligne source.

Autres règles :

- Dans les missions, seuls les outils et technologies sont gardés (« Présenter » est rejeté).
- Un lexique étendu de technologies rattrape celles que le modèle oublie, comme « MLflow » entre
  parenthèses.
- Diplôme et expérience : si la valeur du modèle n'est pas recopiée exactement, la ligne source
  est reprise telle quelle. Le nombre minimal d'années est calculé par le code.

## Fiches de sujets et agent de rôles de sections — 18 décembre 2026

Voir ADR-052. Ordre de lecture d'une offre ou d'une fiche :
0. **Lecteur commun** (`app/documents/reading.py`, ADR-054) : page (en-têtes, pieds et
   numéros écartés), ligne (rôle), lignes (phrases et puces coupées recollées), pages
   (coupure de page recollée).
1. **Vocabulaire** (`app/offers/sections.py`, sans modèle) : intitulés usuels, y compris
   ceux des fiches de sujets (« Travail demandé », « Contexte », « Environnement technique »,
   « Mots-clés », « Encadrant »). Une ligne « Libellé connu : valeur » devient une section
   d'une ligne de ce type.
2. **Agent de rôles** (`app/offers/roles.py`), seulement s'il reste des intitulés hors
   vocabulaire (« Ce que tu vas faire », « Bagage attendu », « What you will hand over ») :
   un appel local, réponse = un rôle par numéro dans une liste fermée, vérifiée par le code.
3. **Règle de la pile** (`with_stack_rule`) : technologies du projet « citées » s'il existe
   une rubrique de compétences, obligatoires sinon (fiche projet, ADR-030).
4. Extraction par section, inchangée ; dans les missions, un terme inconnu de la taxonomie
   n'est gardé que s'il est écrit comme un nom.

5. **spaCy** (`app/offers/nlp.py`, ADR-053) : analyse grammaticale française pour les
   tâches à l'infinitif, les noms d'outils contre les verbes et noms communs des missions, et
   le titre d'un sujet pris pour l'entreprise. Texte anglais : règles seules.

Les intitulés interprétés par le modèle sont listés dans les avertissements de l'offre.
Évaluation : `python -m scripts.evaluate_offers --corpus datasets/subject-eval-v2/offers.json
--out ... [--no-roles]`. Mesures et limites : ADR-052.

## API

| Route | Rôle |
|---|---|
| `POST /api/v1/offers/extract` | `source_type` = `texte` (champ `text`), `pdf` ou `image` (champ `file` ; image PNG, JPEG ou WebP lue par le modèle de vision local `qwen2.5vl:3b` et par Tesseract en témoin, voir ADR-019 et ADR-028 ; une technologie lue par le VLM seul est « à confirmer » et non notée ; repli sur Tesseract seul si le VLM est indisponible), puis le même traitement. Pour une image, `details.ocr` donne le moteur, la durée VLM, les technologies non confirmées (`unconfirmed`) ou lues par Tesseract seul (`witness_only`), la confiance, les lignes peu lisibles et les corrections, et `warnings` signale une lecture douteuse. Un champ qui contredit le type est refusé (422 `type_mismatch`). Le champ fichier vide envoyé par Swagger est ignoré. Renvoie six listes toujours présentes : `mandatory_skills`, `preferred_skills`, `project_technologies` (citées dans les missions), `education_requirements`, `responsibilities`, `deliverables` (section ou ligne « Livrables », copiée par le code, 0 token). Puis, si connus : `position` (titre, entreprise, lieu, contrat, durée, mode, expérience, `min_years`), `languages [{name, level, strength}]`, `soft_skills`, `domains`, `certifications`. |
| `GET /api/v1/offers/{offer_id}/details?ref=Docker` | Pour une exigence : sa ligne source, sa raison et ses lignes de preuve. Sans `ref` : toutes les exigences, les sections avec leurs lignes, et les appels au modèle avec les valeurs rejetées. |

Les analyses sont gardées en mémoire seulement, comme pour le CV (`RESULT_STORE_*`). Le texte
est limité à `OFFER_MAX_CHARACTERS` (20 000 par défaut). Les envois de documents passent par le
même limiteur de taille, de durée et de concurrence (`UPLOAD_PATHS`), désormais appliqué aussi
à `/cv/extract`.

## Mesures

Corpus : `datasets/offer-eval-v1/offers.json`. Il contient 8 offres synthétiques (FR/EN) aux
formats variés :

- sections titrées ;
- libellés en ligne ;
- un seul paragraphe ;
- indications entre parenthèses ;
- outils parasites dans les avantages.

Résultats : `experiments/offer-eval-v1-4b.json`, avec qwen3:4b-instruct en local.

| Mesure | P | R | F1 |
|---|---|---|---|
| Exigences obligatoires | 0,974 | 0,974 | 0,974 |
| Exigences facultatives | 1,000 | 1,000 | 1,000 |
| Outils cités dans les missions | 0,900 | 1,000 | 0,947 |
| Exigence trouvée, quelle que soit la force | 0,970 | 0,985 | 0,977 |
| Titre, entreprise, lieu, contrat | 0,969 | 0,969 | 0,969 |

Années minimales justes sur 8 offres sur 8. En moyenne par offre : 6,6 s, 1 352 tokens
d'entrée et 319 de sortie (4 à 5 appels).

Erreurs restantes :

- « tests » pris pour un outil cité ;
- « EU time zones » au lieu de « Remote » ;
- « sécurité informatique » (domaine du diplôme) compté comme compétence, alors que
  « réseaux » est manqué.

**Limite** : les règles ont été ajustées en écrivant ce corpus. Il faut un second jeu d'offres,
jamais regardé, pour annoncer une précision généralisable.

## Prochaine étape (à valider)

Le matching CV ↔ offre :

1. **Correspondance par compétence**, avec normalisation et alias. Exemples : « Postgres » =
   « PostgreSQL » ; « ML » ≈ « Machine Learning » (marqué comme approximatif).
2. **Couverture expliquée** : obligatoires couvertes et manquantes, facultatives couvertes, et
   la preuve dans le CV (ligne d'expérience ou de projet), pas seulement la liste de compétences.
3. **Score déterministe** et explicable (AGENTS.md) :
   - poids obligatoire > facultatif > cité ;
   - pas de double comptage ;
   - aucun attribut personnel ;
   - ce n'est pas une probabilité d'embauche.
4. **Évaluation « recruteur »** par le LLM, à partir de ces faits seulement : points forts,
   lacunes et conseils, chaque phrase reliée à une preuve.

## Classification des entités et normalisation (3 décembre 2026)

Le modèle propose des noms. `app/offers/entities.py` décide ensuite, de façon
déterministe et sans token, ce que chaque nom **est** :

| Entité | Exemples observés | Destination |
|---|---|---|
| compétence | Python, NLP, esprit d'analyse, anglais | `requirements` (nom normalisé) |
| qualification | « Computer science student », spécialité d'un diplôme (« Bac+5 en sécurité informatique ») | `education` |
| contrainte | convention de stage, permis, disponibilité, mobilité, autorisation de travail, lieu | `constraints` (copiées telles qu'écrites) |
| verbe de mission | « Développer », « Concevoir » | rejeté (`mission_verb`) |
| livrable | « technical reports », « rapports d'audit », code source | rejeté (`deliverable`) ; les livrables listés vont dans `deliverables` |
| mot générique | « outils de développement », « programming fundamentals », « API », « tests » | rejeté (`generic`) |
| fragment | « Bonne connaissance des », « and/or », « etc. » | rejeté (`fragment`) |

Chaque rejet est tracé dans `details.calls[].rejections`.

Autres corrections déterministes :

- Une **formation** lue comme « Driving licence required » (le motif « licence » captait
  le permis de conduire) est rejetée.
- Une **expérience** sans durée (« expérience avec Docker serait un plus ») est rejetée
  (`not_a_duration`).
- La catégorie **langue** n'est acceptée que pour une langue connue : le modèle avait classé
  « EU » comme langue.
- Une **phrase de tâche** (« Le stagiaire concevra une API avec FastAPI ») donne la force
  « citée » et non « obligatoire ».
- Les **livrables** écrits dans une phrase (« Les livrables attendus sont… ») sont
  extraits.
- Le **budget de sortie** est calculé à partir de la longueur : une offre en un seul
  paragraphe était tronquée, et une section d'une ligne aussi (of05, depuis la v1).
- Deuxième **filet de rappel** : les formulations de la taxonomie en plusieurs mots
  (« tests d'intrusion » → pentest).

**Normalisation** (`normalize_skill` dans la taxonomie, partagée avec l'ATS et le
matching) :

- versions retirées : « Python 3 » → Python ;
- acronymes : « JS » → JavaScript ;
- traductions : « Traitement automatique du langage » et « Natural Language Processing »
  → NLP, « English » → anglais ;
- formulations : « communication skills » → communication, « pipeline RAG » → RAG.

Les exigences sont dédoublonnées sur le nom normalisé ; les autres formulations de l'offre
sont conservées dans `aliases` pour la recherche littérale de l'ATS. Un nom inconnu garde
son écriture : rien n'est inventé.

Mesures (qwen3:4b-instruct, `experiments/`) :

| Corpus | Avant | Après |
|---|---|---|
| offer-eval-v2 (6 offres pièges, rédigées le 3 décembre) | pièges retenus : beaucoup (« développement », « outils de développement », « driving licence », « EU »…), 1 offre dégradée | 0 piège retenu sur 34 ; F1 1,0 ; contraintes, livrables et présence de la formation : 1,0 |
| offer-eval-v1 (8 offres, non-régression) | F1 « compétence trouvée » 0,977 ; of05 dégradée | F1 0,977 ; of05 complète |

Réserves :

- **v2 est un jeu de développement.** Les règles ont été écrites à partir de ces offres, et
  le gold a été rédigé par l'assistant puis révisé une fois (révision tracée dans le
  fichier). Ce n'est pas une mesure indépendante.
- **Trois écarts restent sur v1**, tous défendables : REST est réellement cité ; « 1 an en
  analyse de données » est une vraie exigence ; « réseaux TCP/IP » est fusionné en TCP/IP.
- **Le lieu « Remote » lu « EU time zones »** (of02) vient de l'appel d'en-tête, qui n'a pas
  été modifié : c'est une variation du modèle d'une mesure à l'autre.

## Fiches projet (« #AI-PROJECT ») — 7 décembre 2026

Constat utilisateur : sur une fiche « Description / Objectifs / Technologies », les noms de la
description (« catalogue de services », « trame de réponse ») sortaient en compétences
obligatoires et la stack en simples « citées ». Corrections déterministes :
- titres d'un mot reconnus : « Description » (missions), « Technologies », « Stack
  technique », « Environnement technique », « Outils » (exigences : obligatoires) ;
- ligne de pied « Durée 6 mois · … » rangée en conditions, ni mission ni compétence ;
- hors sections d'exigences et sans indice dans l'offre, un terme qui n'est ni une
  technologie ni un domaine connu, ou un « savoir-être » proposé par le modèle, est rejeté
  (`not_a_skill`) ;
- chaque élément d'une liste de stack est lu directement (`_stack_net`), même hors lexique
  (« n8n ») ;
- forme « outil » plus stricte : une majuscule après une espace ne suffit plus
  (« Copilote IA », « Plateforme Web » ne sont pas des outils) ; un acronyme en tête l'est
  (« LLM Evaluation ») ; « BAC+5 » est générique.

Mesuré : corpus offer-eval-v1 et v2 inchangés (voir PROGRESS) ; fiche synthétique : 5
technologies obligatoires, 0 nom parasite (avant : 5 noms parasites obligatoires).

## Outils qui sont aussi des mots courants (8 décembre 2026)

« Mettre en place un tableau de bord » donnait l'outil BI « Tableau », trouvé par le filet
du lexique (recherche insensible à la casse). Règle déterministe (`is_common_word_use`,
`app/extraction/grounding.py`, partagée avec le CV et l'ATS) :
- pour Tableau, Spark, Rust, Helm, Flask, Snowflake et Prometheus, une occurrence en
  minuscules désigne le mot ordinaire ;
- « tableau(x) de bord » n'est jamais l'outil, même en début de ligne avec une majuscule ;
- la règle s'applique au filet du lexique et aux noms renvoyés par le modèle (rejet
  `not_a_skill`).

La liste est explicite : « python » ou « docker » écrits en minuscules désignent bien les
outils dans les offres. offer-eval-v1 et v2 restent inchangés.

**Côté CV et ATS (même jour)** : la même règle s'applique
- aux technologies que le modèle propose pour une expérience ou un projet : rejet
  `common_word` si toutes les lignes de l'entrée qui les écrivent sont le mot ordinaire ;
- au filet du lexique du CV ;
- à la section Compétences (rejet `common_word`) ;
- à la recherche ATS des mots-clés de l'offre dans le CV : une offre qui demande Tableau ne
  « trouve » plus « tableau de bord RH ».

Mesure CV (cv-eval-v1, 5 CV contenant ces mots, qwen3:4b-instruct, règle désactivée puis
activée dans le même code) : F1 global 0,983 dans les deux cas, technologies 31/4/5
(VP/FP/FN) dans les deux cas. Le modèle n'avait pas extrait « Tableau » à partir de
« Tableau de bord » dans ce corpus, donc aucun gain n'est mesurable ici. « Tableau backed by
SQL Server » reste reconnu. Résultats : `experiments/cv-common-word-rule-{off,on}-2026-12-08.json`.

**Limite** : « Spark » écrit avec une majuscule en début de phrase ordinaire reste pris pour
l'outil.


## Listes denses : budget par élément et sections découpées (11 décembre 2026)

Défaut mesuré sur des offres réelles lues par l'agent : une ligne « Technologies : Python, Ragas /
DeepEval, Langfuse, LangChain / LangGraph… » contient environ 20 exigences en 160 caractères.
Le budget de sortie, calculé sur la longueur (500 tokens), était dépassé (571 tokens) : réponse
tronquée, section perdue, offre notée sans ses exigences, et rien en cache, donc le même échec
à chaque recherche. Une offre en listait 61 en 3 lignes (1 672 tokens, plus de 60 s).

- `output_budget` compte aussi les séparateurs de liste (`, ; /`, « et », « ou », « and »,
  « or ») : 32 tokens par élément (mesuré), plafond 1 500 inchangé ;
- `extract_offer` découpe une section dense en groupes de lignes entières, 24 éléments au plus
  par appel (`_parts`) ; chaque élément est vérifié contre sa propre ligne, sous le même titre ;
- la passerelle redemande une fois une réponse tronquée avec un budget double (3 000 au plus).

Vérification sur les 3 offres en échec : toutes « completed », la seconde lecture vient du cache
(0 s). Un délai dépassé isolé a été observé une fois, puis le même appel a réussi en 12 s.
Le changement de budget modifie les clés de cache : les offres sont réanalysées une fois.
