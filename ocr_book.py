"""Extract selectable PDF text and OCR scanned pages with Gemini."""
import os
import sys
import time
from pathlib import Path

import pymupdf
from dotenv import load_dotenv
from google import genai
from google.genai import types

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")

PDF = Path(os.getenv("OCR_PDF", str(BASE / "data" / "arabic_g3.pdf"))).expanduser()
OUT = Path(os.getenv("OCR_OUTPUT_DIR", str(BASE / "ocr_g3"))).expanduser()
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

PROMPT = """انسخ كل النص العربي الظاهر في هذه الصفحة كما هو بالضبط، بما فيه التشكيل.
- حافظ على ترتيب القراءة (من اليمين لليسار ومن أعلى لأسفل).
- لا تشرح ولا تضف شيئًا من عندك.
- الصور والرسومات: اكتب وصفًا قصيرًا جدًا بين قوسين مثل [صورة: ولد يقرأ].
- التمارين والجداول اكتبها بنفس ترتيبها.
- إذا كانت الصفحة بدون نص اكتب: [صفحة بدون نص]"""


def main() -> int:
    if not PDF.is_file():
        print(f"PDF file not found: {PDF}", file=sys.stderr)
        return 1
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY is missing. Add it to .env before running OCR.", file=sys.stderr)
        return 1

    try:
        start = int(sys.argv[1]) if len(sys.argv) > 1 else 1
        requested_end = int(sys.argv[2]) if len(sys.argv) > 2 else None
    except ValueError:
        print("Usage: python ocr_book.py [start_page] [end_page]", file=sys.stderr)
        return 2

    client = genai.Client(api_key=api_key)
    OUT.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(PDF) as document:
        total = len(document)
        end = min(requested_end or total, total)
        if start < 1 or start > total or end < start:
            print(f"Invalid page range. PDF contains {total} pages.", file=sys.stderr)
            return 2

        for number in range(start, end + 1):
            output_path = OUT / f"page_{number:03d}.txt"
            if output_path.exists() and output_path.stat().st_size:
                continue

            page = document[number - 1]
            extracted = page.get_text().strip()
            if len(extracted) > 50:
                result = extracted
            else:
                image_bytes = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5)).tobytes("png")
                result = ""
                for attempt in range(3):
                    try:
                        response = client.models.generate_content(
                            model=MODEL,
                            contents=[
                                types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
                                PROMPT,
                            ],
                        )
                        result = (response.text or "").strip()
                        break
                    except Exception as exc:
                        print(f"Retry page {number} ({attempt + 1}/3): {exc}", file=sys.stderr)
                        if attempt < 2:
                            time.sleep(5 * (attempt + 1))
                if not result:
                    print(f"Failed page {number}; it can be retried later.", file=sys.stderr)
                    continue

            output_path.write_text(result, encoding="utf-8")
            print(f"Page {number}/{total} done")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
