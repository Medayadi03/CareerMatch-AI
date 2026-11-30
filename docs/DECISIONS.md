# Décisions d'architecture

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

## 30 novembre 2026 — Regrouper Ollama dans Docker Compose CareerMatch

À la demande de l'utilisateur, Ollama rejoint le projet Compose `careermatch`.
Un conteneur dédié préserve son cycle de vie, ses dépendances et l'accès GPU ;
il partage le réseau `access` avec le backend. L'image déjà utilisée (0.32.15)
est fixée par digest au lieu d'introduire la version 0.13.0 précédemment prévue.
Un override explicite propre à cette machine monte les modèles existants en
lecture seule. Les autres services et les données existantes sont préservés.
Le regroupement ne modifie pas la qualité sémantique du modèle.
