# Décisions d'architecture

## ADR-022 — Site étudiant : React sans nouvelle dépendance, recherche d'offres par liens (4 décembre 2026)

**Demande.** L'utilisateur demande un site :

- une page d'accueil qui reçoit le CV ;
- un tableau de bord du CV ;
- un champ pour l'offre, avec l'état du CV face à l'offre, les corrections et des
  recommandations ;
- une barre de navigation qui regroupe les grandes sections ;
- une recherche d'offres simple sur LinkedIn et pfebooks.com.

Le connexion viendra plus tard.

**Décisions.**

1. **Frontend existant** (React 19, TypeScript, Vite), **aucune dépendance ajoutée**.
   - Navigation par ancre (`#accueil`, `#cv`, `#offre`, `#recherche`, `#coach`), sans
     routeur : cinq pages suffisent, dans l'esprit de l'ADR-005.
   - La page de statut de la phase 0 est remplacée ; l'état du serveur reste visible dans
     la barre de navigation.
2. **Aucune donnée personnelle stockée dans le navigateur.** Le CV vit en mémoire de la
   page et dans le magasin temporaire du backend ; fermer l'onglet l'oublie.
3. **Recherche d'offres = liens de recherche préremplis**, ouverts dans un nouvel onglet :
   - LinkedIn : `/jobs/search/?keywords=…&location=…` ;
   - pfebooks : `/stages/?search_keywords=…&search_location=…`, paramètres lus dans le
     formulaire public de la page.

   **Aucune collecte automatique** : le scraping LinkedIn non autorisé est exclu par
   AGENTS.md. Importer des offres demandera une API autorisée ou l'accord de la source.
4. **« Pourcentage d'acceptation » refusé dans l'interface.** Le site affiche un « score de
   correspondance » avec la mention « ce n'est pas une probabilité d'être recruté »
   (AGENTS.md).
5. **Recommandations sans conseil générique.** Chacune vient d'un fait calculé :
   - conseils de l'avis vérifié ;
   - terme de l'offre écrit autrement ;
   - expérience sans rôle, sans chiffre ou sans profondeur ;
   - compétences seulement déclarées ;
   - absence de lien GitHub ;
   - recommandations de l'ATS.
6. **Le coach IA** apparaît comme « planifié » ; il n'est pas implémenté.

**Complément (4 décembre 2026) : le site dans le conteneur du backend.** L'utilisateur
demande d'exécuter le site facilement, dans le même conteneur. Une étape de build Node est
ajoutée au Dockerfile du backend, et FastAPI sert `frontend/dist` sur `/` (`StaticFiles`,
déjà fourni par Starlette, aucune dépendance Python ajoutée). Aucun service supplémentaire
n'est créé : il n'y a pas de besoin opérationnel de séparer le site, et l'origine commune
évite CORS. Le serveur Vite reste l'outil de développement de l'interface.

**Inspiration.** Le site de référence (cs-enetcom.com) est une application JavaScript dont
le contenu n'a pas pu être lu (page de chargement seulement). Le thème sombre « tech » est
donc une création originale, à ajuster sur capture d'écran.

## ADR-021 — Recruteur senior connecté à l'ATS v2 (étape 10, 4 décembre 2026)

**Contexte.** Étape 10 de la feuille de route de l'utilisateur, validée par lui. L'avis
« recruteur » (`recruiter-v2`) ne voyait que le matcher. Il pouvait donc écrire
« éligible » sans connaître l'éligibilité ATS, et ignorait la contribution, la profondeur
et les résultats des projets (MATCHING_SPEC §3.3).

**Décisions.**

1. `/match` calcule l'ATS v2 sur le même CV et la même offre (0 token), puis les signaux
   senior (`app/matching/senior.py`, 0 token) **à partir des preuves de l'ATS**, sans
   nouvelle extraction.
2. La fiche de faits (`recruiter-v3`) reçoit l'éligibilité, les critères bloquants, les
   contraintes (non bloquantes), les scores de mots-clés, un fait `[preuve]` par expérience
   ou projet pertinent, la cohérence et les liens. Les critères de l'ATS remplacent les
   faits du matcher sur l'expérience et la formation : une seule source par fait.
3. `review.eligibility` est recopié par le code. Une phrase qui contredit l'éligibilité est
   rejetée (`contradicts_eligibility`).
4. Le contrôle de contradiction ne vise plus que les outils nommés **après** la négation :
   - avant cette correction, « Docker pratiqué, mais aucun résultat chiffré » était
     rejeté ;
   - l'exception « outil proche » reste calculée sur toute la phrase.
5. Un désaccord entre le matcher et l'ATS est affiché (`warnings`,
   `senior.disagreements`), jamais résolu en silence.

**Mesures** (5 CV × 5 offres synthétiques, qwen3:4b-instruct local) :

| | v2 (2 déc.) | v3 | v3 + négation |
|---|---|---|---|
| Points de l'avis conservés | 90,7 % | 97,0 % | 97,2 % |
| Rejets `contradicts_facts` | 7 | 11 | 0 |
| Rejets `contradicts_eligibility` | — | 1 | 3 |
| Avis complets | 22/25 | 21/25 | 19/25 |
| Tokens d'entrée / de sortie (moyenne) | 668 / 639 | 778 / 625 | 803 / 613 |

- **Avis de repli.** 5 des 6 avis de repli de la dernière campagne n'ont produit aucun
  token : le modèle n'a pas répondu, comme lors de l'instabilité d'Ollama déjà connue en
  phase 3. Le sixième a produit 1 726 tokens, ce qui évoque une réponse refusée par la
  validation. Ce point reste à étudier.
- **Bonne offre classée première : 3 CV sur 5, contre 4 sur 5 le 2 décembre.** Le matcher
  n'a pas changé. L'écart vient de l'extraction d'offre du 3 décembre : « réseaux TCP/IP »
  est désormais fusionné en TCP/IP, et la couverture « réseaux » par le domaine (0,8)
  disparaît pour le CV cybersécurité (43 → 29). Ce choix est à trancher avec l'utilisateur.
- **Désaccords matcher / ATS observés.**
  - SQL : l'ATS littéral le voit dans « SQL Server », le matcher ne déduit pas SQL de
    SQL Server.
  - REST : écrit dans une phrase ; l'ATS le trouve en mot entier, le matcher l'ignore
    volontairement en texte libre.
  - Git, un cas. Les deux lectures se défendent.
- **Limite.** Le contrôle d'éligibilité est volontairement prudent : « partiellement
  éligible » et « s'assurer qu'il est éligible » sont rejetés.

## ADR-020 — ATS v2 : deux indicateurs, éligibilité sur critères durs, entités d'offre (3 décembre 2026)

**Contexte.** L'utilisateur a soumis une feuille de route pour un ATS solide. La V1
présentait quatre défauts :

- un mot-clé obligatoire absent rejetait le CV ;
- un score unique mêlait mot exact et variante ;
- l'offre produisait des « compétences » qui n'en étaient pas (mots génériques,
  contraintes, livrables) ;
- le correcteur de langue donnait 8 faux positifs sur 10 CV synthétiques.

**Décisions.**

1. **Entités d'offre classées par le code.** Compétence, qualification, contrainte,
   verbe de mission, livrable, mot générique, fragment. Chaque règle vient d'une erreur
   observée sur `offer-eval-v2`. Les contraintes forment une liste à part, jamais comparée
   aux compétences.
2. **Normalisation unique** dans la taxonomie (`normalize_skill`), partagée par l'offre,
   l'ATS et le matching. Les exigences sont dédoublonnées sur le nom normalisé, et les
   formulations de l'offre sont conservées en `aliases`.
3. **ATS : deux indicateurs indépendants.** Le lexical correspond à ce que voit un filtre
   littéral, le normalisé à ce que voit un lecteur attentif. Aucun coefficient arbitraire
   « variante = 0,5 ». Seuls des mots entiers comptent.
4. **Éligibilité.** Seuls le niveau d'études, l'expérience datée et le niveau de langue
   déclaré peuvent rendre un CV `non_eligible`, et seulement sur un écart écrit. Une
   absence d'information donne `a_verifier`. Les contraintes sont affichées sans changer le
   statut.
5. **Preuves.** Chaque résultat référence les éléments du résultat CV (`skills[3]`,
   `experience[0]`) et leurs lignes PDF.
6. **Validation outillée** (`scripts/evaluate_ats.py`, `datasets/ats-eval-v1`). Les
   annotations actuelles sont marquées `assistant-draft` : une relecture humaine est
   requise avant d'annoncer une validation.

**Rejeté.**

- Un score ATS unique « prédictif » : les algorithmes commerciaux ne sont pas publics.
- La proximité entre familles (TensorFlow ≈ PyTorch) dans l'ATS : elle relève du recruteur
  senior.

**Conséquence.** Le format de réponse de `/api/v1/ats` change (`ats-v2`) ; aucun client
n'en dépend encore. Le recruteur senior recevra `keywords`, `eligibility` et leurs preuves.

## ADR-019 — Offres en image : OCR Tesseract local, avant le même traitement (3 décembre 2026)

**Contexte.** LinkedIn affiche souvent les offres sous forme d'image. Aucun moteur d'OCR ni
modèle de vision n'était installé. AGENTS.md classait l'OCR hors périmètre et demandait le
choix du mode d'exécution avant d'installer un modèle statistique.

**Choix de l'utilisateur (3 décembre 2026).** OCR **Tesseract** local (5.3.0, licence
Apache 2.0, données `fra` et `eng`), installé dans l'image Docker du backend. Option
écartée : un modèle de vision Ollama (par exemple qwen2.5vl:3b). Il coûte environ 1 000 à
1 500 tokens d'image par capture, se dispute 6 Go de VRAM avec qwen3:4b (timeouts déjà
observés) et peut réécrire le texte au lieu de le recopier.

**Fonctionnement.**

- L'image est une donnée non fiable. Décodage, pré-traitement (gris, agrandissement x2 sous
  1600 px de large) et Tesseract tournent dans un processus enfant, avec un délai maximal
  (30 s par défaut), une limite mémoire de 1,5 Gio sous Linux et une limite de 40
  mégapixels. Rien n'est écrit sur disque. Le format est vérifié par les octets magiques
  (PNG, JPEG, WebP).
- Post-correction déterministe :
  - une puce mal lue (« + », « * », « e ») est normalisée ;
  - une confusion classique (l/I, 0/O, 1/l, rn/m, 5/S) n'est corrigée que si elle redonne
    une technologie du lexique ; les mots ordinaires ne sont jamais modifiés ;
  - chaque correction est tracée dans `details.ocr.corrections`.
- Le texte passe ensuite **exactement** dans le traitement des offres texte. L'OCR coûte
  0 token.
- Une confiance OCR moyenne inférieure à 75/100, ou des lignes peu lisibles, produisent un
  avertissement dans le résultat.

**Limites.** Une photo floue, inclinée ou à faible contraste est mal lue ; une capture
d'écran nette convient. Les accents peuvent tomber (« Maîtrise » lu « Maitrise »). La mise
en page à plusieurs colonnes n'est pas reconstruite.

## ADR-018 — ATS déterministe, orthographe par pyspellchecker (2 décembre 2026)

Contexte : l'étudiant découpe l'évaluation en trois volets (ATS, recruteur senior, coach IA)
et commence par l'ATS. Il demande aussi les fautes de langue et l'écriture correcte des
technologies.

Décision : l'ATS est entièrement déterministe (0 token). Il couvre la lisibilité, les
mots-clés littéraux (exact, variante, absent), les critères éliminatoires avec
`not_applicable`, les fautes de langue et l'écriture des technologies. L'orthographe repose sur
`pyspellchecker` 0.8.3 (MIT, dictionnaires français et anglais, aucun modèle).

Alternatives écartées :

- LanguageTool : grammaire en plus, mais un serveur Java supplémentaire ; option future ;
- vérification par LLM : coût en tokens, et des corrections inventées possibles ;
- Hunspell : installation native difficile sous Windows.

Conséquence : l'image backend doit être reconstruite une fois.

## ADR-017 — Matching déterministe, puis un seul appel « recruteur » vérifié (2 décembre 2026)

Contexte : la stratégie de l'étudiant est « domaines de l'offre → domaines du candidat → usage
des technologies dans les projets », avec un objectif de peu de tokens et d'une évaluation
solide.

Décision :

- couverture, domaines et score calculés par le code, avec une taxonomie versionnée
  (`skills-v2`) ;
- score = 80 % exigences + 20 % alignement des domaines ;
- un seul appel LLM sur une fiche de faits numérotés pour l'avis ;
- tout point de l'avis citant un fait inexistant, nommant un outil absent des faits ou
  contredisant les faits est rejeté ;
- repli déterministe si le modèle est indisponible.

Alternatives écartées :

- tout confier au LLM (coût, variance, hallucinations) ;
- embeddings comme base (similarité n'est pas maîtrise) ;
- ESCO (validation de phase distincte).

Conséquences mesurées (`experiments/match-eval-v1-4b.json`) :

- bonne offre classée première pour 4 CV sur 5 ;
- 90,7 % des points de l'avis conservés ;
- environ 1 300 tokens et 20 s par avis.

## ADR-016 — L'analyse d'offre avant les agents ; force décidée par le code (1er décembre 2026)

Contexte : l'étudiant pouvait commencer par l'analyse d'une offre, ou par des agents
LangGraph cherchant des offres LinkedIn via MCP.

Décision : commencer par l'analyse d'offre (`app/offers/`). Les deux parcours partagent
« analyser l'offre puis comparer au CV ». Les agents ne sont qu'une source d'offres et
utiliseront plus tard ces fonctions comme outils. Le scraping LinkedIn est exclu par AGENTS.md ;
la source marché viendra en phase 5, par une API autorisée.

Le modèle nomme les compétences. Le code décide si chacune est obligatoire, facultative ou
citée, d'après les mots de l'offre : indication attachée, segment, proposition, libellé, puis
rubrique. Cette décision est explicable (`reason`) et testable, et ne dépend pas de la variance
du modèle. Toute valeur absente du texte source est rejetée et tracée.

Alternatives écartées :

- tout demander au modèle (force non justifiable, variance observée sur le CV) ;
- règles seules (les noms de compétences en prose, comme « Deep Learning » ou
  « esprit d'équipe », échappent à un lexique).

Conséquence : 4 à 5 petits appels par offre, environ 1 700 tokens et 6,6 s avec le 4B local
(`experiments/offer-eval-v1-4b.json`).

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

### Complément du 3 décembre 2026 — Dépendances en développement Docker

La tâche VS Code de démarrage utilise désormais `up --build` : le montage du code
et `--reload` ne synchronisent pas les dépendances de l'image. Sans reconstruction,
l'ajout ATS provoquait `ModuleNotFoundError: No module named 'spellchecker'` malgré
`pyspellchecker==0.8.3` déjà présent dans `pyproject.toml` et `uv.lock`.
Conserver l'installation verrouillée au build et le cache Docker ; aucune installation
ad hoc dans le conteneur ni modification des versions n'est nécessaire.

## 30 novembre 2026 — Regrouper Ollama dans Docker Compose CareerMatch

À la demande de l'utilisateur, Ollama rejoint le projet Compose `careermatch`.
Un conteneur dédié préserve son cycle de vie, ses dépendances et l'accès GPU ;
il partage le réseau `access` avec le backend. L'image déjà utilisée (0.32.15)
est fixée par digest au lieu d'introduire la version 0.13.0 précédemment prévue.
Un override explicite propre à cette machine monte les modèles existants en
lecture seule. Les autres services et les données existantes sont préservés.
Le regroupement ne modifie pas la qualité sémantique du modèle.
