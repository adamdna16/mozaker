"""Merge OCR page files into the curriculum file used by server.py."""
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
SOURCE_DIR = BASE / "ocr_g3"
OUTPUT = BASE / "data" / "data" / "texts" / "arabic_g3.txt"


def main() -> int:
    pages = sorted(SOURCE_DIR.glob("page_*.txt"))
    if not pages:
        print(f"No OCR pages found in: {SOURCE_DIR}")
        return 1

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    merged = []
    for path in pages:
        match = re.search(r"page_(\d+)\.txt$", path.name)
        if not match:
            continue
        page_number = int(match.group(1))
        try:
            content = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            print(f"Could not read {path.name}: {exc}")
            return 1
        if content:
            merged.append(f"\n\n=== صفحة {page_number} ===\n{content}")

    if not merged:
        print("OCR files were found, but they contained no readable text.")
        return 1

    OUTPUT.write_text("".join(merged).lstrip(), encoding="utf-8")
    print(f"Merged {len(merged)} pages into {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
