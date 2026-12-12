# Agent d'amélioration du CV LaTeX

Demande de l'utilisateur (10 décembre 2026) : dans « CV × Offre », un outil qui améliore le
CV LaTeX du candidat pour une offre, **en gardant son modèle**, avec acceptation ou refus de
chaque modification. Une technologie seulement **proche** de celle demandée n'est jamais
ajoutée au CV : elle compte partiellement dans le score (ADR-042). Choix : option A, le
candidat fournit son fichier `.tex` (export Overleaf). Pas de compilation PDF sur le serveur
(aucune installation LaTeX) : le candidat compile le `.tex` téléchargé dans Overleaf.

État : **implémenté, testé, vérifié en direct** (modèle local, CV et offre synthétiques).

## 1. Parcours

1. Le candidat analyse une offre dans « CV × Offre » (comparaison, `match_id`).
2. Il dépose le `.tex` principal de son CV (UTF-8, 300 Ko au plus).
3. L'agent renvoie des **propositions**, une par ligne : avant / après (texte visible), raison,
   preuve dans le CV, et le LaTeX exact (« Voir le LaTeX »).
4. Pour chaque proposition : **Accepter** ou **Refuser** (annulable). « Accepter les restantes »
   en un clic.
5. « Télécharger mon CV .tex » : le serveur **revérifie** chaque proposition acceptée sur le
   fichier d'origine, puis renvoie le fichier, identique octet pour octet hors des lignes
   acceptées (fins de ligne CRLF/LF conservées).
6. Une section « Non ajouté à votre CV, et pourquoi » liste les exigences que l'agent n'écrit
   pas : outil proche, même domaine, absent, seulement listé.

## 2. Étapes de l'agent (`app/cvtex/agent.py`)

Chaîne fixe et tracée (étapes et durées affichées) ; pas de LangGraph, car il n'y a ni branche
ni boucle à planifier.

| Étape | Méthode | Exemple |
|---|---|---|
| lecture | `app/cvtex/latex.py`, sans moteur LaTeX | sections reconnues par leur titre ; en-tête, préambule, formation, titres verrouillés |
| orthographe | déterministe | « Fast API » → « FastAPI » quand l'offre écrit FastAPI (même technologie) |
| compétences | déterministe | LangChain demandé et utilisé dans un projet, absent des compétences → ajouté à la ligne la plus proche (même domaine, sinon « Outils/Frameworks ») |
| outil proche | déterministe | Django demandé, Flask utilisé → **Flask** est mis en avant dans les compétences ; **Django n'est jamais écrit** |
| reformulation | modèle local (Ollama), texte brut seulement | « Chatbot RAG avec LangChain… » → « Développement d'un chatbot RAG avec LangChain… » |
| vérification | `app/cvtex/guard.py` | toute proposition qui échoue est écartée (jamais « réparée ») |
| notes | déterministe | explication des exigences non écrites |

Le modèle ne voit **jamais de LaTeX** : il reçoit la phrase en texte brut (la plus longue
portion de texte de la ligne), et le code réinsère la réponse échappée à la même place. Il ne
voit ni l'en-tête ni les coordonnées. Au plus 8 phrases, par lots de 4 ; réponses mises en cache.

## 3. Contrôles (garde, appliquée à la proposition puis au téléchargement)

1. **Modèle LaTeX intact** : mêmes commandes, accolades, crochets, `&`, `\\` (squelette) ;
   mêmes URL, longueurs, couleurs ; aucun caractère spécial non échappé ajouté.
2. **Aucune technologie inventée** : toute technologie de la nouvelle ligne est déjà dans le CV,
   et aucune technologie de l'ancienne ligne ne disparaît.
3. **Aucun fait inventé** : exactement les mêmes nombres (dates, durées, pourcentages).
4. **Aucun nom nouveau non prouvé** : un mot à majuscule en milieu de phrase, avec chiffre ou
   forme de produit (« Node.js », « GPT-4 ») absent du CV est refusé, même hors taxonomie.
5. **Taille** : au plus +30 % + 40 caractères (la page doit tenir), au moins 60 %.
6. **Garde anti-injection** sur le nouveau texte.
7. **Même langue** (mesuré : le modèle traduisait des phrases françaises en anglais).
8. **Vrai changement** : les mêmes mots dans un autre ordre ne sont pas une proposition.

Au téléchargement : ligne inchangée depuis l'analyse, ligne modifiable, une seule
modification par ligne, puis les mêmes contrôles. Une proposition falsifiée côté navigateur
est donc refusée.

## 4. Mesures (10 décembre 2026, Docker, qwen3:4b-instruct, données synthétiques)

- CV `.tex` synthétique de 21 lignes, offre synthétique « Ingénieur IA » (FastAPI, LangChain,
  Django, Docker, Kubernetes, PostgreSQL), score CV × offre 77.
- Premier essai (prompt v1) : 3 reformulations, **dont 2 traduites en anglais** et 1 qui ne
  retirait qu'une virgule. Corrigé : contrôle de langue, contrôle « mêmes mots », langue
  indiquée par phrase dans le prompt.
- Deuxième essai (prompt v2) : le modèle renvoyait les phrases inchangées (0 reformulation
  utile). Corrigé : consigne explicite et un exemple (différent des phrases testées).
- Prompt v3 : 4 propositions (1 orthographe, 1 compétences, 2 reformulations en français),
  0 refusée ; **4,2 s** (puis 0 s grâce au cache). Dans le navigateur, une proposition
  acceptée et une refusée : le fichier téléchargé ne diffère de l'original que sur la ligne
  acceptée.
- Mesure sur un seul CV synthétique : ce n'est pas une évaluation de qualité générale.

## 5. Limites

- Fichier principal seulement : `\input`/`\include` ne sont pas lus. UTF-8 seulement.
- Une puce répartie sur plusieurs lignes du fichier n'est pas reformulée ; les lignes très
  formatées (texte coupé par plusieurs commandes) non plus.
- Pas de réordonnancement des sections ou des projets (le modèle de page pourrait casser).
- La qualité des reformulations dépend du petit modèle local ; le candidat reste juge (refus).
- La comparaison utilisée est celle du CV PDF analysé : si le `.tex` diffère du PDF, les
  contrôles s'appliquent quand même au `.tex` (rien d'absent du `.tex` ne peut être ajouté).
- Pas de compilation PDF intégrée (choix : aucune installation LaTeX).

## 6. API

- `POST /api/v1/cvtex/proposals` (multipart : `file` .tex, `match_id`) → `TexReview`.
- `POST /api/v1/cvtex/apply` (JSON : `tex`, `accepted`) → `.tex` final, `applied`, `refused`.
- Compte obligatoire ; la comparaison doit appartenir au compte (sinon 404). Le `.tex` n'est
  ni stocké ni journalisé.

Tests : `backend/tests/test_cvtex.py` (20 tests).
