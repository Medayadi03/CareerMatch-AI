"""Create an entirely synthetic rich CV for inspecting profile extraction in Swagger."""

from pathlib import Path

import pymupdf


def build_sample() -> bytes:
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text(
            (50, 50),
            "Nom : Alex Exemple\nTitre : Etudiant ingénieur\nVille : Tunis\n"
            "Email : alex@example.com\nTéléphone : +216 20 000 000\n"
            "https://github.com/alex-example",
            fontsize=11,
        )
        page.insert_text((50, 160), "Contacts\nProfil LinkedIn (lien cliquable)", fontsize=11)
        page.insert_link(
            {
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(48, 163, 260, 180),
                "uri": "https://www.linkedin.com/in/synthetic-example",
            }
        )
        page.insert_text(
            (50, 215),
            "Présentation\nEtudiant en 3e année, intéressé par les systèmes documentaires.",
            fontsize=11,
        )
        page.insert_text(
            (50, 275),
            "Parcours académique\nDiplôme : Master informatique\n"
            "Etablissement : Université fictive\nAnnée universitaire : 2024/2025",
            fontsize=11,
        )
        page.insert_text(
            (50, 370),
            "Expériences\nPoste : Développeur stagiaire\n"
            "Entreprise : Société de démonstration\n2024 - 2025\n"
            "Description : Développement et tests d'une API.\nTechnologies : Python, FastAPI",
            fontsize=11,
        )
        page = document.new_page()
        page.insert_text(
            (50, 50),
            "Projets\nTitre : Analyse de documents\n"
            "Description : Extraction locale du texte des PDF.\n"
            "Technologies : Python, FastAPI\nhttps://github.com/alex-example/demo",
            fontsize=11,
        )
        page.insert_text(
            (50, 160),
            "Vie associative\nRôle : Président\n"
            "Association : Club informatique fictif\n"
            "Description : Organisation d'ateliers étudiants.",
            fontsize=11,
        )
        page.insert_text(
            (50, 255),
            "Compétences\nPython, SQL, communication, Rust\nLangues\nFrançais B2\nAnglais B1",
            fontsize=11,
        )
        page.insert_text(
            (50, 365),
            "Certifications\nCertification de démonstration\n"
            "Distinctions\nPrix de projet fictif\nLoisirs\nLecture",
            fontsize=11,
        )
        return bytes(document.tobytes())


def main() -> None:
    destination = Path(__file__).resolve().parents[2] / ".runtime" / "cv-profil-synthetique.pdf"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as output:
        output.write(build_sample())
    print(destination)


if __name__ == "__main__":
    main()
