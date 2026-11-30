# Évaluation — résultats locaux et stratégie restante

## Révision sémantique — 30 novembre 2026

`scripts.validate_semantic_extraction` génère deux PDF synthétiques : titre de
rubrique inconnu après Skills (projet Atlas/Rust attendu), puis deux colonnes avec
deux projets distincts (Atlas/Python et Boreal/React). Le second est inséré dans le
PDF colonne droite d'abord, pour vérifier que la géométrie rétablit bien l'ordre.
Les attentes portent sur catégories, titres, technologies par entrée et propositions
de révision. Un seul échec produit un code de sortie 1 ; les résultats sont sauvegardés.

Le modèle `qwen3:4b-instruct` donne 0/2 avec le prompt v4, puis 1/2 avec v5 et v6.
Le premier essai a révélé un défaut de reconstruction des titres, corrigé et couvert
par un test. Le modèle continue à propager Skills sur le titre inconnu, malgré le
retrait des catégories de la baseline et l'ajout d'un exemple générique. Les preuves
et le format sont valides mais le regroupement reste faux sur ce cas : aucun succès
sémantique global n'est annoncé.

Rapports : `semantic-revision-validation.json`, `semantic-revision-validation-final.json`
et `semantic-revision-fewshot-validation.json` dans `experiments`. Ils conservent
les propositions, décisions, profils avant/après, identité du modèle et compteurs
Ollama. Il s'agit de développement itératif sur deux cas connus ; aucune précision
sur un corpus indépendant ni gain de tokens/coût/latence n'en est déduit.

Les **125 tests** vérifient les invariants, la révision avec propositions simulées,
la conservation des données en cas de conflit/indisponibilité et les régressions
historiques. Ils ne remplacent pas les sondes réelles du LLM. La vérification des
relations au-delà des exemples annotés reste à compléter.

## Validation du plan documentaire — 29 novembre 2026

Après la demande disposition → hiérarchie → extraction, le même corpus de treize
PDF donne **12/13 cas conformes** (`experiments/extraction-hierarchy-validation.json`).
La continuation d'expérience en colonne unique passe désormais ; la rubrique
inconnue sans signal visuel reste en échec. Douze nouveaux tests vérifient géométrie
de deux colonnes, en-tête, rubriques repliées/répétées, retours à la ligne, séparation
des projets dans un bloc, technologies par projet, objectifs repliés, liens cachés
candidat/référent, citations et regroupement des propositions hybrides.

**108 tests réussis**, Ruff/format et mypy strict sur 41 fichiers. La route d'upload
a aussi reçu le nouveau PDF synthétique à deux colonnes via TestClient et le vrai
worker : HTTP 200, `no-store`, une rubrique projets et deux entrées avec technologies
distinctes. Résultat : `experiments/hierarchy-api-validation.json`.
La CLI `--analyze --output` a été exécutée sur le même PDF, résultat local ignoré
dans `.runtime/analyse-hierarchique.json`.

Ollama réel : essai intermédiaire 1/3 puis **3/3 contrôles ciblés** après rattachement
aux catégories/entrées du plan et suppression sourcée des libellés explicites.
`experiments/hybrid-hierarchy-validation-final.json` conserve les réponses et le
digest du modèle `qwen3:4b-instruct` avec Ollama 0.32.15. Les contrôles du troisième
cas vérifient maintenant `sections[].entries` (le contrat v2 regroupe une seule
rubrique projets), avec les mêmes titres et technologies attendus. Durées finales
15,234 / 12,168 / 16,472 s : cas différents et état de chauffe non contrôlé,
aucun gain de performance déduit de ces mesures.

Ce sont des sondes de développement connues, pas un test final indépendant ; les
heuristiques de colonnes/frontières et la compréhension générale ne sont pas validées
sur la diversité des vrais CV. La validation de phase demeure partielle.

## Validation d'extraction du 29 novembre 2026

Treize PDF synthétiques sont générés en mémoire par
`backend/scripts/validate_extraction.py`. Les annotations vérifient des champs
précis (identité, contacts candidat/référence, rubriques, regroupements, employeurs,
projets et formation), ainsi que le blocage d'un PDF vide. Les preuves du profil
sont vérifiées contre le document. Aucun CV réel ni export personnel n'est conservé.

Résultat avant corrections : **8/13 cas conformes** dans
`experiments/extraction-validation-before.json`. Après corrections : **11/13** dans
`experiments/extraction-validation-after.json`, sur exactement les mêmes cas.
Ce sont des contrôles d'acceptation partiellement annotés, connus du développement,
pas un taux de précision sur les CV étudiants ni un jeu de test indépendant.

Corrections vérifiées : titre `Selected work`, deux emplois `rôle - entreprise`
dans un bloc, numéro groupé isolé sous Contact. Le profil 1.1 explicite aussi les
mentions technologiques et conserve leur contexte, sans classifier leur intention.

Deux cas restent en échec : continuation d'une expérience sur une autre page sans
rubrique répétée ; rubrique inconnue `Engineering portfolio`. Un exemple simple
à deux colonnes passe, sans démontrer une reconstruction générale des colonnes.
`quality=ready` mesure la lisibilité du texte, jamais la validité sémantique.

Reproduction depuis `backend` (choisir un fichier de sortie inexistant) :

```powershell
uv run --locked python -m scripts.validate_extraction --output ../.runtime/validation-regles.json
uv run --locked python -m scripts.validate_hybrid --model qwen3:4b-instruct --output ../.runtime/validation-hybride.json
```

Le second appel exige un serveur Ollama local avec le modèle explicitement nommé.
Les scripts retournent **1 si un contrôle échoue**, même si le rapport JSON est
correctement produit ; ils refusent d'écraser un résultat. Les durées unitaires
servent au diagnostic, pas à annoncer une latence P95 ou un gain d'optimisation.

Résultats hybrides réellement observés : **0/3 puis 2/3 cas conformes**, avant/après
correction du refus de grammaire JSON. Le modèle disponible `qwen3:4b-instruct`
(digest dans l'artefact), Ollama 0.32.15 et la RTX 4050 ont été utilisés. Ce n'est
pas le tag par défaut `qwen3:4b` ni la version Compose 0.13.0. Le troisième cas
révèle deux projets fusionnés et des titres incluant leur libellé. Les preuves
peuvent donc être exactes alors que le regroupement est faux.

Les fichiers `experiments/hybrid-validation.json` et `hybrid-validation-after.json`
conservent le résultat complet des sondes exclusivement synthétiques, les contrôles,
les avertissements et la provenance du modèle. Les tests automatiques habituels
restent sans dépendance à un serveur Ollama ; les sondes réelles sont explicites.

Contrôle d'intégration supplémentaire : route multipart via FastAPI TestClient,
worker subprocess réel et Ollama réel, HTTP 200 et `Cache-Control: no-store` en
12,834 s ; négation/souhait conformes. Rapport :
`experiments/hybrid-api-validation.json`. Cela vérifie la route et l'isolation
du traitement, sans lancer de serveur TCP ni valider le navigateur Swagger.

La validation complète de phase reste conditionnée à un corpus indépendant plus
représentatif et à la résolution ou au traitement explicite des ambiguïtés. ESCO,
retrieval et scoring n'ont pas été commencés pendant cette validation.

Extension profil : `experiments/profile-pipeline-baseline.json` mesure le pipeline enrichi sur le même corpus synthétique de développement. Les métriques mentions/rubriques ne valident pas l'exactitude des nouveaux champs identité/organisations/regroupements. Ceux-ci disposent de tests ciblés ; une évaluation indépendante par champ et relations reste nécessaire avant comparaison avec un NLP/LLM.

Aucun benchmark IA ni gain mesuré en phase 0. Un premier microbenchmark documentaire déterministe est désormais exécuté sur 7 PDF synthétiques de développement : mentions, classement de passages, qualité textuelle, fidélité des preuves et latences répétées. Résultats bruts : `experiments/document-baseline.json` ; protocole et limites : DOCUMENT_PIPELINE.md. Ce corpus ne remplace pas les partitions indépendantes prévues ci-dessous.

## Données et protocole
CV synthétiques/anonymisés et offres exploitables avec provenance/licence. Annoter exigences, compétences normalisées, extraits et pertinence des correspondances ; conserver les désaccords et règles d'annotation. Séparer train/développement/test par candidat et offre, puis dédoublonner avant partition pour prévenir les fuites. Ne pas ajuster prompts ou poids sur le test final.

## Comparaisons contrôlées
- Retrieval : mots-clés exacts, BM25, dense, hybride, hybride + reranking.
- Architecture : LLM unique, RAG simple, multi-agents.
- Optimisation : baseline, cache, routing, parallélisme, combinaison.

Garder corpus, requêtes, matériel et budgets comparables ; figer versions de modèles, prompts, paramètres, seeds et commit. Mesurer froid/chaud séparément ; plusieurs répétitions et dispersion, coûts fondés sur usage réellement observé et tarifs datés.

## Métriques
Extraction/classification : précision, rappel, F1 et macro-F1. Retrieval : Recall@K et MRR avec K annoncé. Système : P50/P95, tokens, coût par analyse, cache hit rate, workflow success rate ; rapporter taille d'échantillon et échecs. Scoring : cas limites, valeurs absentes, non-double-comptage et obligations affichées séparément.

Un manifeste d'expérience doit conserver configuration, identifiants de partition, environnement, résultats bruts et commande reproductible. Aucun gain ne sera annoncé sans baseline et mesure réelle. Seuils d'acceptation à fixer sur le jeu de développement avant le test final.
