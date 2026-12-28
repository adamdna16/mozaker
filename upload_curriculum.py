"""Upload a curriculum PDF to a reusable Gemini File Search store."""
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")
PDF = Path(os.getenv("CURRICULUM_PDF", str(BASE / "data" / "arabic.pdf"))).expanduser()
STORE_FILE = BASE / "store_name.txt"


def main() -> int:
    if not PDF.is_file():
        print(f"Curriculum PDF not found: {PDF}", file=sys.stderr)
        return 1
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY is missing. Add it to .env first.", file=sys.stderr)
        return 1

    client = genai.Client(api_key=api_key)
    store_name = STORE_FILE.read_text(encoding="utf-8").strip() if STORE_FILE.exists() else ""
    store = None
    if store_name:
        try:
            store = client.file_search_stores.get(name=store_name)
            print(f"Using existing store: {store.name}")
        except Exception as exc:
            print(f"Could not reuse stored File Search store; creating a new one: {exc}")

    if store is None:
        store = client.file_search_stores.create(config={"display_name": "arabic-curriculum"})
        print(f"Created store: {store.name}")

    operation = client.file_search_stores.upload_to_file_search_store(
        file=str(PDF),
        file_search_store_name=store.name,
        config={"display_name": PDF.stem},
    )

    while not operation.done:
        print("Indexing curriculum; please wait...")
        time.sleep(5)
        operation = client.operations.get(operation)

    STORE_FILE.write_text(store.name, encoding="utf-8")
    print(f"Done. Store name saved in {STORE_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
