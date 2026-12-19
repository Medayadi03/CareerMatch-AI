# Décisions d'architecture

## ADR-059 — Fiche du sujet classée partout, recherche par société gardée, logo de la société (18 décembre 2026)

**Demande** : la recherche par société doit rester affichée quand on ouvre une analyse ou une
autre page ; les résultats doivent montrer le logo et une présentation claire (mission,
technologies, profil), classée par le même agent pour toutes les entrées, avec vérification.

**Décisions** :
1. Fiche du sujet (`app/offers/sheet.py`) : une vue de l'extraction déjà faite par le
   pipeline commun (lecteur, agent de rôles, spaCy, agent vérificateur). Aucun appel de
   modèle en plus : la classification est faite une fois, à l'extraction, puis réutilisée
   (catalogue, sujets gardés). Ajoutée à `OfferVerdict.sheet`, donc présente partout où un
   verdict est montré : recherche d'offres, recherche par société, sujets des PDF. CV × Offre
   (texte, PDF, capture) affichait déjà l'extraction complète.
2. Vérification par une autre méthode que l'agent vérificateur : des règles. Un contact
   n'est jamais une mission ni une technologie ; une mission qui ne fait que nommer une
   compétence exigée est écartée ; « A, B ou C » donne une ligne ; doublons retirés. Le
   nombre d'éléments écartés est affiché.
3. Recherche par société tenue par l'application (`useCompanySearch`), plus par l'onglet :
   elle continue en arrière-plan pendant une autre page. La dernière recherche est gardée
   avec le compte (`GET /api/v1/me/last-company`), réaffichée après un rechargement,
   remplacée par la suivante, effacée avec le CV. Un sujet analysé à la demande met à jour
   ces résultats gardés. L'onglet ouvert est retenu (sessionStorage).
4. Logo : lu une seule fois sur une page d'offre de la société (données JobPosting, cache
   1 h, 3 pages essayées au plus), puis donné à tous ses sujets.

**Limites** : la fiche dépend de la qualité de l'extraction (rien n'est inventé : une
rubrique absente de l'offre reste vide) ; les verdicts gardés avant ce changement n'ont pas
de fiche tant que l'offre n'est pas analysée à nouveau. Non vérifié en direct : Docker
Desktop ne répondait plus au moment du déploiement.

## ADR-058 — Lecture des vrais catalogues : modèle de fiche répété, alternatives « A ou B » (18 décembre 2026)

**Constat** (4 vrais catalogues de l'utilisateur, lus en local seulement, jamais copiés) :
0 sur 4 lus correctement. Titres pris dans le pied de page, rubriques répétées (« Stack &
mots-clés », « Recommandation ») affichées comme des sujets, un sujet découpé page par page,
un sujet unique coupé en 3, un e-mail de contact affiché comme « Manque », et chaque option
de « React, Angular ou Vue » comptée comme exigence obligatoire manquante.

**Décisions** (déterministes, sans modèle) :
1. `app/subjects/template.py` : un catalogue qui répète le même modèle de fiche (mêmes
   rubriques sur ≥ 3 pages) est lu fiche par fiche. Les lignes présentes sur ≥ 80 % des pages
   sont du décor ; le titre est le groupe de lignes le plus visible (taille, gras) hors
   rubriques, codes et contacts ; la famille (domaine) est lue au-dessus du titre ou sur une
   page intercalaire ; mise en page à deux colonnes lue colonne par colonne. Essayé en premier.
2. Un document qui présente un seul sujet en rubriques numérotées (1. Domaine, 2. Contexte…)
   reste un seul sujet.
3. Vocabulaire des fiches réelles ajouté (« Compétences nécessaires », « Stack & mots-clés »,
   « Qualités appréciées », « Mission. » en libellé en ligne…), numérotation ignorée.
4. Un contact (e-mail, lien, téléphone) n'est jamais une exigence. « en vue de » n'est pas
   Vue.js.
5. Alternatives : dans une ligne « A, B ou C » (ou « (A ou B) »), les exigences nommées forment
   un groupe ; une liste en « et » demande tout, seuls les deux termes autour du « ou » sont
   alternatifs. Le matching garde l'option la mieux couverte, liste les autres (« React (ou
   Angular, Vue) ») et compte le groupe une seule fois : ni triple lacune, ni double comptage.
6. Lecteur commun : une ligne plus large qu'une colonne (colonne -1) peut être recollée à sa
   suite (« Spring Boot ou » / « Laravel »), le bord gauche et l'écart restent vérifiés.

**Mesures** : les 4 vrais catalogues donnent 31/31 (sommaire du document), 15/15, 59 fiches
(une seule page d'un autre format imparfaite) et 1 sujet unique, titres complets. Porte
d'évaluation (32 cas fictifs, rejeu) : inchangée, aucune réponse à réenregistrer. 525 tests.

**Limites** : mesuré sur 4 documents seulement ; un groupe d'alternatives n'est reconnu que
dans une même ligne de l'offre ; l'entreprise d'une fiche peut encore être lue sur la ligne
du projet. Les PDF n'étant pas conservés, il faut les déposer à nouveau pour profiter de la
nouvelle lecture (la version de lecture a changé).

## ADR-057 — Porte d'évaluation en CI et agent d'évaluation qui apprend de chaque cas (18 décembre 2026)

**Demande** : l'agent d'évaluation doit apprendre de chaque sujet, dans un pipeline CI/CD solide.

**Contraintes** : la CI n'a pas de modèle (pas de GPU, et aucune API payante, voir la mémoire
du projet) ; un modèle local varie d'une exécution à l'autre (subject-eval-v1 : missions
0,914 puis 0,889 sur deux mesures du même code) ; apprendre sur le jeu qui sert de contrôle,
c'est l'apprendre par cœur.

**Décisions** :
1. Réponses enregistrées (`app/llm/replay.py`) : `--record` appelle Ollama en local et garde
   chaque réponse, avec pour clé la requête entière (modèle, messages, schéma, budgets) ;
   la CI rejoue. Une question jamais vue = `replay_miss` = échec : le prompt, une règle
   qui change ce que voit un agent, ou un cas a changé, il faut réenregistrer en local.
2. Porte (`scripts/eval_gate.py`, job CI `eval-gate`) : le pipeline complet (lecteur, rôles,
   spaCy, extraction, vérificateur) sur les 5 jeux de `datasets/eval-suite.json` ; échec si
   une F1 baisse de plus de 0,005, si le taux de pièges monte, si une réponse manque. La
   référence est réécrite par `--update-baseline`, et son diff se relit dans la PR.
3. Agent d'apprentissage (`scripts/eval_learn.py`, déterministe) : chaque erreur de chaque
   cas des jeux **dev** devient une proposition ou une tâche manuelle, jamais une règle
   silencieuse : outil manqué écrit comme un nom et inconnu → « compétence à apprendre » ;
   piège extrait, ou valeur extraite jamais attendue et inconnue → « pas une compétence » ;
   mauvaise force, compétence connue mais perdue, missions, livrables, en-tête → manuel. Le
   jeu **holdout** (subject-eval-v2) est mesuré mais jamais lu par l'agent.
4. Règles apprises (`app/offers/learned_terms.json`, via `eval_learn --apply`, avec leur
   origine) : 4ᵉ filet de l'extraction pour les compétences, rejet tracé
   `learned_not_skill` pour les autres ; leur empreinte entre dans la version d'extraction.
5. Nouveau cas (`scripts/eval_add_case.py`) : un sujet ajouté reçoit l'extraction actuelle
   comme réponse attendue provisoire, `"reviewed": false`, jamais notée tant qu'un humain
   ne l'a pas corrigée ; un texte avec e-mail ou téléphone est refusé.

**Vérifié** : enregistrement dans le conteneur (32 cas, 0 échec), rejeu sur Windows sans
modèle : mêmes chiffres, 16 s, 0 réponse manquante. Une mauvaise règle injectée exprès
(« Python n'est pas une compétence ») fait échouer la porte (obligatoires 0,966 → 0,929 et
réponses manquantes), puis elle a été retirée. 7 tests (`tests/test_eval_learning.py`).
**Premier apprentissage** : une proposition, « statistique n'est pas une compétence »
(sv02, « étudiant en informatique ou statistique »), **non appliquée** : c'est une
filière ici, mais une compétence dans d'autres offres ; la bonne correction est une règle
« filière d'études », pas une liste. **Limites** : 32 cas fictifs ; la CI GitHub n'a pas
encore exécuté le job (rien n'est poussé) ; réenregistrer demande Ollama en local.

## ADR-056 — Recherche par société sur pfebooks.com, catalogue réutilisé (18 décembre 2026)

**Demande** : une barre de recherche prend le nom d'une société, cherche ses sujets sur
pfebooks.com, les analyse et donne ceux qui correspondent au CV.

**Décisions** (`app/search/company.py`, `POST /api/v1/search/company`, onglet « Par société ») :
1. find : le flux RSS officiel de pfebooks.com, déjà utilisé par la recherche (client poli,
   1 requête/s, cache 1 h), cherché avec le nom ; rien du CV ne quitte la machine.
2. match : seules les offres dont le champ « entreprise » est la société (formes juridiques
   SARL/SA/Tunisie…, accents et casse ignorés, ratio de ressemblance ≥ 0,86) ; les offres
   d'autres sociétés qui citent le nom sont montrées à part, jamais mélangées.
3. rank : tri rapide déterministe pour le CV (celui des sujets PDF), sans modèle.
4. analyse : les N meilleures (10 par défaut, 30 au plus) passent par `summarise`, donc par
   le pipeline d'extraction commun ; le catalogue PostgreSQL sert de mémoire : une offre déjà
   extraite à la même version est notée tout de suite, une nouvelle est extraite une fois et
   gardée. Pas de nouvelle table : la clé du catalogue (version d'extraction) suffit.
5. split : pertinentes (≥ 45 %, seuil des bonnes offres) en cartes d'offre ; les autres avec
   titre et domaines et un bouton « Analyser » à la demande.
- Pas d'agent LLM pour orchestrer : les 5 étapes sont fixes, le modèle ne sert qu'à
  l'extraction (déterministe quand il suffit, AGENTS.md).
- Candidatures et offres masquées exclues ; une recherche à la fois (429).

**Vérifié** : 5 tests avec une source simulée (correspondance du nom, pertinents et autres,
seules les N meilleures analysées et exclusions, site injoignable, route API). **Non vérifié** :
le vrai site dans le navigateur. **Limites** : une seule source ; une société publiée sous
un autre nom n'est pas trouvée.

## ADR-055 — Agent vérificateur et discussion avec l'extracteur, sous contrôle du code (18 décembre 2026)

**Demande** : un second agent vérifie l'extraction et la présentation du premier, et les deux
discutent ; spaCy renforce le pipeline, pour toute entrée (PDF, texte, capture, recherche).

**Décisions** (`app/offers/review.py`, étape finale de `extract_offer`, donc partout) :
1. Vérificateur (LLM local) : il lit les lignes numérotées (avec le rôle de leur section) et
   l'extraction, et rend au plus 8 remarques typées : compétence manquante, valeur qui
   n'est pas une compétence, mission manquante, titre faux. Chaque remarque cite sa ligne.
2. Contrôle par le code, pour chaque remarque : confirmée, réfutée ou incertaine. Exemples de
   réfutation : terme absent de la ligne citée, déjà extrait ou contenu dans une exigence,
   intitulé, ligne de conditions ou d'avantages, langue ou savoir-être retirés à tort. spaCy
   tranche entre un nom d'outil et un verbe ou un mot courant.
3. Discussion : seulement s'il reste des remarques incertaines. L'extracteur (LLM local)
   accepte ou rejette chacune avec une raison fermée. Confirmée → appliquée ; incertaine →
   appliquée seulement si l'extracteur l'accepte ; réfutée → jamais.
4. Une correction copie la valeur de la ligne citée (preuve conservée) ; la force vient
   toujours des mots de l'offre. Les remarques retenues ou écartées sont dans `review`.
- Essayé puis retiré : une consigne d'extraction « par rôle de section » (v2), sans gain
  mesuré et avec de petites pertes.

**Mesures** (F1, 5 jeux fictifs, version « lecteur » contre « lecteur + vérificateur ») :
- 1ʳᵉ version : pertes sur les offres (obligatoires 0,974 → 0,919 sur offer-eval-v1,
  1,0 → 0,957 sur offer-eval-v2 : savoir-être retirés, « modern tools » ajouté, doublons).
  Corrigé par les règles de contrôle ci-dessus.
- Version corrigée : aucun jeu en baisse ; missions 0,882 → 0,914 sur subject-eval-v1 ; les
  4 autres jeux identiques. Une première passe avait donné des chiffres faux (statut
  « unavailable ») : le DNS interne de Docker ne résolvait plus `ollama` ; mesure refaite.
**Coût** : 1 appel de plus par offre, 2 s'il y a une discussion. `OFFER_REVIEW_AGENT=false` le
coupe. **Limites** : gain faible et mesuré sur 32 cas fictifs ; le vérificateur ne voit
que le texte, pas la mise en page.

## ADR-054 — Lecteur de document commun en 4 étapes : page, ligne, lignes, pages (18 décembre 2026)

**Demande** : l'extraction se fait page par page, puis ligne par ligne, puis on relie les
lignes entre elles, et si les pages sont liées on les regroupe.

**Constat** : seuls les catalogues écartaient les en-têtes et regroupaient les pages ; une
offre en PDF mettait toutes ses pages bout à bout (en-têtes et « Page 2/3 » compris) ; nulle
part une phrase ou une puce coupée sur deux lignes n'était recollée.

**Décisions** (`app/documents/reading.py`, déterministe) :
1. Page : en-têtes, pieds et numéros de page répétés écartés (règle des catalogues,
   déplacée ici ; sur 2 pages, une ligne des deux pages écrite plus petite que le texte).
2. Ligne : rôle titre (gras, plus grand, intitulé connu), libellé, puce ou texte.
3. Lignes : une ligne qui continue la précédente lui est recollée (pas de ponctuation
   finale, minuscule au début ou mot de liaison) ; avec la géométrie du PDF : même taille,
   même colonne, petit écart ; sans géométrie (texte collé, capture) : seulement une ligne
   longue ou un mot de liaison, et jamais devant un infinitif (spaCy : élément de liste).
   Un titre, une puce ou un libellé ne continuent jamais une ligne.
4. Pages : la dernière ligne d'une page et la première de la suivante, même test ; les
   sujets d'un catalogue restent regroupés par le lecteur de sujets.
- Chaque ligne recollée garde l'id de sa première ligne ; `joined_lines` donne toutes les
  ids sources (preuves), `furniture_lines` les lignes écartées. Branché dans
  `extract_offer` (CV × Offre texte/PDF/capture, recherche, sujets) et dans le lecteur de
  catalogues. Sur un PDF, la première ligne en grand devient le titre quand le modèle n'en
  donne pas ou donne une compétence (« Dart »). La version du lecteur entre dans la version
  d'extraction et dans l'empreinte des PDF déjà lus.

**Mesures** (nouveau jeu `offer-pdf-eval-v1` : 4 offres fictives rendues en vrais PDF,
`--no-reader` pour comparer) : missions 0,73 → 1,0 ; livrables 0,75 → 1,0 (« Page 2/2 »
n'est plus un livrable) ; obligatoires 0,95 → 1,0 ; en-tête 0,33 → 1,0. Jeux texte
(subject-eval-v1/v2, offer-eval-v1/v2) : inchangés (un écart de lieu sur of02 déjà vu avant
ce changement : variation du modèle). **Limites** : PDF synthétiques à une colonne ; deux
colonnes, tableaux et vrais scans non mesurés ; une liste sans puces en minuscules dont les
éléments ne commencent pas par un verbe peut encore être recollée si la ligne est longue.

## ADR-053 — Modèle NLP spaCy dans l'extraction des offres, version d'extraction et PDF déjà lu (18 décembre 2026)

**Demande** : ajouter un vrai modèle NLP spaCy pour les offres ; un document déjà traité doit
donner le même résultat qu'un nouveau, en moins de temps.

**Décisions** :
- `fr_core_news_sm` (déjà installé pour les CV : aucune nouvelle installation) dans
  `app/offers/nlp.py`, avec un EntityRuler `SKILL` construit depuis la taxonomie, placé
  avant le NER statistique (un outil connu n'est plus lu comme une personne). Il décide :
  tâche à l'infinitif (« Déployer le service », lu dans la phrase-cadre « Il faut … » car le
  petit modèle prend un verbe isolé en majuscule pour un nom propre : 19/20 lignes justes) ;
  terme inconnu d'une mission gardé seulement s'il est un nom (PROPN ou entité) ; titre de
  sujet pris pour l'entreprise rendu au titre quand il ne contient aucune entité.
- Texte anglais : non analysé par ce modèle français, les règles décident. Modèle chargé au
  démarrage dans un fil (7 à 11 s) ; appels sérialisés par un verrou ; analyses en cache.
- **Version d'extraction** (`app/offers/version.py`) : méthode, prompts, règles, agent de
  rôles, spaCy, schéma et modèle. Une extraction gardée d'une autre version est ignorée
  (sujet affiché « non analysé »), refaite une seule fois, puis gardée. Le catalogue d'offres
  utilise la même version.
- **PDF déjà lu** : empreinte sha256 du fichier et des réglages de lecture ; le même PDF
  redéposé par le même compte rend son document (plan, sujets, analyses gardées) sans
  relecture ni appel au modèle, classé pour le CV choisi.

**Alternatives écartées** : un NER entraîné sur des compétences (aucune donnée annotée
réelle ; à décider séparément) ; `fr_core_news_md/lg` ou un modèle anglais (installation
non demandée) ; garder les anciennes extractions (résultats différents d'un nouveau dépôt).

**Mesures** (mêmes 4 jeux synthétiques qu'ADR-052) : aucune régression ; en-tête
subject-eval-v2 0,91 → 1,0 et offer-eval-v1 0,97 → 1,0 (titre plus pris pour l'entreprise) ;
les autres mesures sont identiques à celles obtenues avec les règles d'orthographe qu'il
remplace. **Limites** : petit modèle bruité (« Écrire » mal lu) ; pas d'analyse en anglais ;
mémoire : la VM Docker (7,6 Go, dont 5 Go pour Ollama) a manqué de mémoire pendant un
rechargement automatique au premier chargement simultané de spaCy ; redémarrage nécessaire.
Changer de version relance l'extraction des offres du catalogue (209 en file au redémarrage).

## ADR-052 — Agent local de rôles de sections et vocabulaire des fiches de sujets, pour toute extraction d'offre (18 décembre 2026)

**Demande** : extraire intelligemment le nom du sujet, sa description, ses missions et ses
technologies (« frameworks ») et les placer correctement, avec un agent NLP qui serve
partout : sujets d'un catalogue PDF, « CV × Offre » (texte collé, PDF, capture) et « Trouver
des offres ».

**Constat mesuré** (jeu synthétique `subject-eval-v1`, 8 fiches) : missions F1 0,21 ; les
intitulés des fiches (« Travail demandé », « Contexte », « Environnement technique ») étaient
inconnus ; la pile du projet était lue comme obligatoire à côté d'une vraie rubrique de
compétences, ce qui baissait le pourcentage ; les verbes des missions (« Collecter ») étaient
gardés comme compétences « citées ».

**Décisions** :
- Un seul point d'entrée, `extract_offer` : toutes les entrées en profitent sans code dédié.
- **Déterministe d'abord** : vocabulaire des fiches (contexte, travail demandé, objectifs,
  fonctionnalités, mots-clés, encadrant…), nouveau type de section `stack` (technologies du
  projet : « citées » quand l'offre a sa rubrique de compétences, obligatoires sinon, ADR-030
  conservé), libellés en ligne (« Compétences souhaitées : Dart ») lus comme une section
  d'une ligne, et dans les missions un terme inconnu de la taxonomie n'est gardé que s'il est
  écrit comme un nom (« Flutter », pas « Collecter » en tête de phrase).
- **Agent de rôles** (`app/offers/roles.py`, qwen3:4b local) appelé **seulement** quand il
  reste des intitulés hors vocabulaire : un appel, mis en cache 24 h, texte de l'offre seul.
  Il répond un rôle par numéro d'intitulé, dans une liste fermée (missions, compétences
  requises, atouts, technologies, contexte, livrables, infos pratiques, avantages,
  entreprise, pas un intitulé). Il n'écrit aucun texte ; Pydantic refuse un rôle hors liste,
  un numéro inconnu est ignoré, un intitulé connu n'est jamais réétiqueté, et le code
  corrige « livrables » en « missions » quand les lignes commencent par des infinitifs.
- Les intitulés interprétés sont affichés (avertissement de l'offre) pour qu'un mauvais rôle
  se voie. `OFFER_ROLE_AGENT=false` le coupe (CV × Offre, sujets, ingestion du catalogue ;
  la recherche en direct le garde actif). La version du catalogue d'offres inclut la
  version de l'agent : les offres déjà extraites sont relues.

**Alternatives écartées** : un LLM qui réécrit toute l'offre en champs (invention possible,
plus lent, exposé à l'injection) ; un modèle de classification à entraîner ou installer
(non demandé, aucune donnée annotée réelle) ; appeler l'agent sur chaque offre (inutile quand
le vocabulaire suffit : il n'est jamais appelé sur `offer-eval-v1/v2`).

**Mesures** (qwen3:4b-instruct local, F1) :

| Jeu | Mesure | Avant | Après |
|---|---|---|---|
| subject-eval-v1 (8) | missions / citées / toutes compétences | 0,21 / 0,36 / 0,86 | 0,88 / 1,0 / 0,99 |
| subject-eval-v2 (6, intitulés inédits) | obligatoires / missions / livrables, sans → avec agent | 0,58 / 0 / 0 | 1,0 / 1,0 / 1,0 |
| offer-eval-v1, offer-eval-v2 | toutes mesures | inchangées | inchangées (v2 : 1,0) |

Pièges extraits : 0 partout. Le vocabulaire a été ajusté sur `subject-eval-v1` ; seul
`subject-eval-v2`, écrit ensuite, mesure la généralisation, et il reste petit et synthétique.
**Non mesuré** : vraies offres et vrais catalogues, captures d'écran (même code, pas de mesure
dédiée).

## ADR-051 — Lecture des catalogues par pages, domaines, structure recopiée et agent de structure local (17 décembre 2026)

**Demande** : lire les catalogues page par page (un sujet par page, titre sur une page et
présentation sur la suivante, domaine puis ses sujets), présenter la structure du document
comme il la présente (titre puis courte description telle qu'écrite), et construire un agent
capable de comprendre la structure si c'est recommandé.

**Décisions** :
- Règles déterministes d'abord, plusieurs découpages comparés (pages, rubriques répétées,
  taille des titres) sur le nombre de sujets complets ; égalité au plus sûr (pages).
- En-têtes et pieds de page répétés écartés avant toute lecture : sans cela un sujet sur deux
  pages est coupé par l'en-tête de la seconde.
- Domaines : libellés (« Domaine : », « Pôle ») ou par la structure (page de séparation, titre
  suivi directement de ses sujets ; deux au moins, pour ne pas prendre le titre du document).
- Extraits et présentations **recopiés**, coupés à un mot : aucune génération, rien d'inventé.
- **Agent de structure recommandé seulement en repli** : le modèle local reçoit un squelette
  et répond des numéros de lignes, jamais du texte. Le code vérifie chaque numéro et garde la
  réponse seulement si elle trouve plus de sujets que les règles. Mesuré : 0,6 à 1,1 s par
  appel ; il résout 3 mises en page synthétiques que les règles ne lisent pas (C, D, E).
  Il n'est pas appelé quand les libellés, les pages ou les rubriques répétées suffisent.

- **Un sujet n'est montré qu'une fois** (ajout du même jour, à la demande) : mentions
  (sommaire, page d'accueil, présentation répétée) repliées sur la présentation la plus
  complète, suites sur la page suivante réunies, homonymes aux fiches différentes gardés
  séparés ; le sommaire du document devient une stratégie de découpage. Ces règles sont dans
  le code : mesuré, le petit modèle désigne les lignes du sommaire quelle que soit la
  consigne, et une consigne de « prudence » lui fait omettre de vrais sujets.

**Alternatives écartées** : un LLM qui réécrit la structure ou résume les sujets (invention
possible, lent sur 120 pages, exposé à l'injection) ; un agent appelé sur chaque document
(GPU occupé pour rien quand les règles suffisent) ; un modèle de mise en page (LayoutLM…)
à installer (nouveau modèle, non demandé).

**Mesures et limites** : docs/SUBJECT_DOCUMENTS.md (5 catalogues synthétiques).

## ADR-050 — OCR local des catalogues PDF scannés et limite de 120 pages (17 décembre 2026)

**Demande** : lire aussi les catalogues de sujets scannés et accepter des PDF jusqu'à 120 pages.

**Décisions** :
- Seules les pages **sans texte** (< 20 caractères) passent par l'OCR ; une page qui a du texte
  garde la lecture exacte du PDF. Un catalogue mixte est donc lu au mieux des deux.
- **Tesseract local**, déjà installé pour les captures d'offres (ADR-028) : aucun nouveau
  modèle, aucune dépendance, aucun envoi externe. Le modèle de vision n'est pas utilisé ici :
  23 à 99 s par image mesurés en direct (ADR-028, changement de modèle sur le GPU partagé),
  soit bien plus d'une heure pour 120 pages.
- Processus enfant isolé (mémoire limitée sous Linux, délai global, 60 s par page), rendu
  PyMuPDF 200 dpi, 4 pages en parallèle au plus (moitié des cœurs).
- L'OCR produit des lignes avec position et hauteur des mots, réinjectées dans la même
  géométrie que les PDF texte : plan et découpage en sujets inchangés (aucune règle à part).
  Les tailles proches (≤ 8 %) forment un seul niveau de titre, l'OCR les mesurant à ± 1 pt.
- Corrections OCR déterministes limitées aux noms d'outils connus, listées à l'utilisateur ;
  jamais un mot du dictionnaire ni un nombre.
- Limites de cette route seulement : 120 pages, 50 Mo, 600 000 caractères, 60 s de parsing,
  150 sujets, 600 titres. Le CV et les offres gardent 20 pages et 10 Mo (limite de taille
  de requête par route dans le middleware). `SUBJECT_OCR=false` désactive l'OCR.

**Alternatives écartées** : OCRmyPDF (nouvelle dépendance système, réécrit le PDF) ; OCR de
toutes les pages (plus lent, moins exact que le texte du PDF) ; modèle de vision (trop lent).

**Mesures et limites** : docs/SUBJECT_DOCUMENTS.md (120 pages scannées en 29 s sur 20 cœurs,
confiance 93 % sur des scans synthétiques nets ; vrais scans non mesurés).

## ADR-049 — Documents de sujets PDF : plan, découpage déterministe, extraction gardée par sujet (17 décembre 2026)

**Demande** : déposer dans « CV × Offre » le PDF d'un sujet ou le catalogue de sujets d'une
entreprise ; lister les sujets proches du CV avec leur pourcentage, garder les autres
consultables (titre, domaine), ajouter les bons sujets à la liste de recherche et aux
candidatures ; une analyse ne doit jamais être refaite.

**Décisions** :
- Plan et découpage **déterministes** (taille, gras, libellés « Sujet n », rubriques d'offre,
  indices d'offre) plutôt qu'un modèle : rapide (2-3 s pour 3 pages), reproductible, et le
  texte non fiable du PDF n'atteint le modèle qu'à l'extraction vérifiée.
- Pourcentage = matching « CV × Offre » existant, sur l'extraction existante
  (`prepare_offer`) : aucune nouvelle règle de score.
- Extraction faite **une fois par sujet et gardée sous le compte** avec le document (pas dans
  le catalogue public d'ADR-048 : un catalogue d'entreprise n'est pas une page publique).
  Les pourcentages suivent le CV sans modèle.
- Analyse automatique des 8 sujets les mieux classés au tri rapide, un à la fois ; les autres
  à la demande. Seuils : ≥ 35 % « correspondent », ≥ 55 % (bon alignement) ajoutés à la
  liste de recherche.
- Source `document` ajoutée aux offres et aux candidatures ; clé `document://{id}/{n}`.
- Jusqu'à 60 pages pour cette entrée (20 pour un CV ou une offre) ; porté à 120 par ADR-050.

**Alternatives écartées** : découpage par le LLM (lent, non vérifiable, exposé à l'injection) ;
garder le PDF (inutile, données de l'entreprise) ; analyser tous les sujets d'office (GPU
occupé plusieurs minutes pour un catalogue de 30 sujets).

**Mesures et limites** : docs/SUBJECT_DOCUMENTS.md.

## ADR-048 — Collecte complète, mots-clés de secours, catalogue d'offres et ingestion en arrière-plan (12 décembre 2026)

**Demande** : plus de sujets proposés ; un sujet n'a pas besoin de contenir tous les mots
recherchés (préférable, pas obligatoire) ; le scraping au mieux de ses performances, puis
extraction, matching avec le CV et résultat. L'utilisateur a validé les points 1 à 4 et
l'ingestion avec un stock local des offres publiques.

**Diagnostic mesuré** (CV synthétique, 12 décembre 2026) :
- pfebooks.com proposait 474 offres pour les 5 mots-clés (643 avec les dernières), la
  recherche en lisait 30 par mot-clé : 165 trouvées ;
- un mot-clé (« CamemBERT ») ne rapportait qu'1 offre ;
- 107 offres très liées au CV, 10 seulement analysées ;
- la note du tri rapide ne prédisait pas le score final des 10 offres analysées (rang :
  0,01) ; une estimation de couverture à partir du texte non plus (−0,21) : **non livrée**.
- Le flux RSS lu est la barre de recherche du site (même moteur WP Job Manager : tous les
  mots d'un mot-clé dans l'offre, « Learning Machine » = « Machine Learning » = 192) ; les
  mots-clés différents sont déjà cherchés séparément (OU), et le tri rapide ajoute des points
  par mot trouvé : la remarque « préférable, pas obligatoire » était déjà respectée.

**Décisions** :
1. Collecte complète : 200 offres par mot-clé et pour les dernières (`SOURCE_FETCH`), même
   nombre de requêtes (1 par seconde, cache 1 h) ; seules les offres pertinentes (tri
   rapide > 0) sont listées.
2. Mots-clés de secours (`CvInterests.spares`, jusqu'à 6) : un mot-clé du CV qui rapporte
   moins de 5 offres est complété par le suivant (3 au plus) ; jamais un mot retiré par le
   candidat.
3. Tri par le vrai score : une offre du catalogue reçoit son score de matching tout de
   suite (déterministe, sans LLM) ; le LLM n'analyse que les nouvelles offres (les N
   premières au tri rapide).
4. Analyse continue : après la recherche, la page continue d'analyser les offres
   pertinentes jusqu'à 30 ; « Afficher N offres analysées de plus » montre les suivantes.
5. Catalogue local (`app/search/catalog.py`, table PostgreSQL `offer_catalog`) : l'offre
   publiée et son extraction vérifiée après le juge de compétences ; aucune donnée de CV,
   aucun compte, aucun score. Réutilisée seulement pour le même texte (SHA-256) et la même
   version (méthode, prompt, schéma, modèle). Supprimée si elle n'est plus vue dans une source
   depuis 21 jours.
6. Ingestion (`app/search/ingestion.py`) : un fil de fond dans le backend (pas de service
   séparé : un seul GPU, une seule file). Toutes les heures, il met en file les 200 dernières
   offres de pfebooks.com et le vivier keejob.com ; les recherches y ajoutent les offres
   pertinentes non analysées, en priorité. Il extrait une offre à la fois sur un seul
   emplacement du modèle et s'arrête tant qu'un candidat utilise le modèle (toute requête
   POST de l'API, flux compris). Désactivé par défaut (tests, CI), activé par compose.

**Mesures** (CV synthétique, 12 décembre 2026) : offres trouvées 165 → 788, pertinentes
124 → 643 ; « CamemBERT » (1 offre) complété par « DevOps » (200) ; recherche à froid avec
10 nouvelles offres : environ 297 s d'étapes, comme avant (294 s) : le gain vient du
catalogue, pas du chemin à froid. Ingestion : environ 23 s par offre (13 offres en 5 min).
La mesure d'une seconde recherche, catalogue partiellement rempli, n'a pas pu être faite : la
VM Docker a manqué de mémoire (`Cannot allocate memory`, Ollama occupe 5,9 Go sur 7,6 Go),
puis une recherche lancée depuis le navigateur occupait le serveur.
Le fil attend 60 s de calme après la dernière requête d'un candidat avant de reprendre.

**Limites** : le premier remplissage occupe le GPU plusieurs heures (environ 25 s par offre
non mise en cache) ; une extraction déjà commencée finit (environ 25 s) même si un candidat
arrive ; le catalogue ne rend pas le score plus « juste », il le rend disponible plus tôt et
pour plus d'offres.

## ADR-047 — Extraction des offres en cache 24 h ; derniers résultats affichés au rechargement (12 décembre 2026)

**Demande** : garder le cache 24 h (accord donné sur la proposition « offres publiques
seulement ») ; au rechargement du site, réafficher les derniers sujets présentés et, en même
temps, chercher les sujets publiés depuis, en affichant ceux qui ont un meilleur pourcentage.

**Décision — cache** : seule l'extraction des offres (texte de l'offre, aucune donnée du CV)
est gardée 24 h en mémoire et dans Redis (`OFFER_CACHE_TTL_SECONDS=86400`, appel
`cv_free=True` dans `app/offers/extractor.py`), jamais sur disque (contenu tiers). Tout ce qui
dérive du CV (juge, matching, embeddings privés) garde la limite de 1 h du choix « Mémoire +
Redis, TTL 1 h ». Les listes des sources restent à 1 h : c'est ce qui permet de voir les
nouvelles offres.

**Décision — rechargement** :
- à la fin de chaque recherche, le serveur garde avec le compte (`user_items`, type
  `last_search`) les offres analysées et 10 offres pertinentes encore à analyser (la réserve),
  pas toute la liste ; `GET /api/v1/me/last-search`. Remplacé par la recherche suivante,
  effacé avec le CV ou le compte ;
- une offre de réserve analysée après la recherche (`/api/v1/search/offer`) met à jour ces
  résultats : sans cela, une offre manquait au rechargement (constaté en test navigateur) ;
- au rechargement, la page affiche ces résultats tout de suite (même CV seulement), puis
  relance la même recherche en arrière-plan ; chaque offre analysée y est fusionnée : un
  nouveau score remplace l'ancien, une nouvelle offre s'ajoute avec le badge « Nouveau », et
  le tri par pourcentage la fait monter si elle est meilleure. Les contrôles de recherche sont
  verrouillés pendant ce temps (une seule recherche à la fois côté serveur) ;
- le rafraîchissement horaire (sources épuisées) utilise la même fusion au lieu de vider la
  page.

**Mesure** (test navigateur, CV synthétique, cache chaud) : offres réaffichées 1,0-1,1 s
après le rechargement, identiques à celles d'avant ; recherche d'arrière-plan terminée en
1 s, sans nouvelle offre ce jour-là. Le cas « nouvelle offre » n'a pas pu être observé en
direct (aucune publication pendant le test) ; il est couvert par le code de fusion, pas par un
test automatisé du frontend.

**Limites** : une offre retirée de la source reste affichée jusqu'à la recherche suivante ;
le pourcentage reste la correspondance CV × offre, pas une probabilité d'être retenu.

## ADR-046 — Mots-clés de recherche modifiables par le candidat (12 décembre 2026)

**Demande** : afficher les mots-clés de la recherche automatique avec une icône pour en retirer,
pouvoir ajouter une technologie, relancer la recherche avec ces mots et garder le matching avec
le CV et son pourcentage.

**Décision** :
- `KeywordChoice` (`app/search/profile.py`) : mots retirés et ajoutés (2 à 40 caractères, 8
  ajoutés au plus), enregistrés par compte (`user_items`, type `search_keywords`) via
  `GET/PUT /api/v1/me/search-keywords`. Le choix survit à une nouvelle version du CV.
- `apply_choice` : mots-clés du CV moins les retirés, plus les ajoutés, 8 au plus (9 requêtes
  par recherche avec les dernières offres, 1 par seconde, cache 1 h). Appliqué par le serveur à
  la recherche, au préchauffage et au flux NDJSON, quoi que la page envoie.
- Un mot ajouté est cherché et compte dans le tri rapide (poids d'un terme de requête) ; il n'est
  **jamais** ajouté au CV : le pourcentage de chaque offre reste le matching déterministe CV ×
  offre (couverture des exigences par les preuves du CV), pas une probabilité d'être retenu.
- Page : puces avec « × », champ « + Ajouter », mots retirés avec « ↺ » pour les rétablir. Chaque
  changement relance la recherche ; les offres déjà analysées reprennent leur score depuis le
  cache, les offres postulées ou masquées restent exclues. L'anneau affiche « NN % —
  correspondance CV ».

**Écarté** : modifier les mots-clés sans relancer (résultats incohérents avec les mots
affichés) ; compter un mot ajouté comme compétence (inventerait une compétence).

## ADR-045 — Mots-clés de recherche tirés des projets, expériences et de la présentation (12 décembre 2026)

**Demande** : chercher plus d'offres compatibles, à partir des domaines et technologies des
projets et expériences (un résumé, les mots répétés étant un bon signe) et des mots de la
présentation, même absents du reste du CV.

**Décision** (déterministe, 0 token, `app/search/profile.py`) :
- résumé : chaque terme connu (outils et domaines de la taxonomie, alias) compté dans les titres,
  descriptions, puces et technologies des expériences, projets et activités ; un terme présent
  dans plusieurs entrées renforce son domaine (+0,25 par entrée en plus) ;
- intentions : termes de la présentation, du titre, du poste visé ou du résumé qu'aucune
  expérience, aucun projet ni aucune compétence ne montre ; ils deviennent des mots-clés et
  valent 0,5 dans le tri rapide (comme une compétence seulement listée) ;
- 6 mots-clés au lieu de 4 : poste visé court, 3 domaines, 2 outils les plus répétés, 2
  intentions (7 requêtes à pfebooks.com au plus, 1 par seconde, cache 1 h).
Un mot inconnu de la taxonomie n'est pas cherché (bruit : « motivé », « rigoureux »).
Une intention n'est pas une compétence : seul le matching de chaque offre compare les preuves.

**Mesure** (CV synthétique, mêmes sources, 12 décembre 2026) : offres trouvées 141 → 172,
pertinentes au tri rapide 93 → 124, fortement liées (≥ 2) 81 → 112. Un seul CV : cela montre
l'effet, pas un gain général.

## ADR-044 — Nouvelle version du CV : candidatures gardées, recherche mise à jour (12 décembre 2026)

**Demande** : en déposant une nouvelle version du CV, ne pas oublier les offres postulées,
mettre la recherche à jour sur le dernier CV (nouvelle recherche seulement en cas de grand
changement) et retrouver cette dernière version à la prochaine connexion.

**Déjà vrai, désormais testé** : les candidatures et les offres masquées appartiennent au
compte (`user_items`), pas au CV ; un nouveau CV ne les touche pas et le serveur continue de les
exclure des recherches. À la connexion, `cv_id` est le dernier CV du compte (PostgreSQL garde
un seul CV par compte, ADR-036).

**Décision** : à chaque `/cv/extract`, le serveur compare ce que la recherche lit de l'ancien et
du nouveau CV (`read_cv` : domaines, compétences, poste visé, mots-clés ; ni identité ni texte)
et garde le résultat sous le compte (`GET /api/v1/me/cv-change`). Changement **important** si
au moins une condition : mots-clés de recherche différents (l'agent lirait d'autres offres),
poste visé différent, 3 domaines principaux différents, au moins 30 % des compétences ajoutées
ou retirées. Seuils choisis par CareerMatch (heuristique écrite dans `reasons`), non mesurés.
- important (ou inconnu) : nouvelle recherche, même mode, même lieu ;
- léger : mêmes offres, analysées à nouveau contre la nouvelle version (le cache d'extraction
  des offres rend cela rapide dans l'heure) ; le tri rapide d'origine est conservé.
La page affiche ce qui a changé (compétences ajoutées ou retirées, raison) et rappelle que les
candidatures sont conservées.

## ADR-043 — Recherche toujours active, offres masquées, sections denses découpées (11 décembre 2026)

**Demande** : que la recherche reste active (une offre postulée est remplacée tout de suite par
une autre, avec son score), pouvoir supprimer une offre pour qu'elle ne revienne jamais, et une
recherche plus rapide que 3 minutes.

**Mesures avant décision** (CV synthétique, 10 offres, à froid) : 330 s, premier résultat à
54 s ; 36 s de lecture des sources ; 15 à 70 s de LLM par offre, une à la fois. À chaud,
encore 82 s : 4 offres repassaient par le LLM à chaque recherche.

**Défaut trouvé** : une ligne « Technologies : Python, Ragas / DeepEval, Langfuse… » (20
exigences en 160 caractères) dépassait le budget de sortie calculé sur la longueur : réponse
tronquée, section « Profil recherché » perdue (score faux), rien en cache, même échec à chaque
recherche. Une offre en listait 61 en 3 lignes (1 672 tokens, au-delà du délai de 60 s).

**Décisions** :
- budget de sortie compté aussi en éléments de liste (32 tokens par élément, mesuré) ;
- une section dense est découpée en groupes de lignes entières (24 éléments au plus par
  appel) : chaque élément reste vérifié contre sa ligne, sous le même titre ;
- une réponse tronquée est redemandée une fois avec un budget double (passerelle LLM) ;
- `OLLAMA_NUM_PARALLEL=2` et `LLM_MAX_PARALLEL=2` : le nœud `analyse` traite 2 offres par étape,
  jamais plus de requêtes en vol que d'emplacements (sinon l'attente dans le serveur atteint le
  délai de 60 s) ; 6 offres : 61-69 s au lieu de 87 s ; 3 à la fois n'apporte rien ;
- `POST /api/v1/search/warm` : les sources sont lues en arrière-plan dès que le CV est là (mêmes
  requêtes, même cadence, cache 1 h, aucun LLM) ;
- réserve de 3 offres analysées d'avance, côté page : une offre postulée ou masquée est
  remplacée aussitôt, la suivante est analysée derrière ; quand tout est épuisé, la même
  recherche est relancée après l'expiration du cache des sources (1 h) ;
- « Ne plus afficher » : liste `dismissed` du compte (500 au plus), exclue par le serveur de
  toute recherche, comme les candidatures ; réversible (« Réafficher »).

**Écarté** : demander un JSON compact pour économiser des tokens ; le modèle a renvoyé une liste
vide dans 2 cas sur 3.

**Limite honnête** : une recherche complète de 10 offres longues reste au-delà de 3 minutes à
froid sur une RTX 4050 (402 s mesurées, dont 34 s de sources, avec l'extraction désormais
complète ; 294 s, premier résultat à 63 s, après le passage du délai LLM à 120 s, des
générations longues dépassant 60 s avec 2 emplacements). Ce qui change pour le candidat : les résultats arrivent au fil de l'eau, le
remplacement est immédiat, et une recherche refaite dans l'heure est servie par le cache.
Garder plus longtemps l'extraction des offres (au-delà de 1 h) accélérerait les recherches
suivantes, mais modifierait le choix « Mémoire + Redis, TTL 1 h » : non fait sans accord.

## ADR-042 — Agent CV LaTeX et crédit d'un outil proche relevé (10 décembre 2026)

**Demande** : un outil dans « CV × Offre » qui améliore le CV LaTeX du candidat en gardant son
modèle, chaque modification acceptée ou refusée ; une technologie similaire ne doit pas être
« parachutée » dans le CV, mais ne doit pas donner un score faible.

**Décision** :
- option A : le candidat fournit son `.tex` ; seul le texte change, le squelette LaTeX de
  chaque ligne est vérifié identique ; pas de compilation sur le serveur ;
- agent en chaîne fixe : orthographe de l'offre et compétences prouvées (déterministes), puis
  reformulations par le modèle local en **texte brut** (il n'écrit jamais de LaTeX), puis une
  garde de code (technologies, nombres, noms, langue, taille, injection) ; revérification au
  téléchargement ;
- l'explication affichée d'une reformulation est écrite par le code (ce qu'il a vérifié), pas
  par le modèle (mesuré : le modèle affirmait un changement qui n'avait pas eu lieu) ;
- score : un outil de la même famille **pratiqué** passe de 0,5 à **0,7** (au-dessus d'un
  outil seulement déclaré, 0,6 ; sous « utilisé », 1) ; seulement déclaré : 0,3 → 0,4. Il
  reste affiché « outil proche », jamais comme l'outil demandé ;
- taxonomie skills-v6 : écritures en deux mots (« Fast API », « Node JS », « Mongo DB »…) ;
  l'ATS les classe toujours comme variante d'écriture, pas comme alias.

**Alternatives écartées** : reconstruire le LaTeX depuis le PDF (approximatif) ; faire écrire
du LaTeX au modèle (échappements JSON fragiles, risque de casser la mise en page) ; ajouter la
technologie proche au CV (compétence inventée, AGENTS.md) ; LangGraph (aucune branche).

Mesure du changement de score : sur le cas de test de référence (TensorFlow demandé, PyTorch
pratiqué), le score passe de 74 à 77 et le verdict de « bon » à « fort ».

Détails : docs/CV_LATEX.md, docs/MATCHING.md.

## ADR-041 — Comptes obligatoires, sessions par cookie, garde anti-injection déterministe (10 décembre 2026)

**Demande** : connexion/inscription obligatoire avant toute fonction, fenêtre d'inscription,
compte mémorisé, données conservées (CV, candidatures, imports), offres postulées jamais
réaffichées, « agent spécial » de sécurisation contre les attaques et l'injection de prompt.

**Décision** :
- comptes dans le PostgreSQL local existant (`users`, `sessions`, `user_items`, colonne
  `cv_analyses.user_id`), en mémoire sans `DATABASE_URL` ; aucun nouveau service ;
- mots de passe Argon2id (`argon2-cffi==25.1.0`, seule dépendance ajoutée) ;
- session opaque aléatoire dans un cookie HttpOnly SameSite=Strict, empreinte SHA-256 en
  base ; 12 h, 30 jours avec « Se souvenir de moi » ; pas de JWT (révocation immédiate à la
  déconnexion, rien à signer) ;
- verrouillage 15 min après 5 échecs, limites par IP, contrôle d'origine (CSRF), CSP et
  en-têtes de sécurité ;
- tous les routeurs métier protégés par une dépendance au niveau de l'inclusion ;
  isolation : un autre compte reçoit 404 ;
- candidatures et imports stockés côté serveur ; la recherche fusionne les candidatures du
  compte dans `exclude` quoi qu'envoie la page ;
- l'« agent de sécurité » est un composant **déterministe** (`app/security/guard.py`)
  appliqué dans la passerelle LLM et en sortie du serveur MCP, et non un agent LLM : un
  modèle qui lit un texte hostile peut être manipulé par ce texte ;
- serveur MCP : jeton personnel Bearer (90 jours, un par compte).

**Alternatives écartées** : JWT (révocation difficile) ; service d'identité externe
(Keycloak, Auth0 : service supplémentaire ou envoi de données hors de la machine) ; agent
LLM de filtrage (manipulable, coûteux en GPU) ; stockage navigateur (perdu en changeant
d'appareil, contournable pour l'exclusion).

Détails : docs/AUTH.md.

## ADR-040 — Serveur MCP : adaptateur stdio sur l'API locale (10 décembre 2026)

**Demande** : « je veux que tu utilises MCP », avec une explication technique.

**Décision** :
- dépendance `mcp==2.3.0` (SDK Python officiel, MIT), verrouillée ; en v2, `FastMCP` s'appelle
  `MCPServer` ;
- `app/mcp_server.py`, transport stdio, lancé par le host avec
  `docker exec -i careermatch-backend-1 python -m app.mcp_server` ;
- adaptateur sur l'API HTTP locale : mêmes CV, caches, LLM et verrou que le site ; aucun
  nouveau service ;
- 3 outils en lecture seule (`lire_mon_cv`, `chercher_stages` avec progression,
  `analyser_offre`), 1 ressource (`careermatch://sources`), 1 prompt (`trouver_mon_stage`),
  et des instructions qui rappellent les règles ;
- nouvel endpoint `GET /api/v1/search/interests/{cv_id}` : domaines et compétences, sans
  identité ;
- aucun host n'est configuré par CareerMatch. Un host cloud (Claude Code ou Desktop) reçoit
  les résultats des outils, un host local (Ollama) les garde sur la machine : c'est le choix
  du candidat. Les outils ne renvoient jamais l'identité, les contacts ou le texte du CV.

**Alternatives écartées** :
- importer l'agent dans le processus MCP : second chargement des modèles et état séparé du
  site ;
- transport HTTP : ouvre un port et exige OAuth, inutile en local ;
- `docker compose exec` : échoue avec l'environnement minimal que le SDK donne au
  sous-processus.

Détails : docs/MCP.md.

## ADR-039 — Candidatures marquées et seconde source : keejob.com (10 décembre 2026)

**Demande** :
- marquer une offre « postulée » (candidature ou e-mail envoyé) et la ranger à part ;
- garder le nombre d'offres affichées : une autre offre est analysée à sa place ;
- d'autres sites de PFE que pfebooks.com, par web scraping ou MCP.

**Sites examinés le 10 décembre 2026** (robots.txt `User-agent: *`, flux, conditions) :

| Site | Constat | Décision |
|---|---|---|
| keejob.com | `/offres-emploi/` autorisé ; pas de RSS ; conditions muettes sur la lecture automatique ; chaque offre publie ses données JobPosting (JSON-LD) | **retenu** |
| tanitjobs.com | flux `/rss` autorisé mais limité aux 10 dernières offres, tous métiers ; filtres interdits (`Disallow: /*keyword`) | écarté (aucune offre de stage dans l'échantillon) |
| optioncarriere.tn | `Disallow: /job/` et `/search/rss.html` | écarté |
| farojob.net | `Disallow: */feed` | écarté |
| emploitunisie.com | réponse 403 à notre client ; `Content-Signal: use=reference` | écarté |

Pendant ces vérifications, une requête de test a visé `tanitjobs.com/rss?keywords=stage`,
un chemin que robots.txt interdit (`/*keyword`). Elle n'est jamais faite par l'application.

**Décision** :
- `app/search/keejob.py` : pages de recherche « stage » et « pfe » (3 pages au plus
  chacune), puis les données JobPosting de chaque offre (40 au plus). Seules les offres
  de stage sont gardées (`employmentType` INTERN, ou « stage »/« PFE » dans le titre),
  et celles qui ne sont pas expirées (`validThrough`). Le logo vient de la page de
  recherche (`keejob.com/media/`). Mêmes règles que pfebooks.com : 1 requête/s, aucune
  redirection suivie, 2 Mo par réponse, cache 1 h (mémoire et Redis, jamais disque),
  rien du CV envoyé, lien d'origine affiché ;
- l'agent lit keejob.com en parallèle de pfebooks.com (autre site, son propre rythme)
  et classe les offres des deux sources ensemble ; une panne de keejob.com est signalée
  sans arrêter la recherche ;
- **méthode : lecture de pages publiques respectant robots.txt, pas MCP**. MCP est un
  protocole qui expose des outils à un modèle de langage. Ici, aucun LLM ne choisit les
  sources : le graphe appelle du code Python déterministe. Un serveur MCP ajouterait un
  processus sans changer ce qui est lu ;
- « J'ai postulé » : la liste est gardée dans le navigateur (`careermatch.applied`, 300 au
  plus : détails publics de l'offre, date, score vu). Seuls les liens des offres sont
  envoyés au serveur (`SearchRequest.exclude`), pour qu'une nouvelle recherche les écarte ;
- remplacement : `POST /api/v1/search/offer` analyse l'offre suivante du classement (même
  analyse). N'accepte que des offres de pfebooks.com et keejob.com.

**Limites** :
- keejob.com publie peu de stages (9 retenus le 10 décembre) ;
- la structure HTML de ses pages de recherche peut changer (les données JobPosting sont
  plus stables) ;
- le statut « postulé » est déclaratif et reste dans ce navigateur.

## ADR-038 — Présentation claire et éditoriale (9 décembre 2026)

**Demande** : un site qui ressemble au travail d'un designer web, pas à une interface
« générée par IA ». **Choix de l'utilisateur** : « Clair et éditorial ».

**Décision** (`frontend/src/style.css` réécrit, classes existantes conservées) :
- fond papier (`#faf8f4`), une couleur de marque (vert sapin `#1f4d45`), titres en serif,
  texte en sans-serif ;
- ni dégradés, ni halos, ni emojis décoratifs (✨ et icônes de cartes retirés) ;
- fonctionnalités numérotées (01, 02…), filets fins, cartes sobres ;
- textes revus : « Coach carrière », « CareerMatch », promesses vérifiables seulement.

Vérifié en navigateur headless sur chaque page (bureau 1440 px, mobile 390 px sans
débordement horizontal). Aucune nouvelle dépendance (polices système).

## ADR-037 — Recherche v2 : lecture du CV, nombre d'offres au choix, import LinkedIn en un clic (9 décembre 2026)

**Demande** :
- garder toutes les offres bien notées, avec un nombre affiché au choix (5, 10, 15, 20…) ;
- chercher d'après le CV entier (présentation, domaines travaillés) ;
- extraire plus d'offres LinkedIn « par scraping ou agent spécial ».

**Choix de l'utilisateur** : « Import en un clic » pour LinkedIn.

**Décision** :
- `read_cv` (`app/search/profile.py`, déterministe) : poids par domaine selon la preuve
  des compétences (1 / 0,6 / 0,5 / 0,25, parents à moitié) et +1 pour ce qui est cité dans
  la présentation, le titre ou le poste visé ; au plus 4 mots-clés de recherche ;
- en mode profil, un flux par mot-clé (5 au plus) ; le tri rapide ajoute un bonus pour
  les domaines du CV nommés par l'offre (jusqu'à 1,5) ;
- `SearchRequest.analyse` (1 à 30, défaut 10), plafonné par `SEARCH_ANALYSE_MAX`
  (remplace `SEARCH_ANALYSE_TOP`) ;
- LinkedIn : un favori (*bookmarklet*) que le candidat clique sur l'offre qu'il lit ; les
  données passent dans le fragment d'URL (`#importer=`), jamais par un serveur ;
  `POST /api/v1/search/imported` applique la même analyse.

**Refusé** : scraping LinkedIn ou agent navigateur qui parcourt LinkedIn (conditions de
LinkedIn, AGENTS.md, risque de bannissement du compte). L'import en un clic est une action
du candidat, une offre à la fois.

**Limites** : sélecteurs CSS de LinkedIn susceptibles de changer (repli : texte
sélectionné) ; domaine « Mobile » absent de la taxonomie ; la lecture du CV reste une
heuristique (ce qui est cité n'est pas une maîtrise).

## ADR-036 — CV conservé jusqu'à remplacement ou suppression (PostgreSQL local) (9 décembre 2026)

**Demande** : « je veux que le cv reste jusqu'à modifier depuis le candidat », au lieu
d'une analyse qui expire. **Choix de l'utilisateur** : « PostgreSQL local ». Cette
autorisation étend le périmètre initial d'AGENTS.md (persistance) pour le CV analysé.

**Décision** :
- table `cv_analyses` (id, version de schéma, extraction JSONB, lignes JSONB, date) dans
  le PostgreSQL de Compose (réseau interne, aucun port publié) ; `psycopg[binary]==3.3.10` ;
- `PersistentStore` : la mémoire devant la base ; une base indisponible ne bloque pas
  l'analyse (`kept=false`, le CV vit alors en mémoire comme avant) ;
- une ligne d'une ancienne version de schéma est ignorée (le CV est à redéposer) ;
- le navigateur ne garde que l'identifiant aléatoire (`localStorage`), jamais le contenu ;
- rétention : jusqu'au dépôt d'un nouveau CV (l'ancien est supprimé) ou au bouton
  « Supprimer mon CV » (`DELETE /api/v1/cv/{id}`) ;
- le mot de passe n'est pas dans l'URL : `PGPASSWORD` (libpq), tout caractère accepté.

**Limites** : usage local mono-utilisateur ; pas d'authentification ni de chiffrement au
repos ; quiconque connaît l'identifiant sur cette machine peut rouvrir le CV. Une
isolation par utilisateur serait nécessaire avant un usage partagé.

## ADR-035 — Agent de recherche de stage : LangGraph, PFE Books (RSS), LinkedIn en lien (9 décembre 2026)

**Demande** : rechercher un stage par technologie ou domaine (Tunisie par défaut) et classer
les offres comme la page CV × Offre.

**Choix de l'utilisateur** : LinkedIn en lien et import manuel ; PFE Books en lecture polie
limitée ; 10 offres analysées ; LangGraph seul.

**Décision** :
- un graphe LangGraph dans le monolithe (`app/search/`), aucun nouveau service :
  `plan → search → prefilter → analyse (boucle) → rank` ;
- `analyse` réutilise l'extraction d'offre, le juge et le matching existants : pas de
  second score ;
- PFE Books : flux RSS public seulement. `robots.txt` l'autorise. 1 req/s, cache Redis 1 h,
  aucune donnée du CV envoyée, lien d'origine toujours affiché, offres non republiées ;
- LinkedIn : un lien de recherche prérempli, sans lecture automatique (AGENTS.md) ;
- `langgraph` installe `langchain-core` et `langsmith` : le traçage est désactivé dans
  compose ;
- une recherche à la fois (429), car le LLM local est partagé.

**Alternatives écartées** :
- scraping des pages HTML de PFE Books : le flux suffit et il est prévu pour les programmes ;
- LangChain (chaînes, modèles) : le passage LLM existe déjà (gateway Ollama) ;
- analyse parallèle : la mémoire GPU est limitée.

Détails : docs/INTERNSHIP_SEARCH.md.

**Complément du 9 décembre (soir)** :
- **Logos** : JSON-LD JobPosting de la page de chaque offre analysée (10 pages au plus,
  1 req/s, cache 1 h). Le logo du site est exclu ; sinon un monogramme s'affiche.
- **Recherche spontanée** : sans requête, les 50 dernières offres du lieu sont triées par
  les compétences du CV.
- **Affichage progressif** en NDJSON : `graph.stream(stream_mode="updates")`.
- **Point d'accès AJAX interne** de pfebooks.com : non utilisé.
- **Scraping LinkedIn**, demandé par l'utilisateur : refusé. Les conditions d'utilisation
  de LinkedIn l'interdisent, AGENTS.md aussi (« Aucun scraping LinkedIn non autorisé »). Le
  risque juridique et le bannissement de compte sont réels. On garde le lien et l'import
  manuel (texte, PDF, capture).

## ADR-034 — Missions de l'offre retirées du score (9 décembre 2026)

**Décision de l'utilisateur** : la section « Objectifs de l'offre retrouvés dans vos
expériences » n'a pas de sens pour évaluer un CV. Elle décrit le travail du stage.

**Changement** :
- `app/matching/objectives.py` et ses tests sont supprimés (créés le 7 décembre, ADR-029) ;
- les champs `objective_score` et `objectives` sont retirés de l'API ;
- le score devient 65/25 exigences / domaines, rapportés à 100 ;
- les missions restent visibles, sans note.

**Avis** : d'accord. La correspondance de mots ne comprenait pas les paraphrases, et elle
récompensait un vocabulaire proche plutôt qu'une compétence.

## ADR-033 — Retrieval : score normalisé sans plafond, outils du domaine pour le classement (8 décembre 2026)

**Constat (benchmark)** : R@1 de 0,537. Le plafond à 1 du score de reranking mettait la
liste de compétences (« PyTorch ») à égalité avec le projet qui l'utilise ; l'égalité était
départagée par le cosinus, en faveur de la liste. Une requête de domaine (« Backend ») ne
partageait aucun mot avec le CV.

**Décision** :
- score divisé par son maximum (1,20) au lieu d'être plafonné ;
- requête de domaine : les outils du domaine et de ses sous-domaines dans la taxonomie
  participent au classement BM25, sans bonus lexical ni pertinence `mots`, et la raison est
  écrite.

**Mesures** (121 requêtes, cv-eval-v1) :
- R@1 : 0,537 → 0,860 (sans plafond) → 0,917 (avec les outils du domaine) ;
- MRR : 0,749 → 0,917 → 0,955.

Le gain en domaine est en partie mécanique : la pertinence du jeu vient de la même
taxonomie. Détails : docs/SEMANTIC_MATCHING.md.

## ADR-032 — Cache multi-niveaux : mémoire, Redis 1 h, disque public (8 décembre 2026)

**Choix de l'utilisateur** : « Mémoire + Redis, TTL 1 h ».

**Décision** :
- L1 : LRU en mémoire ;
- L2 : Redis local, avec une expiration obligatoire de 3600 s au plus (validée par la
  configuration) ;
- L3 : disque, réservé aux vecteurs des noms de la taxonomie livrée ;
- clés SHA-256 par espace de noms (version + modèle) ;
- pannes absorbées, avec 30 s de repos pour Redis après une erreur ;
- client `redis==8.2.0` verrouillé ; Redis borné à 256 Mo en `volatile-lru` ;
- endpoint `/api/v1/health/cache` qui ne renvoie que des compteurs.

**Mesures** :
- extraction LLM d'une offre : p50 de 9,0 s à froid, 0,015 s en mémoire, 0,017 s après
  redémarrage (Redis) ;
- embeddings d'un CV : 0,49 s → 0,0007 s, puis 0,006 s après redémarrage ;
- noms de la taxonomie : 2,44 s → 0,016 s depuis le disque.

**Limites** : contenu identique seulement ; pas d'isolation par utilisateur (usage local
mono-utilisateur). Détails : docs/CACHE.md.

## ADR-031 — Juge de compétences local : reranking des termes hors taxonomie (8 décembre 2026)

**Demande** : évaluer les compétences extraites (CV et offre, texte, PDF ou image) et écarter
les mots qui ne sont pas des compétences. Choix de l'utilisateur : « Classifieur entraîné
local », benchmark d'abord.

**Décision** :
- régression logistique sur le vecteur bge-m3 du terme + 11 traits de forme, entraînée sur
  des données synthétiques (`scripts/train_skill_judge.py`, groupe uv `train`, scikit-learn
  absent de l'image) ;
- poids exportés en JSON et lus en Python pur : pas de pickle, pas de dépendance
  d'exécution ;
- un nom connu de la taxonomie n'est jamais rejugé ;
- un terme gardé reçoit `skill_score` et devient une technologie notée par le matching ;
- un terme rejeté va dans `judged_out`, avec son score ;
- si bge-m3 est indisponible, les règles décident seules ;
- domaine « Qualité & tests » ajouté à la taxonomie.

**Mesures** (`datasets/skill-eval-v1`, termes exclus de l'entraînement) :
- règles : F1 0,899 ;
- juge : F1 0,965 (rappel 0,847 → 0,993 ; bruit rejeté 0,904 → 0,827) ;
- offer-eval-v1 et v2 avec le juge : identiques aux références (aucun terme retiré à tort
  après l'ajout du domaine tests).

**Complément (même jour)** :
- règle `is_constraint` appliquée avant le classifieur : F1 0,975, bruit rejeté 0,885 ;
- résumé `skill_judge` affiché sur les pages CV et Offre (vérifié dans le navigateur) ;
- le site est servi avec `Cache-Control: no-cache` (pages) et `immutable` (fichiers
  hachés). Sans ces en-têtes, Chrome gardait un ancien `index.html` après une mise à jour.

**Limites** : 42 ms par terme inconnu sans cache. Quelques bruits restent gardés (« Permis
B », « API »). n8n est rejeté. Le score classe les termes, il ne prouve aucune maîtrise.
Détails : docs/SKILL_JUDGE.md.

## ADR-030 — Fiches projet : stack obligatoire, noms de description rejetés, ATS au même périmètre (7 décembre 2026)

**Constat utilisateur** : une fiche « #AI-PROJECT » donnait 5 « compétences obligatoires »
parasites (« coplote », « catalogue de services »…), la stack en « citées » seulement, et un
verdict « Très bon alignement » avec 0/0 obligatoire noté.

**Décision** (déterministe, sans changer le modèle) :
- titres d'un mot « Description » (missions) et « Technologies / Stack / Outils /
  Environnement technique » (exigences) ; pied « Durée … · … » en conditions ;
- hors sections d'exigences, sans indice dans l'offre : terme inconnu de la taxonomie ou
  « savoir-être » du modèle rejeté (`not_a_skill`) ;
- éléments d'une liste de stack lus directement, même hors lexique (« n8n ») ;
- forme « outil » : majuscule interne à un mot, chiffre, symbole, acronyme seul ou en tête ;
  « BAC+5 » générique ;
- ATS : pourcentages et critère « obligatoires » sur les seuls termes notés par le matching
  (technologies, domaines, langues) ; termes inconnus et savoir-être affichés « non comptés » ;
  technologies OCR « à confirmer » non cherchées.

**Mesures** : offer-eval-v1 (38/1/1 obligatoires) et v2 (F1 = 1,0, 0 piège sur 34)
identiques avant et après. En live, fiche synthétique : 5 technologies obligatoires, 0 nom
parasite ; CV NLP : matching 35 (technologies 35), ATS 20 % (1/5) ; CV logiciel : 28 et 20 %.

**Limites** : un titre absent ou inattendu reste mal classé ; une liste de stack de plus de
3 mots par élément n'est pas lue ; ATS et matching restent deux mesures différentes (l'ATS
ne donne aucun crédit « adaptable »), donc proches mais pas égales.

## ADR-029 — Score centré technologies, objectifs par mots-clés, bonus plafonné (7 décembre 2026)

**Choix de l'utilisateur** : technologies 65 %, domaines 25 %, objectifs 10 % ; objectifs
mesurés par mots-clés déterministes ; bonus jusqu'à +5 points pour les termes non notés
présents dans le CV, hors technologies « à confirmer » de l'OCR.

- Objectifs : missions (`responsibilities`, y compris les rubriques « Objectifs ») comparées
  aux entrées pratiquées du CV par racines de mots ; meilleure entrée = preuve ; 12 missions
  au plus. Sans missions, la part est redistribuée (pas de pénalité, pas de gonflement).
- Bonus : asymétrique (présent = +, absent = 0) pour ne pas pénaliser un terme que la
  taxonomie ne sait pas évaluer ; recherche mot entier dans les entrées puis les compétences.
- Une offre sans technologie ni domaine reste « non évaluable » : objectifs et bonus seuls ne
  produisent pas de score.
- **Limites** : les mots-clés ne comprennent pas les paraphrases ni la traduction
  (« dashboard » vs « tableau de bord ») ; similarité de mots ≠ maîtrise ; parts et bonus sont
  des choix de conception, non calibrés sur un corpus ; seuils de verdict inchangés.

## ADR-028 — Offres en image : lecture VLM locale, Tesseract en témoin (7 décembre 2026)

**Choix de l'utilisateur** : modèle de vision local `qwen2.5vl:3b` (Ollama) sur **toutes** les
images d'offre, avec validation croisée. Aucun appel externe.

**Mesure préalable** (`backend/scripts/benchmark_ocr.py`, 8 fiches synthétiques × 5
dégradations, technologies retrouvées / technologies absentes de l'image mais présentes dans le texte) :

| Pipeline | Net | Petit 110 dpi | Petit 90 dpi | Flou ×3 | JPEG q30 | Total | Absentes |
|---|---|---|---|---|---|---|---|
| Tesseract + correction (avant) | 100 % | 95 % | 90 % | 30 % | 95 % | 82 % | 0 |
| VLM + correction | 100 % | 100 % | 98 % | 95 % | 98 % | 98 % | 2 |
| **Hybride (retenu)** | 100 % | 98 % | 98 % | 45 % | 98 % | **88 %** | **0** |

Le VLM a écrit « Python » et « Celery » à la place de « n8n » et « Qdrant » qu'il ne pouvait
pas lire : des noms réels, bien orthographiés, qu'aucun lexique ne détecte.

**Décision** (`app/documents/vision.py`, `app/offers/crossread.py`) :
- le texte du VLM alimente l'extraction (taux d'erreur caractère 0,01 contre 0,07) ;
- Tesseract sert de témoin : une exigence technologique qu'il a lue aussi (mot exact, ou
  forme proche à 1–3 modifications selon la longueur ; exact sous 4 lettres) est confirmée ;
- lue par le VLM seul : `unverified`, affichée « à confirmer », **non notée**, avertissement ;
- un nom absent des lexiques mais lu à l'identique par les deux moteurs (« n8n ») n'est plus
  signalé « mal lu » ;
- une technologie connue lue par Tesseract seul est signalée, jamais ajoutée ;
- VLM indisponible, en erreur ou texte vide : repli sur Tesseract seul, avertissement ;
  `VISION_MODEL=` (vide) désactive le VLM.

**Limites mesurées** :
- sur image très floue, Tesseract lit presque du bruit : il ne confirme plus les vrais noms
  (45 %). La validation croisée privilégie l'absence d'invention à la couverture ;
- latence : 4,4 s par image VLM à chaud, mais le VLM (≈ 3,0 Go) et qwen3 (3,2 Go) ne tiennent
  pas ensemble dans les 6 Go de la RTX 4050 : chaque offre image recharge les modèles. Mesuré
  en live : 49 s puis 99 s pour la lecture VLM, 167 s pour l'offre complète ;
- données synthétiques (une police, une mise en page), un seul modèle.

**Piste mesurée, non implémentée** : une seconde lecture VLM de l'image agrandie ×2. Sur les 8
fiches floues, les vrais noms sont identiques entre les deux lectures sur 7 fiches ; les noms
inventés changent (« Python, Celery » puis « nbn, Qdrant, Flask »).

## ADR-027 — Technologies lues sur une capture : corrigées ou signalées, jamais inventées (6 décembre 2026)

**Contexte.** Sur une capture floue, l'OCR peut lire « FastAPt » au lieu de FastAPI. Ce nom
mal lu devenait une nouvelle technologie « absente » du CV. L'ancienne post-correction ne
connaissait que 66 noms et 7 confusions.

**Décision (choix de l'utilisateur : lexique local, sans recherche en ligne).**
- Lexique de 182 noms : taxonomie, lexique d'extraction et liste ATS
  (`app/offers/verification.py`).
- 20 confusions OCR, dont t/I, m/rn, cl/d, vv/w, u/n, 8/B. Si aucune confusion ne donne un nom
  connu, on cherche le nom le plus proche par distance d'édition : 1 modification jusqu'à
  7 lettres, 2 à partir de 8.
- Garde-fous :
  - un mot du dictionnaire français ou anglais (consulté exactement, sans les règles de
    dérivation) n'est jamais modifié ;
  - les noms de moins de 5 lettres ne sont jamais modifiés ;
  - les noms qui contiennent des chiffres ne sont jamais modifiés.
- Après l'extraction par le modèle, chaque exigence d'une offre en image est vérifiée à
  nouveau :
  - un nom connu reste tel quel ;
  - un nom proche d'une technologie connue est renommé ; la forme lue est gardée en alias et
    les doublons sont fusionnés ;
  - un nom qui ressemble à un outil mais n'est dans aucun lexique est marqué `unverified`. Il
    est affiché avec un avertissement et sort du score.

**Rejeté.** Une recherche sur Wikidata pour les noms inconnus : appel réseau, non choisi.

**Mesuré.**
- Sur 6 lectures erronées synthétiques, 6 sont corrigées.
- Sur 3 offres propres, aucune fausse correction.
- En live, sur des captures à 80 et 64 dpi, Tesseract a lu « FastAPl » et « Kubemetes » ; les
  deux ont été corrigés. Avant, « Kubemetes » restait tel quel.

**Limite.** Une vraie technologie récente absente du lexique est signalée « non reconnue »
et n'est pas notée. Il faut alors l'ajouter à la taxonomie.

## ADR-026 — Adaptabilité par le domaine et plan d'action (6 décembre 2026)

**Contexte.** Idée de l'utilisateur : un candidat qui a travaillé dans un domaine avec les
outils X et Y peut s'adapter à une offre du même domaine, ou d'un domaine proche, qui demande
Z. Ce cas mérite un crédit et un plan (projet, révision).

**Décisions.**
- Nouveau statut `adaptable`, avec un crédit de 0,35 (même domaine) ou 0,2 (domaine proche).
  Il n'est appliqué que si aucun outil de la même famille n'est connu.
- La proximité est calculée par code (`proximity`) : domaine parent direct, domaine frère
  sous un parent hors racine, ou voisins déclarés.
- Un score d'adaptation séparé et un plan d'action déterministe (`AdaptationTip`).
- L'avis du recruteur reçoit le fait « absent ; adaptable : … ». Citer l'outil de base dans
  une lacune n'est pas une contradiction.

**Rejeté.**
- Considérer comme proches deux domaines qui partagent n'importe quel ancêtre : en live, YOLO
  devenait adaptable grâce à LangGraph.
- Prendre un domaine (« Deep Learning ») comme base quand un outil existe.

**Conséquences.**
- Les scores montent légèrement pour les candidats du bon domaine.
- Les crédits 0,35 et 0,2 sont des choix de conception, pas des mesures. L'évaluation du
  matching avec Ollama n'a pas été relancée.

## ADR-025 — Score « domaine d'abord », termes génériques et inconnus non notés (6 décembre 2026)

**Contexte.** L'utilisateur a observé « Natural language », « Privacy », « Security » et
« Engineering » marqués « absent ». Ce ne sont pas des technologies, et ils faisaient baisser le
score. Il demande aussi qu'une offre sans technologie ni domaine n'obtienne pas un pourcentage
gonflé, et que le domaine du projet compte d'abord.

**Décisions (choix de l'utilisateur).**
- Chaque exigence est classée par code (`requirement_kind`) : technologie, domaine, terme
  générique ou inconnu.
  - Les termes génériques ne sont pas notés et sont affichés à part, y compris dans les
    mots-clés ATS.
  - Les termes inconnus sont affichés « non évalué ».
  - Une offre sans exigence notable est « non évaluable ».
- Nouveaux alias : « natural language » → NLP, « security » → Cybersécurité. Nouvelle
  compétence « Protection des données » (privacy, RGPD, GDPR) dans le domaine Cybersécurité.
- Score = 40 % alignement des domaines + 60 % exigences.
- Domaine principal = domaine du projet : poids cumulés sur les domaines parents, plus le
  domaine nommé dans le titre. Ses exigences comptent ×1,5.

**Rejeté.** Choisir comme domaine principal le plus gros domaine pris isolément. Sur une offre
« AI Engineer », cela désignait Cybersécurité, parce que Privacy et Security étaient listés en
obligatoire.

**Conséquences.**
- Les scores montent quand l'offre contient du bruit, et le verdict peut changer (test de
  référence : 72 « bon » devient 76 « fort »).
- L'évaluation du matching avec Ollama (`scripts/evaluate_matching.py`) n'a pas été relancée.
- Les seuils de verdict (75, 55, 35) n'ont pas été recalibrés pour la nouvelle formule.

## ADR-024 — Sections composées, NLP déterministe FR/EN, domaine IA, certifications (6 décembre 2026)

**Contexte.** Retour de l'utilisateur sur un vrai CV. Les faits ont été reproduits sur un CV
synthétique de même mise en page :
- sections « Certifications and Languages » et « Leadership and Activities » perdues ;
- deux rôles sur une ligne chacun fusionnés en un seul ;
- faux positifs d'orthographe : « observabilité », « pretrained », « preprocessing »,
  « et l’ » lu comme « ETL » ;
- « AI » et « Artificial Intelligence » non reconnus comme la même compétence, et « AI
  frameworks » absent.

**Décisions.**
- **Titres composés** : un titre n'est découpé que si **chacune** de ses parties est un titre
  connu (« Research and Development » n'est pas découpé). Dans une section composée, une
  ligne étiquetée qui correspond à une partie annoncée (« Languages: … ») ouvre sa propre
  section.
- **Rôles sur une ligne** : une ligne en gras, de même taille que le titre d'une entrée datée
  et portant sa propre date, devient une nouvelle entrée. Règle déterministe, appliquée après
  la proposition du modèle.
- **NLP déterministe** (choix de l'utilisateur contre spaCy anglais et LanguageTool) :
  - langue détectée par ligne ;
  - un mot accentué n'est jamais corrigé en anglais ;
  - préfixes et suffixes dérivationnels ;
  - aucun nom de technologie formé à partir d'un mot outil.
  Aucune dépendance ajoutée.
- **Taxonomie skills-v3** :
  - domaine racine « Intelligence artificielle », avec ses abréviations ;
  - concept « AI frameworks » satisfait par ses outils ;
  - une rubrique de compétences portant le nom d'un domaine connu déclare ce domaine.
- **Certifications** : preuve légère de 0,4, choix de l'utilisateur. C'est moins que
  « déclaré » (0,6) et plus que « en apprentissage » (0,3), sans cumul avec une preuve plus
  forte. Elles n'entrent pas dans l'alignement par domaine.

**Conséquences.**
- Le score de correspondance peut changer pour les CV avec certifications ou rubriques IA.
- L'évaluation du matching avec Ollama (`scripts/evaluate_matching.py`) n'a pas été relancée
  après ce changement.
- Le découpage d'une certification ambiguë (« LangChain and DevOps Prerequisites ») reste
  décidé par le modèle.

## ADR-023 — Matching sémantique local, au-dessus du score déterministe (6 décembre 2026)

**Contexte.** Checklist 3.2 : ESCO, embeddings, BM25 + dense, reranking, compétences
transférables, preuves dans le CV, avec un résultat visible dans le site.

**Décision.**
- Embeddings bge-m3 via l'Ollama local (choix de l'utilisateur). Le modèle est ajouté au volume
  partagé, et `OLLAMA_MAX_LOADED_MODELS=2` garde qwen3 et bge-m3 chargés. Aucun CV n'est envoyé
  à l'extérieur.
- ESCO : snapshot versionné construit via l'API publique avec les seuls noms de la taxonomie,
  correspondances exactes. Seul un concept *équivalent* élargit la recherche ; un concept *plus
  large* est affiché pour le contexte. Les homonymes lus dans le snapshot sont exclus.
- BM25 écrit à la main, fusion RRF (k = 60), reranking déterministe dont chaque bonus est écrit
  dans `reasons`. Aucun modèle de reranking (choix de l'utilisateur).
- Une preuve ne s'affiche que si elle est pertinente de façon absolue : soit les mots sont
  écrits, soit le cosinus est ≥ 0,50 sur une phrase. Le score relatif du reranking ne sert qu'à
  classer.
- Compétences transférables : taxonomie seulement.
- La couche ne change ni le score ni le verdict du matching déterministe.

**Corrections après mesure (6 décembre 2026).** Le test live et
`scripts/calibrate_semantic.py` ont montré cinq problèmes, tous corrigés :
- les précisions ESCO entre parenthèses polluaient BM25 ;
- le seuil initial de 0,60 ne retenait presque aucune vraie preuve ;
- la similarité nom contre nom n'est pas fiable (Machine Learning ↔ Kubernetes 0,72 >
  MLflow ↔ DVC 0,37), d'où la suppression des transférables par similarité et l'exclusion des
  listes de noms du critère `sens` ;
- le score relatif était affiché comme une note ;
- la recherche affichait toujours 5 résultats.
Détails dans [SEMANTIC_MATCHING.md](SEMANTIC_MATCHING.md).

**Écart avec la proposition initiale.** J'avais proposé d'exiger « mots ET sens ». La mesure
montre que cette règle supprime le cas d'usage principal : trouver « classification d'images »
pour Computer Vision, sans mot commun. La règle retenue est donc « mots OU sens sur une phrase ».

**Conséquences.** Rappel limité (5 paires liées sur 7 retenues dans le jeu de calibration) au
profit de l'absence de fausse preuve. Le seuil est à recalibrer sur un corpus synthétique plus
large.

## ADR-022 — Site étudiant : React sans nouvelle dépendance, recherche d'offres par liens (4 décembre 2026)

**Demande.** L'utilisateur demande un site :

- une page d'accueil qui reçoit le CV ;
- un tableau de bord du CV ;
- un champ pour l'offre, avec l'état du CV face à l'offre, les corrections et des
  recommandations ;
- une barre de navigation qui regroupe les grandes sections ;
- une recherche d'offres simple sur LinkedIn et pfebooks.com.

Le connexion viendra plus tard.

**Décisions.**

1. **Frontend existant** (React 19, TypeScript, Vite), **aucune dépendance ajoutée**.
   - Navigation par ancre (`#accueil`, `#cv`, `#offre`, `#recherche`, `#coach`), sans
     routeur : cinq pages suffisent, dans l'esprit de l'ADR-005.
   - La page de statut de la phase 0 est remplacée ; l'état du serveur reste visible dans
     la barre de navigation.
2. **Aucune donnée personnelle stockée dans le navigateur.** Le CV vit en mémoire de la
   page et dans le magasin temporaire du backend ; fermer l'onglet l'oublie.
3. **Recherche d'offres = liens de recherche préremplis**, ouverts dans un nouvel onglet :
   - LinkedIn : `/jobs/search/?keywords=…&location=…` ;
   - pfebooks : `/stages/?search_keywords=…&search_location=…`, paramètres lus dans le
     formulaire public de la page.

   **Aucune collecte automatique** : le scraping LinkedIn non autorisé est exclu par
   AGENTS.md. Importer des offres demandera une API autorisée ou l'accord de la source.
4. **« Pourcentage d'acceptation » refusé dans l'interface.** Le site affiche un « score de
   correspondance » avec la mention « ce n'est pas une probabilité d'être recruté »
   (AGENTS.md).
5. **Recommandations sans conseil générique.** Chacune vient d'un fait calculé :
   - conseils de l'avis vérifié ;
   - terme de l'offre écrit autrement ;
   - expérience sans rôle, sans chiffre ou sans profondeur ;
   - compétences seulement déclarées ;
   - absence de lien GitHub ;
   - recommandations de l'ATS.
6. **Le coach IA** apparaît comme « planifié » ; il n'est pas implémenté.

**Complément (4 décembre 2026) : le site dans le conteneur du backend.** L'utilisateur
demande d'exécuter le site facilement, dans le même conteneur. Une étape de build Node est
ajoutée au Dockerfile du backend, et FastAPI sert `frontend/dist` sur `/` (`StaticFiles`,
déjà fourni par Starlette, aucune dépendance Python ajoutée). Aucun service supplémentaire
n'est créé : il n'y a pas de besoin opérationnel de séparer le site, et l'origine commune
évite CORS. Le serveur Vite reste l'outil de développement de l'interface.

**Inspiration.** Le site de référence (cs-enetcom.com) est une application JavaScript dont
le contenu n'a pas pu être lu (page de chargement seulement). Le thème sombre « tech » est
donc une création originale, à ajuster sur capture d'écran.

## ADR-021 — Recruteur senior connecté à l'ATS v2 (étape 10, 4 décembre 2026)

**Contexte.** Étape 10 de la feuille de route de l'utilisateur, validée par lui. L'avis
« recruteur » (`recruiter-v2`) ne voyait que le matcher. Il pouvait donc écrire
« éligible » sans connaître l'éligibilité ATS, et ignorait la contribution, la profondeur
et les résultats des projets (MATCHING_SPEC §3.3).

**Décisions.**

1. `/match` calcule l'ATS v2 sur le même CV et la même offre (0 token), puis les signaux
   senior (`app/matching/senior.py`, 0 token) **à partir des preuves de l'ATS**, sans
   nouvelle extraction.
2. La fiche de faits (`recruiter-v3`) reçoit l'éligibilité, les critères bloquants, les
   contraintes (non bloquantes), les scores de mots-clés, un fait `[preuve]` par expérience
   ou projet pertinent, la cohérence et les liens. Les critères de l'ATS remplacent les
   faits du matcher sur l'expérience et la formation : une seule source par fait.
3. `review.eligibility` est recopié par le code. Une phrase qui contredit l'éligibilité est
   rejetée (`contradicts_eligibility`).
4. Le contrôle de contradiction ne vise plus que les outils nommés **après** la négation :
   - avant cette correction, « Docker pratiqué, mais aucun résultat chiffré » était
     rejeté ;
   - l'exception « outil proche » reste calculée sur toute la phrase.
5. Un désaccord entre le matcher et l'ATS est affiché (`warnings`,
   `senior.disagreements`), jamais résolu en silence.

**Mesures** (5 CV × 5 offres synthétiques, qwen3:4b-instruct local) :

| | v2 (2 déc.) | v3 | v3 + négation |
|---|---|---|---|
| Points de l'avis conservés | 90,7 % | 97,0 % | 97,2 % |
| Rejets `contradicts_facts` | 7 | 11 | 0 |
| Rejets `contradicts_eligibility` | — | 1 | 3 |
| Avis complets | 22/25 | 21/25 | 19/25 |
| Tokens d'entrée / de sortie (moyenne) | 668 / 639 | 778 / 625 | 803 / 613 |

- **Avis de repli.** 5 des 6 avis de repli de la dernière campagne n'ont produit aucun
  token : le modèle n'a pas répondu, comme lors de l'instabilité d'Ollama déjà connue en
  phase 3. Le sixième a produit 1 726 tokens, ce qui évoque une réponse refusée par la
  validation. Ce point reste à étudier.
- **Bonne offre classée première : 3 CV sur 5, contre 4 sur 5 le 2 décembre.** Le matcher
  n'a pas changé. L'écart vient de l'extraction d'offre du 3 décembre : « réseaux TCP/IP »
  est désormais fusionné en TCP/IP, et la couverture « réseaux » par le domaine (0,8)
  disparaît pour le CV cybersécurité (43 → 29). Ce choix est à trancher avec l'utilisateur.
- **Désaccords matcher / ATS observés.**
  - SQL : l'ATS littéral le voit dans « SQL Server », le matcher ne déduit pas SQL de
    SQL Server.
  - REST : écrit dans une phrase ; l'ATS le trouve en mot entier, le matcher l'ignore
    volontairement en texte libre.
  - Git, un cas. Les deux lectures se défendent.
- **Limite.** Le contrôle d'éligibilité est volontairement prudent : « partiellement
  éligible » et « s'assurer qu'il est éligible » sont rejetés.

## ADR-020 — ATS v2 : deux indicateurs, éligibilité sur critères durs, entités d'offre (3 décembre 2026)

**Contexte.** L'utilisateur a soumis une feuille de route pour un ATS solide. La V1
présentait quatre défauts :

- un mot-clé obligatoire absent rejetait le CV ;
- un score unique mêlait mot exact et variante ;
- l'offre produisait des « compétences » qui n'en étaient pas (mots génériques,
  contraintes, livrables) ;
- le correcteur de langue donnait 8 faux positifs sur 10 CV synthétiques.

**Décisions.**

1. **Entités d'offre classées par le code.** Compétence, qualification, contrainte,
   verbe de mission, livrable, mot générique, fragment. Chaque règle vient d'une erreur
   observée sur `offer-eval-v2`. Les contraintes forment une liste à part, jamais comparée
   aux compétences.
2. **Normalisation unique** dans la taxonomie (`normalize_skill`), partagée par l'offre,
   l'ATS et le matching. Les exigences sont dédoublonnées sur le nom normalisé, et les
   formulations de l'offre sont conservées en `aliases`.
3. **ATS : deux indicateurs indépendants.** Le lexical correspond à ce que voit un filtre
   littéral, le normalisé à ce que voit un lecteur attentif. Aucun coefficient arbitraire
   « variante = 0,5 ». Seuls des mots entiers comptent.
4. **Éligibilité.** Seuls le niveau d'études, l'expérience datée et le niveau de langue
   déclaré peuvent rendre un CV `non_eligible`, et seulement sur un écart écrit. Une
   absence d'information donne `a_verifier`. Les contraintes sont affichées sans changer le
   statut.
5. **Preuves.** Chaque résultat référence les éléments du résultat CV (`skills[3]`,
   `experience[0]`) et leurs lignes PDF.
6. **Validation outillée** (`scripts/evaluate_ats.py`, `datasets/ats-eval-v1`). Les
   annotations actuelles sont marquées `assistant-draft` : une relecture humaine est
   requise avant d'annoncer une validation.

**Rejeté.**

- Un score ATS unique « prédictif » : les algorithmes commerciaux ne sont pas publics.
- La proximité entre familles (TensorFlow ≈ PyTorch) dans l'ATS : elle relève du recruteur
  senior.

**Conséquence.** Le format de réponse de `/api/v1/ats` change (`ats-v2`) ; aucun client
n'en dépend encore. Le recruteur senior recevra `keywords`, `eligibility` et leurs preuves.

## ADR-019 — Offres en image : OCR Tesseract local, avant le même traitement (3 décembre 2026)

**Contexte.** LinkedIn affiche souvent les offres sous forme d'image. Aucun moteur d'OCR ni
modèle de vision n'était installé. AGENTS.md classait l'OCR hors périmètre et demandait le
choix du mode d'exécution avant d'installer un modèle statistique.

**Choix de l'utilisateur (3 décembre 2026).** OCR **Tesseract** local (5.3.0, licence
Apache 2.0, données `fra` et `eng`), installé dans l'image Docker du backend. Option
écartée : un modèle de vision Ollama (par exemple qwen2.5vl:3b). Il coûte environ 1 000 à
1 500 tokens d'image par capture, se dispute 6 Go de VRAM avec qwen3:4b (timeouts déjà
observés) et peut réécrire le texte au lieu de le recopier.

**Fonctionnement.**

- L'image est une donnée non fiable. Décodage, pré-traitement (gris, agrandissement x2 sous
  1600 px de large) et Tesseract tournent dans un processus enfant, avec un délai maximal
  (30 s par défaut), une limite mémoire de 1,5 Gio sous Linux et une limite de 40
  mégapixels. Rien n'est écrit sur disque. Le format est vérifié par les octets magiques
  (PNG, JPEG, WebP).
- Post-correction déterministe :
  - une puce mal lue (« + », « * », « e ») est normalisée ;
  - une confusion classique (l/I, 0/O, 1/l, rn/m, 5/S) n'est corrigée que si elle redonne
    une technologie du lexique ; les mots ordinaires ne sont jamais modifiés ;
  - chaque correction est tracée dans `details.ocr.corrections`.
- Le texte passe ensuite **exactement** dans le traitement des offres texte. L'OCR coûte
  0 token.
- Une confiance OCR moyenne inférieure à 75/100, ou des lignes peu lisibles, produisent un
  avertissement dans le résultat.

**Limites.** Une photo floue, inclinée ou à faible contraste est mal lue ; une capture
d'écran nette convient. Les accents peuvent tomber (« Maîtrise » lu « Maitrise »). La mise
en page à plusieurs colonnes n'est pas reconstruite.

## ADR-018 — ATS déterministe, orthographe par pyspellchecker (2 décembre 2026)

Contexte : l'étudiant découpe l'évaluation en trois volets (ATS, recruteur senior, coach IA)
et commence par l'ATS. Il demande aussi les fautes de langue et l'écriture correcte des
technologies.

Décision : l'ATS est entièrement déterministe (0 token). Il couvre la lisibilité, les
mots-clés littéraux (exact, variante, absent), les critères éliminatoires avec
`not_applicable`, les fautes de langue et l'écriture des technologies. L'orthographe repose sur
`pyspellchecker` 0.8.3 (MIT, dictionnaires français et anglais, aucun modèle).

Alternatives écartées :

- LanguageTool : grammaire en plus, mais un serveur Java supplémentaire ; option future ;
- vérification par LLM : coût en tokens, et des corrections inventées possibles ;
- Hunspell : installation native difficile sous Windows.

Conséquence : l'image backend doit être reconstruite une fois.

## ADR-017 — Matching déterministe, puis un seul appel « recruteur » vérifié (2 décembre 2026)

Contexte : la stratégie de l'étudiant est « domaines de l'offre → domaines du candidat → usage
des technologies dans les projets », avec un objectif de peu de tokens et d'une évaluation
solide.

Décision :

- couverture, domaines et score calculés par le code, avec une taxonomie versionnée
  (`skills-v2`) ;
- score = 80 % exigences + 20 % alignement des domaines ;
- un seul appel LLM sur une fiche de faits numérotés pour l'avis ;
- tout point de l'avis citant un fait inexistant, nommant un outil absent des faits ou
  contredisant les faits est rejeté ;
- repli déterministe si le modèle est indisponible.

Alternatives écartées :

- tout confier au LLM (coût, variance, hallucinations) ;
- embeddings comme base (similarité n'est pas maîtrise) ;
- ESCO (validation de phase distincte).

Conséquences mesurées (`experiments/match-eval-v1-4b.json`) :

- bonne offre classée première pour 4 CV sur 5 ;
- 90,7 % des points de l'avis conservés ;
- environ 1 300 tokens et 20 s par avis.

## ADR-016 — L'analyse d'offre avant les agents ; force décidée par le code (1er décembre 2026)

Contexte : l'étudiant pouvait commencer par l'analyse d'une offre, ou par des agents
LangGraph cherchant des offres LinkedIn via MCP.

Décision : commencer par l'analyse d'offre (`app/offers/`). Les deux parcours partagent
« analyser l'offre puis comparer au CV ». Les agents ne sont qu'une source d'offres et
utiliseront plus tard ces fonctions comme outils. Le scraping LinkedIn est exclu par AGENTS.md ;
la source marché viendra en phase 5, par une API autorisée.

Le modèle nomme les compétences. Le code décide si chacune est obligatoire, facultative ou
citée, d'après les mots de l'offre : indication attachée, segment, proposition, libellé, puis
rubrique. Cette décision est explicable (`reason`) et testable, et ne dépend pas de la variance
du modèle. Toute valeur absente du texte source est rejetée et tracée.

Alternatives écartées :

- tout demander au modèle (force non justifiable, variance observée sur le CV) ;
- règles seules (les noms de compétences en prose, comme « Deep Learning » ou
  « esprit d'équipe », échappent à un lexique).

Conséquence : 4 à 5 petits appels par offre, environ 1 700 tokens et 6,6 s avec le 4B local
(`experiments/offer-eval-v1-4b.json`).

## ADR-015 — Corpus d'évaluation généré depuis des spécifications (30 novembre 2026)
`datasets/cv-eval-v1/cvs.json` décrit 10 CV synthétiques ; `scripts/eval_corpus.py`
en tire **le PDF et la vérité terrain**, exacte par construction, sans annotation
manuelle. Les mises en page varient (polices, séparateurs, puces, dates alignées,
sous-sections, présentation en en-tête ou en section, rubrique inconnue, FR/EN).
`scripts/evaluate_extraction.py` mesure précision, rappel et F1 par fait atomique,
ainsi que le coût (appels, tokens, prefill, latence, cache). Les résultats ne sont
jamais écrasés. Limite assumée : ce corpus sert aussi au développement, ce n'est pas
un test indépendant. Un jeu tenu à l'écart sera nécessaire avant toute revendication
de précision.

## ADR-014 — Choix du modèle par filtres puis mesures, routage en cascade
Un modèle n'est jamais choisi sur sa réputation. Étape A, filtres éliminatoires :
exécution locale, raisonnement désactivable, sortie JSON contrainte, et modèle
contenu entièrement en VRAM (poids + 0,4 + 0,08 × milliards de paramètres, calibré
sur le 4B). Étape B : qualité et coût mesurés sur le corpus. En production,
`CascadeRouter` essaie le modèle le moins coûteux, puis n'escalade que si la
vérification déterministe refuse la réponse (sortie invalide, entrée vide, trop de
valeurs absentes de la source). Ce critère ne coûte aucun token. Le chargement à
froid d'un modèle est un coût unique et séparé : le banc d'essai préchauffe chaque
modèle, car un chargement 7B dépassait le délai de 60 s par appel. Voir
MODEL_SELECTION.md.

## ADR-013 — Prompt système statique partagé
Un seul prompt système (rôle de recruteur senior, hiérarchie section → sous-section →
élément, règles de chaque tâche) est commun à tous les appels ; seule une ligne
`TASK:` et les lignes de la section changent. Mesure Ollama : un préfixe identique
réduit le prefill de 468 ms à ~45 ms pour 825 tokens. Campagne 1 (10 CV) :
F1 0,960 contre 0,957 pour les prompts par tâche, latence p50 17,6 s contre 22,9 s.
En contrepartie, les **tokens de prompt comptés** passent de 1 903 à 5 967 par CV.
L'économie est du calcul (prefill), pas du volume facturé. Chez un fournisseur
cloud, le bénéfice dépend donc du prompt caching. Le style par tâche reste
sélectionnable (`LLM_PROMPT_STYLE`) pour l'A/B.

## ADR-012 — Extraction LLM par section avec vérification déterministe
Remplace, comme mode recommandé, l'appel unique `hybrid` v6, qui expirait après
174 s sur un CV d'une page. Le code segmente le CV en sections ; il y a un appel
court par section, avec une grammaire JSON bornée et un contexte fixe de 4096
(16384 imposait un rechargement de 31 s et 23 tok/s au lieu de 60). Le modèle
étiquette les lignes et propose des valeurs courtes. Le code vérifie chaque valeur
dans la source et calcule les rattachements, les dates, les descriptions, les
catégories de compétences et le CECRL. Les contacts restent extraits par règles. Le
gateway LLM (`app/llm/`) est générique : cache, budgets, réparation bornée,
comptabilité. Le mode `hybrid` est conservé pour comparaison, sans évolution.

## ADR-011 — Profil JSON typé et séparation entre preuves et interprétation
Demande de mieux structurer identité, contacts, introduction, année d'étude, formation, projets, expérience et associations. Ajout d'un contrat ResumeProfile, rubriques complémentaires et extraction locale explicite/heuristique avec sources textuelles ou annotations de liens. Valeurs inconnues null ; aucune maîtrise déduite. Schéma JSON exporté et sortie fichier uniquement sur demande. Le NLP/LLM est une évolution à comparer sur annotations indépendantes ; aucune dépendance lourde ni transmission externe ajoutée implicitement. Les heuristiques actuelles ne sont pas présentées comme une compréhension universelle.

## ADR-010 — Upload de test et parsing isolé
Demande explicite d'envoyer un PDF via FastAPI pour vérifier l'extraction. Réutilisation du pipeline existant, formulaire Swagger, limite du corps avant multipart, lecture du fichier bornée et fermeture de l'upload. Parsing dans un subprocess tué après timeout, deux requêtes maximum par serveur pour éviter des files illimitées. Pas de persistance durable, pas de logs du contenu, no-store sur la réponse. Le subprocess n'est pas une limite de mémoire native ni un sandbox complet ; usage local sans authentification. Python-multipart 0.0.34 ajouté et verrouillé.

## ADR-009 — Baseline structurée locale et mesures explicites
L'utilisateur autorise texte, qualité, extraction structurée, tests et mesures. Première implémentation déterministe : titres FR/EN, passages cités avec offsets, petit lexique de mentions, aucun niveau de maîtrise ni employeur/date déduit. Le texte original reste intact ; la normalisation ne sert qu'à reconnaître les titres. Les contrôles qualité sont des signaux observables, pas un score de confiance. Les cas inconnus restent visibles et la sortie exige une revue. Un corpus synthétique de développement mesure aussi les limites, avec échantillons temporels bruts ; pas d'affirmation de gain ni de généralisation. Voir DOCUMENT_PIPELINE.md.

## ADR-008 — Parsing local avant extraction sémantique
Accord utilisateur du 25 novembre 2026 limité au parsing PDF. Module réutilisable et CLI pour comprendre/tester l'extraction indépendamment de HTTP, stockage et LLM. PyMuPDF 1.26.7, contrats Pydantic, preuves par page/bloc, limites explicites ; pas de normalisation agressive. Aucune conclusion sur les compétences à partir du texte brut. Une exposition HTTP nécessitera isolation du parser et budgets d'exécution. Détails et sources : PDF_PARSING.md.

## Correctif Docker — 25 novembre 2026
La validation réelle a révélé deux problèmes : BusyBox renommé `probe` refuse de lancer ses applets ; il conserve désormais son nom `busybox`. Docker Engine 29.8 ne publiait pas le port backend avec le seul réseau interne (port effectif vide). Un réseau `access` est ajouté au backend uniquement, avec publication sur 127.0.0.1 ; les trois bases restent exclusivement sur `internal`. Le backend dispose ainsi aussi d'une sortie réseau, à encadrer lors des intégrations externes.

## Extraction hybride locale — 27 novembre 2026

L’utilisateur choisit Ollama, sans facturation à l’usage. Qwen3 4B quantifié est le
point de départ pour 16 Go de RAM et une RTX 4050 ; sa précision sur les CV n’est pas
présumée. spaCy français propose des entités ; le LLM propose les regroupements et
intentions. Les sorties sont extractives, typées et vérifiées contre les blocs PDF.
La baseline demeure dans `profile`, l’interprétation dans `hybrid`. Une citation
exacte ne valide pas une relation. Pas de fusion silencieuse, pas de correction
automatique par un second appel LLM. Modèles locaux autorisés explicitement,
destinations limitées au loopback et au service Compose, sans proxy ni redirection.
Limites d’entrée, sortie, faits et délai ; aucun téléchargement pendant l’upload.
Voir HYBRID_EXTRACTION.md pour les limites et la procédure de mesure.

## Validation et corrections d'extraction — 29 novembre 2026

La demande de validation autorise les mesures et corrections dans la phase
d'extraction, sans démarrer ESCO, retrieval ou scoring. Le corpus de treize sondes
synthétiques conserve ses annotations avant/après : aucun changement des attentes
pour masquer un échec. Les deux défauts restants restent visibles et font retourner
un code non nul au validateur. Les tests de non-régression ciblent les comportements
pris en charge ; ils ne constituent pas une validation générale du profil.

Le schéma profil passe à 1.1 pour imposer un contexte et un statut `mention_only`
sur les technologies d'entrées. Pas de classification universelle de négation par
regex, pas de fusion silencieuse des propositions du LLM dans la baseline.
L'ancien schéma est conservé ; les consommateurs doivent adopter la nouvelle version.

Ollama rejette réellement la grammaire générée par les répétitions imbriquées des
grandes bornes `maxLength`/`maxItems`. Le schéma de génération conserve types,
champs requis, enums et interdiction des champs supplémentaires, mais retire ces
deux bornes. Pydantic les impose toujours après génération ; limites de réponse,
tokens, délai et nombre total de faits sont conservées. Le prompt est versionné v2.
Le modèle existant `qwen3:4b-instruct` est ajouté aux choix explicites pour la
validation locale ; le modèle par défaut `qwen3:4b` n'est pas remplacé.

## Plan documentaire unique avant extraction — 29 novembre 2026

À la demande de l'utilisateur, remplacer le regroupement par changements de blocs
par une étape de planification géométrique et hiérarchique. PyMuPDF fournit les
lignes et la typographie sans dépendance ni OCR supplémentaires. La détection de
colonnes utilise séparation horizontale et recouvrement vertical ; les en-têtes
pleine largeur découpent des bandes de lecture. Il s'agit d'heuristiques explicites,
pas d'un score de confiance statistique ni d'une attention neuronale entraînée.

Une rubrique logique par catégorie ; retours à la ligne conservés comme preuves.
Les entrées reçoivent leurs identifiants avant extraction. Le profil réutilise ces
identifiants, sans seconde segmentation. La continuation entre pages n'est inférée
qu'en disposition simple et pour les rubriques d'entrées, avec avertissement.
Les titres de projets, libellés et détails guident les frontières ; la typographie
seule ne transforme pas une date, une entreprise étiquetée ou une technologie isolée
en nouvelle expérience. Une rubrique inconnue visuellement marquée est conservée
non classée, au lieu de polluer la rubrique précédente.

Le mode hybride reçoit le même plan. Les faits ayant une citation attribuable à
une entrée sont rattachés à cette entrée ; une citation couvrant plusieurs entrées
reste au niveau de la rubrique, sans attribution arbitraire. Les regroupements du
plan peuvent eux-mêmes être incorrects et restent à relire. Une seule catégorie
publique dans `hybrid.sections`, avec `entries` et un index `facts` de compatibilité.
Les libellés explicites nom/titre/organisation sont supprimés de la valeur proposée
par règle, avec `value_method`, tout en gardant la citation exacte.

L'en-tête ne suffit pas à prouver une identité : privilégier les libellés ; distinguer
présentation, titre et objectif. Les technologies souhaitées ne deviennent jamais
des compétences démontrées. Sources de liens rapprochées des rectangles de lignes
pour éviter de confondre candidat et référent dans un bloc commun.
Versions document 1.2, structure/profil/hybride 2.0 ; anciens schémas conservés.
La CLI `--analyze` et la route existante orchestrent toutes ces étapes en une commande.

## Hiérarchie révisable et profil consolidé — 30 novembre 2026

Demande utilisateur explicite : extraction sémantique et résolution des désaccords,
avec ordre des lignes par colonne. La géométrie reste déterministe ; le modèle reçoit
les lignes avec identifiants, positions dans les blocs et colonnes. Les catégories
de la baseline sont retirées du prompt après un essai montrant leur recopie. Un
exemple générique est ajouté au prompt v6 ; il ne contient aucune donnée d'un CV réel.

Les régions proposées peuvent réviser les classements faibles. Les preuves et
références sont des contraintes ; les régions concurrentes/contradictoires sont
conservées comme décisions non résolues. Pas de priorité aveugle du modèle sur les
titres explicites, pas de seconde requête de correction automatique. Les regroupements
acceptés restent des interprétations à revoir. Le profil principal est consolidé,
les champs baseline restent disponibles ; les valeurs contradictoires ne sont pas
écrasées. Contrats profil/hybride 3.0, anciens schémas conservés.

### Fine-tuning Hugging Face : option ultérieure

Ne pas entraîner pour contourner des défauts d'ordre de lecture ou de validation.
Comparer d'abord modèle existant, consignes et exemples, avec les mêmes annotations.
Un SFT avec [TRL](https://huggingface.co/docs/trl/sft_trainer) et des adaptateurs
[LoRA/PEFT](https://huggingface.co/docs/peft/main/conceptual_guides/lora) est une option
si des erreurs sémantiques récurrentes persistent. Ces outils réduisent l'effort
technique d'entraînement, pas le besoin d'annotations et d'évaluation.

Préparer un corpus synthétique ou autorisé avec ordre, rubriques, entrées, champs,
intentions et citations ; séparer entraînement/développement/test par CV, pas par
ligne. Utiliser les poids et le tokenizer compatibles Transformers pour entraîner,
pas directement le fichier GGUF d'inférence Ollama. Mesurer mémoire et durée avant
de choisir le contexte et la taille du modèle. Aucun entraînement, installation HF,
téléchargement de modèle supplémentaire ni envoi de CV n'est réalisé dans cette étape.

## ADR-001 — Monorepo modulaire
Accepté en phase 0. Un backend et un frontend ; frontières Python simples. Réduit le coût d'exploitation dans un projet de 30 jours tout en permettant une extraction ultérieure du service IA.

## ADR-002 — Dépendances minimales et verrouillées
FastAPI/Pydantic/settings/Uvicorn seulement en production backend. uv.lock et package-lock.json enregistrent les dépendances transitives ; CI installe sans résolution libre. Les outils IA/ORM arrivent avec leurs cas d'usage. Versions choisies explicitement, sans prétendre qu'elles sont les plus récentes. Les images utilisent des tags de version ; ces tags ne garantissent pas l'immuabilité d'un digest. Un verrouillage par digest restera à effectuer avant déploiement.

## ADR-003 — Readiness honnête
Le démarrage et l'arrêt pilotent un booléen de disponibilité ; les trois bases inutilisées ne conditionnent pas l'API. Liveness reste indépendant. Ajouter de vrais contrôles de dépendances dès que du métier les nécessite.

## ADR-004 — Infrastructure privée
Aucun port base publié ; backend lié au loopback hôte. Qdrant reçoit un binaire BusyBox musl pour vérifier `/readyz` sans supposer la présence de curl. Les sondes PostgreSQL et Redis utilisent leurs clients natifs. Vérification HTTP Qdrant : https://api.qdrant.tech/api-reference/service/readyz.

## ADR-005 — Frontend limité
React/TypeScript/Vite avec fetch natif, abort après 5 secondes et rafraîchissement 10 secondes. Pas de routeur, TanStack Query ou UI framework pour une page unique. Statut accessible avec `role=status`, erreurs explicites. URL API publique configurable au build.

## ADR-006 — Logs et confidentialité
Événements de cycle de vie en JSON, sans configuration, payload ou données utilisateur. Les commandes désactivent les access logs Uvicorn pour éviter les URLs sensibles futures. Les logs serveur Uvicorn restent au format natif ; centralisation et OpenTelemetry sont planifiés.

## ADR-007 — Construction backend
Image Python 3.12, uv versionné, synchronisation `--locked --no-dev`, exécution non-root. Contexte Docker racine filtré. Référence : https://docs.astral.sh/uv/guides/integration/docker/.

### Complément du 3 décembre 2026 — Dépendances en développement Docker

La tâche VS Code de démarrage utilise désormais `up --build` : le montage du code
et `--reload` ne synchronisent pas les dépendances de l'image. Sans reconstruction,
l'ajout ATS provoquait `ModuleNotFoundError: No module named 'spellchecker'` malgré
`pyspellchecker==0.8.3` déjà présent dans `pyproject.toml` et `uv.lock`.
Conserver l'installation verrouillée au build et le cache Docker ; aucune installation
ad hoc dans le conteneur ni modification des versions n'est nécessaire.

## 30 novembre 2026 — Regrouper Ollama dans Docker Compose CareerMatch

À la demande de l'utilisateur, Ollama rejoint le projet Compose `careermatch`.
Un conteneur dédié préserve son cycle de vie, ses dépendances et l'accès GPU ;
il partage le réseau `access` avec le backend. L'image déjà utilisée (0.32.15)
est fixée par digest au lieu d'introduire la version 0.13.0 précédemment prévue.
Un override explicite propre à cette machine monte les modèles existants en
lecture seule. Les autres services et les données existantes sont préservés.
Le regroupement ne modifie pas la qualité sémantique du modèle.
