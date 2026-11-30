"""Private subprocess entrypoint: PDF bytes in, JSON result out; never a file path."""

import json
import sys

import pymupdf

from app.core.config import Settings
from app.documents.models import ParsingLimits
from app.documents.parser import PdfParsingError, parse_pdf
from app.documents.pipeline import analyze_document


def main() -> int:
    limits = ParsingLimits(
        max_bytes=int(sys.argv[1]), max_pages=int(sys.argv[2]), max_characters=int(sys.argv[3])
    )
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    content = sys.stdin.buffer.read(limits.max_bytes + 1)
    try:
        settings = Settings() if len(sys.argv) > 4 and sys.argv[4] == "hybrid" else None
        result = analyze_document(parse_pdf(content, limits), hybrid_settings=settings)
    except PdfParsingError as error:
        print(json.dumps({"code": error.code, "message": str(error)}))
        return 2
    print(json.dumps(result.model_dump(), ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
