# Documents de sujets (PDF) : un sujet ou le catalogue d'une entreprise

Demande de l'utilisateur (17 décembre 2026) : dans « CV × Offre », déposer en plus du texte,
du PDF d'une offre et de la capture un **PDF de sujets** : un sujet de PFE, ou le catalogue
de sujets d'une société. Le document est lu entièrement (grands titres), chaque sujet est
repéré, les sujets proches du CV reçoivent leur pourcentage, les autres restent consultables
avec leur domaine. Les bons sujets rejoignent la liste de « Trouver des offres » et
« J'ai postulé » les range dans « Mes candidatures ».

État : **implémenté, testé (31 tests), vérifié en direct** (compte, CV et catalogues
synthétiques, modèle local). ADR-049 ; OCR des catalogues scannés et 120 pages : ADR-050 ;
lecture par pages, domaines, structure recopiée et agent de structure : ADR-051.

## 1. Pipeline

```
PDF (120 pages, 50 Mo au plus ; texte ou scanné)
 │ 1. parsing isolé (même worker que le CV, sans modèle)            app/api/documents.py
 │ 2. géométrie des lignes : taille, gras, ordre de lecture         app/documents/layout.py
 │ 2b. pages sans texte (< 20 caractères) = pages scannées          app/subjects/scanned.py
 │      → OCR Tesseract local (fra+eng), processus isolé            app/documents/pdf_ocr.py
 │        rendu 200 dpi en niveaux de gris, 4 pages en parallèle au plus,
 │        60 s par page au plus (page trop longue : signalée, ignorée)
 │      → lignes OCR avec boîte et hauteur des mots = taille de police estimée
 │      → correction déterministe des noms d'outils mal lus (FastAPl → FastAPI),
 │        jamais d'un mot du dictionnaire ni d'un nombre ; liste des corrections affichée
 │ 2c. en-têtes, pieds de page répétés écartés, lignes coupées recollées   app/documents/reading.py
 │      (lignes du haut ou du bas répétées sur ≥ 3 pages et 30 % des pages, « Page 3/20 »)
 │ 3. structure : chaque titre, son niveau, son rôle et son extrait  app/subjects/reader.py
 │      sujet     « Sujet 3 : », « PFE n°12 », « Intitulé : », « AI-04 : »
 │      domaine   regroupe plusieurs sujets (« Domaine : IA », « Pôle Data », page de
 │                séparation, titre suivi directement de ses sujets ; ≥ 2 sans libellé)
 │      rubrique  « Missions », « Profil recherché », « Contexte », « Objectifs »…
 │      titre     présentation de la société, contacts, tout autre titre
 │      extrait   les premiers mots écrits sous le titre, recopiés (aucune reformulation)
 │ 4. découpage en sujets
 │      0. modèle de fiche répété (ADR-058, app/subjects/template.py) : mêmes rubriques sur
 │         ≥ 3 pages → une fiche = un sujet ; titre = lignes les plus visibles hors rubriques,
 │         codes et contacts ; famille lue au-dessus du titre ou sur une page intercalaire ;
 │         deux colonnes lues l'une après l'autre ; un sujet unique en rubriques
 │         numérotées (1. Domaine, 2. Contexte…) reste un seul sujet ;
 │      a. aux titres « sujet » ;
 │      b. sinon le découpage qui donne le plus de sujets complets (égalité : premier cité) :
 │         - sommaire : la liste des sujets du document (titres sans texte) retrouvés plus
 │           loin avec leur présentation ; la ligne de présentation commence le sujet ;
 │         - pages : un sujet par page, titre en haut ; une page sans titre en haut continue
 │           le sujet précédent (titre sur une page, présentation sur la suivante) ;
 │         - rubriques répétées : même fiche d'un sujet à l'autre (« Description : … »,
 │           « Compétences : … »), le titre est la ligne juste avant ;
 │         - taille des titres : le niveau qui coupe en parties « comme une offre » ;
 │      c. sinon le document entier, s'il ressemble à une offre ; sinon aucun sujet.
 │      d. si le découpage n'est que b-taille, c ou rien : agent de structure (modèle local)
 │         app/subjects/structure_agent.py — il reçoit le squelette (lignes candidates :
 │         page, taille, gras, rôle, longueur du texte propre) et répond des NUMÉROS de
 │         lignes ; le code refuse les rubriques et les numéros inconnus, reporte un en-tête
 │         sans texte sur le titre suivant, et ne garde la réponse que si elle donne plus
 │         de sujets que les règles. Une ligne de sommaire désignée par le modèle est
 │         reportée sur la ligne de même titre qui porte la présentation.
 │      Une partie s'arrête au sujet suivant, à un titre aussi grand (« Contact ») ou à un
 │      domaine ; « Domaine : IA » juste sous le titre d'un sujet est le domaine de ce sujet.
 │ 4b. un sujet, une seule fois (titres comparés sans « Sujet n », numéro, « (suite) »,
 │      points de conduite ni numéro de page) :
 │      - même titre sur la page suivante, avec « (suite) » ou des rubriques complémentaires :
 │        suite du sujet, réunie AVANT le tri (chaque moitié seule peut sembler incomplète) ;
 │      - même titre ailleurs (sommaire, page d'accueil, présentation répétée à ≥ 80 % de
 │        mots communs) : mention ; la présentation la plus complète est le sujet, les pages
 │        des mentions sont gardées (« Aussi cité p. 1 ») ;
 │      - même titre, deux fiches complètes différentes : deux sujets, avec un avertissement.
 │ 4c. domaine du document et présentation de chaque sujet (texte jusqu'à la première
 │      rubrique non descriptive, recopié)
 │ 5. domaines et technologies de chaque sujet (taxonomie)          app/subjects/ranking.py
 │ 6. tri rapide face au CV, 0 token (pré-filtre de la recherche)
 ▼ enregistré sous le compte (le PDF n'est pas gardé)               app/subjects/service.py
Page : les 8 sujets les mieux classés (tri rapide > 0) sont analysés en arrière-plan, un à la fois
 │ 7. extraction vérifiée + juge (modèle local, ~10-25 s), UNE fois, gardée avec le sujet
 │ 8. matching déterministe avec le CV → pourcentage, verdict, obligatoires couvertes
 ▼
 « Analyse complète » : l'extraction gardée est placée dans les offres du compte → ATS,
 comparaison détaillée, matching sémantique, comme une offre déposée (aucune nouvelle extraction)
```

Les étapes 1 à 6 sont déterministes, sauf le repli 4d (agent de structure, qui ne désigne que
des numéros de lignes vérifiés). L'extraction par le modèle n'a lieu qu'à l'étape 7, une seule
fois par sujet. Une nouvelle version du CV recalcule les pourcentages à partir des extractions
gardées, sans modèle.

Exigences au choix (ADR-058) : « React, Angular ou Vue » forme un groupe ; l'option la
mieux couverte par le CV est gardée (« React (ou Angular, Vue) ») et le groupe compte une
seule fois ; une seule lacune « React ou Angular ou Vue » si aucune n'est couverte. Un contact
(e-mail, lien, téléphone) n'est jamais une exigence.

## 2. Affichage (« CV × Offre » → onglet « Catalogue / sujets (PDF) »)

- PDF scanné : « n pages scannées lues par OCR · confiance moyenne » ; le détail donne les
  lignes peu sûres, les pages non lues, la durée et les corrections appliquées.
- Mes documents : nom, type (catalogue, sujet, aucun sujet), nombre de sujets, analysés,
  meilleur pourcentage ; ouverture et suppression.
- **Structure du document** (ouverte jusqu'à 40 titres) : chaque titre tel qu'il est écrit,
  indenté par niveau, marqué « domaine » ou « sujet », avec sa page et l'extrait recopié en
  dessous ; la méthode de découpage est indiquée.
- Sur chaque sujet : pages (« Pages 4-5 »), domaine du document en gras, domaines de la
  taxonomie, puis sa présentation recopiée.
- **Sujets qui correspondent à votre CV** : pourcentage ≥ 35 (partiel et plus), du meilleur au
  moins bon, avec exigences prouvées et manques.
- En cours d'analyse.
- **Autres sujets** : pourcentage faible ou pas encore calculé, avec titre, domaine(s),
  technologies et page ; « Lire le sujet », « Calculer le pourcentage ».
- Sur chaque sujet : « Analyse complète », « J'ai postulé », « Lire le sujet ».
- « Trouver des offres » : section « Sujets de vos documents PDF » avec les sujets ≥ 55 %
  (bon alignement), présentés comme les offres du web. Postuler les retire de cette liste.

## 3. API

| Route | Rôle |
|---|---|
| `POST /api/v1/subjects/documents` (fichier + `cv_id`) | lecture du PDF (étapes 1 à 6) |
| `GET /api/v1/subjects/documents` | documents du compte (résumé) |
| `GET /api/v1/subjects/documents/{id}?cv_id=` | plan, sujets, pourcentages pour ce CV |
| `POST …/subjects/{n}/analyse` | pourcentage (modèle la première fois, puis gardé) |
| `POST …/subjects/{n}/offer` | ouverture dans « CV × Offre » (`offer_id`) |
| `DELETE /api/v1/subjects/documents/{id}` | suppression |

## 4. Mesures (17 décembre 2026, Docker, RTX 4050, données synthétiques)

Catalogue fictif de 3 pages, 4 sujets, couverture et page de présentation :

| Étape | Durée |
|---|---|
| lecture du PDF (plan, 4 sujets, domaines, tri) | 2,3 à 3,0 s |
| pourcentage d'un sujet, première fois | 3,3 à 15,4 s |
| même sujet ensuite | 0,03 à 0,07 s |
| ouverture dans « CV × Offre » (sans extraction) | 0,03 à 0,07 s |
| « Analyse complète » avec l'avis du recruteur (1 appel au modèle) | 18,2 s, puis 1,0 s |

Avec un CV synthétique orienté NLP : sujet RAG 75 % (fort), tableau de bord 33 %, mobile 14 %,
comptabilité 0 %. Le découpage, les titres, la page et l'exclusion de la présentation de la
société et du contact sont exacts sur ce document.

### OCR et 120 pages (17 décembre 2026, même machine, 20 cœurs, Tesseract 5 dans le conteneur)

Catalogues synthétiques **scannés** : les pages du catalogue fictif rendues en images JPEG
150 dpi, sans aucun texte dans le PDF (vérifié).

| Document | Lecture complète | dont OCR | Résultat |
|---|---|---|---|
| 3 pages | 4,2 s | 0,8 s | 4 sujets, mêmes titres, domaines et technologies que la version texte ; confiance 93 % ; 1 correction (FastAPl → FastAPI) |
| 5 pages | 4,5 s | 1,1 s | 8 sujets ; confiance 93 % |
| 120 pages (7,5 Mo) | 29,3 s | 23,9 s | 150 sujets gardés (limite atteinte : ce document répété en a 239) ; confiance 93 % ; aucune page en échec |
| 121 pages | refus 413 en 1,8 s | — | « Le PDF dépasse le nombre de pages autorisé. » |

Navigateur (Chrome sans interface, compte fictif) : catalogue scanné de 3 pages lu en 4,1 s,
sujet RAG à 75 % comme la version texte, note OCR affichée, « J'ai postulé » et
« Analyse complète » fonctionnent, le document revient après rechargement.

Défaut trouvé pendant la mesure et corrigé : la confusion OCR « 5 → S » transformait
« Sujet 53 » en « Sujet S3 » (Amazon S3). Un mot sans lettre n'est plus jamais corrigé. La
même fonction sert à l'OCR des captures d'offres, qui avait le même défaut.

### Lecture par pages, domaines et agent (17 décembre 2026, mêmes conditions)

Catalogues synthétiques :

| Document | Mise en page | Méthode | Résultat |
|---|---|---|---|
| A, 9 pages | pages de domaine, 1 sujet par page, titre seul sur une page et présentation sur la suivante, en-tête et « Page n / 9 » sur chaque page | pages, 1,8 à 2,4 s | 4 sujets exacts, 2 domaines exacts, sujet « pages 4-5 », en-têtes et numéros écartés, présentations exactes |
| B, 1 page | fiches modèle sans titres visibles (titre en police du texte, « Description : », « Compétences : ») | rubriques répétées, 2,0 s | 3 sujets exacts, présentation = la ligne « Description » |
| C, 1 page | titres en police du texte, sans gras ni libellé, sous un en-tête « Propositions de stage » | agent, 1,9 à 3,3 s | 3 sujets exacts (1ʳᵉ version : l'en-tête pris pour un sujet ; corrigé, voir ci-dessous) |
| D, 1 page | domaines et sujets en titres de même taille et même gras, sujets d'un paragraphe | règles seules : 1 sujet (document entier) ; agent : 1 appel, 1,0 s | 4 sujets et 2 domaines exacts |
| E, 1 page | liste numérotée « 1. Chatbot interne » sans mise en forme | règles seules : document entier ; agent : 1 appel, 0,6 s | 3 sujets exacts |
| F, 5 pages | page d'accueil listant les sujets avec une phrase, un sujet par page, un sujet coupé en deux pages (« (suite) ») dont la première moitié seule n'a qu'une technologie | pages, sans agent | 3 sujets, chacun une fois, « Aussi cité p. 1 », sujet réuni pages 3-4 (1ʳᵉ version : la moitié écartée, la « suite » gardée seule ; corrigé) |
| G, 2 pages | sommaire en police normale, puis les sujets en police normale | sommaire, sans agent | 3 sujets, chacun une fois, cités p. 1 |

Consigne de l'agent mesurée sur C et G (qwen3:4b, 2 essais chacune) : une consigne longue
de prudence et de mentions multiples (v3, v4) lui fait omettre un vrai sujet de C (2 sur 3) ;
la consigne v5 (courte : « si un titre est listé deux fois, la ligne qui a du texte ») donne
3 sur 3. Sur G, aucune formulation ne l'empêche de désigner les lignes du sommaire : la
prudence est donc dans le code (stratégie sommaire, report des lignes de sommaire, fusion
des mentions), pas dans la consigne.

Défauts trouvés pendant ces mesures et corrigés (un test chacun) : un titre de 3 mots
prenait la ligne suivante comme un libellé « Sujet 3 » ; un sous-titre de même taille coupait
un sujet en mode « une page par sujet » ; un sous-titre placé avant « Compétences » trompait la
règle des rubriques répétées ; l'agent choisissait l'en-tête au lieu du premier titre (le
squelette montrait le titre suivant comme « texte qui suit ») ; un domaine court au-dessus
d'un titre était fusionné avec lui comme un titre sur deux lignes ; un domaine trouvé par la
structure était pris pour le champ « Domaine » du sujet précédent.

Navigateur : catalogue A lu en 3,3 s, structure affichée (domaines, sujets, extraits), sujet
RAG à 81 %, « J'ai postulé », « Analyse complète » et rechargement vérifiés.

## 5. Sécurité et données

- Le texte du PDF est une donnée non fiable : il ne passe que par l'extraction vérifiée et la
  garde anti-injection de la passerelle (docs/AUTH.md).
- Gardés sous le compte (`user_items`, type `subject_document`, 10 documents au plus) : texte
  des sujets, plan, extractions. Le fichier PDF n'est pas conservé. Suppression par document,
  ou avec le compte. Les sujets ne vont **pas** dans le catalogue public des offres (ADR-048).
- Le pourcentage est l'adéquation aux exigences écrites, pas une probabilité d'être retenu.

## 6. Limites

- Découpage par règles de mise en page : un catalogue sans libellé « Sujet n » et sans
  différence de taille ou de gras peut être lu comme un seul sujet. La page de chaque sujet
  permet de vérifier, et un avertissement est affiché quand la règle de taille décide seule.
- OCR : mesuré seulement sur des scans synthétiques nets (police Helvetica, JPEG 150 dpi).
  Un vrai scan (papier penché, tampon, photo, deux colonnes) donnera des erreurs de lecture
  et une confiance plus basse, non mesurées. Aucune correction de rotation ou d'inclinaison.
- Sur une page scannée, le gras n'est pas connu : le plan repose sur la hauteur des lettres
  (tailles proches à 8 % regroupées en un niveau) et sur les libellés « Sujet n ».
- Le temps d'OCR dépend des cœurs : 4 pages en parallèle au plus (moitié des cœurs) ; une
  machine à 2 cœurs lirait 120 pages scannées en plusieurs minutes (non mesuré).
- Un PDF où aucune page n'a de texte, même après OCR, est refusé (422).
- Tableaux à plusieurs colonnes de sujets : lus dans l'ordre de lecture du parsing, non testés.
- Lecture par pages, domaines et agent : 5 catalogues synthétiques seulement, construits pour
  ces cas ; aucune mesure sur de vrais catalogues. L'agent (qwen3:4b) peut se tromper : sa
  réponse n'est que des numéros de lignes vérifiés, gardée seulement si elle trouve plus de
  sujets ; elle est signalée dans l'interface. `SUBJECT_STRUCTURE_AGENT=false` le désactive.
- Une liste numérotée (« 1. ») n'est pas une règle : elle est laissée à l'agent, car les
  missions d'un sujet sont souvent numérotées aussi.
- Domaines limités à la taxonomie : mobile (Flutter, Kotlin) ou finance n'ont pas de domaine.
- Testé sur un seul catalogue synthétique : aucune mesure de précision sur de vrais catalogues.
- « Tableau de bord » n'est plus lu comme l'outil Tableau pour les domaines du sujet ; le
  matching des offres garde ce comportement (non modifié ici).
- Optionnel : analyse de tous les sujets en tâche de fond, redressement des scans.

## Extraction des fiches (ADR-052)

Une fois un sujet ouvert, sa fiche passe par l'extraction d'offre commune : vocabulaire
des fiches (contexte, travail demandé, environnement technique…), puis l'agent local de
rôles pour les intitulés inconnus. Les technologies du projet sont « citées » quand la fiche
a sa rubrique de compétences. Une extraction mémorisée d'une ancienne version est refaite une fois (même résultat qu'un
nouveau document), et le même PDF redéposé est rendu tel quel, sans relecture (ADR-053).
