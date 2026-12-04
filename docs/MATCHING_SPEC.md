# Spécification — moteur Matching & Evaluation (v2)

Statut : spécification de référence, rédigée le 2 décembre 2026. Rien n'est encore implémenté ;
le moteur actuel (v1) est décrit dans MATCHING.md.

Périmètre : comparaison d'un CV étudiant déjà extrait avec une offre déjà extraite, puis
évaluation. L'utilisateur est uniquement l'étudiant : pas d'espace recruteur, pas de classement
de candidats.

Convention : les **pondérations et seuils** proposés ici sont des **choix de conception de
CareerMatch AI, à calibrer**. Ce ne sont pas des normes du secteur. Les pratiques ATS citées comme
« documentées » renvoient aux sources de la section 14.

---

## 1. Analyse critique du résultat JSON actuel

Le CV et l'offre d'origine sont inconnus ; l'analyse porte seulement sur la logique. Chaque défaut
est rattaché, quand c'est possible, à sa cause dans le code v1.

| # | Défaut observé | Cause dans le code v1 | Conséquence |
|---|---|---|---|
| 1 | « 0/0 » interprété comme une incompatibilité | `matcher.py` : `score = … if total else 0`, puis le verdict « faible » | Une absence d'exigences (offre mal extraite, ou offre vague) devient un échec du candidat. |
| 2 | L'expérience est « non exigée », mais elle apparaît comme une lacune | `recruiter.py` envoie toujours le fait « [expérience] CV : environ 6 mois », même sans exigence. Le validateur ne contrôle que les noms d'outils, pas la polarité des phrases. | Pénalité inventée, contraire à la règle « ne pas pénaliser une exigence absente ». |
| 3 | `domains: []` et `skills: {}` sans avertissement | `warnings` n'est rempli que si `status != completed`. Une offre « completed » mais sans aucune exigence passe. | L'étudiant reçoit une évaluation fondée sur rien. |
| 4 | `candidate_other_domains` liste 11 domaines | « Autres » est calculé par rapport aux domaines de l'offre, ici vides. | Information trompeuse : rien n'est « autre » quand l'offre n'a pas de domaine. |
| 5 | « Compétences **déclarées** en IA générative… » | `candidate_other_domains` ne contient que des domaines **pratiqués**, mais le LLM a écrit « déclarées ». | Confusion déclaré / démontré, au détriment de l'étudiant. Aucune règle ne vérifie le statut affirmé. |
| 6 | « Les compétences sont déclarées mais insuffisamment démontrées » | Phrase générique sans outil cité, donc invisible au contrôle « outil absent des faits ». | Affirmation invérifiable. La vue « résultat » masque les identifiants de faits. |
| 7 | « Absence d'expérience **significative** (6 mois seulement) » | Jugement de valeur libre. | Six mois de stage sont substantiels pour un étudiant ; « significatif » n'est défini nulle part. |
| 8 | Pas de distinction entre « non mentionné » et « non maîtrisé » | Le v1 ne connaît qu'un seul état `missing`. | Viole l'exigence « absence de preuve ≠ absence de compétence ». |
| 9 | Missions, conditions et lisibilité du CV non évaluées | Hors du v1. | L'analyse ignore ce que le poste fait réellement. |
| 10 | Questions d'entretien génériques | Elles ne sont pas reliées à un projet précis. | Peu utiles pour préparer l'entretien. |

Défauts de conception sous-jacents :

- le score global est utilisé comme verdict ;
- un « inconnu » est traité comme un zéro ;
- la validation de l'avis est **lexicale** (noms d'outils) au lieu d'être **sémantique par
  critère** (statut, polarité, applicabilité).

---

## 2. Critères d'évaluation ATS

### 2.1 Pratiques documentées des ATS

Un ATS (Applicant Tracking System) est d'abord un logiciel de gestion des candidatures. Ses
fonctions documentées sont les suivantes :

1. **Analyse (parsing) du CV** vers des champs : identité, expériences, formation, compétences.
2. **Recherche par mots-clés et filtres** utilisés par les recruteurs.
3. **Questions éliminatoires** (knockout) et filtres négatifs sur des critères binaires :
   diplôme, autorisation de travail, interruption de carrière.
4. **Classement** de candidats par des fonctions propriétaires.

Le rapport *Hidden Workers* (Harvard Business School et Accenture, 2021) documente que ces
filtres négatifs écartent des candidats capables. Les algorithmes de classement commerciaux ne
sont **pas publics** : toute affirmation précise sur « comment l'ATS X note » est invérifiable,
et cette spécification n'en fait aucune.

### 2.2 Règles proposées pour CareerMatch AI

Chaque critère a un **statut d'applicabilité** :

- `applicable` : l'offre l'exige ou le souhaite ;
- `not_applicable` : l'offre n'en dit rien. Le critère est **exclu des dénominateurs et des
  lacunes** ;
- `unknown` : l'information manque ou est ambiguë, côté CV ou côté offre. Le critère n'est pas
  noté, mais il est signalé « à préciser ».

| Critère | Ce qui est évalué | Méthode | Si non exigé / ambigu / inconnu |
|---|---|---|---|
| Compétences obligatoires | présence et niveau de preuve de chaque exigence | normalisation → relation → niveau de preuve (sections 4 et 5) | non exigé : N/A ; formulation vague (« bonnes bases ») : statut normal, sans pénaliser le niveau |
| Compétences souhaitées | idem, poids plus faible | idem | idem |
| Mots-clés pertinents | termes de l'offre retrouvés dans le CV (lisibilité « ATS ») | correspondance exacte et alias sur le texte du CV | sert de conseil (« ajouter le terme exact »), pas de pénalité |
| Synonymes et acronymes | K8s = Kubernetes, RAG = Retrieval-Augmented Generation | table d'alias versionnée | terme inconnu : comparaison exacte normalisée, puis embeddings optionnels (crédit plafonné) |
| Domaines techniques | domaines de l'offre face aux domaines pratiqués | taxonomie domaine → technologies | aucun domaine dans l'offre : N/A |
| Missions et responsabilités | missions de l'offre couvertes par un projet ou un stage | correspondance de concepts (taxonomie), embeddings optionnels | aucune mission : N/A |
| Niveau d'études | niveau demandé face au niveau en cours | échelle (Bac+3, Bac+5…) ; « étudiant en dernière année » = condition | non précisé : N/A ; « ou équivalent » : accepté |
| Spécialisation | filière du CV face à la filière demandée | table de filières (informatique ⊃ informatique industrielle…) | « ou domaine équivalent » : relation « liée » acceptée |
| Expérience exigée | mois cumulés face au minimum | calcul sur dates, chevauchements fusionnés | **non exigée : N/A, jamais une lacune** ; dates manquantes : `unknown` |
| Langues | niveau CECRL demandé face au niveau déclaré | mots de niveau → CECRL | non exigée : N/A ; niveau absent du CV : `unknown` |
| Certifications | certifications exigées ou souhaitées | exacte ou équivalente | rarement exigée pour un étudiant |
| Structure et lisibilité du CV | texte extractable, sections reconnues, dates lisibles, contacts | signaux déjà produits par le parsing | mesuré pour le conseil, **hors score de compatibilité** |
| Conditions explicites | date de début, durée, lieu, mode, convention de stage | extraction de l'offre ; côté CV souvent absent | presque toujours `unknown` côté CV : « à confirmer », jamais pénalisé |

Règle d'or : **une exigence absente de l'offre n'entre ni au numérateur, ni au dénominateur, ni
dans les lacunes.**

---

## 3. Critères d'évaluation d'un recruteur technique senior

### 3.1 Comment un recruteur lit le CV d'un étudiant

1. **Cadrage** (environ 30 secondes) : formation et année, type de poste, disponibilité, et
   premier coup d'œil aux compétences.
2. **Exigences bloquantes** : les obligatoires sont-elles présentes, et où sont-elles prouvées ?
3. **Preuves** : pour chaque technologie clé, existe-t-il un projet ou un stage qui la met en
   œuvre ? Un projet académique, personnel ou open source est une preuve valide.
4. **Profondeur** : qu'a fait la personne elle-même, avec quelle complexité, quel résultat ?
5. **Cohérence** : les compétences listées sont-elles utilisées quelque part ? Les dates et les
   intitulés sont-ils cohérents ?
6. **Points à clarifier** : ce qui doit être vérifié en entretien.

### 3.2 Informations d'un CV étudiant

| Indispensable | Recommandé | Facultatif |
|---|---|---|
| Formation (établissement, filière, année ou diplôme visé, dates) | Liens vérifiables (GitHub, démo, rapport) | Centres d'intérêt |
| Au moins un projet ou un stage décrit avec ses technologies | Résultats chiffrés | Photo, âge, situation familiale (à **exclure** du scoring) |
| Compétences techniques | Contribution personnelle explicite (« j'ai conçu… ») | Associations sans lien avec le poste |
| Contacts (e-mail, téléphone ou LinkedIn) | Période de disponibilité et durée recherchée | Références |
| Langues et niveaux, si l'offre en exige | Certifications pertinentes | |

### 3.3 Grille d'évaluation, en signaux déterministes quand c'est possible

| Dimension | Ce qu'on regarde | Signal mesurable | LLM nécessaire ? |
|---|---|---|---|
| Pertinence des projets | technologies et missions communes avec l'offre | exigences couvertes par le projet | non |
| Contribution personnelle | verbe d'action à la 1re personne ou à l'infinitif, rôle, taille d'équipe | motifs « conçu, développé, implémenté, j'ai… », « en équipe de N » | non (règles) ; ambigu : `unknown` |
| Profondeur technique | intégration de plusieurs briques, déploiement, tests, évaluation | nombre de technologies liées, mots « déployé, tests, CI, évaluation, production » | non |
| Cohérence déclaré / projets | compétences listées jamais utilisées | ensemble « déclaré » moins ensemble « démontré » | non |
| Stages et expériences | sujet, technologies, durée | idem projets, plus la durée | non |
| Résultats et métriques | chiffres liés à un effet | regex : %, ms, ×, précision, F1, utilisateurs… | non |
| Formation face au poste | filière et niveau | table de filières | non |
| Qualité rédactionnelle | phrases verbales, longueur des puces, fautes | longueur, verbes ; orthographe en option (LanguageTool) | non |
| Compétences transférables | outils proches ou liés | relations de la taxonomie (section 4) | non |
| À clarifier en entretien | preuves faibles, outils proches, exigences non mentionnées | dérivé des statuts | LLM utile pour formuler la question |

### 3.4 À examiner obligatoirement avant toute conclusion

1. L'offre a-t-elle des exigences exploitables ? Sinon : « données insuffisantes ».
2. Chaque obligatoire a-t-il un statut justifié par une preuve ou par « non mentionné » ?
3. Les critères N/A sont-ils exclus ?
4. Les inconnus sont-ils séparés des absences ?
5. La conclusion contredit-elle un fait calculé ? Si oui, elle est rejetée.

---

## 4. Nouvelle logique de matching

### 4.1 Deux axes indépendants

**Axe 1 : relation entre l'exigence R et la compétence C du CV** (taxonomie versionnée).

| Relation | Définition | Exemple | Facteur proposé `f_rel` |
|---|---|---|---|
| `exact` | même identifiant canonique | Python = Python | 1,0 |
| `equivalent` | alias, acronyme, forme longue | K8s = Kubernetes ; Postgres = PostgreSQL ; RAG = Retrieval-Augmented Generation | 1,0 |
| `specific_of` | C est une instance de la catégorie R | R = CI/CD, C = GitHub Actions | 1,0 (l'instance prouve la catégorie) |
| `generic_of` | C est la catégorie, R l'instance | R = GitHub Actions, C = CI/CD | 0,5 (partielle) |
| `substitute` | même famille, interchangeable après adaptation | TensorFlow ~ PyTorch ; AWS ~ Azure | 0,5 |
| `related` | même écosystème ou prérequis, mais non équivalent | LangGraph ~ LangChain ; Kubernetes ~ Docker | 0,25 |
| `none` | aucune relation, **même si les noms se ressemblent** | Java ≠ JavaScript | 0 |

**Axe 2 : niveau de preuve de C dans le CV.**

| Niveau | Définition | `f_ev` proposé |
|---|---|---|
| `demonstrated` | cité dans un projet ou un stage, avec ses technologies ou dans sa description | 1,0 |
| `implied` | déduit d'une relation `implies` de la taxonomie : FastAPI, LangChain et scikit-learn sont des bibliothèques Python, donc les utiliser implique Python | 0,8 |
| `declared` | seulement dans la section compétences | 0,5 |
| `learning` | « en cours », « notions » | 0,25 |
| `not_mentioned` | absent du CV | 0 (**absence de preuve**) |
| `confirmed_absent` | le CV dit explicitement ne pas le maîtriser (rare) | 0 |
| `unknown` | l'information ne peut pas être établie (texte illisible, section non parsée) | non noté |

Crédit d'une exigence = max sur les compétences C du CV de `f_rel(R, C) × f_ev(C)`, avec la preuve
qui donne ce maximum.

Statut affiché, dérivé :

- `satisfied_demonstrated` : crédit ≥ 0,8 avec une relation exact, equivalent ou specific_of ;
- `satisfied_declared` : crédit 0,5, déclaré seulement ;
- `partial` : relation generic_of ou substitute ;
- `related_only` : relation related ;
- `not_mentioned` ;
- `confirmed_absent` ;
- `unknown` ;
- `not_applicable`.

`not_mentioned` est formulé « aucune preuve dans le CV », jamais « ne maîtrise pas ».

### 4.2 Les exemples demandés

| Offre | CV | Relation | Pourquoi |
|---|---|---|---|
| Kubernetes | K8s | `equivalent` | abréviation officielle (numéronyme) |
| PostgreSQL | Postgres | `equivalent` | nom court courant du même SGBD |
| Java | JavaScript | `none` | langages distincts ; le piège lexical exige une liste d'exclusion testée et l'interdiction de la correspondance par sous-chaîne |
| LangGraph | LangChain | `related` | même écosystème ; LangGraph sert à orchestrer des graphes d'agents, une compétence que LangChain seul ne prouve pas |
| Kubernetes | Docker | `related` | les conteneurs sont un prérequis ; l'orchestration est une autre compétence |
| TensorFlow | PyTorch | `substitute` | frameworks de deep learning aux concepts transférables |
| AWS | Azure | `substitute` | concepts cloud transférables, services et certifications différents |
| RAG | Retrieval-Augmented Generation | `equivalent` | acronyme |
| CI/CD | GitHub Actions | `specific_of` | GitHub Actions est un outil de CI/CD ; il prouve la catégorie |

La proximité sémantique d'un embedding n'est **jamais** convertie en `equivalent`. Au mieux, elle
donne `related` (0,25), marqué « similarité, à vérifier ».

---

## 5. Méthode de scoring et formules

### 5.1 Plusieurs scores indépendants, plus une décision à règles

Un score global unique masque les obligations non satisfaites. CareerMatch produit donc :

1. des **sous-scores indépendants**, chacun avec son statut d'applicabilité ;
2. une **décision de préparation** (readiness), obtenue par une table de règles et non par un
   seuil sur un score ;
3. un **indice global facultatif**, seulement pour trier les offres d'un même étudiant, plafonné
   tant qu'une obligatoire manque.

### 5.2 Formules

Notations : `A` est l'ensemble des exigences applicables d'une catégorie, et `c(r) ∈ [0, 1]` le
crédit d'une exigence r (section 4).

- **Couverture obligatoire** : `S_mand = Σ_{r∈A_mand} c(r) / |A_mand|`. Si `|A_mand| = 0`, alors
  `S_mand = N/A`.
- **Couverture souhaitée** : `S_pref = Σ_{r∈A_pref} c(r) / |A_pref|`, avec le même cas N/A.
- **Force des preuves** : `S_evid = |{r couverte : statut demonstrated ou implied}| / |{r couverte}|`.
  Elle mesure démontré face à déclaré ; N/A si rien n'est couvert.
- **Alignement des missions** : `S_miss = |missions couvertes par ≥ 1 projet ou stage| / |missions|`.
- **Formation** : 1 si le niveau et la filière sont satisfaits ; 0,5 si la filière est liée et que
  l'offre dit « ou équivalent » ; 0 sinon ; N/A si rien n'est demandé.
- **Expérience** : `min(1, mois / (12 × années_min))` ; **N/A si aucun minimum**.
- **Langues** : moyenne des crédits par langue (CECRL atteint 1 ; un niveau en dessous 0,5 ;
  niveau inconnu : statut `unknown`, exclu du calcul).

**Indice global facultatif**, renormalisé sur les seuls critères applicables :

```
w = {mand: 0.45, pref: 0.15, evid: 0.15, miss: 0.15, edu: 0.05, exp: 0.03, lang: 0.02}
G = Σ_{k applicable} w_k × S_k / Σ_{k applicable} w_k
si une obligatoire est not_mentioned ou confirmed_absent : G = min(G, 0.69)  # plafond
si |A_mand| + |A_pref| = 0 : G = N/A, readiness = insufficient_offer_data
```

Ces poids sont des **hypothèses de départ**. Ils se calibrent sur un jeu annoté (section 12),
pas à l'intuition.

### 5.3 Décision de préparation (table de règles)

| Condition, évaluée dans l'ordre | Readiness |
|---|---|
| Aucune exigence exploitable dans l'offre | `insufficient_offer_data` |
| Toutes les obligatoires satisfaites, dont au moins 50 % démontrées | `ready` |
| Toutes les obligatoires satisfaites, majoritairement déclarées | `ready_with_proof_to_add` |
| Exactement une obligatoire non mentionnée, et `S_mand ≥ 0.6` | `almost_ready` |
| Deux obligatoires ou plus non mentionnées, et `S_mand ≥ 0.4` | `to_strengthen` |
| Sinon | `low_alignment` |

Aucun libellé n'emploie « probabilité », « chance » ou « embauche ». Le texte affiché dit :
« indicateur d'alignement du CV avec l'offre ».

### 5.4 Fiche par critère

| Critère | Pourquoi | Données | Calcul | Poids proposé | Cas particuliers | Technologie |
|---|---|---|---|---|---|---|
| Obligatoires | conditions posées par l'employeur | exigences avec force, index des preuves | 5.2 | 0,45 et plafond | formulation vague : statut normal | Python, taxonomie YAML |
| Souhaitées | différenciation | idem | 5.2 | 0,15 | | idem |
| Force des preuves | déclaré ≠ démontré | niveaux de preuve | 5.2 | 0,15 | si rien n'est couvert : N/A | idem |
| Missions | ce que le poste fait réellement | missions, descriptions des projets | concepts communs ; embeddings optionnels | 0,15 | mission vague (« participer à… ») : ignorée | taxonomie ; option : modèle d'embeddings local |
| Formation | condition fréquente des stages | formation de l'offre et du CV | table niveau et filière | 0,05 | « ou équivalent » | table YAML |
| Expérience | seulement si exigée | dates | mois fusionnés | 0,03 | non exigée : N/A | Python |
| Langues | si exigées | CECRL | correspondance | 0,02 | niveau absent : `unknown` | Python |
| Conditions | dates, lieu, convention | offre ; CV rarement | « à confirmer » | 0 (hors score) | toujours affichées | Python |
| Lisibilité du CV | conseil | signaux du parsing | règles | 0 (hors compatibilité) | | existant |

---

## 6. Architecture technique du moteur

```
CandidateProfile ─┐                                        (déjà extrait, vérifié)
OfferProfile ─────┤
                  ▼
 [1] Normalisation        taxonomie YAML : alias, relations, implies      déterministe, 0 token
 [2] Index des preuves    compétence → [(niveau, référence CV, extrait)]   déterministe, 0 token
 [3] Matching             exigence × preuve → (relation, crédit, statut)   déterministe, 0 token
 [3b] Similarité (option) termes hors taxonomie, crédit ≤ 0,25             embeddings locaux, 0 token LLM
 [4] Critères et scores   applicabilité, sous-scores, readiness, plafond   déterministe, 0 token
 [5] Constats             liste typée de constats (criterion_id, polarité) déterministe, 0 token
 [6] Recommandations      gabarits par statut (ajouter une preuve…)        déterministe, 0 token
 [7] Avis LLM             synthèse et questions d'entretien sur les faits  1 appel, facultatif
 [8] Validation           schéma, critère existant, polarité, N/A, outils, nombres
 [9] Rendu                résultat clair et détails (preuves, traces)
```

| Traitement | LLM indispensable ? | Justification |
|---|---|---|
| Normalisation, matching, scores, readiness | **Non** | doit être reproductible et explicable |
| Recherche de preuves | **Non** | les preuves sont déjà dans le profil vérifié |
| Termes inconnus de la taxonomie | Non (embeddings) | similarité suffisante pour un indice plafonné |
| Constats et recommandations standard | **Non** (gabarits) | les statuts suffisent à les rédiger |
| Synthèse rédigée, questions d'entretien ciblées, reformulation d'une puce de projet | **Utile** | formulation naturelle, contextualisée à un projet |
| Validation | **Non** | contrôles déterministes |

Différence majeure avec le v1 : **les points forts, les lacunes et les conseils deviennent
déterministes (gabarits)**. Le LLM n'écrit plus que la synthèse et les questions d'entretien, et
il ne peut ni recalculer ni contredire un résultat.

---

## 7. Algorithmes, pseudocode et structures

### 7.1 Structures de données

```python
Relation = Literal["exact", "equivalent", "specific_of", "generic_of", "substitute", "related", "none"]
Evidence = Literal["demonstrated", "implied", "declared", "learning", "not_mentioned",
                   "confirmed_absent", "unknown"]
Applicability = Literal["applicable", "not_applicable", "unknown"]

class Proof(BaseModel):          # where the CV shows it
    ref: str                     # "projects.0"
    level: Evidence
    excerpt: str                 # copied text, <= 160 chars

class RequirementResult(BaseModel):
    id: str                      # "R3"
    name: str; canonical: str
    strength: Literal["mandatory", "optional"]
    relation: Relation; via: str | None   # CV skill that gave the credit
    status: str                  # satisfied_demonstrated | partial | not_mentioned | ...
    credit: float                # f_rel * f_ev
    proof: Proof | None
    offer_source: str            # offer line

class Criterion(BaseModel):
    id: Literal["mandatory", "preferred", "evidence", "missions", "education",
                "experience", "languages", "conditions"]
    applicability: Applicability
    score: float | None          # None when not applicable / unknown
    detail: dict

class Finding(BaseModel):        # deterministic, the only thing the LLM may rephrase
    id: str                      # "F7"
    criterion: str; requirement: str | None
    polarity: Literal["strength", "gap", "neutral", "to_clarify"]
    text: str                    # template sentence

class Evaluation(BaseModel):
    readiness: str; global_index: float | None; capped: bool
    criteria: list[Criterion]; requirements: list[RequirementResult]
    findings: list[Finding]; recommendations: list[Finding]
    review: Review | None        # LLM part, validated
```

### 7.2 Taxonomie (YAML versionné, extrait)

```yaml
version: skills-v3
skills:
  kubernetes: {label: Kubernetes, aliases: [k8s], domain: devops}
  docker:     {label: Docker, domain: devops}
  fastapi:    {label: FastAPI, implies: [python], domain: backend}
  langgraph:  {label: LangGraph, implies: [python], domain: genai}
  github_actions: {label: GitHub Actions, is_a: [ci_cd]}
relations:
  - [tensorflow, pytorch, substitute]
  - [aws, azure, substitute]
  - [langgraph, langchain, related]
  - [kubernetes, docker, related]
never_match: [[java, javascript], [c, c_sharp], [r, rust]]
```

### 7.3 Matching

```python
def relation(req: str, cv: str) -> Relation:
    if req == cv: return "exact"
    if {req, cv} in NEVER_MATCH: return "none"
    if cv in IS_A.get(req_inverse := req, ()) : ...          # see helper below
    if req in IS_A.get(cv, ()): return "specific_of"          # GitHub Actions is_a CI/CD
    if cv in IS_A.get(req, ()): return "generic_of"
    if frozenset((req, cv)) in SUBSTITUTE: return "substitute"
    if frozenset((req, cv)) in RELATED: return "related"
    return "none"

def evidence_index(cv: CandidateProfile) -> dict[str, list[Proof]]:
    index = defaultdict(list)
    for ref, item in cv.entries():                    # experience, projects, associations
        for skill in canonical_skills(item):          # technologies + text scan
            index[skill].append(Proof(ref, "demonstrated", excerpt(item, skill)))
            for implied in IMPLIES.get(skill, ()):
                index[implied].append(Proof(ref, "implied", excerpt(item, skill)))
    for ref, skill in cv.skills():
        index[skill.canonical].append(Proof(ref, "learning" if skill.learning else "declared", skill.name))
    return index

def match_requirement(req, index) -> RequirementResult:
    best = None
    for cv_skill, proofs in index.items():
        rel = relation(req.canonical, cv_skill)
        if rel == "none": continue
        for proof in proofs:
            credit = F_REL[rel] * F_EV[proof.level]
            if best is None or credit > best.credit:
                best = candidate(req, rel, cv_skill, proof, credit)
    return best or not_mentioned(req)
```

### 7.4 Critères, readiness et constats

```python
def evaluate(offer, cv) -> Evaluation:
    reqs = [match_requirement(r, index) for r in offer.skill_requirements]
    mand = [r for r in reqs if r.strength == "mandatory"]
    crit = [
        ratio("mandatory", mand),                   # N/A when mand == []
        ratio("preferred", [r for r in reqs if r.strength == "optional"]),
        evidence_strength(reqs),
        missions(offer.responsibilities, cv),       # N/A when no mission
        education(offer.education, cv.education),
        experience(offer.experience_years_min, cv), # N/A when None  <- fixes the v1 bug
        languages(offer.languages, cv.languages),
    ]
    readiness = decide(mand, crit, offer)           # rule table 5.3
    findings = templates(reqs, crit)                # never a gap on an N/A criterion
    return Evaluation(readiness, global_index(crit, mand), ...)
```

### 7.5 Validation de l'avis LLM (contrôle sémantique par critère)

```python
def validate(claim, findings, evaluation) -> Rejection | None:
    finding = findings.get(claim.finding_id)
    if finding is None:                                   return "unknown_finding"
    if claim.kind == "gap" and finding.polarity != "gap": return "polarity_mismatch"
    if criterion(finding).applicability != "applicable" and claim.kind == "gap":
                                                          return "not_applicable_penalised"
    if tools(claim.text) - tools(finding.text):           return "unsupported_tool"
    if numbers(claim.text) - numbers(finding.text):       return "unsupported_number"
    if status_words(claim.text) contradict finding.status: return "status_mismatch"  # 'déclaré' vs demonstrated
    return None
```

Avec ce contrôle, les défauts 2, 5 et 6 de la section 1 deviennent impossibles :

- une lacune doit pointer un constat de polarité `gap` ;
- un critère N/A n'en a jamais ;
- « déclaré » sur un constat `demonstrated` est rejeté.

---

## 8. Exemple complet : scénario « Generative AI Engineer Intern »

Calculs avec les facteurs proposés en 4.1 :

| ID | Exigence | Force | Meilleure preuve dans le CV | Relation × niveau | Crédit | Statut |
|---|---|---|---|---|---|---|
| R1 | Python | obligatoire | projets 1 à 3 : FastAPI, LangChain, LangGraph, scikit-learn impliquent Python ; Python aussi déclaré | exact × implied | 0,8 | satisfied (implicite) |
| R2 | RAG | obligatoire | projet 1 « chatbot RAG » | exact × demonstrated | 1,0 | satisfied_demonstrated |
| R3 | LangGraph | obligatoire | projet 2 « système multi-agents avec LangGraph » | exact × demonstrated | 1,0 | satisfied_demonstrated |
| R4 | LLM Evaluation | obligatoire | aucune | | 0 | not_mentioned |
| R5 | Docker | souhaitée | compétences seulement | exact × declared | 0,5 | satisfied_declared |
| R6 | Kubernetes | souhaitée | Docker (déclaré) | related × declared = 0,25 × 0,5 | 0,125 | related_only |
| R7 | FastAPI | souhaitée | projet 1 | exact × demonstrated | 1,0 | satisfied_demonstrated |
| R8 | Qdrant | souhaitée | projet 1 | exact × demonstrated | 1,0 | satisfied_demonstrated |

Calcul des sous-scores :

- `S_mand` = (0,8 + 1 + 1 + 0) / 4 = **0,70**, avec 3 obligatoires satisfaites sur 4 ;
- `S_pref` = (0,5 + 0,125 + 1 + 1) / 4 = **0,66** ;
- `S_evid` : parmi les 6 exigences couvertes (R1, R2, R3, R5, R7, R8), 5 sont démontrées ou
  impliquées, donc 5/6 = **0,83** ;
- `S_miss` : sur 4 missions, 3 sont couvertes (applications LLM : projets 1 et 2 ; workflows
  multi-agents : projet 2 ; pipelines RAG : projet 1). « Évaluer et optimiser » n'a aucune
  preuve, d'où **0,75** ;
- formation : informatique industrielle, filière d'informatique, et l'offre accepte « ou domaine
  équivalent ». Le statut est `satisfied_equivalent`, score **1,0** ;
- expérience : **N/A**, aucune durée minimale. Le stage de 6 mois est une information, pas une
  note ;
- langues : **N/A** ;
- indice global :
  `(0,45×0,70 + 0,15×0,66 + 0,15×0,83 + 0,15×0,75 + 0,05×1,0) / 0,95 = 0,705 / 0,95 = 0,742`.
  Une obligatoire étant `not_mentioned`, il est plafonné à **0,69** ;
- readiness : une seule obligatoire non mentionnée et `S_mand = 0,70 ≥ 0,6`, donc
  **`almost_ready`**.

```json
{
  "evaluation_version": "matching-v2",
  "taxonomy_version": "skills-v3",
  "offer": {"title": "Generative AI Engineer Intern", "requirements_found": 8},
  "readiness": {
    "level": "almost_ready",
    "label": "Presque prêt : une exigence obligatoire à traiter avant de postuler",
    "blocking": ["R4"]
  },
  "global_index": {"value": 0.69, "raw": 0.74, "capped": true,
                   "cap_reason": "R4 (obligatoire) sans preuve dans le CV",
                   "disclaimer": "Indicateur d'alignement du CV, pas une probabilité de recrutement"},
  "criteria": [
    {"id": "mandatory",  "applicability": "applicable",     "score": 0.70, "detail": {"satisfied": 3, "total": 4}},
    {"id": "preferred",  "applicability": "applicable",     "score": 0.66, "detail": {"satisfied": 3, "partial": 1, "total": 4}},
    {"id": "evidence",   "applicability": "applicable",     "score": 0.83, "detail": {"demonstrated_or_implied": 5, "declared_only": 1}},
    {"id": "missions",   "applicability": "applicable",     "score": 0.75, "detail": {"covered": 3, "total": 4, "uncovered": ["Évaluer et optimiser les performances des modèles"]}},
    {"id": "education",  "applicability": "applicable",     "score": 1.0,  "detail": {"status": "satisfied_equivalent"}},
    {"id": "experience", "applicability": "not_applicable", "score": null, "detail": {"required": null, "candidate_months": 6, "note": "Aucune durée minimale exigée : non pénalisant"}},
    {"id": "languages",  "applicability": "not_applicable", "score": null, "detail": {}}
  ],
  "requirements": [
    {"id": "R1", "name": "Python", "strength": "mandatory", "status": "satisfied", "evidence": "implied", "relation": "exact", "credit": 0.8,
     "proof": {"ref": "projects.0", "excerpt": "chatbot RAG avec FastAPI, LangChain et Qdrant"},
     "note": "Python est déduit des bibliothèques utilisées ; le nommer dans les projets le rendrait explicite"},
    {"id": "R2", "name": "RAG", "strength": "mandatory", "status": "satisfied_demonstrated", "relation": "exact", "credit": 1.0,
     "proof": {"ref": "projects.0", "excerpt": "chatbot RAG avec FastAPI, LangChain et Qdrant"}},
    {"id": "R3", "name": "LangGraph", "strength": "mandatory", "status": "satisfied_demonstrated", "relation": "exact", "credit": 1.0,
     "proof": {"ref": "projects.1", "excerpt": "système multi-agents avec LangGraph"}},
    {"id": "R4", "name": "LLM Evaluation", "strength": "mandatory", "status": "not_mentioned", "credit": 0.0, "proof": null,
     "note": "Aucune preuve dans le CV ; cela ne signifie pas que la compétence est absente"},
    {"id": "R5", "name": "Docker", "strength": "optional", "status": "satisfied_declared", "relation": "exact", "credit": 0.5,
     "proof": {"ref": "skills", "excerpt": "Docker"}},
    {"id": "R6", "name": "Kubernetes", "strength": "optional", "status": "related_only", "relation": "related", "via": "Docker", "credit": 0.125, "proof": {"ref": "skills", "excerpt": "Docker"}},
    {"id": "R7", "name": "FastAPI", "strength": "optional", "status": "satisfied_demonstrated", "relation": "exact", "credit": 1.0, "proof": {"ref": "projects.0", "excerpt": "chatbot RAG avec FastAPI"}},
    {"id": "R8", "name": "Qdrant", "strength": "optional", "status": "satisfied_demonstrated", "relation": "exact", "credit": 1.0, "proof": {"ref": "projects.0", "excerpt": "LangChain et Qdrant"}}
  ],
  "findings": [
    {"id": "F1", "polarity": "strength", "criterion": "mandatory", "requirement": "R2", "text": "RAG démontré par le projet « chatbot RAG »."},
    {"id": "F2", "polarity": "strength", "criterion": "mandatory", "requirement": "R3", "text": "LangGraph démontré par le projet « système multi-agents »."},
    {"id": "F3", "polarity": "strength", "criterion": "missions",  "requirement": null, "text": "3 missions sur 4 correspondent à des projets réalisés."},
    {"id": "F4", "polarity": "gap",      "criterion": "mandatory", "requirement": "R4", "text": "LLM Evaluation (obligatoire) : aucune preuve dans le CV."},
    {"id": "F5", "polarity": "to_clarify","criterion": "preferred", "requirement": "R5", "text": "Docker est déclaré mais n'apparaît dans aucun projet."},
    {"id": "F6", "polarity": "gap",      "criterion": "preferred", "requirement": "R6", "text": "Kubernetes (souhaité) : non mentionné ; Docker est une technologie liée, non équivalente."},
    {"id": "F7", "polarity": "neutral",  "criterion": "experience","requirement": null, "text": "Stage de 6 mois ; l'offre n'exige pas d'expérience."}
  ],
  "recommendations": [
    {"priority": 1, "finding": "F4", "text": "Si vous avez évalué votre chatbot RAG (jeu de questions, métriques de fidélité ou de pertinence), décrivez-le dans le projet 1 avec les résultats. Sinon, ajoutez cette évaluation au projet avant de postuler."},
    {"priority": 2, "finding": "F5", "text": "Indiquez dans quel projet Docker a été utilisé (conteneurisation de l'API FastAPI ?), seulement si c'est le cas."},
    {"priority": 3, "finding": "R1", "text": "Nommez Python dans les projets ; il est aujourd'hui seulement déduit."},
    {"priority": 4, "finding": "F6", "text": "Kubernetes est souhaité, pas exigé : un déploiement simple (minikube ou kind) d'un projet existant suffirait à le démontrer."}
  ],
  "review": {
    "status": "completed",
    "summary": "Profil très aligné sur le cœur du poste : RAG et LangGraph sont démontrés par des projets. Le point à traiter avant de postuler est l'évaluation des LLM, exigée et absente du CV.",
    "interview_questions": [
      {"finding": "F1", "text": "Comment avez-vous découpé et indexé les documents de votre chatbot RAG dans Qdrant ?"},
      {"finding": "F2", "text": "Comment les agents de votre système LangGraph se coordonnent-ils, et comment gérez-vous les erreurs d'un agent ?"},
      {"finding": "F4", "text": "Comment mesureriez-vous la qualité des réponses de votre chatbot RAG ?"}
    ],
    "rejected": []
  }
}
```

Comment le moteur distingue les cas demandés :

- **Python** est `satisfied`, par preuve implicite des bibliothèques Python des projets (0,8).
  Le moteur ne l'invente pas : il le déduit de relations `implies` documentées, et conseille de
  l'écrire explicitement.
- **Docker** est `satisfied_declared` (0,5). Il est couvert mais non démontré : c'est un constat
  « à clarifier », pas une lacune.
- **Kubernetes** est `related_only` (0,125). Souhaité, non mentionné : une lacune de faible poids,
  avec Docker affiché comme lien, jamais comme équivalent.
- **LLM Evaluation** est `not_mentioned`. Obligatoire, c'est la seule exigence bloquante ; elle
  plafonne l'indice et fixe la readiness à `almost_ready`. Le texte dit « aucune preuve », pas
  « ne maîtrise pas ».
- **Les 6 mois de stage** relèvent d'un critère `not_applicable`. Ils sont affichés en neutre,
  sans aucune note, et le validateur rejetterait toute lacune « expérience ».

---

## 9. Interprétation pour l'étudiant (texte affiché)

> **Presque prêt pour ce stage.** Votre CV montre déjà le cœur du poste : un pipeline RAG
> (chatbot avec FastAPI, LangChain et Qdrant) et un système multi-agents LangGraph. Trois des
> quatre missions correspondent à vos projets.
>
> **Un point bloque** : l'offre exige l'évaluation des LLM, et votre CV n'en montre aucune
> preuve. Cela ne veut pas dire que vous ne savez pas le faire, seulement que le recruteur ne
> peut pas le voir.
>
> **À renforcer** : Docker est listé sans projet associé, et Kubernetes (souhaité) n'apparaît
> pas.
>
> Votre stage de 6 mois n'est pas un critère pour cette offre : il ne compte ni pour ni contre
> vous.
>
> Indicateur d'alignement : 69/100, plafonné tant que l'exigence obligatoire n'est pas
> démontrée. Ce n'est pas une probabilité d'être retenu.

---

## 10. Recommandations concrètes d'amélioration du CV

Toutes sont générées à partir des constats, et **conditionnelles** : on ne demande jamais
d'ajouter ce qui n'a pas été fait.

1. **Exigence obligatoire sans preuve (LLM Evaluation)** : si l'évaluation a été faite, la
   décrire dans le projet RAG (jeu de test, métriques, résultat). Sinon, la réaliser, par exemple
   20 questions de référence et un score de fidélité, puis l'ajouter.
2. **Compétence déclarée sans preuve (Docker)** : la rattacher au projet où elle a servi, ou la
   retirer si elle n'a pas été pratiquée.
3. **Compétence implicite (Python)** : la nommer dans les projets.
4. **Lisibilité ATS** : reprendre les termes exacts de l'offre quand ils sont vrais (« LLM
   evaluation », « multi-agent workflows ») ; une seule colonne ; dates lisibles.
5. **Contribution et résultats** : commencer chaque puce par un verbe d'action et ajouter un
   chiffre réel (latence, précision, nombre de documents indexés).
6. **Stage** : décrire ses missions et ses technologies ; sinon il ne peut servir de preuve à
   aucune exigence.

---

## 11. Stratégie de réduction des tokens

| Levier | Effet |
|---|---|
| Matching, scores, constats et recommandations **déterministes** | 0 token pour environ 90 % du résultat |
| LLM limité à la **synthèse et aux questions d'entretien** | sortie passe d'environ 640 tokens (v1) à moins de 250 visés |
| Entrée = **constats typés compacts** (`F4 gap mandatory R4 LLM Evaluation: no proof`), pas le CV | environ 300 tokens visés, contre environ 670 en v1 |
| Critères N/A **jamais envoyés** au LLM | moins de tokens, et plus aucune pénalité inventée |
| Prompt système statique partagé | réutilisation du préfixe KV, déjà mesurée sur le CV |
| Cache par empreinte des constats | 0 appel si le CV et l'offre n'ont pas changé |
| Avis LLM **facultatif** (`review=false`) | la version gabarits seule suffit pour comparer plusieurs offres |
| Contraintes de grammaire bornées (≤ 200 caractères, listes tronquées par le code) | pas de boucles, pas de réparation coûteuse (leçon v1) |

Les objectifs chiffrés (300 et 250 tokens) sont **à mesurer** : ce ne sont pas des résultats.

---

## 12. Tests fonctionnels et métriques

### 12.1 Tests unitaires et fonctionnels, à écrire avant le code

| Cas | Attendu |
|---|---|
| Les 9 paires de 4.2 | relations exactes du tableau ; Java/JavaScript = `none` |
| Offre sans exigence | readiness `insufficient_offer_data`, aucune lacune, indice N/A |
| Expérience non exigée, 6 mois au CV | critère N/A ; un LLM qui écrit une lacune d'expérience est rejeté (`not_applicable_penalised`) |
| Excellent sur tout sauf une obligatoire | indice plafonné, `blocking` non vide |
| LLM qui écrit « déclaré » pour une compétence démontrée | rejet `status_mismatch` |
| LLM qui ajoute un chiffre absent des constats | rejet `unsupported_number` |
| Compétence uniquement implicite | statut `implied`, recommandation « nommer » |
| Contrefactuel : changer nom, genre, âge ou nationalité | résultat strictement identique (aucun attribut personnel utilisé) |
| Même entrée deux fois | partie déterministe identique au caractère près |

### 12.2 Métriques sur un jeu annoté

Constituer environ 30 paires synthétiques, puis anonymisées. Chaque exigence est annotée avec son
statut par une personne, idéalement deux.

| Métrique | Mesure |
|---|---|
| Exactitude des statuts par exigence, F1 macro sur les statuts | qualité du matching |
| Accord de la readiness avec l'annotation humaine (κ de Cohen) | qualité de la décision |
| Top-1 et nDCG@3 pour classer les offres d'un même étudiant | utilité du tri |
| Fidélité de l'avis : affirmations conservées et rejets par motif ; **taux de contradiction après validation = 0** | solidité du LLM |
| Stabilité : 5 exécutions de l'avis, variance du contenu | reproductibilité |
| Tokens, latence, taux de cache | coût |

---

## 13. Plan d'implémentation par priorité

| Priorité | Étape | Indispensable ? |
|---|---|---|
| **P0** | Applicabilité (`not_applicable`, `unknown`) ; offre sans exigence donne `insufficient_offer_data` ; expérience non exigée = N/A ; ne plus envoyer les critères N/A au LLM | indispensable (corrige les défauts 1 à 4) |
| **P0** | Validation sémantique de l'avis (constat, polarité, N/A, statut, nombres) | indispensable (corrige 5 à 7) |
| **P0** | Readiness à règles et plafond de l'indice | indispensable |
| **P1** | Niveaux de preuve `implied`, `confirmed_absent`, `unknown` ; relations `specific_of`, `generic_of`, `related` et liste `never_match` ; taxonomie en YAML | indispensable |
| **P1** | Constats et recommandations déterministes (gabarits) ; LLM limité à la synthèse et aux questions | indispensable (tokens) |
| **P1** | Critères missions (concepts de la taxonomie) et formation (table des filières, « ou équivalent ») | indispensable |
| **P2** | Signaux de contribution, profondeur et métriques par projet ; lisibilité ATS du CV | recommandé |
| **P2** | Jeu annoté, calibration des poids, métriques 12.2 | recommandé |
| **P3** | Embeddings locaux pour les termes hors taxonomie (crédit ≤ 0,25), via Qdrant déjà en place | facultatif |
| **P3** | Import ESCO (après validation de phase) | facultatif |
| **P3** | Fonction innovante, « simulateur de preuve » : montrer l'effet de chaque recommandation sur la readiness (« si R4 est démontré, vous passez à `ready` ») ; calcul déterministe, 0 token | facultatif, forte valeur pour l'étudiant |

---

## 14. Sources

Sources vérifiées le 2 décembre 2026 :

- Fuller, Raman et al., *Hidden Workers: Untapped Talent*, Harvard Business School et
  Accenture, 2021 : les ATS reposent sur des filtres négatifs qui écartent des candidats
  qualifiés.
  [Résumé exécutif HBS](https://pubwww.hbs.edu/managing-the-future-of-work/Documents/research/Hidden%20Workers%20Executive%20Summary.pdf)
  — [HBS Working Knowledge](https://hbswk.hbs.edu/item/how-to-tap-the-talent-automated-hr-platforms-miss)
- Règlement (UE) 2024/1689 (AI Act), annexe III, point 4(a) : les systèmes d'IA destinés au
  recrutement (analyse et filtrage des candidatures, évaluation des candidats) sont à haut
  risque. CareerMatch est un outil d'auto-évaluation pour l'étudiant, non utilisé par un
  employeur : sa qualification juridique **reste à vérifier**, mais les bonnes pratiques sont
  appliquées (transparence, pas d'attribut personnel, pas de probabilité).
  [AI Act Service Desk, annexe III](https://ai-act-service-desk.ec.europa.eu/en/ai-act/annex-3)
  — [Texte de l'annexe III](https://artificialintelligenceact.eu/annex/3/)
- ESCO, classification européenne des compétences et métiers : API hébergée ou locale (EUPL
  1.2). [Services API ESCO](https://esco.ec.europa.eu/en/use-esco/use-esco-services-api)
- Qin et al., *Enhancing Person-Job Fit for Talent Recruitment: An Ability-aware Neural Network
  Approach*, SIGIR 2018. [arXiv:1812.08947](https://arxiv.org/abs/1812.08947)
- Zhu et al., *Person-Job Fit: Adapting the Right Talent for the Right Job with Joint
  Representation Learning*, ACM TMIS 2018. [arXiv:1810.04040](https://arxiv.org/abs/1810.04040)

Références citées de mémoire, identifiants à vérifier avant publication :

- Reimers et Gurevych, *Sentence-BERT*, EMNLP 2019, arXiv:1908.10084 : embeddings de phrases
  (option P3).
- Decorte et al., *JobBERT: Understanding Job Titles through Skills*, 2021, arXiv:2109.09605 :
  normalisation de compétences et de métiers.
- Zhang et al., *SkillSpan: Hard and Soft Skill Extraction from English Job Postings*, NAACL
  2022, arXiv:2204.12811.
- Zheng et al., *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena*, NeurIPS 2023,
  arXiv:2306.05685 : limites des LLM évaluateurs, d'où le score déterministe.
- Es et al., *RAGAS: Automated Evaluation of Retrieval Augmented Generation*, 2023,
  arXiv:2309.15217 : métriques de fidélité (aussi utile pour la recommandation « LLM
  Evaluation »).
- Raghavan et al., *Mitigating Bias in Algorithmic Hiring*, FAT* 2020, arXiv:1906.09208 :
  risques des outils de sélection automatisée.
- Documentation Ollama, sorties structurées (`format` JSON Schema) : base des contraintes de
  grammaire et des leçons v1 sur `pattern`, `maxLength` et `maxItems`.
