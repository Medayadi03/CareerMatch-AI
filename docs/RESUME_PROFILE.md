# Profil CV structuré — contrat et méthode d'extraction

## Objectif
Depuis le 30 novembre, le mode hybride produit un **profil consolidé** en version
3.0 : [resume-profile-v3.schema.json](schemas/resume-profile-v3.schema.json).
Les versions précédentes sont conservées pour les anciens résultats. Le mode règles
continue à fonctionner sans Ollama ; il utilise aussi le contrat 3.0.

### Révision sémantique et désaccords

Les lignes sont numérotées dans l'ordre de lecture (`p1-l1`, etc.). Pour une colonne,
lecture de haut en bas ; pour deux, première colonne puis seconde, dans chaque bande
délimitée par un texte pleine largeur. `ordered_text` expose ce texte lisible ; le
texte brut des blocs conserve son ordre et ses offsets pour vérifier les preuves.

Le LLM reçoit ces lignes ordonnées et la géométrie des pages, sans les catégories
heuristiques du premier passage pour limiter leur influence. Il propose des régions
avec catégorie, lignes, titres de rubrique et clé d'entrée. Une région est un ensemble
de lignes consécutives ; elle n'est pas une rubrique supplémentaire à afficher.
Les régions de même catégorie sont regroupées dans une seule rubrique publique.

Le résolveur peut accepter une nouvelle catégorie pour un groupe faiblement classé,
en conservant `review_required`. Il refuse les identifiants inexistants, les doublons,
le changement d'ordre, le mélange des colonnes, les fusions d'entrées explicitement
distinctes et l'attribution d'un référent à l'identité candidate. Les contradictions
avec un titre de rubrique explicite restent non résolues. Les lignes non couvertes
gardent leur classification initiale ; une proposition partielle unique d'une entrée
conserve son identifiant pour éviter de la scinder à cause d'un retour à la ligne.

Le profil consolidé est extrait de cette hiérarchie. Des faits LLM avec citations
vérifiées peuvent compléter un titre, une organisation ou une localisation manquante,
ainsi que des technologies absentes du lexique. Une valeur existante différente n'est
pas remplacée silencieusement : le désaccord est enregistré. Les intentions des
technologies indiquent `assertion_method=local_llm` et restent des interprétations ;
`mention_only` ne devient pas une preuve de maîtrise. Des intentions contradictoires
ne sont pas éliminées par la déduplication.

Lire `profile` / `structure` pour le résultat ; `baseline_profile` / `baseline_structure`
pour l'état initial, `hybrid.proposed_regions` pour les propositions et `hybrid.decisions`
pour les statuts `accepted`, `rejected`, `unresolved` et `retained` avec motifs.
`accepted` signifie que les contrôles structurels ont réussi, pas que le sens est
vérifié automatiquement. Un modèle indisponible laisse le profil initial intact.

Les détails ci-dessous décrivent également les règles de base conservées.

Transformer le document en données utilisables par les prochaines étapes, sans confondre une extraction de texte, une interprétation et une preuve. Le champ `profile` est un contrat versionné, défini dans `backend/app/documents/profile_models.py` et exporté dans [resume-profile-v3.schema.json](schemas/resume-profile-v3.schema.json). Les schémas 1.0 et 1.1 restent conservés comme historique.

## Disposition puis hiérarchie : fonctionnement actuel

Une seule commande `python -m app.documents CV.pdf --analyze` exécute :

1. Lecture du PDF avec blocs, lignes, positions, taille des caractères et gras.
2. Contrôle de lisibilité, puis étude géométrique : colonne unique ou deux colonnes
   présentant une séparation et un recouvrement vertical ; bandes de texte pleine largeur.
3. Construction d'un plan : une rubrique logique par catégorie, ses titres/sources,
   puis ses projets, emplois ou diplômes. Titres explicites, typographie et contexte
   signalent les frontières ; un simple retour à la ligne ou changement de bloc ne suffit pas.
4. Extraction des champs dans les entrées déjà identifiées. Les identifiants d'entrée
   sont communs à `structure.sections[].entries` et `profile.projects/experience/...`.

```text
projects (une rubrique)
  projects-1 : Atlas
    description et preuves
    technologies : Python, FastAPI
  projects-2 : Boreal
    description et preuves
    technologies : React
```

Lire `structure.layout.pages` pour l'ordre de lecture et les hypothèses de colonnes,
`structure.sections` pour la hiérarchie et `profile` pour les champs extraits.
`structure.passages` reste une liste de preuves avec `section_id`, `entry_id` et
`is_header` : la répétition d'une catégorie dans ces preuves n'est pas une nouvelle rubrique.
Chaque citation conserve ses offsets dans le bloc brut ; le texte brut n'est pas réordonné.

L'en-tête est une **zone candidate**, pas une preuve d'identité automatique. Les
champs explicites sont privilégiés ; les noms/titres non étiquetés restent heuristiques.
`identity.objectives` contient les ambitions et domaines ciblés, avec citations.
`identity.target_technologies` contient les technologies mentionnées dans ces objectifs,
jamais assimilées à de la maîtrise ou transférées aux projets. Les liens GitHub,
LinkedIn et portfolio restent dans `contacts`, avec leur association au candidat.
Les annotations PDF sont rapprochées des lignes, pas seulement des blocs.

Il ne s'agit pas d'un nouveau mécanisme d'attention neuronale entraîné : géométrie,
typographie et règles assurent la première étape ; Ollama peut interpréter le contexte
en mode hybride explicite. Aucun nouveau modèle ni service n'est nécessaire.

Limites : géométrie une/deux colonnes heuristique (pas une solution générale aux
tableaux, trois colonnes ou dispositions imbriquées), noms/intentions ambigus,
lexique de technologies limité, titres inconnus sans signal visuel. Les documents
anciens sans métadonnées de lignes gardent l'ordre des blocs et un avertissement.
La continuation d'une entrée n'est inférée entre pages que pour deux pages
successives à colonne unique ; toute extraction reste à relire.

Depuis le 29 novembre 2026, les technologies de chaque entrée incluent
`interpretation: "mention_only"` et `context` (la ligne complète avec ses offsets).
Une négation ou un souhait conserve ainsi son contexte ; les règles ne lui attribuent
pas automatiquement une intention sémantique. Les consommateurs du JSON doivent
prendre en charge la version courante 3.0 et ne pas transformer ces mentions en compétences acquises.
Régénération : `python -m scripts.export_profile_schema` depuis `backend`.

Le champ `profile` est produit localement par des règles et heuristiques. Depuis le
27 novembre 2026, le mode optionnel `hybrid` ajoute spaCy et Ollama dans un champ
séparé ; voir [l’extraction hybride](HYBRID_EXTRACTION.md). Les explications
ci-dessous décrivent la baseline, conservée pour comparer les résultats.

## Organisation des données
| Champ | Contenu |
| --- | --- |
| `identity.full_name`, `headline`, `location` | Nom, intitulé de profil et localisation lorsqu'ils peuvent être extraits |
| `identity.presentation` | Passages sous Profil, Présentation, About me, Summary… |
| `identity.study_level` | Mentions explicites telles que « 3e année », « M1 » ou « final year » |
| `identity.academic_years` | Année scolaire/universitaire explicitement désignée, sans déduction depuis l'année actuelle |
| `contacts` | Emails, téléphones, LinkedIn, GitHub, portfolio et autres sites ; association au candidat ou simple mention dans le document |
| `education` | Formations avec titre, établissement, localisation, dates brutes et description |
| `experience` | Expériences avec titre, employeur si explicite, dates et description |
| `projects` | Projets avec descriptions, mentions technologiques et liens textuels associés |
| `associations` | Vie associative/bénévolat : rôle, organisation, dates et description |
| `skills` | Passages de compétences préservés, y compris les termes absents du lexique technologique |
| `languages`, `certifications` | Passages de langues et certifications |
| `awards`, `publications`, `interests`, `references` | Rubriques supplémentaires reconnues |
| `unclassified` | Texte non classé, conservé pour revue et améliorations futures |

Les entrées formation/expérience/projet/association utilisent une structure commune `ResumeEntry`. Les champs inconnus restent `null`, les listes sans observation restent vides. Cela ne signifie pas que le candidat ne possède pas l'information ou la compétence : elle n'a pas été extraite.

## Ce que contient une valeur
Chaque `ProfileFact` contient une valeur, ses sources, la méthode utilisée et `review_required: true`. La méthode distingue `explicit_label` (ex. « Entreprise : … »), `pattern` (email/date), `section_context` (passage sous une rubrique) et `heuristic` (regroupement ou nom candidat en en-tête).

Exemple réel issu du CV synthétique :

```json
{
  "value": "Alex Exemple",
  "sources": [{
    "kind": "text", "page": 1, "reference_id": "p1-b1",
    "quote": "Alex Exemple", "start": 6, "end": 18
  }],
  "method": "explicit_label",
  "review_required": true
}
```

Pour un lien cliquable dont l'URL n'est pas affichée, la source est `kind: pdf_link`, avec un identifiant de lien et son URI. Les coordonnées sont conservées dans `document.pages[].links`. Les liens ne sont jamais visités. Seuls les schémas HTTP(S), mailto et tel sont retenus ; la classification LinkedIn/GitHub compare le nom d'hôte, et non une sous-chaîne arbitraire.

La validation vérifie que les citations et URI existent réellement dans le document. **Elle ne démontre pas que leur interprétation est correcte**, ni que les affirmations du CV sont vraies. Les champs restent à revoir.

## Comment le traitement fonctionne
1. **Parsing** : texte, blocs, coordonnées, pages et annotations de liens du PDF. Au plus 200 liens, avec URI de 2 048 caractères maximum ; dépassement signalé par `links_truncated`.
2. **Qualité** : le contrôle existant bloque la structuration s'il n'y a pas de texte exploitable. Un PDF avec seulement des liens reste ainsi visible dans `document`, sans profil complet fabriqué.
3. **Rubriques** : reconnaissance de titres FR/EN, accents/casse normalisés pour la comparaison seulement. Les majuscules d'un établissement ne suffisent plus à le sortir de sa rubrique. Une ligne « Technologies : … » à l'intérieur d'un projet/emploi conserve ce contexte.
4. **Contacts** : patterns sur le texte et extraction des annotations. Les dates comme 2020–2024 ne deviennent pas des téléphones. Les numéros nationaux nécessitent un libellé, sauf une ligne isolée au format `XX XXX XXX` dans une rubrique Contact. Cette exception reste heuristique et à relire ; aucune région téléphonique n'est supposée. Ces règles ne vérifient pas l'existence d'une boîte email, d'un numéro ou d'un compte.
5. **Regroupement** : titres reconnus, libellés, changements de blocs et indices lexicaux regroupent les entrées. Les liens et technologies textuels sont associés au passage concerné. Les cas ambigus restent explicitement heuristiques.
6. **Identité** : privilégier un libellé explicite ; à défaut, un nom peut être proposé à partir de la toute première ligne, sous conditions et avec avertissement. Aucun âge, sexe ou autre caractéristique sensible n'est déduit.
7. **Contrat et preuves** : sérialisation JSON et validation des références, tout en conservant le document brut, `structure` et `quality` pour l'inspection.

Les contacts et mentions technologiques sont indexés par bloc avant association, pour éviter de reparcourir toutes les mentions pour chaque ligne. Aucun gain de performance n'est affirmé sans comparaison contrôlée.

Le format compact `Developer - Entreprise fictive` peut séparer deux emplois dans
un même bloc PDF : le rôle initial et le séparateur espacé sont nécessaires ; les
puces et descriptions étiquetées sont exclues. Le titre et l'organisation restent
des hypothèses avec citations distinctes. Cette règle ne traite pas tous les formats.
`Selected work` est désormais une rubrique de projets reconnue. Les rubriques
inconnues et continuations sur une autre page restent des limites reproductibles,
voir [les résultats de validation](EVALUATION.md).

## Tester et exporter
Le backend expose toujours `POST /api/v1/documents/analyze` dans http://127.0.0.1:8000/docs. Inspecter désormais **`profile`**, en plus de `document`, `quality` et `structure`.

Un exemple complet est créé localement dans `.runtime/cv-profil-synthetique.pdf`. Son contenu est synthétique. Le générateur reproductible, depuis backend, est :

```powershell
uv run --locked python -m scripts.create_profile_sample
```

Le générateur refuse d'écraser un fichier existant. Pour sauvegarder l'analyse d'un CV dans un fichier JSON local :

```powershell
uv run --locked python -m app.documents ../.runtime/cv-profil-synthetique.pdf --analyze --output ../.runtime/mon-analyse.json
```

`--output` écrit uniquement sur demande explicite et refuse d'écraser un fichier existant. Le fichier contient l'analyse complète, avec son champ `profile`. Sans cette option, la CLI affiche le résultat ; l'API ne conserve pas durablement le CV. Ne pas versionner un export contenant des données personnelles.

## Pourquoi recommander une approche hybride NLP ?
Les formats email/URL sont adaptés aux règles. En revanche, reconnaître une présentation sans titre, distinguer école et employeur, relier une mission à la bonne expérience ou résoudre « je souhaite apprendre X » nécessite une analyse du contexte plus générale.

spaCy permet de combiner règles et reconnaissance statistique d'entités. Une entité PERSON ou ORG n'indique cependant pas, à elle seule, que cette personne est le candidat ou que cette organisation est son employeur. Il faut des données annotées et une logique de relations adaptée au CV. [Documentation officielle spaCy](https://spacy.io/usage/rule-based-matching/).

**Recommandation pour la prochaine itération :** conserver le parsing et les contacts déterministes, puis évaluer un modèle linguistique à sorties structurées pour les passages ambigus et leurs relations. Il devra remplir ce même schéma, citer les sources, laisser les champs inconnus à null et traiter le document comme des données non fiables. Un modèle local ou un fournisseur externe devra être choisi explicitement avant installation ou transmission de CV. Aucune transmission à un modèle externe n'a eu lieu.

Le choix doit être mesuré sur des CV synthétiques/anonymisés annotés et indépendants : précision/rappel par champ, regroupement des entrées, taux de valeurs non étayées, latence et coût. Ajouter spaCy seul n'est pas une garantie de compréhension sémantique. Un LLM ne garantit pas non plus l'absence d'erreurs.

## Limites à connaître
Validation actuelle : 63 tests réussis, Ruff/mypy réussis, upload Docker et export JSON vérifiés sur un CV synthétique complet. Le microbenchmark existant mesure 7 documents de développement (P50/P95 total 1,327/1,859 ms), mais n'évalue pas la précision de tous les nouveaux champs. Ces résultats ne démontrent pas la robustesse sur tous les CV.

- Regroupement heuristique : colonnes, rubriques originales, entrées continues sur plusieurs pages et descriptions longues peuvent être mal associés.
- Organisations et noms : les champs explicites sont privilégiés ; aucune reconnaissance statistique générale des entités n'est présente.
- Dates : années et intervalles sont conservés en texte ; pas de calcul de durée, de calendrier normalisé ni d'année d'étude déduite.
- Compétences et langues : les formulations et niveaux déclarés sont conservés ; pas de validation de maîtrise, de négation générale ni de normalisation ESCO.
- Liens cachés : récupérés avec preuve, mais leur association à un projet ou au candidat peut nécessiter une revue ; les liens de projet textuels sont rattachés par passage.
- OCR et vérification factuelle : non implémentés.

Exercice : modifie le titre « Parcours académique » dans un PDF synthétique en une formulation inconnue. Observe ce qui devient non classé. C'est précisément la différence entre une règle de reconnaissance et un modèle capable de généraliser, que nous devrons mesurer ensuite.
