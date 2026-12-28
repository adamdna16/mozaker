"""Merge OCR page files into a separate curriculum text file without overwriting the source book."""
import argparse
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
SOURCE_DIR = BASE / "ocr_g3"
DEFAULT_OUTPUT = BASE / "data" / "data" / "texts" / "arabic_g3_ocr_merged.txt"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Merged output file")
    args = parser.parse_args()

    pages = sorted(SOURCE_DIR.glob("page_*.txt"))
    if not pages:
        print(f"No OCR pages found in: {SOURCE_DIR}")
        return 1

    merged = []
    for path in pages:
        match = re.search(r"page_(\d+)\.txt$", path.name)
        if not match:
            continue
        page_number = int(match.group(1))
        try:
            page_text = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            print(f"Could not read {path.name}: {exc}")
            return 1
        if page_text:
            merged.append(f"\n\n=== صفحة {page_number} ===\n{page_text}")

    if not merged:
        print("OCR files were found, but they contained no readable text.")
        return 1

    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(merged).lstrip(), encoding="utf-8")
    print(f"Merged {len(merged)} pages into {output}")
    print("The original curriculum file was not changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
