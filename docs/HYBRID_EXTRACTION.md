# Comprendre l’extraction hybride

## Version actuelle 3.0 — révision sémantique, 30 novembre 2026

Le LLM propose maintenant des `regions` (lignes ordonnées, catégorie, titres et clé
d'entrée) et des faits cités. Le prompt v6 donne un exemple générique de changement
de rubrique. Les catégories par règles ne sont plus envoyées comme indications au
modèle : l'essai initial montrait qu'elles pouvaient être simplement recopiées.
La géométrie et l'ordre des lignes sont conservés. Une seule requête de génération
par CV ; aucun agent supplémentaire ni fine-tuning.

`reconciliation.py` contrôle les affectations et révise les hypothèses faibles.
Les conflits avec les titres explicites, les mélanges de colonnes ou les fusions
non justifiées restent visibles dans `decisions`. Les citations exactes restent
obligatoires. Le profil principal peut donc changer ; sa baseline est conservée
dans des champs séparés. Voir RESUME_PROFILE.md pour la politique détaillée.

`hybrid.usage` conserve les compteurs Ollama disponibles : `prompt_eval_count`,
`eval_count`, `total_duration` et `load_duration` (durées en nanosecondes). Un champ
absent reste null. Ces mesures ne suffisent pas à revendiquer un gain de tokens ou
de latence sans expérience comparative contrôlée.

Contrat public : [hybrid-report-v3.schema.json](schemas/hybrid-report-v3.schema.json).
Le plan révisé est transmis en mémoire au pipeline, puis exposé dans `structure` ;
il n'est pas dupliqué dans le rapport hybride sérialisé. Le profil principal utilise
le schéma 3.0, la baseline reste disponible dans la réponse.

Depuis `backend`, pour tester explicitement le serveur local et son modèle installé :

```powershell
uv run --locked python -m scripts.validate_semantic_extraction --model qwen3:4b-instruct --output ../.runtime/validation-semantique.json
```

Ce validateur utilise deux PDF synthétiques et échoue si une attente n'est pas
satisfaite. Le fichier de sortie doit être inexistant. Il ne télécharge aucun modèle.
Les sections suivantes conservent les résultats et le fonctionnement des versions antérieures.

## Hiérarchie commune — version 2.0 (historique)

Le pipeline construit d'abord le plan documentaire à partir de la disposition.
Ollama reçoit ce plan compact : ordre de lecture, indices de colonnes, rubriques,
identifiants d'entrée et zones candidates d'en-tête. Ce sont des indices heuristiques,
pas de nouvelles preuves. Aucun modèle d'attention supplémentaire n'est installé.

La sortie publique comporte **une rubrique par catégorie** dans `hybrid.sections`.
Ses `entries` conservent séparément les faits de chaque projet, emploi ou diplôme.
Une citation située dans une entrée identifiée est rattachée à cette entrée ; une
citation qui en traverse plusieurs n'est attribuée à aucune entrée arbitraire.
Les catégories connues du plan priment sur les catégories proposées par le modèle ;
un nom cité dans Références ne devient ainsi pas une identité candidate. Le plan
peut toutefois lui-même être erroné : toutes ces relations restent à relire.

`sections[].facts` reste un index plat de compatibilité, **pas** une liste de
compétences à attribuer à tous les projets. Utiliser `sections[].entries[].facts`
pour les associations. `value_method=explicit_label_removed` signale la suppression
déterministe d'un préfixe tel que `Projet :` dans une valeur ; la citation est inchangée.
Contrat courant : [hybrid-report-v2.schema.json](schemas/hybrid-report-v2.schema.json),
prompt `hybrid-v3`. Les schémas précédents restent archivés.

Validation réelle finale : **3/3 sondes synthétiques conformes** (intentions,
candidat/référent, deux projets avec technologies distinctes), voir
`experiments/hybrid-hierarchy-validation-final.json`. Cette réussite ciblée ne
remplace pas l'évaluation indépendante prévue. Le modèle utilisé reste explicitement
`qwen3:4b-instruct`, pas le tag par défaut `qwen3:4b`.

## Résultat réel du 29 novembre 2026

La validation a réutilisé le modèle déjà installé `qwen3:4b-instruct` avec Ollama
0.32.15 dans un conteneur local temporaire, GPU activé, poids existants en lecture
seule. Le tag et le digest figurent dans `experiments/hybrid-validation-after.json`.
Le défaut reste `qwen3:4b` : les deux tags ne sont pas assimilés. Le couple prévu
par Compose (Ollama 0.13.0 / `qwen3:4b`) n'a pas été validé lors de cette session.

Premier essai : grammaire JSON refusée par Ollama (bornes imbriquées trop complexes).
Le schéma de génération v2 omet désormais `maxLength` et `maxItems` ; le contrat
Pydantic strict les contrôle toujours sur la réponse, avec les plafonds de tokens,
octets et délai existants. Aucune sortie invalide n'est acceptée pour contourner l'erreur.

Après correction : négation/souhait et candidat/référent conformes, mais les deux
projets du troisième cas sont fusionnés. **2/3 sondes réussies ne valident pas la
qualité générale de l'extraction.** La baseline reste conservée, les relations
restent à relire. Durées observées : 73,950 / 10,875 / 13,178 secondes, une seule
exécution par cas, avec chargement à la demande ; ce ne sont pas des percentiles.
Le prompt n'a pas été ajusté pour masquer le défaut sémantique observé.

Depuis `backend`, avec le serveur local et le modèle indiqué disponibles :
`uv run --locked python -m scripts.validate_hybrid --model qwen3:4b-instruct --output ../.runtime/validation-hybride.json`.
Le fichier doit être inexistant ; un contrôle raté donne un code de sortie 1.

Le mode `hybrid` ajoute spaCy et un LLM local au pipeline existant. Le modèle choisi est
`qwen3:4b` via Ollama : poids quantifiés d’environ 2,5 Go, licence Apache 2.0,
multilingue, exécution locale sans facturation par requête. La RAM, le GPU et
l’électricité restent nécessaires. Ce choix doit être évalué sur nos CV ; les benchmarks
généraux du fournisseur ne prouvent pas sa qualité sur cette tâche.

Sources : [modèle Ollama](https://ollama.com/library/qwen3:4b),
[fiche Qwen](https://huggingface.co/Qwen/Qwen3-4B),
[JSON structuré Ollama](https://docs.ollama.com/capabilities/structured-outputs),
[modèles français spaCy](https://spacy.io/models/fr/).

## Les six étapes

| Étape | Ce que fait le code | Ce qu’elle ne garantit pas |
| --- | --- | --- |
| PDF parsing | PyMuPDF conserve texte, pages, blocs, coordonnées et liens | Pas d’OCR pour les scans ; ordre de lecture parfois imparfait |
| Regex et règles | Contacts, dates, technologies connues, premières rubriques | Ne comprend pas toutes les formulations |
| NER | `fr_core_news_sm` propose personnes, organisations, lieux et autres entités | Modèle général français, pas entraîné sur nos CV ; pas un détecteur exhaustif de compétences |
| LLM | Qwen regroupe emplois, projets, formations et interprète leur contenu à partir des blocs et des indices NER | Les relations et intentions peuvent être incorrectes |
| Pydantic | Contrat strict : champs, types, catégories autorisées, tailles limitées | Un JSON conforme peut contenir une erreur factuelle |
| Vérification déterministe | Vérifie bloc, citation exacte et valeur littéralement présente dans la citation ; calcule les offsets | Une citation réelle peut être attribuée au mauvais projet/personnage |

Exemple : « Je souhaite apprendre Rust » peut donner `value: "Rust"` et
`assertion: "desired"`. Cela doit rester distinct d’une technologie utilisée dans un
projet. L’assertion est une interprétation du modèle, à contrôler : le vérificateur
ne transforme jamais cette sortie en preuve automatique de maîtrise.

## Où lire les résultats

- `document` : texte source et blocs.
- `quality` : état du texte, notamment pages vides ou trop pauvres.
- `profile` : baseline déterministe existante, contacts inclus.
- `hybrid.entities` : indices NER avec sources.
- `hybrid.sections` : rubriques sémantiques ; chaque emploi/projet/diplôme peut avoir son propre groupe.
- `hybrid.sections[].facts` : valeur, type, intention, citation et offsets vérifiés.
  `context` conserve le bloc entier pour ne pas perdre une négation hors de la citation.
- `hybrid.rejected_fact_count` : propositions rejetées faute de preuve exacte.
- `hybrid.status` et `warnings` : résultat disponible, modèle indisponible ou entrée trop longue.

Le `profile` reste la baseline : les propositions du LLM ne l’écrasent pas. Les
consommateurs futurs devront choisir les faits revus avant la normalisation ESCO.
Une entrée manquante n’indique pas une compétence absente. Les informations non
classées restent accessibles dans le texte original.

## Lancer et tester

Depuis la racine, avec Docker Desktop démarré :

```powershell
docker compose --profile hybrid -f compose.yaml -f compose.gpu.yaml up --build -d --wait backend ollama
docker compose exec ollama ollama pull qwen3:4b
```

Le second appel télécharge une seule fois les poids dans le volume `ollama_data`.
Le fichier `compose.gpu.yaml` active la carte NVIDIA si Docker/WSL2 la prend en charge.
Pour le CPU, omettre les deux arguments `-f` ; le traitement peut être plus lent.
Les dépendances NER et leur modèle français sont verrouillés dans `backend/uv.lock` et
installés dans l’image backend. Aucun téléchargement de modèle n’a lieu lors d’un upload.

1. Ouvrir http://127.0.0.1:8000/docs.
2. Ouvrir `POST /api/v1/documents/analyze`, puis **Try it out**.
3. Choisir `mode=hybrid`, sélectionner un PDF, puis **Execute**.
4. Lire `hybrid.status`, puis `hybrid.sections`, leurs citations et les avertissements.
5. Comparer avec le même fichier en `mode=rules` et avec le PDF visible à l’écran.

Avec le backend exécuté directement sous Windows et Ollama publié par Docker :

```powershell
cd backend
uv sync --locked
uv run --locked python -m app.documents ../.runtime/cv-profil-synthetique.pdf --hybrid --output ../.runtime/hybrid-result.json
```

L’export refuse d’écraser un fichier. `OLLAMA_URL` vaut localement
`http://127.0.0.1:11434`, tandis que Compose utilise `http://ollama:11434`.
Ces deux destinations sont les seules acceptées. Aucun proxy d’environnement ou
redirect HTTP n’est suivi. Aucun fournisseur OpenAI n’est intégré dans ce mode.

## Limites et efficacité

- Mode `rules` par défaut : aucun chargement NER et aucun appel Ollama.
- Mode `hybrid` explicite : une passe NER par blocs, puis un appel LLM par CV.
- NER chargé dans le processus isolé pour chaque document ; coût de démarrage assumé
  pour conserver l’isolation. Ollama garde les poids chargés cinq minutes.
- Entrée hybride limitée à 12 000 caractères : les documents plus longs restent
  analysés par règles avec `input_too_long`, sans troncature silencieuse.
- Contexte Ollama 16 384 tokens et sortie limitée à 6 000 tokens ; une sortie
  interrompue est refusée. Le budget caractères est une approximation, pas un compteur de tokens.
- Une seule génération simultanée côté Ollama. Le délai total API vaut 180 secondes
  par défaut, réglable via `HYBRID_TIMEOUT_SECONDS` (maximum 600).
- Si Ollama/NER est indisponible, le JSON conserve la baseline et signale
  `hybrid.status=unavailable`. Si le processus complet dépasse son délai, l’API renvoie 504.
- Le worker arrêté ne garantit pas l’arrêt immédiat du calcul déjà lancé dans Ollama.
- Les scans, le NER multilingue et le découpage sémantique de très longs CV restent à développer.

## Comment mesurer les progrès

Les tests automatiques vérifient les contrats, citations falsifiées, mauvaises valeurs,
blocs inexistants, citations ambiguës, intentions conservées, indisponibilités,
limites, requêtes Ollama et spans du vrai NER. Ils ne mesurent pas à eux seuls la
précision du LLM.

`uv run --locked python -m scripts.check_hybrid_api` effectue un upload réel d’un
CV synthétique et affiche les compteurs, avertissements et la durée. Il échoue si
le modèle n’a pas fourni de rubriques vérifiées. C’est un test de fonctionnement,
pas un benchmark de précision. Le contrat de sortie est publié dans
`docs/schemas/hybrid-report-v1.schema.json`.

Construire ensuite un petit jeu annoté de CV synthétiques variés : une/deux colonnes,
rubriques inhabituelles, projets multiples, négations, formation en cours, références.
Pour chaque fait attendu, noter valeur, rubrique, groupe, intention et citation.
Séparer les exemples servant à ajuster le prompt des exemples de test final.
Comparer règles et hybride avec précision/rappel par champ, exactitude des regroupements
et intentions, taux de rejet des preuves, latences à froid/à chaud, échecs et mémoire.
Ne pas réutiliser le benchmark des règles comme mesure de qualité sémantique du LLM.

## Ollama dans le groupe Docker CareerMatch — 30 novembre 2026

Sur cette machine, démarrer Docker Desktop puis, depuis la racine du dépôt :

```powershell
docker compose -f compose.yaml -f compose.gpu.yaml -f compose.models-local.yaml --profile hybrid up -d --no-deps ollama
docker compose --profile hybrid exec ollama ollama run qwen3:4b-instruct
```

Le service appartient au projet `careermatch`, avec un conteneur dédié. Le backend
Docker utilise `http://ollama:11434` ; le CLI Windows utilise
`http://127.0.0.1:11434`. L'image Ollama 0.32.15 est fixée par digest.
L'override `compose.models-local.yaml` réutilise le volume externe préexistant
`deploy_ollama_storage` en lecture seule : aucun téléchargement ni déplacement
des poids. Cet override est spécifique à cette machine et ne permet pas de
modifier/télécharger les modèles. Sans cet override, Compose utilise son volume
propre `ollama_data`, initialement sans modèles. `compose.gpu.yaml` requiert le
support NVIDIA de Docker Desktop/WSL2. Conserver les trois fichiers dans les
commandes `up` suivantes sur cette machine pour préserver cette configuration.

L'ancien conteneur `careermatch-validation-ollama` est conservé arrêté. Ne pas
le démarrer en même temps : il utilise également le port 11434.

Contrôle du 30 novembre : conteneur sain, modèles visibles depuis le backend,
GPU accessible. Les sondes de génération ont dépassé 180 s puis 60 s au chargement ;
la génération dans ce nouveau conteneur reste à diagnostiquer/valider.
