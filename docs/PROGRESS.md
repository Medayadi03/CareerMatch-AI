# État réel — mise à jour du 10 décembre 2026

## Fiche du sujet classée, recherche par société gardée, logo — 18 décembre 2026 (non commité)

Voir ADR-059. Implémenté : `app/offers/sheet.py` (missions, technologies, profil, livrables,
conditions, vérifiés par règles) dans chaque verdict ; recherche par société tenue par
l'application et gardée avec le compte (`/api/v1/me/last-company`) ; logo de la société lu
une fois. 527 tests, porte d'évaluation inchangée. Non vérifié dans le navigateur.

## Lecture des vrais catalogues et alternatives « A ou B » — 18 décembre 2026 (non commité)

Voir ADR-058. Implémenté : lecteur de modèle de fiche répété (`app/subjects/template.py`),
sujet unique en rubriques numérotées, vocabulaire des fiches réelles, contacts jamais
exigés, groupes d'alternatives comptés une fois dans le matching, jonction des lignes plus
larges qu'une colonne. Mesuré : 4 vrais catalogues lus correctement en local (avant : 0/4),
porte d'évaluation inchangée, 525 tests. Non vérifié en direct : Docker Desktop était en
panne (erreur 500 du moteur) au moment des derniers changements.

## Porte d'évaluation en CI et agent d'évaluation qui apprend — 18 décembre 2026 (non commité)

Voir ADR-057. Implémenté : réponses du modèle enregistrées puis rejouées
(`app/llm/replay.py`), porte `scripts/eval_gate.py` (job CI `eval-gate`, 5 jeux, 32 cas),
agent d'apprentissage `scripts/eval_learn.py` (propositions, jamais appliquées seules),
règles apprises `app/offers/learned_terms.json` (vide), ajout de cas `scripts/eval_add_case.py`.
Rejeu sans modèle : mêmes chiffres qu'avec le modèle, 16 s. Une mauvaise règle injectée fait
échouer la porte. Non vérifié : exécution sur GitHub Actions (rien n'est poussé).

## Recherche par société — 18 décembre 2026 (non commité)

Voir ADR-056. Onglet « Par société » de « Trouver des offres », `POST /api/v1/search/company` :
offres pfebooks.com de la société, analyse des meilleures (catalogue réutilisé), sujets
pertinents et autres sujets avec domaines. 5 tests ; pas encore vérifié dans le navigateur
contre le vrai site.

## Agent vérificateur et discussion — 18 décembre 2026 (non commité)

Voir ADR-055. Implémenté : `app/offers/review.py`, dernière étape de toute extraction d'offre.
Mesure (version corrigée) : aucun jeu en baisse, missions 0,882 → 0,914 sur subject-eval-v1.

## Lecteur de document commun en 4 étapes — 18 décembre 2026 (non commité)

Voir ADR-054. Implémenté : `app/documents/reading.py` (page : en-têtes/pieds écartés ;
ligne : rôle ; lignes : phrases et puces coupées recollées ; pages : coupure de page
recollée), branché dans toute extraction d'offre et dans le lecteur de catalogues ; titre
d'un PDF repris de sa première ligne en grand si besoin. Tests : 8 (`test_document_reading.py`) ;
501 au total. Mesuré sur `offer-pdf-eval-v1` (4 PDF fictifs) : missions 0,73 → 1,0,
livrables 0,75 → 1,0 ; jeux texte inchangés. Non mesuré : vrais PDF, deux colonnes.

## spaCy dans l'extraction des offres, version d'extraction, PDF déjà lu — 18 décembre 2026 (non commité)

Voir ADR-053. Implémenté : `fr_core_news_sm` + EntityRuler SKILL pour les offres et les
fiches (tâches à l'infinitif, noms d'outils contre verbes et noms communs, titre pris pour
l'entreprise) ; extraction versionnée, une extraction périmée est refaite une fois ; même PDF
redéposé rendu sans relecture. Tests : 5 spaCy, 2 sujets ; 493 au total. Mesuré : aucune
régression, en-têtes améliorés. Non mesuré en direct : temps du redépôt (couvert par tests).

## Agent de rôles de sections et fiches de sujets — 18 décembre 2026 (non commité)

Voir ADR-052. Implémenté, pour toute extraction d'offre (CV × Offre texte/PDF/capture,
Trouver des offres, sujets d'un catalogue) : vocabulaire des fiches de sujets, type de
section « technologies du projet », libellés en ligne, verbes des missions écartés des
compétences, agent local de rôles pour les intitulés inconnus (réponse vérifiée, affichée).
Tests : 6 nouveaux (`tests/test_offer_roles.py`) ; 486 au total. Jeux synthétiques
`subject-eval-v1` et `subject-eval-v2` ; résultats dans `experiments/*-2026-12-18.json`.
Testé en direct sur la route CV × Offre (7,4 s). Non mesuré : vraies offres, captures.

## Lecture par pages, domaines et agent de structure — 17 décembre 2026 (non commité)

Voir ADR-051. Implémenté : en-têtes et pieds de page écartés ; découpage par pages (titre
sur une page, présentation sur la suivante), par rubriques répétées ou par taille ; domaines
du document ; structure affichée avec extraits recopiés ; présentation recopiée et pages de
chaque sujet ; agent local de structure en repli, réponse vérifiée ; un sujet montré une
seule fois (mentions du sommaire ou de l'accueil repliées, suites réunies, homonymes gardés
séparés, sommaire utilisé comme plan). Tests : 31 pour les sujets ; 480 au total. Mesuré sur
7 catalogues synthétiques (tous exacts après les corrections trouvées en mesurant) ; agent
0,6 à 1,1 s par appel. Non mesuré : vrais catalogues.

## OCR des catalogues scannés et 120 pages — 17 décembre 2026 (non commité)

Voir ADR-050. Implémenté : pages sans texte lues par Tesseract local (processus isolé,
4 pages en parallèle), réinjectées dans le plan et le découpage ; limite portée à 120 pages et
50 Mo pour cette entrée seulement ; note OCR dans l'interface (confiance, pages non lues,
corrections). Corrigé : un nombre n'est plus « corrigé » en nom d'outil (« 53 » → « S3 »),
aussi pour les captures d'offres. Tests : 4 de plus pour les sujets (lignes OCR, page scannée
découpée en sujets, niveaux de titres, limites par route) et 1 pour l'OCR. Mesuré en direct
sur des scans synthétiques : 3 pages en 4,2 s, 120 pages en 29,3 s, confiance 93 %,
121 pages refusées. Non mesuré : vrais scans (inclinaison, bruit, colonnes).

## Documents de sujets PDF — 17 décembre 2026

Voir ADR-049 et docs/SUBJECT_DOCUMENTS.md. Implémenté : onglet « Catalogue / sujets (PDF) »
dans « CV × Offre », plan du document, découpage en sujets, domaines, tri rapide, pourcentage
calculé une fois par sujet puis gardé, « Analyse complète » sans nouvelle extraction, bons
sujets dans « Trouver des offres », « J'ai postulé » sur un sujet. Tests : 10 (lecture,
découpage par libellés, par taille, sujet unique, document sans sujet, analyse gardée,
suppression, isolation entre comptes, candidature, « tableau de bord »). Vérifié en direct
(catalogue synthétique de 4 sujets) : lecture 2-3 s, pourcentage 3-15 s la première fois puis
moins de 0,1 s. Non vérifié dans le navigateur : la section de la page de recherche (pour ne
pas lancer de recherche sur le GPU partagé). Limites : règles de mise en page, un seul
catalogue de test (OCR ajouté ensuite : section ci-dessus).

## Collecte complète, catalogue et ingestion — 12 décembre 2026

Voir ADR-048 : 200 offres par mot-clé, mots-clés de secours, score immédiat des offres du
catalogue (sans LLM), analyse continue jusqu'à 30, catalogue PostgreSQL des offres publiques
et fil d'ingestion en arrière-plan qui cède la place au candidat. L'estimation de couverture
à partir du texte a été mesurée sans gain et n'est pas livrée. Tests : catalogue (texte,
version, priorité, échecs), score sans LLM, file des offres restantes, mots-clés de secours,
worker (pause, échec du modèle).

## Cache 24 h et derniers résultats au rechargement — 12 décembre 2026

Voir ADR-047 : extraction des offres en cache 24 h (sans donnée du CV, jamais sur disque) ;
derniers résultats gardés avec le compte, affichés au rechargement, puis fusionnés avec une
recherche en arrière-plan (badge « Nouveau », tri par pourcentage). Tests : durée Redis
24 h / 1 h, derniers résultats par compte, réduits à l'utile, effacés avec le CV.

## Mots-clés de recherche modifiables — 12 décembre 2026

Voir ADR-046 : puces « × », ajout d'une technologie, mots retirés rétablissables, choix
enregistré par compte et appliqué par le serveur ; relance de la recherche, scores déjà
calculés repris du cache ; anneau « % correspondance CV ». Tests backend (unitaires, API,
isolation entre comptes) ; vérifications complètes vertes (438 tests).

## Mots-clés de recherche enrichis — 12 décembre 2026

Voir ADR-045 : résumé des projets et expériences (termes répétés), intentions de la
présentation, 6 mots-clés. Mesuré sur un CV synthétique : 141 → 172 offres trouvées,
93 → 124 pertinentes au tri rapide.

## Nouvelle version du CV — 12 décembre 2026

Voir ADR-044. Candidatures conservées et dernier CV rouvert (vérifiés par un test), comparaison
déterministe ancien/nouveau CV (`/api/v1/me/cv-change`), nouvelle recherche si le changement
est important, sinon mêmes offres avec scores recalculés ; bandeau « Nouvelle version de votre
CV » sur la page de recherche.

## Recherche toujours active, offres masquées, vitesse — 11 décembre 2026

Voir ADR-043 et docs/INTERNSHIP_SEARCH.md. Implémenté : réserve de 3 offres analysées
d'avance et remplacement immédiat, « Ne plus afficher » lié au compte et exclu par le serveur,
préchauffage des sources, 2 offres analysées à la fois, correction des sections denses
(budget par élément, découpage, nouvelle tentative). Mesures : 330 s à froid avant (avec des
sections perdues), 402 s après avec une extraction complète, 294 s (premier résultat à 63 s) avec le délai LLM
porté à 120 s ; remplacement visible en 200 ms ;
6 offres en 61-69 s au lieu de 87 s avec 2 emplacements. Le cold start reste au-delà de
3 minutes pour 10 offres longues.

## Rapport technique — 11 décembre 2026

Documentation seulement, aucun code modifié : [RAPPORT_TECHNIQUE.md](RAPPORT_TECHNIQUE.md) décrit les technologies (versions figées), le socle LLM, chaque pipeline (CV, offre, matching, ATS, sémantique), les agents et leur raisonnement (règles et prompts), la sécurité, les mesures (corpus synthétiques uniquement) et les limites.

## Agent CV LaTeX et crédit de l'outil proche — 10 décembre 2026

- **Implémenté** (ADR-042, docs/CV_LATEX.md) :
  - `app/cvtex/` (lecture LaTeX, garde, agent), `POST /api/v1/cvtex/proposals` et `/apply` ;
  - carte « Améliorer mon CV LaTeX pour cette offre » dans « CV × Offre » : propositions
    avant/après, accepter/refuser chacune, téléchargement du `.tex` ;
  - score : outil proche pratiqué 0,5 → 0,7, seulement déclaré 0,3 → 0,4 (jamais écrit dans
    le CV) ; taxonomie skills-v6 (noms en deux mots) ; ATS : variante d'écriture conservée.
- **Mesuré en direct** (Docker, modèle local, données synthétiques) : 4 propositions en 4,2 s ;
  défauts trouvés et corrigés : traduction en anglais, changement de virgule seulement,
  phrases renvoyées inchangées, FastAPI ajouté deux fois, explication du modèle inexacte.
  Navigateur : seule la ligne acceptée change dans le fichier téléchargé.
- **Vérifié** : `scripts/check.ps1` vert ; pytest 423 réussis, 2 ignorés (20 tests de l'agent).
- **Limites** : fichier principal UTF-8 seulement, pas de puces sur plusieurs lignes, pas de
  réordonnancement, pas de compilation PDF intégrée, mesuré sur un seul CV synthétique.

## Comptes, connexion obligatoire et sécurité — 10 décembre 2026

- **Implémenté** (ADR-041, docs/AUTH.md) :
  - inscription, connexion, déconnexion, « Se souvenir de moi » (30 jours), page « Mon
    compte » (jeton MCP, suppression du compte avec mot de passe) ;
  - site public : fenêtre de connexion ouverte d'elle-même, toute fonction exige un
    compte (401 sur toutes les routes métier) ;
  - CV, candidatures et imports conservés par compte dans PostgreSQL ; isolation (404
    pour un autre compte) ; un CV par compte ; offres postulées exclues de la recherche
    par le serveur ;
  - Argon2id, sessions opaques hachées, verrouillage (5 échecs / 15 min), limites par IP,
    contrôle d'origine (CSRF), CSP et en-têtes de sécurité ;
  - garde anti-injection de prompt déterministe dans la passerelle LLM et en sortie MCP ;
  - serveur MCP : jeton personnel `CAREERMATCH_TOKEN`, CV du compte par défaut ;
  - libellé « Lisibilité ATS » renommé « Lisibilité » (page Mon CV).
- **Mesuré en direct** (Docker, PostgreSQL réel, Chrome headless, comptes et CV
  synthétiques) : fenêtre ouverte seule sur « Inscription » ; mot de passe court refusé ;
  inscription, dépôt du CV (39,3 s à froid, 10,1 s ensuite), déconnexion, rechargement
  (visiteur, fenêtre sur « Connexion »), reconnexion et CV restauré ; candidature retrouvée
  après reconnexion ; requête d'une autre origine refusée (403) ; mot de passe stocké
  `$argon2id$v=19$m=65536,t=3,p=4`. Comptes de test supprimés ensuite.
- **Corrigé pendant la vérification** : menu du compte déformé par les règles de la barre
  de navigation.
- **Vérifié** : `scripts/check.ps1` vert ; pytest 403 réussis, 2 ignorés (32 nouveaux
  tests d'authentification et de sécurité, 2 MCP, 1 persistance).
- **Limites** : pas de vérification d'e-mail ni de réinitialisation du mot de passe (pas de
  serveur d'envoi) ; limiteur en mémoire (une instance) ; garde à base de règles, taux de
  détection non mesuré ; CV enregistrés avant les comptes non rattachés (à redéposer).

## Serveur MCP — 10 décembre 2026

- **Implémenté** (ADR-040, docs/MCP.md) :
  - `app/mcp_server.py` : 3 outils, 1 ressource, 1 prompt, progression ;
  - `GET /api/v1/search/interests/{id}` ;
  - identifiant du CV affiché sur « Mon CV » ;
  - dépendance `mcp==2.3.0`.
- **Mesuré** :
  - client stdio réel vers le conteneur : connexion en 2,3 s (protocole 2026-07-28) ;
  - `chercher_stages` (3 offres) en 28,5 s, 153 offres, 4 notifications de progression ;
  - échange JSON-RPC brut en version 2025-06-18 accepté.
- **Corrigé** : `docker compose exec` échoue avec l'environnement minimal du SDK ;
  remplacé par `docker exec -i`.
- **Non fait** : aucun host IA branché (choix cloud/local laissé au candidat) ; transport
  HTTP ; outils d'écriture.

## Candidatures et seconde source keejob.com — 10 décembre 2026

- **Implémenté** (ADR-039) :
  - `app/search/keejob.py`, lu en parallèle de pfebooks.com ;
  - offres postulées exclues des recherches (`exclude`) ;
  - `POST /api/v1/search/offer` ;
  - bouton « J'ai postulé », onglet « Mes candidatures », remplacement automatique.
- **Sites examinés** : keejob.com retenu ; tanitjobs.com, optioncarriere.tn, farojob.net
  et emploitunisie.com écartés (robots.txt, flux trop limité ou accès refusé).
- **Mesuré** (Docker, CV synthétique, sites réels, Chrome headless) :
  - keejob.com : 9 offres de stage lues en 30,5 s, en parallèle de pfebooks.com ; 4 logos ;
  - recherche d'après le CV : 165 offres (148 avant), 10 analysées, 290 s à froid, 25 s
    avec le cache ;
  - « J'ai postulé » : l'offre passe dans « Mes candidatures », sa remplaçante est
    analysée en 9 s et la liste revient à 10 ; l'onglet garde la candidature après
    rechargement ; la recherche suivante l'écarte (« 1 déjà postulées écartées ») ;
  - aucune erreur JS.
- **Corrigé pendant la vérification** : le classement final effaçait le logo venu de la
  page de recherche (test ajouté).
- **Limites** : peu de stages sur keejob.com ; statut « postulé » déclaratif, gardé dans le
  navigateur.

## CV conservé, recherche v2, import LinkedIn, nouvelle présentation — 9 décembre 2026

- **Implémenté** :
  - CV conservé dans PostgreSQL jusqu'à remplacement ou suppression (ADR-036) :
    `app/persistence/`, `PersistentStore`, `GET`/`DELETE /api/v1/cv/{id}`, bouton
    « Supprimer mon CV », réouverture automatique au chargement ;
  - lecture du CV pour la recherche (`app/search/profile.py`), mots-clés multiples, bonus de
    domaine, nombre d'offres analysées au choix 5 à 30 (ADR-037) ;
  - import LinkedIn en un clic (favori) et `POST /api/v1/search/imported` ;
  - présentation claire et éditoriale (ADR-038) ;
  - `scripts/check.ps1` : mêmes vérifications que la CI.
- **Mesuré** (Docker, CV synthétique, pfebooks.com réel, Chrome headless) :
  - CV : `kept=true`, rouvert après redémarrage du backend (200) et après rechargement de
    la page ; suppression 204 puis 404, ligne retirée de la table ;
  - recherche d'après le CV, 5 offres : 148 offres trouvées (5 flux), 113 s, scores 48 à 68 ;
  - même recherche dans la page, 10 offres : 104 s (5 analyses déjà en cache), meilleur
    score 72, 10 scores ≥ 45, 138 autres offres repliées ;
  - import LinkedIn simulé (offre synthétique via `#importer=`) : reçu, analysé, score 73 ;
  - mobile 390 px sans débordement ; aucune erreur JS.
- **Corrigé pendant la vérification** : le mot de passe de `.env` contenait un caractère
  réservé des URL ; il passe maintenant par `PGPASSWORD`.
- **Vérifié** : `scripts/check.ps1` vert (Ruff, format, mypy, pytest 353 réussis /
  2 ignorés, ESLint, build, compose config).
- **Limites** : domaine « Mobile » absent de la taxonomie ; sélecteurs LinkedIn
  susceptibles de changer ; pas d'authentification (usage local) ; le test de la base
  réelle (`CAREERMATCH_TEST_DATABASE_URL`) est ignoré sans base, vérifié ici par l'API.

## Recherche de stage (agent LangGraph) — 9 décembre 2026

- **Implémenté** (ADR-035, docs/INTERNSHIP_SEARCH.md) :
  - `app/search/` (modèles, source PFE Books RSS, lien LinkedIn, préfiltre, graphe) ;
  - `POST /api/v1/search/internships` ;
  - page « Trouver des offres » : barre de recherche, suggestions du CV, résultats notés,
    bouton « Analyser en détail » vers CV × Offre, carte LinkedIn, étapes et limites ;
  - dépendances `langgraph==1.3.0` et `redis==8.2.0` (verrouillées) ;
  - traçage LangSmith désactivé.
- **Mesuré** (recherche réelle « Python », Tunisie, CV synthétique, navigateur headless) :
  - 30 offres lues en 2,6 s (1 requête), 10 analysées ;
  - durée totale 162 s, analyse 7 à 29 s par offre ;
  - scores de 10 à 46 ;
  - « Analyser en détail » ouvre la page CV × Offre en 20 s ; même score (46) ;
  - aucune erreur console.
- **Résultats conservés** (`useInternshipSearch`, état tenu par `App`, mémoire seulement) :
  les offres restent après « Analyser en détail » et le retour à la page. Elles sont
  remplacées par une nouvelle recherche et masquées si un autre CV est analysé. Vérifié dans
  le navigateur : 30 offres et la requête toujours affichées au retour. Seconde recherche
  identique en 26 s au lieu de 162 s (flux et analyses d'offres en cache).
- **Logos, recherche spontanée, affichage progressif, nouvelle présentation** :
  - **implémenté** : endpoint `/internships/stream` (NDJSON), `parse_logo` (JSON-LD),
    mode profil ; page avec anneaux de score, barres de couverture, indicateurs, filtres,
    file d'analyse en direct ;
  - **correction** : classes `.hit` renommées en `.job`. Elles entraient en conflit avec
    les cartes sémantiques de la page Offre ;
  - **mesuré** (recherche spontanée réelle, CV synthétique, navigateur headless) :
    - lancée seule à l'ouverture de la page ;
    - 50 offres, premier score à environ 30 s, 10 analysées en 174 s ;
    - 10 logos d'entreprise sur 10 analysées, 40 monogrammes ;
    - 15 s en relançant avec le cache ;
    - aucune erreur console ;
  - **vérifié** : Ruff, mypy, pytest (344 réussis, 1 ignoré), TypeScript, ESLint ;
  - **scraping LinkedIn** : refusé (ADR-035).
- **Limites observées** : les variantes de la requête viennent des alias ESCO et sont
  parfois bruitées (« Python3000 », « Pyston »). Elles ne servent qu'au tri rapide. La durée
  dépend du LLM local.
- **Vérifié** : Ruff, mypy (89 fichiers), pytest (339 réussis, 1 ignoré), TypeScript, ESLint.
- **Planifié / optionnel** : autres sources autorisées, analyse parallèle, historique (hors
  périmètre).

## Missions de l'offre retirées du score — 9 décembre 2026

- **Implémenté** (ADR-034) :
  - carte « Objectifs » supprimée ;
  - score = 72 % technologies + 28 % domaines (65/25 rapportés à 100) ;
  - missions affichées sans note dans « Ce que demande l'offre ».
- **Vérifié** : Ruff, mypy, pytest (331 réussis, 1 ignoré), TypeScript et ESLint.

## Évaluation des compétences, cache multi-niveaux et retrieval — 8 décembre 2026

- **Benchmark d'abord** : `scripts/benchmark_quality.py` (suites `terms`, `retrieval`,
  `latency`), jeu `datasets/skill-eval-v1` (207 termes annotés, synthétiques), référence
  `experiments/quality-baseline-2026-12-08.json`.
- **Juge de compétences** (ADR-031, docs/SKILL_JUDGE.md) :
  - entraîné localement, branché sur le CV et sur l'offre (texte, PDF, image) ;
  - F1 de 0,899 (règles) à 0,965 ;
  - offer-eval-v1 et v2 inchangés avec le juge ;
  - domaine « Qualité & tests » ajouté à la taxonomie après une erreur vue en évaluation
    (« unit tests »).
- **Cache multi-niveaux** (ADR-032, docs/CACHE.md) : mémoire, Redis (1 h) et disque
  (taxonomie seulement). Extraction d'offre : 9,0 s → 0,017 s après redémarrage. Embeddings
  d'un CV : 0,49 s → 0,006 s.
- **Retrieval** (ADR-033) : score sans plafond et outils du domaine. R@1 de 0,537 à 0,917,
  MRR de 0,749 à 0,955.
- **Vérifié** :
  - Ruff, mypy strict, pytest (328 réussis, 1 ignoré) ;
  - image reconstruite (dépendance redis, volume `cache_data`) ;
  - `/api/v1/health/cache` montre les trois niveaux actifs.
- **Affichage du juge (complément)** :
  - carte « Termes évalués par le juge de compétences » sur le CV et sur l'offre ;
  - règle des contraintes avant le classifieur : F1 0,975 ;
  - vérifié dans Chrome headless avec un CV et une offre synthétiques, sans erreur console ;
  - pytest : 331 réussis, 1 ignoré ; TypeScript et ESLint passent.
- **Correction trouvée pendant la vérification** : `index.html` était servi sans
  `Cache-Control`, si bien que le navigateur gardait l'ancien site après une mise à jour.
  Désormais : `no-cache` pour les pages, `immutable` pour `/assets` (`app/web.py`).
- **Faux « Tableau » corrigé** :
  - cause : le filet du lexique cherchait les noms sans tenir compte de la casse, et
    trouvait « tableau » dans « tableau de bord » ;
  - correction : sept outils qui sont aussi des mots courants (Tableau, Spark, Rust, Helm,
    Flask, Snowflake, Prometheus) doivent être écrits avec leur majuscule, et
    « tableau(x) de bord » n'est jamais l'outil ; la règle s'applique aussi aux noms
    renvoyés par le LLM (rejet `not_a_skill`) ;
  - mesures : offer-eval-v1 et v2 inchangés ; pytest 333 réussis ;
  - vérifié dans le navigateur : « Tableau » n'apparaît plus, la note technologies passe de
    79 à 82.
- **Même règle côté CV et ATS** :
  - règle déplacée dans `app/extraction/grounding.py` ;
  - appliquée aux technologies des entrées, au filet du lexique, aux compétences (rejet
    `common_word`) et à la recherche ATS ;
  - cv-eval-v1 (5 CV concernés), règle désactivée puis activée : F1 0,983 dans les deux cas,
    ni régression ni gain mesurable ;
  - pytest : 336 réussis, 1 ignoré.
- **Optionnel / planifié** : termes réels annotés pour une v2 du juge ; préfixe par
  utilisateur pour le cache avant tout usage multi-utilisateur.

## Fiches projet et ATS au même périmètre que le matching — 7 décembre 2026

- **Implémenté** (ADR-030) : titres « Description / Technologies / Stack… », pied de fiche en
  conditions, rejet des noms de description, lecture directe des listes de stack, forme
  « outil » plus stricte, ATS compté sur les termes notés, tableau « Citées dans le projet »
  et marque « non compté » dans la page Offre.
- **Mesuré** : offer-eval-v1 et v2 inchangés ; fiche synthétique 5/5 technologies
  obligatoires, 0 parasite ; matching 35 / ATS 20 % (CV NLP), 28 / 20 % (CV logiciel).
- **Vérifié** : Ruff, mypy strict (126 fichiers), pytest 305 réussis et 1 ignoré ; TypeScript
  et ESLint.
- **Complément (8 décembre 2026)** : la description d'une fiche n'est plus comptée comme
  objectif ; une ligne coupée par la capture est recollée ; « Formation » ne garde que le
  segment du diplôme (« Profils 2 stagiaires BAC+5 ») ; délai navigateur 420 s pour une
  offre image (180 s avant, dépassé). offer-eval-v1 et v2 relancés : inchangés.
- **Vérifié dans le navigateur** (image reconstruite, Chrome headless piloté par CDP, CV et
  capture synthétiques) : 5 technologies obligatoires, formule 65/25/10, carte Objectifs à
  3 missions, ATS cohérent (FastAPI trouvé ; LangGraph, Qdrant, React non trouvés).
- **Limite constatée** : RAM hôte 15,7 Go dont ~2 Go libres, VM Docker 8 Go ; le chargement
  d'un modèle prend ~100 s. Une offre image prend 3 à 6 minutes, le VLM dépasse ses 120 s
  et l'image est lue par Tesseract seul ; bge-m3 indisponible pendant ces échanges.
- **Après libération de mémoire par l'utilisateur** (VM Docker : 6,7 Go disponibles sur 8) :
  offre image en 63 à 90 s (VLM 23 à 80 s), extraction « completed » ; parcours navigateur
  complet en 74 s, sans avertissement ; VLM utilisé et confirmé par Tesseract, n8n lu et
  noté (absent du CV), bge-m3 disponible.


## Score 65/25/10, objectifs et bonus — 7 décembre 2026

- **Implémenté** (ADR-029) :
  - score = 65 % exigences + 25 % domaines + 10 % objectifs (65/25 renormalisés sans objectifs) ;
  - objectifs par mots-clés dans un même projet/expérience, avec preuve (`objectives.py`) ;
  - rubriques « Objectifs / Objectives / Goals » lues comme missions ;
  - bonus ≤ 5 points pour les termes non notés présents dans le CV (jamais pour l'OCR « à confirmer ») ;
  - page Offre : formule détaillée, bonus, carte « Objectifs de l'offre ».
- **Vérifié** : Ruff, mypy strict (126 fichiers), pytest 302 réussis et 1 ignoré, dont 5
  nouveaux ; TypeScript et ESLint.
- **Effet observé** : test de référence 76 → 74, verdict « fort » → « bon ».
- **Non fait** : recalibration des seuils ; test live dans le navigateur.


## Offres en image : VLM local + validation croisée Tesseract — 7 décembre 2026

- **Implémenté** (ADR-028) :
  - `qwen2.5vl:3b` installé dans le volume Ollama partagé (modèles existants inchangés) ;
  - lecture VLM de toute image d'offre (`app/documents/vision.py`), Tesseract en témoin ;
  - technologies lues par le VLM seul : « à confirmer », non notées, avertissement ;
  - technologies lues par Tesseract seul : signalées ;
  - repli sur Tesseract seul si le VLM est indisponible ; `VISION_MODEL` / `VISION_TIMEOUT_SECONDS`.
- **Mesuré** (benchmark synthétique, 40 images) : technologies retrouvées 82 % → 88 %, 0 nom
  inventé (le VLM seul : 98 %, mais 2 noms inventés) ; sur flou ×3 : 30 % → 45 %.
- **Vérifié** :
  - Ruff, mypy strict (124 fichiers), pytest 297 réussis et 1 ignoré, dont 7 nouveaux ;
  - en live : capture floue, Python et Celery (inventés) non notés ; capture nette, les
    5 technologies confirmées, n8n compris.
- **Limites** : rechargement des modèles à chaque offre image (6 Go de VRAM) : 167 s mesurés
  pour une offre ; sur flou fort, de vrais noms restent « à confirmer ».
- **Non fait** : aperçu modifiable du texte lu ; seconde lecture VLM (piste mesurée).


## Vérification des technologies lues sur une capture — 6 décembre 2026

- **Implémenté** (ADR-027) :
  - lexique local de 182 noms ;
  - 20 confusions OCR et distance d'édition, sans modifier les mots du dictionnaire ;
  - deuxième vérification des exigences extraites : renommage avec la forme lue en alias,
    fusion des doublons ;
  - les noms en forme d'outil inconnus sont marqués « non reconnus », signalés par un
    avertissement et sortis du score.
- **Vérifié** :
  - Ruff, mypy strict (120 fichiers), pytest 290 réussis et 1 ignoré, dont 5 nouveaux ;
  - en live, sur des captures synthétiques à 80 et 64 dpi : « FastAPl » → FastAPI et
    « Kubemetes » → Kubernetes ;
  - 0 fausse correction sur 3 offres texte.
- **Non fait** : vérification en ligne (Wikidata), non choisie.

## Capacité d'adaptation et plan d'action — 6 décembre 2026

- **Implémenté** (ADR-026) :
  - statut « adaptable » (0,35 même domaine, 0,2 domaine proche) ;
  - score d'adaptation ;
  - plan par technologie : mini-projet, révision, phrase d'entretien ;
  - carte « Capacité d'adaptation et plan d'action » dans la page Offre.
- **Vérifié** :
  - Ruff, mypy strict, pytest 285 réussis et 1 ignoré ;
  - TypeScript et ESLint ;
  - en live sur une offre synthétique demandant YOLO, Qdrant et Kafka : YOLO est adaptable via
    le projet Deep Learning, Qdrant via le projet RAG et LangGraph, Kafka reste à apprendre ;
    score d'adaptation 44.
- **Non vérifié** : évaluation Ollama du matching.

## Score « domaine d'abord » et termes non techniques — 6 décembre 2026

- **Implémenté** (ADR-025) :
  - classification technologie, domaine, générique ou inconnu ;
  - « Natural language » = NLP, « Security » = Cybersécurité, « Privacy » = Protection des
    données ;
  - termes génériques et inconnus hors du score ;
  - offre sans technologie ni domaine : « non évaluable » ;
  - score = 40 % domaines + 60 % exigences, ×1,5 dans le domaine du projet (titre et parents) ;
  - site : domaine principal, termes ignorés, pastille « non évalué ».
- **Vérifié** :
  - Ruff, mypy strict (118 fichiers), pytest 282 réussis et 1 ignoré ;
  - TypeScript et ESLint ;
  - en live sur une offre synthétique « AI Engineer » : « Engineering » est ignoré, le domaine
    principal est Intelligence artificielle, le score passe d'environ 42 à 50.
- **Non vérifié** : évaluation Ollama du matching, recalibrage des seuils de verdict.

## Sections composées, orthographe FR/EN, domaine IA, certifications — 6 décembre 2026

- **Implémenté** (ADR-024) :
  - titres composés (« Certifications and Languages », « Leadership and Activities ») ;
  - rôles sur une ligne séparés ;
  - NLP déterministe FR/EN pour l'orthographe ;
  - AI / IA / Artificial Intelligence et AI frameworks dans la taxonomie skills-v3 ;
  - rubriques de compétences lues par l'ATS ;
  - certifications comptées 0,4 dans le matching.
- **Vérifié** :
  - Ruff, mypy strict (118 fichiers), pytest 277 réussis et 1 ignoré, dont 8 nouveaux tests ;
  - TypeScript et ESLint ;
  - en live sur un CV synthétique reprenant la mise en page signalée : les 5 sections sont
    lues, les 2 rôles de trésorier sont séparés, 0 faute signalée (contre 4 faux positifs),
    7 mots-clés obligatoires sur 7, « AI frameworks » est pratiqué via LangGraph.
- **Non vérifié** :
  - le vrai CV de l'utilisateur, à redéposer dans le site ;
  - l'évaluation du matching avec Ollama après skills-v3.

## Matching sémantique 3.2 — 6 décembre 2026 (non commité, branche `feat/semantic-matching`)

- **Implémenté**, dans le backend et dans le site :
  - ESCO (relation équivalent ou plus large, homonymes exclus) ;
  - embeddings bge-m3 locaux ;
  - BM25 + dense avec fusion RRF ;
  - reranking expliqué ;
  - pertinence absolue (mots, ou sens sur une phrase, cos ≥ 0,50) ;
  - transférables issus de la taxonomie ;
  - preuves avec lignes sources.
  Voir [SEMANTIC_MATCHING.md](SEMANTIC_MATCHING.md) et ADR-023.
- **Vérifié** :
  - Ruff, mypy strict (117 fichiers), pytest 269 réussis et 1 ignoré ;
  - TypeScript et ESLint ;
  - test live sur le port 8000 avec le CV et l'offre synthétiques : 7 confirmées, 0 preuve
    possible, 8 sans preuve, environ 1,7 s ;
  - les recherches hors sujet renvoient « aucun passage pertinent ».
- **Mesuré** (`scripts/calibrate_semantic.py`) : au seuil de 0,50, 5 phrases liées sur 7 et
  0 non liée sur 5 sont retenues. Le jeu est petit.
- **Limites** : couverture ESCO de 31 sur 136 ; seuil à recalibrer ; environ 60 s au premier
  chargement de bge-m3.
- **Planifié** : corpus de calibration plus large. **Optionnel** : reranker neuronal (non retenu
  à ce stade).

## Site étudiant (frontend) — 4 décembre 2026

Demandé par l'utilisateur. Voir ADR-022.

Implémenté dans `frontend/src` :

- **Accueil** : dépôt du CV (PDF, 10 Mo).
- **Mon CV** : tableau de bord avec l'identité, les contacts, la lisibilité ATS, les
  sections attendues, chaque section du CV, les corrections et les conseils.
- **CV × Offre** :
  - offre en texte, PDF ou capture ;
  - score de correspondance, éligibilité, critères, état de chaque exigence, mots-clés
    ATS ;
  - avis du recruteur senior, recommandations reliées aux faits, corrections.
- **Trouver des offres** : liens de recherche préremplis vers LinkedIn et PFE Books, sans
  collecte automatique.
- **Coach IA** : marqué « planifié ».
- Barre de navigation commune.

Vérifié :

- ESLint, TypeScript et le build passent ;
- parcours réel contre le serveur Docker : CV synthétique, puis offre, ATS et match,
  avec l'en-tête CORS de `127.0.0.1:5173` accepté.

Le site est intégré à l'image Docker du backend et servi sur http://127.0.0.1:8000.
Vérifié après reconstruction :

- le site, `/api/v1/health/ready` et `/docs` répondent ;
- le site compilé appelle l'API sur sa propre origine ;
- `tests/test_web.py` (2 tests) passe.

Non fait :

- aucun test automatisé de l'interface (pas d'outil de test frontend installé) ;
- pas de connexion ;
- le rendu visuel n'a pas été vérifié par capture d'écran.

## Étape 10 : recruteur senior connecté à l'ATS v2 — 4 décembre 2026

Validé par l'utilisateur. Voir ADR-021 et MATCHING.md.

- Implémenté :
  - `app/matching/senior.py` (signaux : pertinence, contribution, profondeur, résultats
    chiffrés, cohérence, liens, écriture, désaccords) ;
  - `recruiter-v3` (faits ATS, contrôle `contradicts_eligibility`, contrôle de
    contradiction limité à la partie niée) ;
  - `/match` renvoie `ats` et `senior` ; les détails contiennent le rapport ATS complet.
- Tests : 7 nouveaux dans `tests/test_senior.py`, assertions ajoutées au test d'API. Au
  total, 257 tests passent ; Ruff et mypy ne signalent rien.
- Mesures :
  - `experiments/match-eval-v1-4b-recruiter-v3.json` ;
  - `experiments/match-eval-v1-4b-recruiter-v3-negation.json` : 97,2 % des points
    conservés, 0 rejet `contradicts_facts`, 19 avis complets sur 25.
- Ouvert :
  - instabilité d'Ollama (5 avis sans réponse) ;
  - bonne offre classée première pour 3 CV sur 5 (cause : fusion « réseaux TCP/IP » de
    l'extraction d'offre) ;
  - désaccords SQL / SQL Server et REST.


## ATS v2 selon la feuille de route — 3 décembre 2026

Feuille de route proposée par l'utilisateur (10 étapes), analysée puis réalisée jusqu'à
l'étape 9. L'étape 10 (recruteur senior) attend le feu vert de l'utilisateur.

| Étape | État avant | Fait |
|---|---|---|
| 1. Extraction des exigences | partielle (rejets `not_in_source`, `is_heading`, chiffres) | mots génériques, fragments, verbes, livrables, contraintes rejetés ; budget de sortie corrigé ; corpus pièges `offer-eval-v2` |
| 2. Classification des entités | partielle (catégories du modèle) | compétence / qualification / contrainte / mission décidées par le code ; `constraints` dans le résultat |
| 3. Normalisation | partielle (alias utilisés par le matching seulement) | `normalize_skill` : versions, acronymes, traductions FR↔EN, langues ; dédoublonnage + `aliases` |
| 4. Lexical / normalisé | non (un score mêlé) | deux indicateurs indépendants, mots entiers seulement |
| 5. Éligibilité | non (mot-clé absent = échec) | critères durs seulement ; absence = `a_verifier` |
| 6. Correcteur de langue | faux positifs (8 sur 10 CV) | 0 faux positif sur le corpus, 16/16 fautes de contrôle, 44 fois plus rapide |
| 7. ATSReport V2 | non | schémas Pydantic, statuts, `EvidenceRef`, scores séparés |
| 8. Tests unitaires | partiels | 40 tests d'entités et de normalisation, 14 tests ATS (cas limites, équivalences, contradictions) |
| 9. Validation | absente | `scripts/evaluate_ats.py` + 8 cas annotés ; 2 défauts trouvés et corrigés ; annotations **non relues par un humain** |
| 10. Recruteur senior | — | fait le 4 décembre 2026 (voir plus haut et ADR-021) |

Mesures : voir `docs/ATS.md` et `docs/OFFER_EXTRACTION.md` ; fichiers dans `experiments/`
(`offer-eval-v2-4b.json`, `offer-eval-v1-4b-entities.json`,
`offer-eval-v1-4b-baseline-2026-12-03.json`, `ats-eval-v1-assistant-draft.json`).

Vérifié : 250 tests passent, Ruff et mypy ne signalent rien. Parcours testé sur le serveur
Docker avec une offre piège et un CV synthétique (sortie `ats-v2`).

## Offres en image (captures LinkedIn) par OCR local — 3 décembre 2026

Validé par l'utilisateur : moteur OCR Tesseract (voir ADR-019).

Implémenté :

- `source_type=image` sur `/offers/extract` (PNG, JPEG ou WebP, 10 Mio maximum).
- OCR dans un processus isolé (`app/documents/ocr.py`), puis le même traitement que le texte.
- Post-correction tracée, avertissement si la confiance est faible.
- Tesseract 5.3.0 (`fra` et `eng`) ajouté au Dockerfile ; l'image a été reconstruite.

Mesuré sur une capture synthétique imitant LinkedIn (747 × 587 px) :

- 18 lignes lues, confiance moyenne 91,8/100, OCR en 1,8 à 2,2 s, 0 token.
- Puis 3 appels LLM : 1 356 tokens d'entrée et 266 de sortie, environ 18 s au total.
- Résultat identique à l'offre texte : Python et NLP obligatoires, Docker souhaité,
  FastAPI, React et PostgreSQL, « Étudiant en informatique », trois livrables.
- Avant la post-correction, l'OCR donnait « FastAPl » et « + Étudiant… » ; les deux sont
  corrigés et tracés.

Vérifié : 204 tests passent ; le test Tesseract réel est sauté sous Windows, car Tesseract
n'y est pas installé. Ce test a été exécuté directement dans le conteneur. Ruff et mypy ne
signalent rien.

Non mesuré : une vraie capture LinkedIn (aucune utilisée, conformément aux règles sur les
données), les photos d'écran prises au téléphone.

## Format de l'offre en six listes ; l'ATS lit le résultat du CV — 3 décembre 2026

Implémenté :

- **Format du résultat de l'offre.** `/offers/extract` renvoie toujours six listes :
  `mandatory_skills`, `preferred_skills`, `project_technologies` (technologies citées dans les
  missions), `education_requirements`, `responsibilities` et `deliverables`. Une liste vaut
  `[]` quand l'offre ne dit rien. Le titre, l'entreprise, le lieu et la durée passent dans
  `position` ; les langues, les savoir-être et les domaines restent en option.
- **Livrables.** Ils sont copiés par le code depuis une section « Livrables » ou une ligne
  « Livrables : a, b et c » (0 token). Une phrase n'est pas découpée en fragments. Si
  l'offre ne cite aucun livrable, la liste reste vide : rien n'est inventé.
- **Formation.** Le repli déterministe reconnaît aussi « Étudiant en … ». Dans l'ATS, une
  formation demandée sans niveau précis vaut `not_applicable` pour le filtre de niveau.
- **ATS sans ré-extraction.** Les mots-clés sont cherchés dans le résultat déjà vérifié de
  `/cv/extract` (compétences, technologies, intitulés, descriptions, langues), et non plus
  dans le texte brut. Un terme absent du résultat compte comme absent. Seuls la lisibilité et
  l'orthographe lisent le texte du document, ce qui n'est pas une extraction de compétences.
  L'ATS ne fait aucun appel LLM.
- **Orthographe.** « amelioration » (mot anglais valide) est signalé dans un CV en français
  comme « amélioration » sans accent. La forme écrite dans le CV (« Fast API ») est donnée
  pour une variante d'écriture.

Vérifié : 197 tests passent, Ruff et mypy ne signalent rien. Parcours testé sur le serveur
Docker (rechargement automatique) avec une offre et un CV synthétiques : l'offre donne
Python et NLP en obligatoire, Docker en souhaité, FastAPI, React et PostgreSQL en
technologies du projet, et trois livrables. L'ATS conclut `a_risque` (NLP absent du CV).

## Correction du démarrage backend — 3 décembre 2026

Erreur reproduite dans Docker : `ModuleNotFoundError: No module named 'spellchecker'`.
Le code ATS monté en développement était plus récent que les dépendances de l'image.
`pyspellchecker==0.8.3` était déjà déclaré et verrouillé ; aucune modification Python
ni changement de dépendances nécessaire. Les anciens journaux montrent aussi une erreur
I/O du montage `/app/app`, dont la cause n'est pas établie.

Correction : reconstruction et recréation du seul backend avec les overrides existants,
`up --build -d --no-deps --wait --wait-timeout 90 backend`. La tâche VS Code et le guide
de développement incluent désormais `--build` pour synchroniser l'image au démarrage.
Les autres services et les modifications utilisateur existantes sont conservés.

Validation observée : conteneur `Healthy`, readiness `ready`, Swagger HTTP 200,
route `/api/v1/ats` présente dans OpenAPI. Ruff et mypy strict (95 fichiers) passent.
Pytest : 194 tests réussis, un avertissement de dépréciation Starlette/AnyIO.
Le premier essai en sandbox avait 187 succès et 7 erreurs de permissions temporaires ;
la relance hors sandbox avec `-p no:cacheprovider` a réussi.
Aucune nouvelle fonctionnalité ni phase ajoutée. Dépôt déjà modifié avec fichiers non suivis ;
aucun commit, push ou déploiement distant effectué.

## Ollama regroupé dans CareerMatch — 30 novembre 2026

Service `careermatch-ollama-1` créé dans le projet Compose existant, état `healthy`.
Ancien conteneur de validation arrêté et conservé. Les quatre autres services
restent démarrés. Image Ollama 0.32.15 fixée par digest ; override local explicite
pour réutiliser `deploy_ollama_storage` en lecture seule et override GPU conservé.
Aucun modèle téléchargé, aucun poids déplacé. Configuration Compose validée ;
accès `/api/tags` depuis le backend confirmé avec les quatre modèles existants.
GPU RTX 4050 visible dans le conteneur ; premier chargement/préchauffage lent.
Les deux sondes de génération synthétiques depuis le backend ont dépassé leurs
délais (180 s puis 60 s avec contexte 2048). Le regroupement et la connectivité
sont validés ; la génération dans ce nouveau conteneur n'est pas validée.
Commandes de lancement documentées dans `docs/HYBRID_EXTRACTION.md`.
Modifications limitées à Compose et à la documentation ; pas de commit/push.

## Évaluation ATS (1/3) — 2 décembre 2026

L'étudiant découpe l'évaluation en ATS, recruteur senior et coach IA, et commence par l'ATS.

Livré : module `app/ats/` (moteur, orthographe, contrats), route `POST /api/v1/ats`
(`cv_id`, `offer_id` facultatif), tests `tests/test_ats.py` et documentation ATS.md. Le module
couvre :

- la lisibilité du CV ;
- les mots-clés de l'offre (exact, variante, absent, avec les sections) ;
- les critères éliminatoires, dont `not_applicable` quand l'offre n'exige rien ;
- les fautes de langue (accent, orthographe) ;
- l'écriture des technologies (casse, forme, faute de frappe).

Il ne fait aucun appel LLM. Nouvelle dépendance : `pyspellchecker==0.8.3` (ADR-018).

Vérifié sur une réplique synthétique avec des fautes volontaires. Erreurs détectées :
« Fast API », « Langchain », « Kubernets », « Pytorch », « Javascript », « developpement » et
« performences ». Aucun faux positif sur Datalab, Sfax, chatbot, RAG ou K8s. K8s est signalé
comme variante de Kubernetes au niveau des mots-clés.

Validation : 194 tests réussis, Ruff et mypy strict sur 95 fichiers. Aucun commit ni push.

## Spécification du moteur Matching & Evaluation v2 — 2 décembre 2026

Document de référence `docs/MATCHING_SPEC.md`, rédigé à la demande de l'étudiant (14 sections).
Il couvre :

- l'analyse critique du résultat v1, avec la cause de chaque défaut dans le code ;
- les critères ATS et recruteur ;
- la relation entre exigence et compétence, indépendante du niveau de preuve ;
- des sous-scores indépendants avec applicabilité (`not_applicable`, `unknown`) ;
- une readiness à règles et un indice plafonné ;
- la validation sémantique de l'avis LLM ;
- l'exemple « Generative AI Engineer Intern » calculé ;
- les tests, les métriques et un plan P0 à P3.

Les pondérations sont des hypothèses à calibrer. Rien n'est implémenté ; le moteur v1 reste
celui décrit dans MATCHING.md. Aucun commit ni push.

## Type de l'offre : texte ou PDF — 2 décembre 2026

`POST /api/v1/offers/extract` reçoit maintenant `source_type` (liste déroulante dans Swagger) :

- `texte` lit le champ `text` ;
- `pdf` lit le champ `file` (même parsing isolé que le CV).

Le traitement est ensuite identique, et `source_type` est renvoyé dans le résultat et dans les
détails.

Bug corrigé au passage : Swagger envoie une chaîne vide pour un fichier non choisi, ce qui
faisait échouer la saisie en texte (422 « Expected UploadFile »). Le formulaire est désormais lu
directement et ce champ vide est ignoré. Les erreurs de saisie ont des codes clairs :
`missing_file`, `missing_text`, `type_mismatch` et `unknown_source_type`.

Vérifié sur le serveur en cours d'exécution (rechargement automatique) : la même offre en
texte et en PDF donne les mêmes exigences. 188 tests réussis, Ruff et mypy sur 89 fichiers.
Aucun commit ni push.

## Rechargement automatique du backend — 2 décembre 2026

Demande : qu'une modification soit enregistrée automatiquement et déjà exécutée.

Ajouts :

- `compose.dev.yaml` : code monté en lecture seule, uvicorn `--reload` (StatReload) ;
- `.vscode/tasks.json` : démarrage du backend et d'Ollama à l'ouverture du dossier, plus des
  tâches pour les journaux et les tests ;
- section « Rechargement automatique » dans DEVELOPMENT.md.

Vérifié :

- le backend a été recréé avec l'override et répond « ready » ;
- les routes `/cv`, `/offers` et `/match` sont servies. Avant, l'image contenait un code plus
  ancien ;
- la modification de `app/api/health.py` a déclenché « StatReload detected changes…
  Reloading », et le serveur est revenu prêt ;
- Ollama tourne avec les quatre modèles.

`files.autoSave: afterDelay` est actif dans le dossier de travail, mais la version commitée de
`.vscode/settings.json` contient encore `off`. Aucun commit ni push.

## Comparaison CV ↔ offre et avis « recruteur senior » — 2 décembre 2026

L'étudiant a validé la phase 3 avec sa stratégie : domaines de l'offre, puis domaines du
candidat, puis usage des technologies. Voir MATCHING.md et ADR-017.

Livré :

- module `app/matching/` : taxonomie `skills-v2`, matcher déterministe, avis recruteur
  vérifié ;
- routes `POST /api/v1/match` et `GET /api/v1/match/{id}/details` ;
- tests `tests/test_matching.py` ;
- script `scripts/evaluate_matching.py`.

Mesuré (`experiments/match-eval-v1-4b.json`, 5 CV × 5 offres synthétiques, 4B local) :

- bonne offre en tête pour 4 CV sur 5. Le cas manqué est expliqué : le CV ne contient pas
  Python et comporte un stage d'analyste ;
- score moyen 54,4 sur le couple attendu contre 23,2 sur les autres ;
- avis : 90,7 % des points conservés après vérification ;
- coût d'un avis : 668 + 639 tokens, 20 s ;
- 3 avis de repli sur 25 : le conteneur Ollama s'est arrêté (sortie 255) en fin de campagne.

Incidents : le conteneur `careermatch-ollama-1` a été trouvé arrêté deux fois. Il a été
relancé avec `docker start` ; la cause (mémoire du conteneur) reste à investiguer. La
comparaison signale désormais par `warnings` une extraction incomplète, au lieu d'un score
trompeur.

Validation : 186 tests réussis, Ruff et mypy strict sur 89 fichiers. Aucun commit ni push.

## Analyse d'offre : exigences obligatoires et facultatives — 1er décembre 2026

L'étudiant a demandé le bon point de départ, puis de le réaliser. Le choix retenu est l'analyse
d'offre avant les agents LinkedIn/MCP (ADR-016 ; détails dans OFFER_EXTRACTION.md).

Livré :

- module `app/offers/` (contrats, sections et règles de force, prompts, extracteur, vues) ;
- routes `POST /api/v1/offers/extract` (texte collé ou PDF) et
  `GET /api/v1/offers/{id}/details?ref=` ;
- magasin mémoire rendu générique (CV et offres) ;
- lexique de technologies étendu, utilisé par les offres seulement ;
- corpus `datasets/offer-eval-v1` (8 offres synthétiques) et script
  `scripts/evaluate_offers.py`.

Correctif de sécurité au passage : `/api/v1/cv/extract` (ajouté plus tôt) n'était pas couvert
par le limiteur de taille, de durée et de concurrence des envois. Il l'est désormais, comme
`/offers/extract`.

Mesuré avec le 4B local (`experiments/offer-eval-v1-4b.json`) :

- exigences obligatoires : F1 0,974 ;
- exigences facultatives : F1 1,0 ;
- exigence trouvée, quelle que soit la force : F1 0,977 ;
- titre, entreprise, lieu, contrat : 0,969 ;
- années minimales : 8 justes sur 8 ;
- en moyenne 6,6 s par offre.

Les règles ont été ajustées sur ce corpus : un jeu de test séparé reste à créer.

Validation : 179 tests réussis, Ruff et mypy strict sur 81 fichiers. Aucun commit ni push.

Prochaine étape proposée, à valider : matching CV ↔ offre avec couverture expliquée, score
déterministe, puis évaluation « recruteur » par le LLM, fondée uniquement sur ces preuves.

## Corrections : dates à droite, établissement, libellés de compétences — 1er décembre 2026

Trois bugs signalés sur un vrai CV. Ils ont été reproduits sur une réplique synthétique et
corrigés de façon générale ; le test de non-régression est `tests/test_education_layout.py`.

1. **Dates d'éducation perdues.** Les dates et les villes étaient écrites comme des blocs
   séparés, alignés sur la marge droite. `detect_gutter` les prenait pour une seconde colonne,
   lue après toute la page, si bien que les dates finissaient dans la section Compétences.
   - Correction : une bande à droite dont au moins 80 % des lignes sont courtes et posées sur
     la rangée d'une ligne de gauche n'est pas une colonne.
   - L'ordre de lecture suit désormais les rangées visuelles (`reading_order`), donc chaque
     date vient juste après son titre.
   - `aujourd’hui` avec une apostrophe typographique est reconnu.
2. **Établissement mis en description.** Les lignes d'en-tête (courtes, sans puce ni phrase,
   entre le titre et le premier détail) servent maintenant aux champs organisation, lieu et
   dates. Cela vaut pour la valeur du modèle comme pour une règle de repli : en éducation, la
   ligne sous le diplôme est l'établissement. Ailleurs, la règle exige un mot d'institution ou
   la forme « Organisation | Ville ». Elle ne s'applique jamais aux projets. Une ligne
   entièrement utilisée comme champ sort de la description.
3. **Libellé de groupe pris pour une compétence.** Dans « Agents et IA générative : LLM, RAG »,
   une compétence doit se trouver dans la partie liste, pas dans le libellé. Une ligne qui en
   prolonge une autre (ligne précédente terminée par une virgule, ou début en minuscule) hérite
   de sa catégorie.

Benchmark de non-régression (`experiments/extraction-eval-v1-4b-layout-fix.json`) : F1 0,989
(P 0,992, R 0,987) contre 0,990 avant, avec une technologie de moins. L'écart vient d'oublis du
modèle sur cv03 et cv08 (Helm, Prometheus et C absents de sa sortie), vérifiés par
observation des appels ; ce n'est pas une régression du code.

Validation : 164 tests réussis, Ruff et mypy strict sur 72 fichiers. Aucun commit ni push.

## Résultat clair et détails de vérification — 1er décembre 2026

Il y a maintenant deux sorties pour une même analyse (voir TEST_PDF_API.md) :

- `POST /api/v1/cv/extract` renvoie le résultat clair, une entrée par objet, sans
  identifiants de lignes ;
- `GET /api/v1/cv/{id}/details?ref=…` renvoie les preuves, l'origine de chaque champ, les
  rejets et la trace du modèle.

Le magasin des analyses est en mémoire seulement : 16 analyses et 30 min par défaut, avec un
identifiant aléatoire.

Nouveaux fichiers : `app/extraction/view.py`, `app/extraction/store.py`, `app/api/cv.py` et
`tests/test_cv_api.py`. L'envoi et le parsing du PDF ont été extraits dans
`documents.parse_upload`, une fonction partagée, sans changement de comportement de
`/documents/analyze`.

Vérifié :

- avec le vrai 4B sur le CV synthétique cv02 : sous-sections de projets, compétences par
  catégorie, langues avec CECRL ;
- 160 tests réussis, Ruff et mypy strict sur 71 fichiers.

Aucun commit ni push.

## Choix du modèle mesuré et entrées regroupées — 1er décembre 2026

Ce qui est livré :

- Entrées regroupées en une seule unité : titre, organisation, lieu et dates, puis description
  (puces recollées) et technologies (y compris la ligne « Technologies : »).
- Vérifications déterministes contre la variance du modèle (voir MODEL_SELECTION.md §6).
- Test sur une réplique synthétique dans `tests/test_entry_details.py`.

Mesures sur `datasets/cv-eval-v1`, 10 CV synthétiques :

- Comparaison des modèles (`experiments/extraction-eval-v1-models.json`) :
  - qwen3:4b-instruct : F1 0,977, 17,9 s par CV ;
  - qwen2.5-coder:7b : F1 0,967, 45,3 s ;
  - qwen3:8b : F1 0,957, 80,9 s ;
  - cascade 4b → 8b : F1 0,877. Les deux modèles ne tiennent pas ensemble dans 6 Go de VRAM,
    ce qui provoque rechargements et dépassements de délai. Ce n'est pas un échec de qualité.
- Avec les nouvelles vérifications (`experiments/extraction-eval-v1-4b-entries-fix2.json`) :
  F1 0,990 (P 0,992, R 0,989). Il reste 5 faux positifs et 7 technologies oubliées.

Décision : qwen3:4b-instruct par défaut, `LLM_FALLBACK_MODEL` vide sur 6 Go.

Limite : ces règles ont été mises au point sur ce corpus de développement. Un corpus de test
séparé est nécessaire avant d'annoncer une précision généralisable.

Validation : 157 tests réussis, Ruff et mypy strict sur 67 fichiers. Aucun commit ni push.

## Extraction sémantique révisable — 30 novembre 2026

Demande exécutée : lecture ligne par ligne, première colonne puis seconde dans
chaque bande de page, proposition de regroupements par LLM, résolution explicite
des désaccords et profil consolidé. Les lignes possèdent des identifiants stables
dans le résultat, et `ordered_text` expose leur ordre. Le LLM reçoit ces lignes et
la géométrie, sans les catégories de la baseline depuis le prompt v5 ; le prompt
v6 ajoute un exemple générique de séparation de rubriques.

Nouveaux modules : `reconciliation.py` et `semantic_profile.py`. Les régions faibles
peuvent être révisées ; références inexistantes, lignes concurrentes, ordre inversé,
mélange de colonnes et fusion d'entrées explicitement distinctes sont rejetés ou
signalés non résolus. Le profil principal est extrait de la hiérarchie retenue et
peut recevoir des champs et technologies cités par le LLM. Les valeurs existantes
contradictoires restent conservées avec décision explicite. Une citation couvrant
plusieurs entrées n'est pas attribuée arbitrairement. Les intentions contradictoires
sont conservées pour revue, pas masquées par la déduplication.

Contrats profil/hybride 3.0, schémas antérieurs conservés. `profile`/`structure`
constituent le résultat ; `baseline_profile`/`baseline_structure` conservent l'état
initial ; `hybrid.proposed_regions`/`decisions` donnent la trace. `accepted` signifie
contrôles structurels réussis, sans garantie de justesse sémantique. Usage/tokens et
durées Ollama disponibles conservés. CLI `--model` ajouté pour un modèle local
explicite en une commande `--hybrid`, sans téléchargement automatique.

Validation du code : **125 tests réussis en 10,17 s**, Ruff/format et mypy strict
sur 45 fichiers. Premier passage : 115 tests réussis et quatre erreurs de permissions
temporaires Windows ; réexécution complète autorisée ensuite. Un avertissement
Starlette/AnyIO demeure. Aucun paquet ou modèle nouveau installé.

Essais réels 4B : 0/2 sondes avec v4, 1/2 avec v5 après correction d'un préfixe de
titre réintroduit lors de la reconstruction, et 1/2 avec v6. Les versions intermédiaires
restent dans `experiments/semantic-revision-validation.json`,
`semantic-revision-validation-final.json` et `semantic-revision-fewshot-validation.json`.
Le CV à deux colonnes passe, technologies correctement rattachées ; le modèle classe
encore `Engineering portfolio` dans les compétences. La révision de ce cas fonctionne
avec une proposition correcte dans les tests simulés, mais n'est pas démontrée avec
ce modèle sur cette entrée. La phase n'est donc pas déclarée entièrement validée.

Fine-tuning HF seulement étudié/documenté : corpus annoté et comparaison des modèles
avant entraînement éventuel. Aucun entraînement ni transfert de CV. Aucun commit,
push, déploiement ou démarrage de phase ESCO/retrieval/scoring.

## Disposition → hiérarchie → extraction — 29 novembre 2026

Demande utilisateur : étudier le CV avant d'extraire, regrouper les rubriques malgré
les retours à la ligne, préserver projet → technologies et distinguer l'en-tête.
Implémenté sans nouvelle dépendance : géométrie et typographie par ligne via
PyMuPDF, `layout.py`, ordre de lecture une/deux colonnes avec bandes pleine largeur,
plan unique dans `structure.sections` (rubrique → entrées → preuves). Le profil
consomme les identifiants du plan ; il ne reclassifie plus chaque bloc en entrée.
Les lignes restent des preuves, pas des rubriques indépendantes. Titres repliés,
titres répétés et continuation monopage/multipage ciblée sont couverts.

L'en-tête distingue nom, titre, contacts/liens, présentation et objectifs.
`identity.target_technologies` reste séparé des compétences et des technologies
de projets ; objectifs repliés conservés avec plusieurs preuves. Association des
liens PDF par ligne pour distinguer candidat et référent dans un même bloc.

Versions nouvelles : document 1.2, structure/profil/hybride 2.0, prompt hybride v3.
Schémas antérieurs conservés ; nouvelles sorties `resume-profile-v2.schema.json`
et `hybrid-report-v2.schema.json`. Les propositions LLM utilisent le plan, sont
regroupées une fois par catégorie et disposent d'entrées sourcées. Les libellés
explicites sont retirés des valeurs titre/nom/organisation sans changer les citations.
`hybrid.sections[].facts` est un index plat de compatibilité, les relations se lisent
dans `entries`. Les regroupements restent des heuristiques à relire.

Validation réelle : **108 tests réussis en 11,12 s**, Ruff/format et mypy strict
sur 41 fichiers réussis. Un avertissement Starlette/AnyIO demeure. Tests complets
hors sandbox après refus des temporaires Windows au test ciblé initial.
Corpus précédent inchangé : **12/13 cas**, contre 11/13. Reste la rubrique inconnue
sans indice typographique (`Engineering portfolio`). Une rubrique inconnue en gras
est isolée comme non classée ; elle n'est pas arbitrairement déclarée projet.
Résultat : `experiments/extraction-hierarchy-validation.json`.

Ollama réel, même modèle disponible `qwen3:4b-instruct` : essai intermédiaire 1/3
(labels de titres et catégorie identité incorrects), puis **3/3 sondes conformes**
après rattachement au plan et suppression des libellés explicites. Résultats conservés
dans `hybrid-hierarchy-validation.json` et `hybrid-hierarchy-validation-final.json`.
Ce jeu est connu du développement : aucun taux de précision générale revendiqué.
Le modèle/tag Compose par défaut reste non validé ; aucun téléchargement nouveau.

Commande CLI complète exécutée sur un nouveau PDF synthétique à deux colonnes :
`.runtime/cv-hierarchie-synthetique.pdf --analyze --output .runtime/analyse-hierarchique.json`
(chemins adaptés depuis backend). JSON créé, durée unique 34,454 ms hors démarrage
Python ; pas un benchmark. Frontend inchangé ; pas de commit, push ou déploiement.
La phase demeure partiellement validée, notamment pour les mises en page complexes.

Upload de ce PDF à deux colonnes via TestClient et worker réel : HTTP 200,
`no-store`, profil 2.0, une rubrique projets, deux entrées (Python/FastAPI et React),
rapport `experiments/hierarchy-api-validation.json`. Le conteneur Ollama temporaire
est arrêté après validation ; les modèles existants restent inchangés en lecture seule.

## Validation demandée — 29 novembre 2026

**Verdict : validation partielle de l'extraction ; phase non déclarée terminée.**
Treize PDF synthétiques avec attentes explicites exécutés avant/après corrections :
8/13 puis 11/13 cas conformes. Artefacts `experiments/extraction-validation-{before,after}.json`.
Corrections : `Selected work`, séparation d'emplois compacts `rôle - entreprise`
dans un bloc, numéro groupé isolé sous Contact. Restent en échec la continuation
sur une autre page sans rubrique répétée et une rubrique inconnue. Aucun test
indépendant représentatif et aucune précision globale annoncée.

Profil version 1.1 : contexte et `mention_only` sur les technologies d'entrées,
schéma 1.0 préservé et exporteur de schéma ajouté. Les négations et souhaits ne
deviennent pas des preuves d'usage. Corrections testées : **96 tests réussis en
9,37 s**, Ruff/format et mypy strict sur 39 fichiers réussis. Quatre erreurs de
permissions temporaires Windows au premier passage, résolues par réexécution
autorisée hors sandbox. Avertissement Starlette/AnyIO toujours présent.

Validation Ollama réelle sur trois sondes synthétiques : premier essai 0/3,
grammaire refusée à cause des bornes imbriquées du schéma. Correction du schéma
de génération seulement (les bornes Pydantic restent obligatoires), prompt v2.
Second essai : **2/3 cas conformes**, négation/souhait et candidat/référent corrects,
mais deux projets fusionnés par le modèle et titres contenant leur libellé.
Artefacts `experiments/hybrid-validation.json` et `hybrid-validation-after.json`.

Environnement observé : services Compose arrêtés ; image Ollama existante
0.32.15, modèle `qwen3:4b-instruct` Q4_K_M disponible, digest enregistré dans les
résultats. Un conteneur temporaire loopback avec GPU réutilise les poids existants
en lecture seule. Ce n'est pas une validation du couple Compose Ollama 0.13.0 /
`qwen3:4b`, absent localement. Aucun téléchargement ni changement du modèle par
défaut. Pas de benchmark tokens/coût/mémoire ni gain de latence revendiqué.

Route d'upload également exercée par FastAPI TestClient, sans serveur TCP, avec
le vrai subprocess et Ollama : HTTP 200, `Cache-Control: no-store`, profil 1.1,
`hybrid.status=review_required`, contrôles négation/souhait réussis en 12,834 s.
Résultat dans `experiments/hybrid-api-validation.json`. Aucun mock du modèle ou
du worker sur ce contrôle ; aucune validation visuelle de Swagger. Le conteneur
Ollama de validation est arrêté après les essais ; les services Compose existants
n'ont pas été redémarrés.

Le dépôt possédait déjà de nombreux fichiers modifiés/non suivis ; ils ont été
préservés. Aucun commit, push, déploiement, ESCO, retrieval ou scoring.
Voir EVALUATION.md, RESUME_PROFILE.md et DECISIONS.md pour le protocole et les décisions.

## Extraction hybride locale — 27 novembre 2026

Choix utilisateur explicite : Ollama local. Ajout du mode API `mode=hybrid` et CLI
`--hybrid`, NER spaCy 3.8.11 avec modèle français 3.8.0 verrouillé, Qwen3 4B via
Ollama, contrat Pydantic strict, vérification des citations/valeurs/blocs et maintien
de la baseline. Les relations et intentions restent des propositions à relire.
Guide : HYBRID_EXTRACTION.md. Aucun OpenAI, ESCO, scoring, commit ou push ajouté.

Validation du code : **77 tests réussis en 11,92 s**, dont le vrai NER local ; Ruff
et mypy strict réussis sur 35 fichiers. Configuration Compose GPU et différences
Git vérifiées. Les tests LLM utilisent un fournisseur simulé : ils ne mesurent pas
la précision de Qwen. Image backend finale reconstruite et healthy.

Upload HTTP réel du CV synthétique : NER = 31 entités, baseline conservée,
`hybrid.status=unavailable`, durée 16,938 s. Ce test valide le comportement de
repli, pas la compréhension sémantique. Le téléchargement de l’image Ollama a été
lancé mais n’est pas terminé (progression figée autour de 937 Mo au dernier
contrôle). Les poids Qwen ne sont pas encore téléchargés ; aucun résultat réel
du LLM n’a été validé. Reprise : commandes Docker et test
`python -m scripts.check_hybrid_api` dans HYBRID_EXTRACTION.md. Aucun gain de
précision ou de latence n’est annoncé.

## Enregistrement automatique VS Code — 27 novembre 2026
À la demande explicite de l'utilisateur, `.vscode/settings.json` configure `files.autoSave: afterDelay` et un délai de 1 000 ms pour ce workspace. Fichier JSON vérifié ; activation visuelle de l'éditeur non pilotée. Il s'agit d'enregistrer les fichiers modifiés, pas d'une sauvegarde historique ni d'un commit/push automatique.

## Profil CV enrichi et export JSON
Nouvelle demande : identifier et structurer identité, contacts, présentation, année scolaire, parcours académique, projets, expériences, compétences et vie associative. Ajout de `profile_models.py` et `profile.py`, schéma versionné `docs/schemas/resume-profile-v1.schema.json`, extraction des annotations URI du PDF, rubriques supplémentaires et mode CLI `--output` explicite avec protection contre l'écrasement. Les champs ont une source et une méthode ; inconnus null, heuristiques à revoir. La réponse API ajoute `profile` et conserve les champs précédents. Source documentaire schema 1.1, règles de rubriques v2, profil schema 1.0. Aucune dépendance NLP statistique ou LLM ajoutée, aucune donnée envoyée à un fournisseur.

Validation réelle : **63 tests réussis en 3,92 s**, Ruff et formatage réussis, mypy strict sur 30 fichiers réussi ; avertissement Starlette/AnyIO connu conservé. Cas ajoutés : coordonnées/identité, dates distinctes des téléphones, liens cachés et domaines trompeurs, rubriques complémentaires, références distinctes des contacts candidat, projets séparés, technologies dans leur projet, preuves et export sans écrasement. Le CV synthétique complet créé par `scripts/create_profile_sample.py` a été analysé et exporté dans `.runtime/profil-exemple.json`.

Backend Docker reconstruit, démarré healthy ; vrai upload HTTP du PDF synthétique → 5 contacts (dont LinkedIn caché), 1 formation, 1 expérience, 1 projet, 1 activité associative et nom explicite attendu. Interface Swagger rend le profil disponible ; aucune modification du frontend React. Schéma JSON généré depuis Pydantic. Aucun commit ou push.

Microbenchmark réexécuté avec le profil dans le pipeline : 7 documents synthétiques, 140 répétitions chronométrées, P50/P95 total **1,327/1,859 ms** en mémoire ; résultats dans `experiments/profile-pipeline-baseline.json`. Les scores existants évaluent mentions/rubriques, pas l'exactitude de tous les nouveaux champs du profil. Les nouveaux champs sont couverts par tests ciblés, sans corpus indépendant représentatif. Aucun gain d'optimisation revendiqué.

Limites : regroupements et nom en en-tête heuristiques, rubriques inconnues/multicolonnes potentiellement mal classées, pas de normalisation complète des dates, pas d'interprétation générale des négations ni de vérification factuelle. Guide RESUME_PROFILE.md : approche hybride recommandée et choix futur d'un modèle local ou fournisseur explicite pour les passages ambigus. Cette livraison ne prétend pas posséder une compréhension sémantique générale.

## Upload PDF FastAPI disponible et vérifié
Demande utilisateur : insérer un PDF pour vérifier réellement l'extraction. Route `POST /api/v1/documents/analyze` ajoutée avec champ multipart Swagger et réponse ResumeAnalysis. Python-multipart 0.0.34 installé et verrouillé. Corps borné avant décodage, contrôle MIME et signature via parser, fermeture de l'upload, limites taille/pages/caractères, réception 30 s, parsing isolé 15 s, deux requêtes simultanées par processus serveur. Pas de persistance durable ni journalisation du contenu ; réponse no-store. Pas d'OCR ni d'extraction dédiée des images/annotations/formulaires.

Tests réellement exécutés : **51 réussis en 3,76 s**, Ruff et mypy strict sur 26 fichiers réussis ; avertissement Starlette/AnyIO connu toujours présent. Les neuf tests ajoutés couvrent aussi un vrai subprocess, son timeout, la concurrence, les limites sans Content-Length et la confidentialité des erreurs. Configuration Compose validée et backend Docker reconstruit/redémarré avec succès, healthy. Requête HTTP multipart réelle depuis Windows : PDF synthétique → 2 pages, 150 caractères, 4 mentions, qualité ready, extraction review_required. Schéma OpenAPI contenant la route et `/docs` HTTP 200 vérifiés ; formulaire navigateur non piloté automatiquement.

Guide utilisateur et explication du flux : TEST_PDF_API.md. Le backend reste lancé sur 127.0.0.1:8000. Aucune modification du frontend React. La limite mémoire native stricte et l'authentification restent à développer avant exposition publique ; le subprocess est une isolation d'exécution, pas un sandbox complet. Aucun commit ou push effectué. Cette section remplace les mentions historiques « pas de route HTTP / image non reconstruite » ci-dessous.

## Livraison actuelle — texte, qualité, structure et mesures
La nouvelle demande autorise ces quatre sous-étapes ; elle remplace la restriction historique au parsing seul ci-dessous. Progression implémentée et expliquée dans DOCUMENT_PIPELINE.md : tests supplémentaires des preuves paginées, contrôle qualité par signaux observables, passages de rubriques FR/EN et mentions de technologies par règles, vérification stricte des citations. Mode `--analyze` ajouté sans changer le JSON du mode parsing seul. Texte inexploitable → structure bloquée ; toute structure produite exige une revue. Profil complet (employeurs, dates, diplômes, maîtrise) non implémenté : cette livraison est une baseline de structuration, pas une compréhension universelle du CV.

Validation exécutée : Ruff et formatage réussis, mypy strict réussi sur 21 fichiers, **42 tests réussis en 0,98 s** (contre 21 auparavant). Un avertissement de dépréciation Starlette/AnyIO demeure. Exécution Pytest hors sandbox pour les fichiers temporaires Windows. Aucun paquet ajouté. Tests de métriques : faux positifs/faux négatifs et percentiles vérifiés.

Benchmark exécuté : 7 documents synthétiques annotés, une chauffe par document puis 20 répétitions, 140 mesures par étape ; données brutes dans `experiments/document-baseline.json`. P50/P95 total en mémoire : **1,168/1,544 ms** ; F1 mentions **96,30 %**, F1 passages/rubriques **88 %**, fidélité des citations **100 % sur ce corpus**. La technologie Rust et le titre « Selected work » ne sont pas reconnus par la baseline. Ce corpus de développement est connu des règles, n'est pas un test indépendant et ne prouve pas une performance sur de vrais CV. Pas de gain relatif annoncé, pas de mesure mémoire native.

CLI `--analyze` vérifiée sur le PDF synthétique existant. Frontend/API/Docker inchangés ; aucune reconstruction du conteneur en cours, ni test navigateur nécessaire pour cette livraison locale. Pas de commit ou push. Les prochaines phases (OCR, ESCO, recherche, scoring, LLM, persistance) restent hors périmètre.

## Présentation GitHub
README réorganisé pour les visiteurs : objectif, état actuel, fonctionnalités prévues, stack, principes et démarrage rapide. Les instructions détaillées de l'ancien README sont conservées dans DEVELOPMENT.md. Liens locaux du nouveau README vérifiés ; modification documentaire uniquement, sans changement applicatif ni nouvelle exécution des tests.

## Phase 1 — parsing PDF local autorisé et implémenté
L'utilisateur a validé le démarrage de la phase 1, limité au parsing du CV PDF. Cette section remplace les mentions historiques « phase 1 non commencée » ci-dessous. L'extraction sémantique du profil, ESCO, retrieval, scoring, persistance et upload HTTP ne sont pas autorisés dans cette sous-étape.

Ajouts : `backend/app/documents/{__init__,__main__,models,parser}.py`, `backend/tests/test_pdf_parser.py`, `backend/scripts/create_sample_cv.py` et `docs/PDF_PARSING.md`. Mise à jour des règles AGENTS.md, documentation, dépendances/lockfile et périmètre mypy dans la CI. Parsing local sans LLM : texte par page/bloc, coordonnées, empreinte SHA-256, version du moteur, limites de lecture/pages/caractères, erreurs typées et avertissements d'extraction vide/partielle.

Validation réelle : synchronisation `uv sync --locked` réussie ; PyMuPDF 1.26.7 installé, les dix dépendances inutiles de la résolution initiale 2.1 retirées. Ruff et formatage réussis sur 14 fichiers ; mypy réussi sur 14 fichiers (import PyMuPDF non typé exempté explicitement). **21 tests réussis** (14 nouveaux + 7 existants) en 0,85 s ; un avertissement de dépréciation Starlette/AnyIO subsiste. Première exécution en sandbox : 19 succès, 2 erreurs de permissions des fichiers temporaires ; exécution complète hors sandbox réussie avec cache Pytest désactivé.

Commande de démonstration réellement exécutée : `python scripts/create_sample_cv.py`, puis `python -m app.documents ../.runtime/cv-synthetique.pdf`. Résultat : 2 pages, 3 blocs, 150 caractères, aucun avertissement. Durée CLI observée : 25,656 ms (hors imports/démarrage Python, incluant sérialisation/écriture) ; mesure unique sur document synthétique, pas une preuve de gain ni un benchmark représentatif. Le PDF synthétique est ignoré par Git.

Limites : pas d'OCR, pas de reconstruction fiable des colonnes, pas de vérification de vérité du texte ; pas de timeout ou limite mémoire native stricte. Interface locale uniquement, isolation à prévoir avant upload public. L'image Docker en cours d'exécution reste celle du socle précédent : ce parsing est testé dans l'environnement Python local, pas encore dans une image reconstruite. Frontend inchangé. Aucun commit ni push ; validation pédagogique de cette sous-étape attendue avant la suite.

## Validation Docker du 25 novembre — remplace les limitations Docker ci-dessous
Docker Desktop démarré, Engine 29.8.0 disponible. `.env` local créé avec mot de passe aléatoire, confirmé ignoré par Git, sans affichage du secret. Depuis la racine : `docker compose config --quiet`, construction des images et `docker compose up -d --wait` réussis après deux correctifs : nom du binaire BusyBox pour la sonde Qdrant, et réseau `access` réservé au backend pour rendre sa publication locale effective.

`docker compose ps` confirme les quatre services **healthy** : backend, PostgreSQL, Qdrant et Redis. Backend publié exclusivement sur `127.0.0.1:8000` ; aucun port hôte pour les bases. Volumes créés. Requêtes depuis Windows : live répond `alive`, ready répond `ready`, Swagger HTTP 200. Les conteneurs restent démarrés à la demande de l'utilisateur ; arrêt possible avec `docker compose down` (sans `-v` pour conserver les données).

Les contrôles navigateur restent à effectuer. Phase 1 non commencée ; aucun commit ni push. Les résultats historiques du 24 novembre ci-dessous sont conservés pour traçabilité ; les étapes manuelles Docker 1 à 4 sont désormais réalisées.

Phase 0 implémentée, validation utilisateur en attente. Phase 1 non commencée. Aucun commit, push ou déploiement.

## Réalisé
- Monorepo initialement vide (seul .git existait), 39 fichiers de projet créés.
- API FastAPI : configuration centralisée, environnement, logs JSON du cycle de vie, arrêt propre, CORS restrictif, OpenAPI, liveness/readiness et sept tests.
- Frontend React/TypeScript : titre, état de connexion, indisponibilité, timeout et rafraîchissement ; aucun dashboard métier.
- Compose : backend non-root, PostgreSQL, Qdrant avec sonde HTTP BusyBox, Redis ; réseau interne et volumes ; seul le port backend loopback est publié.
- Ruff, mypy strict, Pytest, ESLint, TypeScript, builds, lockfiles et CI sans déploiement.
- Documentation permanente et règles AGENTS.md.

## Vérifications réellement exécutées
| Vérification | Résultat |
| --- | --- |
| Installation uv 0.9.11 locale et Python 3.12.12 | Réussie dans .tools/.runtime, sans changer Python système |
| Installation backend / résolution uv.lock | Réussie, 28 paquets installés |
| Ruff check et format --check | Réussis, 8 fichiers Python formatés |
| mypy app tests | Réussi, 8 fichiers sans erreur |
| Pytest | 7 tests réussis en 1,31 s, 2 avertissements ci-dessous |
| Installation frontend / package-lock.json | Réussie après mises à jour ciblées |
| Audit npm final lors de l'installation | 0 vulnérabilité signalée sur 169 paquets audités |
| ESLint | Réussi sans avertissement après séparation App.tsx/main.tsx |
| TypeScript + build Vite | Réussis hors sandbox, 29 modules, build 767 ms |
| Compose config --quiet | Réussi avec mot de passe factice de validation |
| Compose up --build -d --wait | Échec : moteur Docker Linux absent (pipe dockerDesktopLinuxEngine introuvable) |
| Images, démarrage et santé des quatre conteneurs | Non vérifiés : moteur Docker indisponible |
| API native Uvicorn | HTTP 200 sur live, ready et docs ; réponses alive/ready correctes |
| CORS réel | Origines localhost:5173 et 127.0.0.1:5173 autorisées ; origine hostile rejetée par tests |
| Serveur frontend | Vite démarré, HTML et module App.tsx servis en HTTP 200 |
| Communication frontend/backend | URL de fetch et réponse API/CORS vérifiées ; pas de validation de l'exécution JavaScript dans un navigateur |
| Recherche de secrets | Aucun motif de clé AWS/OpenAI/GitHub ou clé privée détecté dans les sources ; exemples factices revus ; environnements et caches ignorés |
| CI distante | Configurée, non exécutée (aucun push) |

## Erreurs résolues et limitations
Accès registre initial bloqué par sandbox : téléchargements autorisés ensuite. L'audit npm initial indiquait huit vulnérabilités, corrigées avec Vite 7.3.8 et typescript-eslint 8.74.0. La première mise à jour groupée ESLint a rencontré un conflit de résolution ; migration en deux étapes réussie vers ESLint 10.15.0. Vite/esbuild était bloqué par `spawn EPERM` ; build et lancement réussis hors sandbox.

Pytest a signalé une dépréciation `anyio.abc.BlockingPortal` dans Starlette TestClient et un refus de création de cache lié aux permissions Windows. Les assertions ont toutes réussi ; le dossier temporaire de cache est ignoré. Ces avertissements ne sont pas présentés comme corrigés.

Pas d'outil de contrôle navigateur disponible : rendu, transitions connecté/indisponible et délai de reconnexion restent à vérifier manuellement. Aucun test navigateur automatisé ajouté. Pas d'audit complet des dépendances Python ou des images. Tags Docker explicites mais non verrouillés par digest ; construction Linux et téléchargement des tags restent à confirmer.

## Validation manuelle restante
1. Démarrer Docker Desktop (moteur Linux), vérifier `docker info`.
2. Copier `.env.example` vers `.env`, choisir un mot de passe local ; `docker compose config --quiet`.
3. Arrêter toute API locale sur 8000 ; `docker compose up --build -d --wait`, puis `docker compose ps` : quatre services sains attendus.
4. Vérifier `Invoke-RestMethod http://localhost:8000/api/v1/health/ready` et `/docs`.
5. `cd frontend`, `npm ci`, `npm run dev` ; ouvrir http://127.0.0.1:5173 et observer « Backend connecté et prêt ».
6. `docker compose stop backend` : la page doit signaler l'indisponibilité sous environ 15 secondes ; `docker compose start backend` : elle doit retrouver la connexion.
7. Confirmer volumes et absence de ports base publiés ; exécuter la CI après un push effectué uniquement par l'utilisateur.

## Git
Branche `master`, aucun commit initial. Tous les fichiers du projet sont nouveaux et non suivis ; rien n'a été ajouté à l'index. `git diff --stat` et `git diff --check` sont vides car les fichiers sont non suivis : cela ne constitue pas une revue de leur contenu. Les environnements locaux et artefacts ne font pas partie des fichiers versionnables.

Message de commit proposé : `chore: initialize CareerMatch AI phase 0 foundations`.

## Critères de validation de phase
Qualité backend/frontend locale réussie ; lockfiles présents ; API et CORS vérifiés ; documentation conforme au périmètre. Validation finale encore conditionnée au démarrage Docker, aux quatre health checks et au contrôle navigateur ci-dessus, puis à l'accord explicite de l'utilisateur. Ne pas commencer la phase 1 avant cet accord.

## Arborescence finale / liste des fichiers créés
```text
CareerMatchAI/
├── .dockerignore
├── .env.example
├── .gitignore
├── .github/workflows/ci.yml
├── AGENTS.md
├── README.md
├── compose.yaml
├── backend/
│   ├── .python-version
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── api/__init__.py
│   │   ├── api/health.py
│   │   ├── core/__init__.py
│   │   ├── core/config.py
│   │   └── core/logging.py
│   └── tests/test_health.py
├── frontend/
│   ├── .env.example
│   ├── package.json
│   ├── package-lock.json
│   ├── index.html
│   ├── tsconfig.json
│   ├── vite.config.ts
│   ├── eslint.config.js
│   └── src/
│       ├── App.tsx
│       ├── main.tsx
│       └── style.css
├── infrastructure/qdrant.Dockerfile
├── datasets/README.md
├── experiments/README.md
└── docs/
    ├── PROJECT_SPEC.md
    ├── ARCHITECTURE.md
    ├── ROADMAP.md
    ├── TECH_STACK.md
    ├── DECISIONS.md
    ├── EVALUATION.md
    └── PROGRESS.md
```

Artefacts locaux ignorés : .tools, .runtime, backend/.venv, caches Python, frontend/node_modules et frontend/dist. Les serveurs de validation sont arrêtés à la fin de la session ; lancement décrit dans README.md.
