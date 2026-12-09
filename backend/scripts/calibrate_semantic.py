"""Measure bge-m3 cosines on synthetic pairs to justify the semantic thresholds.

Usage (local Ollama with bge-m3):
    PYTHONPATH=. python scripts/calibrate_semantic.py [--url http://localhost:11434]

Prints every pair, then how SENSE_THRESHOLD separates related from unrelated sentences.
Synthetic sentences only (no real CV). A small set: it bounds the threshold, it does not
prove a general precision.
"""

import argparse

from app.semantic.embeddings import OllamaEmbedder, cosine
from app.semantic.retrieval import SENSE_THRESHOLD

# (requirement or query, CV sentence, related?)
SENTENCES = [
    ("Computer Vision", "Classification d'images de défauts avec un CNN", True),
    ("vision par ordinateur", "Classification d'images de défauts avec un CNN", True),
    ("Machine Learning", "Entraînement d'un modèle XGBoost pour prédire la demande", True),
    ("NLP", "Développement d'un chatbot RAG avec FastAPI et LangChain", True),
    ("Docker", "Conteneurisation de l'application et déploiement", True),
    ("travail en équipe", "Projet réalisé en équipe de 4 étudiants en méthode Scrum", True),
    ("MLOps", "Déploiement d'un modèle avec MLflow et suivi des expériences", True),
    ("Machine Learning", "Cycle ingénieur en informatique industrielle (3e année)", False),
    ("SQL", "Développement d'un chatbot RAG avec FastAPI et LangChain", False),
    ("Java", "Développement d'un site web en JavaScript et React", False),
    ("Computer Vision", "Gestion de la trésorerie d'une association étudiante", False),
    ("Kubernetes", "Rédaction de la documentation utilisateur", False),
]
# Bare names (skills list): shown to document why they are excluded from "sens".
NAMES = [
    ("Machine Learning", "Kubernetes", False),
    ("Java", "JavaScript", False),
    ("Azure", "Docker", False),
    ("Excel", "Kubernetes", False),
    ("LangGraph", "LangChain", True),
    ("MLflow", "DVC", True),
    ("PyTorch", "TensorFlow", True),
    ("Azure", "AWS", True),
]


def measure(embedder: OllamaEmbedder, pairs: list[tuple[str, str, bool]]) -> list[float]:
    vectors = embedder.embed([text for pair in pairs for text in pair[:2]])
    values = [cosine(vectors[2 * i], vectors[2 * i + 1]) for i in range(len(pairs))]
    for (left, right, related), value in zip(pairs, values, strict=True):
        print(f"{value:.3f} {'lié    ' if related else 'non lié'} {left} | {right}")
    return values


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:11434")
    args = parser.parse_args()
    embedder = OllamaEmbedder(args.url, "bge-m3", timeout_seconds=120)
    print("== Phrases du CV")
    values = measure(embedder, SENTENCES)
    kept = [rel for (_, _, rel), v in zip(SENTENCES, values, strict=True) if v >= SENSE_THRESHOLD]
    related = sum(rel for _, _, rel in SENTENCES)
    print(
        f"seuil {SENSE_THRESHOLD}: {sum(kept)}/{related} liées retenues, "
        f"{len(kept) - sum(kept)} non liée(s) retenue(s)"
    )
    print("== Noms seuls (exclus du critère « sens »)")
    measure(embedder, NAMES)


if __name__ == "__main__":
    main()
