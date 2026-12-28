"""Merge curriculum text files selected by a filename keyword."""
import argparse
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Folder containing .txt files")
    parser.add_argument("output", type=Path, help="Output text file")
    parser.add_argument("keyword", nargs="?", default="", help="Optional filename filter")
    args = parser.parse_args()

    if not args.folder.is_dir():
        parser.error(f"Input folder does not exist: {args.folder}")

    files = sorted(
        path for path in args.folder.iterdir()
        if path.is_file() and path.suffix.lower() == ".txt" and args.keyword in path.name
    )
    if not files:
        print("No matching text files found.")
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as output:
        for path in files:
            output.write(f"\n\n=== {path.name} ===\n")
            output.write(path.read_text(encoding="utf-8", errors="replace"))

    print(f"Merged {len(files)} files into {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
