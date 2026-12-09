# Juge de compétences (reranking des termes extraits)

État au 8 décembre 2026 : **implémenté, non commité** (branche `feat/semantic-matching`).

## But

Après l'extraction (CV ou offre, saisie texte, PDF ou image), certains termes ne sont pas des
compétences : « catalogue de services », « Mobilité nationale », débris OCR comme « Ftd) ».
Les règles de la taxonomie ne connaissent qu'une liste fermée de noms. Le juge note chaque
terme **hors taxonomie** : probabilité d'être une compétence (technologie ou domaine) ou du
bruit. Il garde, retire ou classe ces termes.

Ce score classe des termes. Il ne prouve pas que le candidat maîtrise la compétence.

## Fonctionnement

| Étape | Détail |
|---|---|
| Nom connu (taxonomie, alias, lexique partagé) | gardé, score 1,0, raison `connu`, jamais jugé |
| Terme générique (« Software », « Bac+5 ») | retiré par les règles, raison `generique` |
| Contrainte administrative (« Permis B », « Mobilité nationale ») | retirée par la règle `is_constraint` de l'offre, raison `contrainte` (ajout du 8 décembre 2026) |
| Autre terme | vecteur bge-m3 (1024 dim.) + 11 traits de forme → régression logistique |
| Décision | gardé si probabilité ≥ seuil (0,47, choisi hors évaluation) |

Les 11 traits de forme sont : nombre de mots, longueur, chiffre, symbole `.#+/`, majuscule
interne, acronyme, majuscule initiale, part de mots du dictionnaire, part de mots vides,
part de ponctuation, ponctuation isolée.

- Code : `backend/app/matching/skill_judge.py` (inférence en Python pur, poids JSON, sans
  pickle ni dépendance d'exécution) et `backend/app/matching/judging.py` (application au CV
  et à l'offre).
- Branchement :
  - offre : après la vérification OCR et la validation croisée (`api/offers.py`) ;
  - CV : après l'extraction LLM (`api/cv.py`).
- Effet : un terme jugé « bruit » est retiré et conservé dans `judged_out`, avec son score
  et la raison. Un terme gardé reçoit `skill_score`. Le matching le note alors comme une
  technologie, alors qu'avant il était « inconnu » et ne pouvait donner qu'un bonus.
- Exclusions : les termes OCR « à confirmer » ne sont pas jugés, la validation croisée
  décide pour eux. Les catégories savoir-être et langue ne sont pas jugées.
- Repli : si bge-m3 est indisponible ou si le fichier de poids est absent, rien ne change
  et les règles décident seules. `SKILL_JUDGE_ENABLED=false` désactive le juge (les tests
  le désactivent par défaut).

## Entraînement (`backend/scripts/train_skill_judge.py`)

- Groupe de dépendances `train` (scikit-learn 1.7.2), absent de l'image de production
  (`--no-dev`). Exécuté dans un conteneur jetable, voir la commande dans le script.
- Données synthétiques : 582 positifs et 1 824 négatifs.
  - Positifs : taxonomie, lexique, alias et outils réels listés à la main.
  - Négatifs : mots fréquents, paires de mots, formules d'offre, villes, documents,
    conditions, titres de rubrique et débris OCR générés.
- Tous les termes de l'évaluation sont exclus de l'entraînement.
- Réglages : C choisi par validation croisée à 5 plis (3,0), classes équilibrées, seuil qui
  maximise le F1 hors pli (0,47, F1 hors pli 0,888).
- Sortie : `backend/app/matching/data/skill-judge-v1.json`, qui contient les métadonnées
  d'entraînement.

## Évaluation (`datasets/skill-eval-v1`, `backend/scripts/benchmark_quality.py --suite terms`)

Termes annotés : offres de référence, pièges, compétences des CV synthétiques et cas choisis
à la main (outils réels placés dans les avantages, par exemple « MacBook Pro »).

| Juge | Précision | Rappel | F1 | Bruit rejeté | ms/terme |
|---|---|---|---|---|---|
| Règles seules | 0,959 | 0,847 | 0,899 | 0,904 | 0,05 |
| Juge (connu + classifieur), avant la règle des contraintes | 0,938 | 0,993 | 0,965 | 0,827 | 42 |
| Juge + règle des contraintes (version actuelle) | 0,958 | 0,993 | **0,975** | 0,885 | 43 |
| Classifieur seul | 0,923 | 0,956 | 0,939 | 0,788 | 49 |

Mesures du 8 décembre 2026. Le domaine « Qualité & tests » (tests unitaires, Pytest, JUnit,
Selenium) a été ajouté à la taxonomie après que le juge a retiré « unit tests » dans
offer-eval-v2. Cette correction vient donc d'une erreur vue en évaluation. Elle fait passer
le F1 du juge de 0,961 à 0,965.

**Effet sur l'extraction d'offres** (`scripts/evaluate_offers.py --judge`) :
- offer-eval-v1 : obligatoires 38/1/1 (VP/FP/FN), comme la référence, aucun terme retiré ;
- offer-eval-v2 : F1 = 1,0 partout, 0 piège sur 34, aucun terme retiré.

Avant l'ajout du domaine tests, « unit tests » était retiré à tort (score 0,184).

La règle des contraintes existait déjà pour les offres. Elle est maintenant appliquée avant le
classifieur, qui gardait « Permis B », « Driving licence » et « Mobilité nationale ». Comme ces
termes font partie du jeu d'évaluation, ce gain a été constaté sur ce jeu. offer-eval-v1 et
v2 restent identiques aux références.

## Affichage (8 décembre 2026)

Les vues `/cv/extract` et `/offers/extract` renvoient `skill_judge`, qui contient `removed`
(termes, score, raison) et `kept` (termes hors taxonomie gardés, avec leur probabilité). La
page affiche la carte « Termes évalués par le juge de compétences » :
- sur le tableau de bord du CV ;
- sur la page Offre ;
- les termes retirés sont barrés, avec leur pourcentage ou la mention « contrainte » ;
- les termes gardés apparaissent en vert ;
- sans aucune décision à montrer, la carte n'est pas affichée.

Vérifié dans Chrome headless (CV et offre synthétiques) :
- CV : « Permis B » et « Mobilite nationale » retirés comme contraintes ; Dart, Supabase,
  Flutter, Bun et Pack Office gardés ;
- offre : « Catalogue de services » (37 %) et « tableau de bord » (2 %) retirés ; Supabase,
  Bun et Flutter gardés puis notés dans « État de votre CV face à l'offre » (Supabase
  « pratiqué ») ;
- aucune erreur dans la console.

**Erreurs restantes**
- Bruit gardé : « API », « Copilote IA », « Plateforme Web », « stack », « Gcirert »,
  « LangGieech ».
- « Pack Office » est gardé (97 %) : c'est un outil, même s'il n'est pas technique.
- « Tableau » (outil BI) était extrait à tort à partir de « tableau de bord » ; c'est
  corrigé dans l'extraction d'offre (voir docs/OFFER_EXTRACTION.md, 8 décembre 2026).
- Compétence retirée : « n8n ».

Le juge rejette donc moins de bruit que les règles (0,827 contre 0,904), mais il récupère
presque toutes les compétences hors taxonomie.

## Limites et suite planifiée

- Les données d'entraînement sont synthétiques et ont été écrites par le même auteur que
  les règles : il y a un risque de biais commun. Les ajustements ont été arrêtés après
  2 itérations pour ne pas s'adapter au jeu d'évaluation.
- Le coût est de ~42 ms par terme inconnu (un appel d'embedding par lot). Le cache
  multi-niveaux planifié doit le réduire pour les termes déjà vus.
- Optionnel : ajouter des termes réels annotés à la main (sans données personnelles) pour
  une version v2.
