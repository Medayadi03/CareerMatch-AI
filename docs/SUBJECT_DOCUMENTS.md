# Documents de sujets (PDF) : un sujet ou le catalogue d'une entreprise

Demande de l'utilisateur (17 décembre 2026) : dans « CV × Offre », déposer en plus du texte,
du PDF d'une offre et de la capture un **PDF de sujets** : un sujet de PFE, ou le catalogue
de sujets d'une société. Le document est lu entièrement (grands titres), chaque sujet est
repéré, les sujets proches du CV reçoivent leur pourcentage, les autres restent consultables
avec leur domaine. Les bons sujets rejoignent la liste de « Trouver des offres » et
« J'ai postulé » les range dans « Mes candidatures ».

État : **implémenté, testé (10 tests), vérifié en direct** (compte, CV et catalogue
synthétiques, modèle local). ADR-049.

## 1. Pipeline

```
PDF (60 pages, 10 Mo au plus)
 │ 1. parsing isolé (même worker que le CV, sans modèle)            app/api/documents.py
 │ 2. géométrie des lignes : taille, gras, ordre de lecture         app/documents/layout.py
 │ 3. plan : chaque titre, son niveau et son rôle                   app/subjects/reader.py
 │      sujet     « Sujet 3 : », « PFE n°12 », « Projet 2 – », « AI-04 : »
 │      rubrique  « Missions », « Profil recherché »… (vocabulaire des offres)
 │      titre     présentation de la société, contacts, tout autre titre
 │ 4. découpage en sujets
 │      a. aux titres « sujet » ;
 │      b. sinon au niveau de titre qui donne le plus de parties « comme une offre »
 │         (≥ 2 indices : rubriques missions/compétences/livrables, ≥ 2 technologies
 │         connues, mots stage/PFE) ;
 │      c. sinon le document entier, s'il ressemble à une offre ; sinon aucun sujet.
 │      Une partie s'arrête au sujet suivant ou à un titre aussi grand (« Contact »).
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

Les étapes 1 à 6 sont déterministes. Le modèle n'intervient qu'à l'étape 7, une seule fois
par sujet. Une nouvelle version du CV recalcule les pourcentages à partir des extractions
gardées, sans modèle.

## 2. Affichage (« CV × Offre » → onglet « Catalogue / sujets (PDF) »)

- Mes documents : nom, type (catalogue, sujet, aucun sujet), nombre de sujets, analysés,
  meilleur pourcentage ; ouverture et suppression.
- Plan du document : tous les titres (hors rubriques), niveau et page.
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
- PDF scannés sans texte : refusés (pas d'OCR sur cette entrée pour l'instant).
- Tableaux à plusieurs colonnes de sujets : lus dans l'ordre de lecture du parsing, non testés.
- Domaines limités à la taxonomie : mobile (Flutter, Kotlin) ou finance n'ont pas de domaine.
- Testé sur un seul catalogue synthétique : aucune mesure de précision sur de vrais catalogues.
- « Tableau de bord » n'est plus lu comme l'outil Tableau pour les domaines du sujet ; le
  matching des offres garde ce comportement (non modifié ici).
- Optionnel : OCR des catalogues scannés, analyse de tous les sujets en tâche de fond.
