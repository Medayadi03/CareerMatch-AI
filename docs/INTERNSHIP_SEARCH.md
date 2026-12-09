# Agent de recherche de stage

Page « Trouver des offres » (`#recherche`), endpoint `POST /api/v1/search/internships`.
Décision : ADR-035.

## Ce que fait l'agent (implémenté)

Le candidat tape une technologie ou un domaine (« Python », « data science »). Le lieu par
défaut est « Tunisie ».

**Recherche spontanée** : à l'ouverture de la page avec un CV analysé, ou avec le bouton
« ✨ Pour mon profil », l'agent part sans requête. Il lit les 50 dernières offres du lieu
(une requête) et les trie par les compétences du CV qu'elles citent.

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
| `plan` | mots-clés de recherche : la requête, plus sa forme canonique dans la taxonomie si elle diffère | non |
| `search` | flux RSS public de PFE Books ; le second mot-clé n'est lu que si la première lecture donne moins de 5 offres | non |
| `prefilter` | tri rapide : mots de la requête (et outils du domaine) présents dans le texte, compétences du CV citées (pondérées par le niveau de preuve) | non |
| `analyse` | **la même analyse que la page CV × Offre** (extraction de l'offre, juge de compétences, matching déterministe), une offre par passage dans la boucle | oui (local, Ollama) |
| `rank` | offres notées classées par score, puis les autres par tri rapide | non |

`analyse` boucle sur lui-même (arête conditionnelle) jusqu'à ce que la file soit vide :
10 offres au plus (`SEARCH_ANALYSE_TOP`, 1 à 20). Les offres suivantes sont listées sans
note, avec leur lien.

Chaque résultat affiche :
- le logo de l'entreprise, ou un monogramme coloré ;
- le score /100 en anneau et le verdict ;
- une barre des compétences obligatoires couvertes ;
- les exigences prouvées par le CV (✓) et les compétences obligatoires manquantes (✗) ;
- les types (PFE, Hybride…) et la date ;
- le lien vers l'offre d'origine.

Au-dessus, quatre indicateurs (offres trouvées, analysées, meilleur score, scores ≥ 45) et
des filtres (Toutes / Notées / Score ≥ 45, par type). Le bouton « Analyser en détail » envoie le texte de l'offre à la page CV × Offre
(ATS, revue recruteur, couche sémantique).

Les résultats restent affichés quand on passe à une autre page, par exemple après « Analyser
en détail ». Ils sont remplacés par la recherche suivante. Ils sont gardés en mémoire
seulement, sans localStorage, et masqués si un autre CV est analysé.

## Sources

| Source | Mode | Pourquoi |
|---|---|---|
| PFE Books | lecture automatique du flux RSS public (`?feed=job_feed&search_keywords=…&search_location=…`) | `robots.txt` l'autorise, aucune connexion, flux prévu pour être lu par des programmes |
| LinkedIn | **lien seulement** (recherche de stages préremplie) | les conditions de LinkedIn interdisent la lecture automatisée sans autorisation (AGENTS.md) ; le candidat ouvre le lien puis importe une offre (texte ou capture) dans la page CV × Offre |

Logos (demande de l'utilisateur, 9 décembre) :
- seules les offres analysées (10 au plus) sont concernées ;
- leur page est lue une fois, au même rythme et avec le même cache ;
- seul `hiringOrganization.logo` est gardé. Il vient des données JobPosting (JSON-LD) que
  le site publie pour les moteurs de recherche ;
- l'image doit être déposée sur pfebooks.com et ne jamais être le logo du site ;
- en cas d'échec, un monogramme s'affiche ;
- l'image est chargée par le navigateur sans référent (`no-referrer`).

Le point d'accès AJAX interne du site n'est pas utilisé.

Règles de politesse pour PFE Books (`app/search/pfebooks.py`) :
- une requête de flux par recherche (deux au plus) et une page par offre analysée (logo),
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
- LinkedIn automatique : seulement avec une API autorisée par LinkedIn.
- Scraping LinkedIn : refusé (conditions de LinkedIn, AGENTS.md), voir ADR-035.
- Analyse parallèle de plusieurs offres : possible (`parallel`) mais limitée par la mémoire
  GPU du LLM local ; non activée.
- Alertes ou historique de recherche : exige persistance et rétention, hors périmètre.
