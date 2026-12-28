"""Manual Gemini API smoke test. Not run in CI."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY is missing. Add it to .env first.", file=sys.stderr)
        return 1

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        contents="اشرح لي الفاعل في اللغة العربية في جملتين بسيطتين",
    )
    print(response.text or "The model returned no text.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
