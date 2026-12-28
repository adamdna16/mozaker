"""Simple Gemini terminal chat for development smoke tests."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")

SYSTEM_PROMPT = """
أنت مُذاكِر، مساعد مذاكرة للطلاب في مصر.
أجب بالعربية الفصحى المبسطة، واشرح بوضوح وبأمثلة عند الحاجة.
لا تخترع معلومات ولا تطلب بيانات شخصية.
"""


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY is missing. Add it to .env first.", file=sys.stderr)
        return 1

    client = genai.Client(api_key=api_key)
    chat = client.chats.create(
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT),
    )
    print("أنا مُذاكِر. اكتب «خروج» لإنهاء المحادثة.")
    while True:
        try:
            message = input("أنت: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if message.casefold() in {"خروج", "exit", "quit"}:
            break
        if not message:
            continue
        try:
            response = chat.send_message(message)
            print("مُذاكِر:", response.text or "لم يصل رد نصي. حاول مرة أخرى.")
        except Exception as exc:
            print(f"تعذر الحصول على رد: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
