"""Scanned PDF pages -> text lines with their geometry (local Tesseract, no model, 0 token).

Used by the subject documents (app/subjects): a company catalogue is often a scan. Only the
pages without extractable text are read here; the other pages keep the PDF's own text.

- Isolation: rendering and Tesseract run in a child process with a timeout and, on Linux, a
  memory cap (as app/documents/ocr.py for images). The parent never renders the PDF.
- Geometry: each line keeps its box in PDF points and a size estimated from the tallest
  word of the line, so titles are still found by their size (app/subjects/reader.py). Bold
  is unknown on a scan.
- Speed: pages are read in parallel (several Tesseract processes, one thread each).
"""

import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter

from pydantic import BaseModel, ValidationError

from app.documents.ocr import LOW_CONFIDENCE, MEMORY_CAP, OcrError

DPI = 200  # 9-10 pt body text: 93 % mean confidence measured on synthetic scans (300 not compared)
MAX_PAGE_PIXELS = 25_000_000  # an oversized page is rendered at a lower resolution
PAGE_SECONDS = 60.0  # one page; a page that takes longer is skipped and reported


class OcrLine(BaseModel):
    page: int
    text: str
    bbox: tuple[float, float, float, float]  # PDF points
    font_size: float  # estimated: tallest word of the line, in points
    confidence: float


class PdfOcrOutput(BaseModel):
    lines: list[OcrLine]
    pages: list[int]  # pages read
    failed: list[int]  # pages not read (timeout, Tesseract error)
    mean_confidence: float | None
    low_confidence_lines: int
    wall_ms: float


def tsv_lines(tsv: str, page: int, scale: float) -> list[OcrLine]:
    """Tesseract TSV (pixels) -> lines in reading order, boxes and sizes in PDF points."""
    words: dict[tuple[str, str, str], list[tuple[str, float, int, int, int, int]]] = {}
    for row in tsv.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) < 12 or cells[0] != "5":
            continue
        word, confidence = cells[11].strip(), float(cells[10])
        if not word or confidence < 0:
            continue
        if not any(c.isalnum() for c in word) and confidence < LOW_CONFIDENCE:
            continue  # icons and bullets read as symbols
        left, top, width, height = (int(v) for v in cells[6:10])
        words.setdefault((cells[2], cells[3], cells[4]), []).append(
            (word, confidence, left, top, width, height)
        )
    lines: list[OcrLine] = []
    for items in words.values():
        x0 = min(w[2] for w in items) / scale
        y0 = min(w[3] for w in items) / scale
        x1 = max(w[2] + w[4] for w in items) / scale
        y1 = max(w[3] + w[5] for w in items) / scale
        lines.append(
            OcrLine(
                page=page,
                text=" ".join(w[0] for w in items),
                bbox=(round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)),
                font_size=round(max(w[5] for w in items) / scale, 1),
                confidence=round(sum(w[1] for w in items) / len(items), 1),
            )
        )
    return lines


def _render(document: object, number: int) -> tuple[bytes, float]:
    import pymupdf

    page = document.load_page(number - 1)  # type: ignore[attr-defined]
    zoom = DPI / 72
    pixels = page.rect.width * page.rect.height * zoom * zoom
    if pixels > MAX_PAGE_PIXELS:
        zoom *= (MAX_PAGE_PIXELS / pixels) ** 0.5
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
    return pix.tobytes("png"), zoom


def _tesseract(binary: str, png: bytes, languages: str) -> str | None:
    try:
        result = subprocess.run(
            [binary, "stdin", "stdout", "-l", languages, "--psm", "3", "tsv"],
            input=png,
            capture_output=True,
            timeout=PAGE_SECONDS,
            check=False,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},  # parallelism is across pages
        )
    except subprocess.TimeoutExpired:
        return None
    return result.stdout.decode("utf-8", errors="replace") if result.returncode == 0 else None


def run_pdf_ocr(content: bytes, pages: list[int], languages: str, workers: int) -> PdfOcrOutput:
    """The work itself (child process)."""
    import pymupdf

    started = perf_counter()
    binary = shutil.which("tesseract")
    if binary is None:
        raise OcrError(503, "ocr_unavailable", "Tesseract n'est pas installé sur le serveur.")
    lines: list[OcrLine] = []
    failed: list[int] = []
    with pymupdf.open(stream=content, filetype="pdf") as document:
        # Rendering stays in this thread (PyMuPDF is not thread-safe); Tesseract runs beside.
        with ThreadPoolExecutor(max_workers=workers) as pool:
            jobs = []
            for number in pages:
                png, zoom = _render(document, number)
                jobs.append((number, zoom, pool.submit(_tesseract, binary, png, languages)))
            for number, zoom, job in jobs:
                tsv = job.result()
                if tsv is None:
                    failed.append(number)
                else:
                    lines.extend(tsv_lines(tsv, number, zoom))
    confidences = [line.confidence for line in lines]
    return PdfOcrOutput(
        lines=lines,
        pages=[p for p in pages if p not in failed],
        failed=failed,
        mean_confidence=round(sum(confidences) / len(confidences), 1) if lines else None,
        low_confidence_lines=sum(1 for c in confidences if c < LOW_CONFIDENCE),
        wall_ms=round((perf_counter() - started) * 1000, 1),
    )


def workers_for(pages: int) -> int:
    return max(1, min(4, (os.cpu_count() or 2) // 2, pages))


def ocr_pdf_isolated(content: bytes, pages: list[int], languages: str) -> PdfOcrOutput:
    """Read the given pages (1-based) of a scanned PDF in a child process."""
    workers = workers_for(len(pages))
    timeout = 30 + PAGE_SECONDS * -(-len(pages) // workers)
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "app.documents.pdf_ocr",
                languages,
                ",".join(map(str, pages)),
                str(workers),
            ],
            input=content,
            capture_output=True,
            timeout=timeout,
            check=False,
            cwd=Path(__file__).resolve().parents[2],
        )
    except subprocess.TimeoutExpired:
        raise OcrError(504, "ocr_timeout", "Délai de lecture des pages scannées dépassé.") from None
    except OSError:
        raise OcrError(503, "ocr_unavailable", "Lecture des pages scannées indisponible.") from None
    try:
        if result.returncode == 2:
            error = json.loads(result.stdout)
            raise OcrError(int(error["status"]), str(error["code"]), str(error["message"]))
        if result.returncode == 0:
            return PdfOcrOutput.model_validate_json(result.stdout)
    except (ValidationError, ValueError, KeyError):
        pass
    # stderr is not echoed: it may contain text read from the document.
    raise OcrError(500, "ocr_failed", "La lecture des pages scannées n'a pas abouti.")


def _main() -> int:
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_CAP, MEMORY_CAP))
    languages, pages, workers = sys.argv[1], sys.argv[2], int(sys.argv[3])
    try:
        numbers = [int(p) for p in pages.split(",") if p]
        output = run_pdf_ocr(sys.stdin.buffer.read(), numbers, languages, workers)
    except OcrError as error:
        sys.stdout.write(
            json.dumps({"status": error.status, "code": error.code, "message": str(error)})
        )
        return 2
    sys.stdout.write(output.model_dump_json())
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
