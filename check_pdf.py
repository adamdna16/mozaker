"""Inspect how much selectable text a PDF contains."""
import argparse
from pathlib import Path

import pymupdf


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", nargs="?", type=Path, default=Path("data/arabic_g3.pdf"))
    args = parser.parse_args()
    pdf_path = args.pdf.expanduser().resolve()
    if not pdf_path.is_file():
        parser.error(f"PDF file not found: {pdf_path}")

    with pymupdf.open(pdf_path) as document:
        total = len(document)
        with_text = sum(1 for page in document if len(page.get_text().strip()) > 50)

    print(f"Pages: {total}")
    print(f"Pages with selectable text: {with_text}")
    print(f"Pages likely needing OCR: {total - with_text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
