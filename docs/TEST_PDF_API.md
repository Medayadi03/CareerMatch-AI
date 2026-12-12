# Tester un CV PDF depuis FastAPI


> Depuis les comptes (docs/AUTH.md), toute route métier exige une session : dans Swagger, exécuter d’abord `POST /api/v1/auth/signup` (ou `/login`) ; le navigateur garde le cookie pour les appels suivants.

## Deux résultats pour un même CV (recommandé)

Il y a deux routes, avec chacune un rôle :

| Route | Rôle |
|---|---|
| **POST /api/v1/cv/extract** | **Résultat clair** : le CV tel qu'il se lit, sections dans l'ordre. Chaque expérience, projet ou formation forme un seul objet : `title`, `organization`, `location`, `dates {text, start, end}`, `description` (une phrase par puce) et `technologies` (liste). Les compétences sont regroupées par catégorie. |
| **GET /api/v1/cv/{document_id}/details** | **Vérification (backend)** de la même analyse. Sans `ref`, la route donne chaque section avec ses lignes sources et la trace du modèle. Avec `ref` (par exemple `experience.0`, `skills.3`, `candidate` ou `section.2`), elle donne la valeur complète, l'origine de chaque champ (`llm` vérifié dans la source ou `rule`), les lignes sources (texte, page, bbox, police, gras, colonne) et les valeurs rejetées de la section. |

Parcours :

1. Exécuter `/cv/extract` avec le PDF.
2. Si un élément semble faux, copier son `ref` et le `document_id`, puis ouvrir `details_url`
   en ajoutant `?ref=<ref>`.

Les analyses sont gardées **en mémoire seulement** :

- au plus `RESULT_STORE_ENTRIES` analyses (16 par défaut), pendant
  `RESULT_STORE_TTL_SECONDS` (30 min par défaut) ;
- l'identifiant est aléatoire, pas l'empreinte du fichier ;
- un redémarrage efface tout ;
- `RESULT_STORE_ENTRIES=0` désactive les détails.

La route historique `/api/v1/documents/analyze` reste disponible.

## Analyser une offre

1. Dans Swagger, groupe **offers**, ouvrir **POST /api/v1/offers/extract**.
2. Choisir `source_type` :
   - **texte** : coller l'offre dans `text` et laisser `file` vide ;
   - **pdf** : choisir le fichier dans `file` et laisser `text` vide.
   - **image** : choisir la capture (PNG, JPEG ou WebP, par exemple une offre LinkedIn) dans
     `file` et laisser `text` vide. L'image est lue par OCR (environ 2 s, 0 token) ;
     `details_url` montre ensuite `ocr.mean_confidence` et `ocr.corrections`.

   Cliquer ensuite sur **Execute**. Le traitement est le même pour les deux types, et la
   réponse rappelle `source_type`.
3. Lire les six listes : `mandatory_skills`, `preferred_skills`, `project_technologies`,
   `education_requirements`, `responsibilities` et `deliverables` (`[]` si l'offre ne dit
   rien).
4. Pour comprendre une classification, ouvrir `details_url?ref=<compétence>` : la réponse donne
   la ligne source et la raison (par exemple `cue: serait un plus` ou `section: preferred`).

Voir OFFER_EXTRACTION.md.

## Comparer un CV et une offre

1. Analyser le CV avec `/cv/extract` et noter son `document_id`.
2. Analyser l'offre avec `/offers/extract` et noter son `offer_id`.
3. Dans le groupe **match**, appeler **POST /api/v1/match** avec ce corps :
   `{"cv_id": "<document_id>", "offer_id": "<offer_id>"}`.
   Ajouter `"review": false` pour obtenir le calcul sans avis LLM.
4. Lire dans la réponse :
   - `score` et ses deux composantes, `requirement_score` et `domain_alignment` ;
   - `domains` : les domaines de l'offre et ce que le candidat y a pratiqué ;
   - `skills` : l'état de chaque exigence, avec sa preuve dans le CV ;
   - `ats` : le filtre ATS v2 sur lequel l'avis s'appuie (éligibilité, scores littéral et
     normalisé, obligatoires trouvés) ;
   - `senior` : les signaux du recruteur par expérience ou projet (compétences de l'offre
     montrées, contribution, profondeur, résultats chiffrés), la cohérence et les liens ;
   - `review` : l'avis « recruteur senior » ; `review.eligibility` est recopié de l'ATS par
     le code.
5. `details_url` donne le rapport ATS complet, la fiche de faits envoyée au modèle et les
   phrases rejetées.

Voir MATCHING.md.

## Parcours dans Swagger
1. Ouvrir http://127.0.0.1:8000/docs.
2. Dans **documents**, ouvrir **POST /api/v1/documents/analyze**.
3. Cliquer sur **Try it out**, puis choisir un PDF dans le champ **file**.
4. Cliquer sur **Execute** et lire **Response body**.

Pour comparer sans utiliser de données personnelles, choisir `.runtime/cv-synthetique.pdf` créé lors de l'atelier 1. Si absent, depuis backend : `uv run --locked python scripts/create_sample_cv.py`.

## Lire la réponse
| Champ | Ce qu'il permet de vérifier |
| --- | --- |
| `document.pages[n].text` | Tout le texte extrait de cette page par le parser actuel |
| `document.pages[n].blocks` | Passages avec identifiants et coordonnées |
| `document.page_count` | Nombre de pages |
| `document.character_count` | Nombre de caractères conservés |
| `document.warnings` | Extraction partielle, vide ou PDF réparé |
| `quality` | Signaux de qualité du texte, sans garantie de vérité |
| `structure` | Passages classés et mentions de technologies avec preuves |
| `profile` | Identité, contacts, parcours académique, expériences, projets, associations et autres rubriques, avec sources et méthodes |
| `extraction_status` | Revue requise, ou blocage faute de texte exploitable |

Ouvrir le PDF à côté de Swagger et comparer chaque page à `document.pages`. Une mention dans `structure` ne prouve pas une compétence. La sortie ne contient pas « tout le PDF » : images, scans sans couche texte, pièces jointes, annotations, champs de formulaire et tableaux ne font pas l'objet d'une extraction dédiée. Le texte multicolonne peut avoir un ordre imparfait. Aucun OCR ni LLM ajouté.

Extension : les annotations de **liens URI** sont désormais extraites dans `document.pages[].links` et utilisées pour les contacts. Les autres annotations restent hors périmètre. Voir [RESUME_PROFILE.md](RESUME_PROFILE.md) et le CV synthétique complet `.runtime/cv-profil-synthetique.pdf` pour tester le nouveau champ `profile`.

## Ce que fait la route
`multipart/form-data → limites HTTP → UploadFile → sous-processus Python → parser → qualité/structure → JSON`

- La dépendance `python-multipart` décode le formulaire envoyé par Swagger ; FastAPI expose un champ de fichier avec `UploadFile`.
- Le corps est borné avant le décodage multipart, y compris lorsqu'il est envoyé par morceaux sans Content-Length. Une marge de 64 Kio couvre l'enveloppe multipart.
- Le type MIME est vérifié, puis le parser vérifie la signature et la validité du PDF. Le nom `.pdf` ne suffit pas.
- Le PDF est transmis au processus enfant par stdin, jamais par un chemin fourni par l'utilisateur. Le nom du fichier n'est ni enregistré ni utilisé pour construire un chemin.
- Le parent attend dans un thread dédié ; le parsing natif s'exécute dans un processus séparé. Un dépassement de délai tue le processus enfant et attend sa terminaison.
- Le résultat est validé par Pydantic et envoyé avec `Cache-Control: no-store`. Les messages natifs du parser ne sont pas renvoyés au client.
- Aucun enregistrement durable dans les bases ou dans le projet. Le framework peut utiliser un fichier temporaire pour les uploads, fermé après lecture. Le contenu est renvoyé à ton navigateur : ne pas partager le JSON d'un CV personnel.

## Limites par défaut
10 Mio par fichier, 20 pages, 200 000 caractères ; 30 secondes pour recevoir le corps et 15 secondes pour le processus d'analyse, démarrage compris. Deux requêtes d'analyse simultanées maximum par processus serveur ; les autres reçoivent 429.

Variables configurables : `PDF_MAX_BYTES`, `PDF_MAX_PAGES`, `PDF_MAX_CHARACTERS`, `PDF_TIMEOUT_SECONDS`, `UPLOAD_TIMEOUT_SECONDS`, `PDF_MAX_CONCURRENT` ; exemples dans `.env.example`. Docker Compose les transmet au backend. L'isolation par processus n'est pas un sandbox de sécurité et ne fixe pas une limite stricte de mémoire native. Usage local : l'API ne possède pas encore d'authentification et ne doit pas être exposée publiquement.

## Réponses attendues
| HTTP | Signification |
| --- | --- |
| 200 | Analyse effectuée ; lire les avertissements, même si le texte est vide |
| 408 | Réception du fichier trop lente |
| 413 | Corps, fichier, nombre de pages ou volume de texte trop important |
| 415 | Type de fichier non accepté |
| 422 | Fichier absent, vide, invalide ou protégé par mot de passe |
| 429 | Capacité d'analyse momentanément atteinte |
| 504 | Parsing interrompu après dépassement du délai |
| 500 / 503 | Échec interne ou lancement du parser indisponible, sans détails du document |

## Lancement et commande alternative
Depuis la racine :

```powershell
docker compose up --build -d --wait backend
```

Pour envoyer le fichier sans Swagger :

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/documents/analyze -F "file=@.runtime/cv-synthetique.pdf;type=application/pdf"
```

Si la route n'apparaît pas, reconstruire le backend et recharger `/docs`. Le frontend React n'a pas encore de bouton d'import ; le formulaire est disponible dans Swagger.

## Vérifications automatiques
`backend/tests/test_document_api.py` couvre un vrai upload avec subprocess, le schéma OpenAPI multipart, les fichiers invalides/vides/protégés, le type MIME, les limites de taille même sans Content-Length, le timeout réel du parser, CORS POST, les erreurs expurgées et la libération des places après rejet ou timeout. Les tests existants couvrent l'extraction et les scans synthétiques.

Référence : [fichiers envoyés avec FastAPI](https://fastapi.tiangolo.com/tutorial/request-files/).
