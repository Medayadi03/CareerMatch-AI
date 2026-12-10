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

Une recherche à la fois (`429 search_running` sinon). Le LLM local traite les offres l'une
après l'autre.

## Mesures

Voir la section « Recherche de stage » de docs/PROGRESS.md (durée réelle, offres trouvées
et analysées, mesurées sur pfebooks.com avec le CV synthétique).

## Planifié / optionnel (non implémenté)

- Autres sources avec API ou autorisation (ex. API d'offres officielle) : optionnel.
- LinkedIn automatique : seulement avec une API autorisée par LinkedIn ; l'import en un clic
  le remplace.
- Scraping LinkedIn : refusé (conditions de LinkedIn, AGENTS.md), voir ADR-035.
- Analyse parallèle de plusieurs offres : possible (`parallel`) mais limitée par la mémoire
  GPU du LLM local ; non activée.
- Alertes ou historique de recherche : non implémenté (seul le CV est conservé, ADR-036).
- Domaine « Mobile » (Flutter, Dart) absent de la taxonomie : ces compétences ne donnent pas
  de domaine de recherche.
