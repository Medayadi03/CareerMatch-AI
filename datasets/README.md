# Données
Réservé aux futurs jeux synthétiques ou anonymisés, accompagnés de leur provenance, licence et partitions. Aucun CV réel en Git. `raw/` et `private/` sont ignorés ; cela ne remplace pas une revue des données avant ajout.

## Porte d'évaluation et réponses enregistrées (18 décembre 2026)

- `eval-suite.json` : les 5 jeux mesurés par `scripts/eval_gate.py` (rôle `dev` ou
  `holdout`), la tolérance et la référence des scores (ADR-057).
- `eval-cassettes/` : réponses du modèle local (qwen3:4b-instruct) aux questions du pipeline
  sur ces textes fictifs, rejouées en CI. Aucune donnée réelle : seuls les textes de ces jeux
  synthétiques y figurent. Réenregistrer avec `python -m scripts.eval_gate --record`.
- Un cas `"reviewed": false` (ajouté par `scripts/eval_add_case.py`) n'est pas noté.

## Jeux synthétiques de fiches de sujets (18 décembre 2026)

- `subject-eval-v1/` : 8 fiches PFE fictives (intitulés usuels des catalogues).
- `subject-eval-v2/` : 6 fiches fictives aux intitulés absents du vocabulaire, écrites après
  l'ajustement du vocabulaire pour mesurer l'agent de rôles (ADR-052).

- `offer-pdf-eval-v1/` : 4 offres fictives rendues en vrais PDF par l'évaluation
  (en-têtes répétés, lignes et phrases coupées, coupure de page ; ADR-054).

Aucune donnée réelle ; rédigées pour ce projet.
