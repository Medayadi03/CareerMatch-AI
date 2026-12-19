# Agent de recherche de stage

Page « Trouver des offres » (`#recherche`), endpoint `POST /api/v1/search/internships`.
Décisions : ADR-035 (agent), ADR-037 (lecture du CV, nombre d'offres, import LinkedIn),
ADR-039 (keejob.com, candidatures).

**Candidatures (implémenté)** :
- sur chaque offre, le bouton « J'ai postulé » la range dans l'onglet « Mes candidatures »,
  avec la date et le score vu (gardé dans ce navigateur, `careermatch.applied`) ;
- l'offre suivante du classement est analysée à sa place (`POST /api/v1/search/offer`), et
  le nombre d'offres analysées reste celui choisi ;
- les recherches suivantes écartent les offres postulées (`exclude`) ;
- « Retirer de mes candidatures » annule.

## Ce que fait l'agent (implémenté)

Le candidat tape une technologie ou un domaine (« Python », « data science »). Le lieu par
défaut est « Tunisie ».

**Recherche d'après le CV** : à l'ouverture de la page avec un CV analysé, ou avec le bouton
« D'après tout mon CV », l'agent part sans requête. Il lit d'abord le CV
(`app/search/profile.py`, déterministe, sans LLM) :
- chaque compétence crédite son domaine de la taxonomie selon sa preuve (utilisée 1,
  certifiée 0,6, listée 0,5, en apprentissage 0,25) et ses domaines parents à moitié ;
- une compétence ou un domaine cité dans la présentation, le titre ou le poste visé
  ajoute +1 (intention déclarée) ;
- « Langages » est ignoré ; « Intelligence artificielle » s'efface derrière un domaine IA
  plus précis sauf s'il est cité dans la présentation.

Il en tire au plus 4 mots-clés : le poste visé s'il est court (3 mots au plus), le mot de
recherche des 2 premiers domaines et les 2 premiers outils. Il lit les 50 dernières offres
du lieu, puis 30 offres par mot-clé, et les trie par les compétences du CV qu'elles citent
et par les domaines du CV qu'elles nomment (bonus jusqu'à 1,5 selon le poids du domaine).
La page affiche ce que l'agent a retenu : domaines avec leurs compétences, poste visé et
recherches lancées.

**Nombre d'offres analysées** : le candidat choisit 5, 10, 15, 20 ou 30 (10 par défaut ;
plafond serveur `SEARCH_ANALYSE_MAX`, 30). La page affiche la durée estimée (environ 15 s
par offre la première fois, quelques secondes avec le cache). Les offres analysées sont
classées par score ; les autres sont repliées derrière « Voir les N autres offres
trouvées (non analysées) ».

**Affichage progressif** : `POST /api/v1/search/internships/stream` envoie des événements
NDJSON (une ligne JSON par événement) :
- `step` : chaque nœud ;
- `candidates` : offres triées, pas encore notées ;
- `analysed` : une offre notée, avec son logo ;
- `done` : le résultat final.

La page affiche toutes les offres dès le tri rapide, puis chaque score dès qu'il est
calculé, avec une barre de progression. `POST /internships` (réponse unique) reste pour
l'API.
 Un graphe LangGraph (`app/search/agent.py`) enchaîne cinq nœuds :

| Nœud | Rôle | LLM |
|---|---|---|
| `plan` | mots-clés de recherche : la requête, plus sa forme canonique dans la taxonomie si elle diffère ; sans requête, lecture du CV (domaines, intention, mots-clés) | non |
| `search` | flux RSS public de PFE Books ; avec une requête, le second mot-clé n'est lu que si la première lecture donne moins de 5 offres ; d'après le CV, tous les mots-clés sont lus (5 flux au plus) | non |
| `prefilter` | tri rapide : mots de la requête (et outils du domaine) présents dans le texte, compétences du CV citées (pondérées par le niveau de preuve), domaines du CV nommés | non |
| `analyse` | **la même analyse que la page CV × Offre** (extraction de l'offre, juge de compétences, matching déterministe), une offre par passage dans la boucle | oui (local, Ollama) |
| `rank` | offres notées classées par score, puis les autres par tri rapide | non |

`analyse` boucle sur lui-même (arête conditionnelle) jusqu'à ce que la file soit vide :
le nombre choisi par le candidat (1 à 30). Les offres suivantes sont listées sans note,
avec leur lien.

Chaque résultat affiche :
- le logo de l'entreprise, ou un monogramme coloré ;
- le score /100 en anneau et le verdict ;
- une barre des compétences obligatoires couvertes ;
- les exigences prouvées par le CV (✓) et les compétences obligatoires manquantes (✗) ;
- les types (PFE, Hybride…) et la date ;
- le lien vers l'offre d'origine.

Au-dessus, quatre indicateurs (offres trouvées, analysées, meilleur score, scores ≥ 45) et
des filtres (Toutes les offres analysées / Bons scores ≥ 45, par type). Le bouton « Analyse complète » envoie le texte de l'offre à la page CV × Offre
(ATS, revue recruteur, couche sémantique).

Les résultats restent affichés quand on passe à une autre page, par exemple après « Analyse
complète ». Ils sont remplacés par la recherche suivante. Ils sont gardés en mémoire
seulement, sans localStorage, et masqués si un autre CV est analysé.

## Sources

| Source | Mode | Pourquoi |
|---|---|---|
| PFE Books | lecture automatique du flux RSS public (`?feed=job_feed&search_keywords=…&search_location=…`) | `robots.txt` l'autorise, aucune connexion, flux prévu pour être lu par des programmes |
| keejob.com | pages de recherche « stage » et « pfe », puis données JobPosting (JSON-LD) de chaque offre ; 1 lecture par heure | `robots.txt` autorise `/offres-emploi/`, pas de flux RSS, conditions muettes sur la lecture ; seules les offres de stage non expirées sont gardées (ADR-039) |
| LinkedIn | **lien + import en un clic par le candidat** (favori « Envoyer à CareerMatch ») | les conditions de LinkedIn interdisent la lecture automatisée sans autorisation (AGENTS.md) ; CareerMatch ne se connecte jamais à LinkedIn |

Logos (demande de l'utilisateur, 9 décembre) :
- seules les offres analysées (10 au plus) sont concernées ;
- leur page est lue une fois, au même rythme et avec le même cache ;
- seul `hiringOrganization.logo` est gardé. Il vient des données JobPosting (JSON-LD) que
  le site publie pour les moteurs de recherche ;
- l'image doit être déposée sur pfebooks.com et ne jamais être le logo du site ;
- en cas d'échec, un monogramme s'affiche ;
- l'image est chargée par le navigateur sans référent (`no-referrer`).

Le point d'accès AJAX interne du site n'est pas utilisé.

### Import LinkedIn en un clic (implémenté)

Le candidat glisse le bouton « Envoyer à CareerMatch » dans ses favoris (un *bookmarklet*,
`frontend/src/useImports.ts`). Sur une offre LinkedIn qu'il lit lui-même, un clic :
- prend le texte sélectionné (plus de 200 caractères) ou le bloc de description de la page,
  le titre et l'entreprise ;
- ouvre CareerMatch avec ces données dans le fragment d'URL (`#importer=…`) : le fragment
  n'est jamais envoyé à un serveur, et la page LinkedIn n'envoie aucune requête ailleurs ;
- une offre par clic, aucune navigation ni lecture automatique.

CareerMatch valide l'import (texte de 40 à 20 000 caractères, seuls les liens
`https://*.linkedin.com` sont gardés), le garde dans `localStorage` (`careermatch.imports`,
30 offres au plus, texte d'offre public seulement), puis l'analyse avec
`POST /api/v1/search/imported` : la même analyse que PFE Books, une offre à la fois.

Limite : les sélecteurs CSS de LinkedIn peuvent changer ; le favori demande alors de
sélectionner le texte de l'offre puis de cliquer à nouveau.

Règles de politesse pour PFE Books (`app/search/pfebooks.py`) :
- une requête de flux par mot-clé (deux au plus avec une requête, cinq au plus d'après le
  CV) et une page par offre analysée (logo),
  1 requête/s au maximum pour tout le processus ;
- User-Agent générique qui annonce un outil étudiant local ; pas de redirection suivie ;
  réponse limitée à 2 Mo ; seuls les liens `pfebooks.com` sont gardés ;
- cache Redis 1 h (jamais sur disque) ;
- rien du CV n'est envoyé : seuls les mots de la recherche et le lieu partent dans l'URL ;
- les offres ne sont pas republiées : le texte sert à l'analyse locale, le lien d'origine
  est toujours affiché.

Le texte des offres est une donnée non fiable : il passe par le même extracteur que la page
Offre (preuves exigées, aucune instruction suivie).

## Ce que le score n'est pas

- Le tri rapide sert seulement à choisir les offres analysées ; il ne compare pas l'offre au
  CV.
- Le score est celui de CV × Offre (72 % technologies + 28 % domaines, prouvés par le CV) :
  ce n'est pas une probabilité d'être recruté.
- Une offre « non notée » n'est pas une mauvaise offre : elle est au-delà du top analysé,
  ou ses exigences sont trop vagues pour être évaluées.

## LangGraph

`langgraph==1.3.0` seul (choix de l'utilisateur). Il installe `langchain-core` et `langsmith`
comme dépendances. Aucun modèle LangChain n'est utilisé. Le traçage LangSmith est désactivé
dans `compose.yaml` (`LANGSMITH_TRACING=false`, `LANGCHAIN_TRACING_V2=false`) : aucune trace
ne quitte la machine.

Une recherche à la fois (`429 search_running` sinon). Le nœud `analyse` traite autant d'offres
par étape que le serveur local a d'emplacements (`LLM_MAX_PARALLEL` = `OLLAMA_NUM_PARALLEL` = 2
par défaut, ADR-043), et chaque résultat est diffusé dès que son étape se termine.

## Catalogue d'offres et ingestion en arrière-plan (implémenté, 12 décembre 2026)

Voir ADR-048.

```
INGESTION (sans CV, fil de fond)              RECHERCHE (pour le candidat)
 pfebooks (200 dernières) + keejob, 1 h        plan : mots-clés du CV + choix + secours
   │ + offres pertinentes des recherches         │
   ▼                                             ▼
 file par priorité (PostgreSQL)                collecte : 200 offres par mot-clé
   │ attend tant qu'un candidat                  │
   ▼ utilise le modèle                           ▼
 extraction LLM + juge (1 emplacement)         tri rapide (0 token) -> offres pertinentes
   │                                             │
   ▼                                             ▼
 catalogue : offre + extraction ─────────────► score immédiat (matching, sans LLM)
                                                 │ nouvelles offres : LLM (N premières)
                                                 ▼
                                               classement + analyse continue (30)
```

- `GET /api/v1/search/catalog` : offres extraites, en attente, mises de côté.
- Réglages : `CATALOG_INGESTION`, `CATALOG_FEED_SECONDS` (3600), `CATALOG_RETENTION_DAYS` (21).

## Derniers résultats au rechargement (implémenté, 12 décembre 2026)

Voir ADR-047. Au rechargement, les offres présentées à la fin de la dernière recherche
s'affichent tout de suite avec leur pourcentage (`GET /api/v1/me/last-search`), pendant
qu'une recherche en arrière-plan cherche les offres publiées depuis. Une nouvelle offre
porte le badge « Nouveau » et se place selon son pourcentage. L'extraction des offres est
gardée 24 h (texte de l'offre seulement) : une offre déjà lue dans la journée n'est pas
réextraite.

## Mots-clés modifiables (implémenté, 12 décembre 2026)

Voir ADR-046. Sous « Ce que l'agent a retenu de votre CV », les mots-clés de la recherche
s'affichent en puces : « × » en retire un, le champ « Ajouter une technologie » en ajoute un
(8 au plus), « ↺ » rétablit un mot retiré. Le choix est enregistré par compte
(`GET/PUT /api/v1/me/search-keywords`) et appliqué par le serveur à chaque recherche depuis le
CV, y compris après une nouvelle version du CV. Chaque changement relance la recherche : les
offres déjà analysées gardent leur score (cache), les nouvelles sont analysées. Un mot ajouté
sert à chercher et à trier, jamais de compétence : le pourcentage affiché reste la
correspondance CV × offre.

## Mots-clés tirés des projets, expériences et présentation (implémenté, 12 décembre 2026)

Voir ADR-045. La page « Trouver des offres » montre ce que les projets et expériences
racontent (termes les plus répétés, « ×2 » quand plusieurs entrées les citent) et les sujets
cités seulement dans la présentation, que l'agent cherche aussi. Mots-clés : poste visé, 3
domaines, 2 outils les plus répétés, 2 intentions (6 au plus).

## Nouvelle version du CV (implémenté, 12 décembre 2026)

Voir ADR-044. Les candidatures et offres masquées restent (elles appartiennent au compte).
Quand un nouveau CV remplace celui des résultats, le serveur indique ce qui a changé pour la
recherche (`GET /api/v1/me/cv-change`) :

| Changement | Ce que fait la page |
|---|---|
| important : autres mots-clés, autre poste visé, autres domaines principaux, ≥ 30 % des compétences | nouvelle recherche (même mode, même lieu) |
| léger | mêmes offres, scores recalculés avec la nouvelle version |
| premier CV ou inconnu | nouvelle recherche |

À la prochaine connexion, le dernier CV est rouvert et la recherche part de lui.

## Recherche toujours active (implémenté, 11 décembre 2026)

- **Préchauffage** : dès que le CV est disponible, `POST /api/v1/search/warm` lit en arrière-plan
  les sources de la recherche spontanée (mêmes requêtes et cadence, cache 1 h, aucun LLM).
- **Réserve** : après les N offres choisies, la page fait analyser jusqu'à 3 offres de plus
  (`POST /api/v1/search/offer`, offres du tri rapide > 0). Une offre marquée « J'ai postulé » ou
  « Ne plus afficher » est remplacée aussitôt par la meilleure offre de la réserve.
- **Offres masquées** : `GET/PUT/DELETE /api/v1/me/dismissed`, liées au compte (500 au plus) ;
  le serveur les ajoute à `exclude` de chaque recherche, comme les candidatures. Section
  « Offres masquées » avec « Réafficher ».
- **Épuisement** : quand plus aucune offre pertinente n'est à analyser, la page annonce l'heure
  de la prochaine lecture des sources (1 h après la recherche, fin de leur cache) et relance la
  même recherche à ce moment-là.

Vérifié dans le navigateur (11 décembre 2026, compte et CV synthétiques) : 10 offres affichées,
réserve de 3 prête 111 s après la fin de la recherche ; « Ne plus afficher » puis « J'ai
postulé » : toujours 10 offres affichées 200 ms après ; après rechargement, la nouvelle
recherche ne montre ni l'une ni l'autre ; aucune erreur JavaScript.

## Recherche par société (implémenté, 18 décembre 2026)

Voir ADR-056. Onglet « Par société » de « Trouver des offres » : une barre de recherche prend
le nom d'une société (2 à 80 caractères), `POST /api/v1/search/company`
(`cv_id`, `company`, `location`, `analyse` 1..30, 10 par défaut).

```
nom de la société
  │ 1. find    flux RSS officiel de pfebooks.com cherché avec ce nom (100 offres, client poli
  │            1 requête/s, cache 1 h, rien du CV n'est envoyé)
  ▼
  │ 2. match   seules les offres dont le champ « entreprise » est cette société (forme
  │            juridique, accents, casse et petite faute ignorés) ; les offres d'autres
  │            sociétés qui citent le nom sont rangées à part (« cité »)
  ▼
  │ 3. rank    classement rapide pour le CV (sans modèle)
  ▼
  │ 4. analyse analyse complète des N meilleures (pipeline d'extraction commun : lecteur,
  │            rôles, spaCy, agent vérificateur) ; une offre déjà au catalogue PostgreSQL est
  │            notée tout de suite sans modèle, une nouvelle est extraite une fois et gardée
  ▼
  5. split     pertinents (≥ 45 %) en cartes d'offre ; les autres avec titre et domaines,
               bouton « Analyser » pour une analyse à la demande
```

- Les offres postulées ou masquées du compte sont exclues, comme dans toute recherche.
- Une recherche à la fois par serveur (`429 search_running` sinon).
- Limites : seule la source pfebooks.com ; une société qui publie sous un autre nom n'est pas
  trouvée (seule une orthographe très proche est acceptée) ; vérifiée par des tests avec une
  source simulée, pas encore dans le navigateur contre le vrai site.

## Mesures

Voir la section « Recherche de stage » de docs/PROGRESS.md (durée réelle, offres trouvées
et analysées, mesurées sur pfebooks.com avec le CV synthétique).

## Planifié / optionnel (non implémenté)

- Autres sources avec API ou autorisation (ex. API d'offres officielle) : optionnel.
- LinkedIn automatique : seulement avec une API autorisée par LinkedIn ; l'import en un clic
  le remplace.
- Scraping LinkedIn : refusé (conditions de LinkedIn, AGENTS.md), voir ADR-035.
- Cache de l'extraction des offres au-delà d'1 h (recherches suivantes plus rapides) :
  optionnel, demande de revenir sur le choix « TTL 1 h ».
- Alertes ou historique de recherche : non implémenté (seul le CV est conservé, ADR-036).
- Domaine « Mobile » (Flutter, Dart) absent de la taxonomie : ces compétences ne donnent pas
  de domaine de recherche.

### Résultats gardés, fiche et logo (ADR-059)

La recherche par société reste affichée quand on change de page (état tenu par
l'application) et revient après un rechargement (`GET /api/v1/me/last-company`). Chaque
sujet analysé montre sa fiche (missions, technologies demandées, profil recherché,
livrables, conditions), issue du pipeline commun et vérifiée par règles. Le logo de la
société est lu une fois et partagé par tous ses sujets.
