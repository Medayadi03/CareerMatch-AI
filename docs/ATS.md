# Évaluation 1/3 : l'ATS (version 2)

La V1 a été implémentée le 2 décembre 2026, la V2 le 3 décembre 2026. L'ATS est la première
des trois évaluations de la phase Matching & Evaluation :

1. **ATS** (ce document) : comment un logiciel de suivi des candidatures lit et filtre le CV ;
2. **recruteur senior** : pertinence, preuves, profondeur. Il est connecté à l'ATS v2
   depuis le 4 décembre 2026 et reçoit l'éligibilité, les mots-clés et leurs preuves (voir
   MATCHING.md) ;
3. **coach IA** : recommandations (à venir).

L'ATS est **entièrement déterministe : 0 appel LLM, 0 token.** Il lit le **résultat déjà
vérifié** de `/cv/extract` (compétences, technologies, intitulés, descriptions, langues) :
aucune ré-extraction du CV.

## Ce qui change entre la V1 et la V2

| Problème de la V1 | V2 |
|---|---|
| Un mot-clé obligatoire absent faisait échouer le CV (`a_risque`). | Un mot-clé absent vaut « non trouvé » et donne au plus `a_verifier`, jamais un rejet. Seul un **écart écrit** sur un critère dur rend le CV `non_eligible`. |
| Un score unique mêlait mot exact (1) et variante (0,5). | **Deux indicateurs indépendants** : `lexical_match` (les mots de l'offre, tels quels) et `normalized_match` (la même compétence sous un alias, une traduction ou une autre écriture). |
| Aucune preuve n'était rattachée aux résultats. | Chaque mot-clé et chaque critère porte des `EvidenceRef` : section, chemin dans le résultat du CV (`skills[3]`, `experience[0]`), texte trouvé, lignes du PDF. |
| « Java » était trouvé dans « JavaScript » : une sous-chaîne comptait. | Seuls des mots entiers comptent (défaut trouvé par le script de validation). |
| 8 faux positifs d'orthographe sur 10 CV synthétiques. | 0 sur les mêmes CV (voir « Correcteur de langue »). |

## Mots-clés : deux indicateurs

Pour chaque exigence de l'offre (nom tel qu'écrit, nom normalisé, autres formulations de
l'offre) :

- **lexical** : un filtre ATS littéral trouve-t-il les mots de l'offre dans le CV (casse
  ignorée, mots entiers) ?
- **normalisé** : le CV nomme-t-il la même compétence ? `via` indique comment :
  - `identique` : même nom ;
  - `alias_ou_traduction` : K8s = Kubernetes, English = anglais, « traitement automatique du
    langage » = NLP ;
  - `ecriture` : « Fast API » = FastAPI, uniquement sur des mots entiers.
- **statut** : `trouve_litteral`, `trouve_normalise` ou `non_trouve`.
- **`demonstrated`** : la compétence apparaît dans une expérience, un projet ou une
  association, et pas seulement dans une liste.

Les scores sont pondérés : obligatoire 2, facultative 1, citée 0,5. `lexical_match` et
`normalized_match` sont calculés séparément ; `mandatory_found / mandatory_total` donne la
couverture des compétences obligatoires.

**Même périmètre que le score de matching** (7 décembre 2026) : les pourcentages ne
comptent que les technologies, les domaines et les langues (`scored: true`). Un terme hors
taxonomie (« catalogue de services ») ou un savoir-être est cherché et affiché « non
compté », sans entrer dans le pourcentage ni dans le critère « compétences obligatoires ».
Une technologie « à confirmer » lue sur une image (VLM seul) n'est pas cherchée.

Une compétence plus large ou plus étroite **ne compte pas** : Machine Learning n'est pas
Deep Learning, TensorFlow n'est pas PyTorch. La proximité entre familles relève du
recruteur senior, pas d'un filtre ATS.

## Éligibilité

| Critère | Bloquant | Règle |
|---|---|---|
| Niveau d'études | oui | `non_satisfait` si le niveau écrit est inférieur (Bac+N déduit des intitulés) ; `a_verifier` s'il est impossible à déduire ; `non_applicable` si l'offre ne fixe pas de niveau (« Étudiant en informatique ») |
| Expérience | oui | `non_satisfait` si la durée datée est inférieure au minimum ; `a_verifier` si les expériences n'ont pas de dates ; `non_applicable` si aucune durée n'est exigée |
| Langues | oui | `non_satisfait` si le niveau déclaré est inférieur ; `a_verifier` si la langue n'est pas mentionnée ou si son niveau manque |
| Compétences obligatoires | non | `a_verifier` si l'une d'elles n'est pas trouvée : absence de preuve écrite ≠ absence de compétence |
| Contraintes | non | Disponibilité, permis, convention de stage… : à confirmer par le candidat, sans effet sur le statut |

| Statut | Règle |
|---|---|
| `eligible` | tous les critères applicables sont satisfaits |
| `a_verifier` | aucun critère bloquant en échec, mais une information manque (compétence non trouvée, langue non mentionnée…) |
| `non_eligible` | un critère bloquant est contredit par le CV (écart écrit) |
| `offre_insuffisante` | l'offre n'a aucune exigence |
| `cv_seul` | pas d'offre : lisibilité et orthographe seulement |

## Lisibilité

Les contrôles sont inchangés depuis la V1 :

- texte extractable ;
- caractères illisibles ;
- icônes de police ;
- deux colonnes ;
- nombre de pages ;
- sections standard ;
- titres non usuels ;
- e-mail et téléphone ;
- dates lisibles.

Score sur 100 : erreur −30, avertissement −10.

## Correcteur de langue

Un mot n'est signalé que s'il est inconnu des dictionnaires français **et** anglais, et s'il
n'est ni une technologie, ni du jargon, ni un nom propre du profil. Ajouts de la V2, chacun
tiré d'un faux positif observé :

- **Formes fléchies** reconnues : « ingénieure », « conteneurisée » (participe de
  « conteneuriser »), « Serverless » (server + less).
- **Mots composés** de deux mots connus : « homelab », « datathon ».
- **Orthographe à une seule modification près** (« performences »). À deux modifications
  près, c'est presque toujours du jargon ou une marque (« Fortinet » → « Fortune »).
- **Mot à majuscule inconnu** : seule une faute d'accent est signalée, car le mot peut être
  une marque.
- **Abréviations de mois** ignorées (« févr. »).
- **NLP déterministe FR/EN** (choix de l'utilisateur, 6 décembre 2026), après trois faux
  positifs signalés sur un vrai CV :
  - la langue est détectée **pour chaque ligne** (mots outils, puis accents français) ;
  - un mot écrit avec des accents français n'est jamais « corrigé » en anglais
    (« observabilité » ↛ observability) ;
  - morphologie : préfixes (« pretrained » = pre + trained, « preprocessing »,
    « préentraîné ») et familles de suffixes (« observabilité » ← observable,
    « scalability » ← scalable) ;
  - un nom de technologie n'est jamais assemblé à partir d'un mot outil ou d'une lettre
    seule : « et l’apprentissage » n'est pas « ETL ».
- **Mots-clés** : les titres de rubriques de compétences (« AI Frameworks: … ») sont lus
  comme du texte du CV.
- **Suggestion** : le mot connu le plus fréquent à une modification près, en français ou en
  anglais (« databse » → database). Si les deux langues ne diffèrent que par l'accent, la
  langue du CV décide (« experiance » → « expérience » dans un CV français).
- **Rapidité** : un index « forme sans accents → mot » remplace la correction de
  pyspellchecker. Les tests ATS passent de 163 s à 3,7 s.

Mesures (corpus de développement : les règles en sont tirées, ce ne sont donc pas des
mesures indépendantes) :

- 0 faux positif sur les 10 CV synthétiques de `cv-eval-v1`, contre 8 avant ;
- 16 vraies fautes sur 16 détectées dans une liste de contrôle ;
- 0 faux positif sur 6 mots corrects pièges.

## Validation contre des annotations

`python -m scripts.evaluate_ats` compare le moteur aux annotations de
`datasets/ats-eval-v1/cases.json` : 8 cas, 26 termes, l'éligibilité attendue et les vraies
fautes. Le script affiche **chaque désaccord**, pour qu'un humain décide qui a tort.
`--cases autre-fichier.json` permet de charger d'autres annotations.

- **Premier passage** : deux défauts réels du moteur trouvés et corrigés : « JavaScript »
  satisfaisait « Java », et « févr » était signalé comme faute.
- **Après correction** : accord de 100 % (lexical, normalisé, éligibilité, fautes).
- **Limite majeure** : les annotations ont été **rédigées par l'assistant**, qui a aussi
  écrit le moteur (`annotator: assistant-draft`). Ce n'est pas une validation humaine. Une
  relecture humaine des 8 cas, puis l'ajout de cas annotés par d'autres personnes, est
  nécessaire avant de parler de validation.

## Limites

- La grammaire n'est pas vérifiée, seulement l'orthographe mot à mot.
- Les mots-clés dépendent de l'extraction du CV : une compétence mal extraite est
  « non trouvée » (vérifiable via `/cv/{id}/details`).
- Le niveau d'études est déduit de mots de l'intitulé ; une formation non standard donne
  `a_verifier`.
- Les alternatives (« Java ou Kotlin ») sont traitées comme deux compétences obligatoires.

## API

`POST /api/v1/ats` avec `{"cv_id": "…", "offer_id": "…"}`. Sans `offer_id`, seul le CV est
évalué.

La réponse contient :

- `ats_version` (« ats-v2 ») ;
- `eligibility` : `status`, `reason` et `criteria`, avec leurs preuves ;
- `scores` : `readability`, `lexical_match`, `normalized_match`, `mandatory_found` et
  `mandatory_total` ;
- `keywords` ;
- `language_issues` et `technology_spelling` ;
- `recommendations` et `limits`.

Dépendance : `pyspellchecker==0.8.3` (MIT). Voir ADR-018 et ADR-020.

## Outils qui sont aussi des mots courants (8 décembre 2026)

La recherche d'un mot-clé de l'offre dans le CV ignore la casse. Pour Tableau, Spark, Rust,
Helm, Flask, Snowflake et Prometheus, une occurrence en minuscules, ou dans « tableau(x) de
bord », est le mot ordinaire : elle ne compte pas comme « trouvé ». La règle est la même que
pour l'extraction (`is_common_word_use`, docs/OFFER_EXTRACTION.md).

