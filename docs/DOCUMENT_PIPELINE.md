# Atelier 2 — du texte du CV à une structure vérifiable

Extension ultérieure disponible : le même pipeline est accessible par upload FastAPI/Swagger, avec limites HTTP et subprocess. Voir [TEST_PDF_API.md](TEST_PDF_API.md). Les mentions « pas d'endpoint HTTP » de cet atelier décrivent sa livraison initiale.

## Ce qui est livré
Quatre sous-étapes locales : extraction du texte, contrôle de qualité, structuration par règles, tests et mesures. C'est une **baseline**, pas un système universel de compréhension de CV. Aucun LLM, OCR, ESCO, stockage ou endpoint HTTP n'a été ajouté. La structure décrit des passages de rubriques et des mentions de technologies ; elle ne reconstruit pas encore des entités complètes « emploi / employeur / dates ».

```text
PDF
 └─ parser.py : pages et blocs, texte source préservé
     └─ quality.py : mesures et décision ready / review / unusable
         ├─ unusable : structure = null, extraction_status = blocked
         └─ texte disponible : structured.py
             └─ passages classés + mentions + preuves vérifiées
                 extraction_status = review_required
```

## 1. Extraction du texte : conserver ce que le PDF contient
Le parser existant appelle PyMuPDF une seule fois par page pour les blocs textuels, conserve leurs coordonnées et numéros de page, et borne taille/pages/caractères. Deux tests supplémentaires couvrent les pages tournées et un même texte répété sur plusieurs pages : les références doivent rester distinctes.

Nous ne réécrivons pas le texte et ne supprimons pas les caractères suspects. Les espaces et retours de ligne constituent une partie des références utilisées ensuite. Sans cette conservation, une citation pourrait ne plus correspondre à sa source. Le tri géométrique n'est toujours pas une résolution complète des colonnes.

**À comprendre :** extraire du texte ne signifie pas comprendre sa signification. Un nom de technologie peut se trouver dans une liste, une expérience, un objectif futur ou une négation.

## 2. Contrôle de qualité : mesurer avant de décider
`assess_quality(document, policy)` calcule par page : caractères totaux, caractères alphanumériques, caractères de remplacement `U+FFFD` et caractères non imprimables autres que les espaces. Aucun score de confiance arbitraire n'est produit.

| Signal | Interprétation et action |
| --- | --- |
| Page vide | `empty_page` ; conserver la page, demander une revue |
| Moins de 40 caractères alphanumériques | `sparse_text` ; seuil initial configurable dans QualityPolicy |
| Caractère de remplacement ou de contrôle | Signaler une possible dégradation, conserver le texte original |
| PDF réparé par le moteur | Revue nécessaire, car le fichier d'entrée avait une anomalie |
| Aucun caractère alphanumérique dans le document | `unusable` ; ne pas produire une fausse structure vide « réussie » |

`ready` signifie uniquement « aucun des signaux contrôlés n'a été détecté ». Cela ne certifie ni la qualité OCR, ni la bonne lecture des colonnes, ni la vérité des informations. Un CV très court peut être légitime et recevoir `review`. Le seuil de 40 n'a pas été optimisé sur un corpus réel.

**Exercice :** dans un terminal Python, créer `QualityPolicy(min_alphanumeric_per_page=5)` et comparer un texte de cinq caractères à la politique par défaut. Le test `test_quality_policy_boundary` montre le comportement à la frontière du seuil.

## 3. Extraction structurée : des règles explicites et des preuves
Le module `structured.py` utilise deux mécanismes indépendants :

1. Il lit les lignes dans l'ordre et reconnaît des titres FR/EN : Compétences/Skills, Expériences/Work experience, Formation/Education, Projets/Projects. Les accents et la casse sont normalisés **pour reconnaître le titre uniquement**. « Compétences : Python, SQL » fonctionne aussi sur une seule ligne.
2. Il repère les mentions d'un petit lexique versionné de technologies avec des frontières de mots. `JavaScript` ne produit pas une fausse mention de `Java`, et `NoSQL` ne produit pas `SQL`. Ce lexique est une baseline locale, pas ESCO.

Chaque ligne utile devient un passage avec `section = skills | experience | education | projects | unclassified`. Les lignes non reconnues restent visibles. Une nouvelle page réinitialise la rubrique par prudence ; une expérience continuée sur deux pages pourra donc demander une revue. Des titres inconnus et certaines mises en page peuvent être mal classés. Une ligne n'est pas nécessairement une expérience entière.

Chaque preuve contient :

```json
{
  "page": 1,
  "block_id": "p1-b1",
  "start": 8,
  "end": 14,
  "quote": "Python"
}
```

Les offsets sont des indices de caractères Python dans **le texte du bloc**, début inclus et fin exclue. Ils ne désignent ni des octets PDF ni une position dans le texte global. `validate_evidence` vérifie l'identité du document et l'égalité `texte_du_bloc[start:end] == quote`. Un test remplace volontairement « Python » par « Expert Python » : la validation doit échouer.

Une mention conserve aussi sa ligne de contexte et `interpretation = mention_only`. « Je ne connais pas Docker » produit une mention de Docker avec cette phrase comme contexte, **jamais une compétence acquise**. Le système ne déduit pas les négations, l'ancienneté, les niveaux ou les dates. Toutes les structures restent `review_required`, même si la qualité textuelle est `ready`.

**À comprendre :** Pydantic vérifie la forme, la validation de preuve vérifie l'ancrage dans le texte, et une future extraction sémantique devra vérifier le sens. Ce sont trois garanties différentes.

## 4. Tests et mesures : deux objectifs distincts
Les tests vérifient les contrats : offsets, citations, pages, erreurs, limites, caractères suspects, blocage du vide, rubriques françaises/anglaises, technologies avec ponctuation, négations conservées, CLI et formules des métriques.

Le benchmark génère **7 PDF synthétiques** avec annotations explicites : français, anglais, absence de titre, négation, page vide, document partiel et rubrique/technologie non reconnues. Ces données sont un corpus de développement connu, pas un jeu d'évaluation indépendant. Le cas « Selected work » avec Rust expose une limite au lieu de supposer une couverture parfaite.

Commande depuis `backend` :

```powershell
uv run --locked python -m scripts.benchmark_documents --runs 20
```

Une exécution de chauffe par document, puis 20 répétitions : 140 échantillons par étape. Les latences comprennent parsing et analyse en mémoire, excluent génération PDF, imports, lecture disque et sérialisation JSON. P50/P95 utilisent la méthode du rang supérieur (`ceil(n × p / 100)`). Les résultats bruts, versions, empreintes du corpus et du code, commit et état modifié sont enregistrables pour comparaison.

La précision mesure les prédictions correctes parmi celles produites ; le rappel mesure les éléments trouvés parmi ceux attendus ; F1 combine les deux. Pour les passages, l'unité est le couple `(rubrique, citation exacte)` ; pour les mentions, l'ensemble des technologies par document. Les répétitions temporelles n'augmentent pas artificiellement la taille de l'évaluation qualité : elle reste de sept documents.

Résultat réellement observé dans [document-baseline.json](../experiments/document-baseline.json) :

| Mesure | Résultat |
| --- | --- |
| Parsing P50 / P95 | 1,060 / 1,431 ms |
| Qualité + structuration P50 / P95 | 0,084 / 0,173 ms |
| Total P50 / P95 | 1,168 / 1,544 ms |
| Mentions : précision / rappel / F1 | 100 % / 92,86 % / 96,30 % |
| Passages classés : précision / rappel / F1 | 84,62 % / 91,67 % / 88 % |
| Fidélité des citations au texte source | 100 % sur ce corpus |
| Statut qualité et texte normalisé attendus | 7/7 documents |

Ces chiffres ne prouvent pas une qualité équivalente sur de vrais CV. Pas de mesure mémoire native, de corpus complexe multicolonne, de modèle alternatif ou de gain d'optimisation à annoncer. Le système manque Rust et ne reconnaît pas « Selected work » ; les résultats détaillés le montrent. Une future comparaison devra conserver ce corpus comme développement et ajouter un jeu indépendant.

## Manipuler le pipeline toi-même
Depuis `backend`, avec le PDF synthétique de l'atelier 1 :

```powershell
uv run --locked python -m app.documents ../.runtime/cv-synthetique.pdf
uv run --locked python -m app.documents ../.runtime/cv-synthetique.pdf --analyze
uv run --locked pytest -q
```

Si uv n'est pas dans PATH, remplacer `uv run --locked python` par `.\.venv\Scripts\python.exe` après synchronisation des dépendances.

La première commande retourne le document brut ; la seconde ajoute `quality`, `structure` et `extraction_status`. La sortie JSON contient le texte du document, donc ne pas la publier si le CV est personnel. Aucune persistance automatique.

Pour vérifier ta compréhension :
1. Retrouve un passage dans `structure.passages`, puis son `block_id` dans `document.pages`.
2. Vérifie que ses indices restituent exactement la citation.
3. Observe que FastAPI peut être mentionné dans plusieurs rubriques : cela ne justifie pas de compter plusieurs compétences différentes.
4. Compare un document sans texte et un document court : pourquoi le premier est-il bloqué et le second seulement signalé ?
5. Regarde le cas Rust du benchmark : quelle partie faut-il améliorer, le parser PDF ou le lexique ?

## Ce qui reste à développer
Entités complètes de profil (employeur, intitulé, dates, diplôme), résolution sémantique des négations et objectifs, layouts complexes, OCR, évaluation indépendante et isolation temps/mémoire avant exposition HTTP. Cette livraison fournit une première extraction structurée vérifiable, pas l'achèvement de toute l'analyse métier du CV.
