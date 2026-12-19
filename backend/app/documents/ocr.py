"""Image -> text with local Tesseract OCR (CPU, 0 LLM token), in an isolated child process.

Used for job offers given as screenshots (LinkedIn shows offers as images). The image is
untrusted: decoding, preprocessing and Tesseract all run in a child process with a timeout
and, on Linux, a memory cap; nothing is written to disk. The text then goes through exactly
the same pipeline as a pasted offer.

Preprocessing (deterministic): drop transparency, convert to grey, upscale x2 when the image
is narrower than 1600 px (screen text is small; Tesseract reads best around 30 px letters).
"""

import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from time import perf_counter

from pydantic import BaseModel, ValidationError

MAX_PIXELS = 40_000_000  # 8000 x 5000: far above a screenshot, stops decompression bombs
UPSCALE_BELOW = 1600
MEMORY_CAP = 1536 * 1024 * 1024
LOW_CONFIDENCE = 60.0  # mean word confidence (0-100) under which a line is flagged


class OcrInfo(BaseModel):
    engine: str
    languages: str
    image_format: str
    width: int
    height: int
    upscaled: bool
    lines: int
    characters: int
    mean_confidence: float | None
    low_confidence_lines: list[str]
    corrections: list[str] = []
    unverified: list[str] = []  # technologies found in no lexicon: possible misreads
    # Cross-validation with the VLM (app/offers/crossread.py); empty when it did not run.
    vision_model: str | None = None
    vision_error: str | None = None  # why the VLM was skipped (Tesseract alone then)
    vision_ms: float | None = None
    unconfirmed: list[str] = []  # read by the VLM alone: shown, not scored
    witness_only: list[str] = []  # read by Tesseract alone: reported, not added
    wall_ms: float


class OcrOutput(BaseModel):
    text: str
    info: OcrInfo


class OcrError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def image_format(data: bytes) -> str | None:
    """Format from the file's magic bytes (the declared type is not trusted)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def parse_tsv(tsv: str) -> list[tuple[str, float]]:
    """Tesseract TSV -> [(line text, mean word confidence)] in reading order.

    Words without letters or digits and with a low confidence are dropped: they are icons
    read as symbols (LinkedIn's bullets, logos).
    """
    lines: dict[tuple[str, str, str, str], list[tuple[str, float]]] = {}
    for row in tsv.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) < 12 or cells[0] != "5":
            continue
        word, confidence = cells[11].strip(), float(cells[10])
        if not word or confidence < 0:
            continue
        if not any(c.isalnum() for c in word) and confidence < LOW_CONFIDENCE:
            continue
        key = (cells[1], cells[2], cells[3], cells[4])  # page, block, paragraph, line
        lines.setdefault(key, []).append((word, confidence))
    return [
        (" ".join(w for w, _ in words), sum(c for _, c in words) / len(words))
        for words in lines.values()
    ]


def _prepare(data: bytes) -> tuple[bytes, str, int, int, bool]:
    import pymupdf

    kind = image_format(data)
    if kind is None:
        raise OcrError(415, "unsupported_image", "Image PNG, JPEG ou WebP requise.")
    try:
        pix = pymupdf.Pixmap(data)
    except Exception:
        raise OcrError(422, "unreadable_image", "Image illisible ou corrompue.") from None
    width, height = pix.width, pix.height
    if width * height > MAX_PIXELS:
        raise OcrError(413, "image_too_large", "Image trop grande (40 mégapixels maximum).")
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    if pix.colorspace is not None and pix.colorspace.n != 1:
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
    upscaled = width < UPSCALE_BELOW
    if upscaled:
        pix = pymupdf.Pixmap(pix, width * 2, height * 2, None)
    return pix.tobytes("png"), kind, width, height, upscaled


def run_ocr(data: bytes, languages: str, timeout: float) -> OcrOutput:
    """The work itself (runs inside the child process)."""
    started = perf_counter()
    png, kind, width, height, upscaled = _prepare(data)
    binary = shutil.which("tesseract")
    if binary is None:
        raise OcrError(503, "ocr_unavailable", "Tesseract n'est pas installé sur le serveur.")
    try:
        result = subprocess.run(
            [binary, "stdin", "stdout", "-l", languages, "--psm", "3", "tsv"],
            input=png,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise OcrError(504, "ocr_timeout", "Délai de lecture de l'image dépassé.") from None
    if result.returncode != 0:
        raise OcrError(500, "ocr_failed", "La lecture de l'image n'a pas abouti.")
    lines = parse_tsv(result.stdout.decode("utf-8", errors="replace"))
    text = "\n".join(line for line, _ in lines)
    confidences = [c for _, c in lines]
    return OcrOutput(
        text=text,
        info=OcrInfo(
            engine="tesseract",
            languages=languages,
            image_format=kind,
            width=width,
            height=height,
            upscaled=upscaled,
            lines=len(lines),
            characters=len(text),
            mean_confidence=round(sum(confidences) / len(confidences), 1) if lines else None,
            low_confidence_lines=[line for line, c in lines if c < LOW_CONFIDENCE][:10],
            wall_ms=round((perf_counter() - started) * 1000, 1),
        ),
    )


# Classic OCR confusions, undone only when they give back a known technology name.
# Glyphs Tesseract confuses on blurred captures (observed: 'FastAPt' for FastAPI,
# 'Kubemetes' for Kubernetes). A swap is kept only if it yields a known technology.
CONFUSIONS = (
    ("l", "I"), ("I", "l"), ("1", "l"), ("1", "I"), ("0", "O"), ("O", "0"), ("rn", "m"),
    ("m", "rn"), ("5", "S"), ("t", "I"), ("I", "t"), ("cl", "d"), ("d", "cl"), ("vv", "w"),
    ("8", "B"), ("6", "G"), ("u", "n"), ("n", "u"), ("ii", "u"), ("li", "h"),
)  # fmt: skip
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+#-]*[A-Za-z0-9+#]")
# A bullet '•' read as another sign or as a lone 'e'/'o', before a capital: '+ Étudiant'.
_MISREAD_BULLET = re.compile(r"^(?:[+*«»°¢©®]|[eo])\s+(?=[A-ZÀ-Ý])")


def fix_ocr_text(
    text: str, lexicon: dict[str, str], fallback: Callable[[str], str | None] | None = None
) -> tuple[str, list[str]]:
    """Deterministic post-correction (parent side). Returns (text, ['FastAPl -> FastAPI']).

    `lexicon` maps casefolded technology names to their spelling. A token is changed only
    if it is NOT a known name and ONE confusion makes it one; ordinary words are untouched.
    `fallback` (optional) proposes the closest technology for a token no confusion fixes
    (edit distance, dictionary words excluded): 'LangChian' -> LangChain.
    """
    corrections: list[str] = []

    def fix_token(match: re.Match[str]) -> str:
        token = match.group()
        if token.casefold() in lexicon or not any(c.isalpha() for c in token):
            return token  # a number ("Sujet 53") is never a misread name ("S3")
        for wrong, right in CONFUSIONS:
            start = token.find(wrong)
            while start != -1:
                candidate = token[:start] + right + token[start + len(wrong) :]
                if candidate.casefold() in lexicon:
                    official = lexicon[candidate.casefold()]  # '0'/'O' says nothing of case
                    corrections.append(f"{token} -> {official}")
                    return official
                start = token.find(wrong, start + 1)
        closest = fallback(token) if fallback else None
        if closest:
            corrections.append(f"{token} -> {closest}")
            return closest
        return token

    lines = []
    for line in text.splitlines():
        bullet = _MISREAD_BULLET.sub("• ", line)
        if bullet != line:
            corrections.append(f"{line.split()[0]} -> • (puce)")
        lines.append(_TOKEN.sub(fix_token, bullet))
    return "\n".join(lines), list(dict.fromkeys(corrections))


def ocr_isolated(data: bytes, languages: str, timeout: float) -> OcrOutput:
    """Run the OCR in a child process; the parent never decodes the image."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "app.documents.ocr", languages, str(timeout)],
            input=data,
            capture_output=True,
            timeout=timeout + 10,
            check=False,
            cwd=Path(__file__).resolve().parents[2],
        )
    except subprocess.TimeoutExpired:
        raise OcrError(504, "ocr_timeout", "Délai de lecture de l'image dépassé.") from None
    except OSError:
        raise OcrError(503, "ocr_unavailable", "Lecture d'image indisponible.") from None
    try:
        if result.returncode == 2:
            error = json.loads(result.stdout)
            raise OcrError(int(error["status"]), str(error["code"]), str(error["message"]))
        if result.returncode == 0:
            return OcrOutput.model_validate_json(result.stdout)
    except (ValidationError, ValueError, KeyError):
        pass
    # stderr is not echoed: it may contain text read from the image.
    raise OcrError(500, "ocr_failed", "La lecture de l'image n'a pas abouti.")


def _main() -> int:
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_CAP, MEMORY_CAP))
    languages, timeout = sys.argv[1], float(sys.argv[2])
    try:
        output = run_ocr(sys.stdin.buffer.read(), languages, timeout)
    except OcrError as error:
        sys.stdout.write(
            json.dumps({"status": error.status, "code": error.code, "message": str(error)})
        )
        return 2
    sys.stdout.write(output.model_dump_json())
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
