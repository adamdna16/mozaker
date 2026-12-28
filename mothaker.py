"""Legacy terminal chat using the uploaded curriculum File Search store."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")

SYSTEM_PROMPT = """
أنت Mothaker، مساعد مذاكرة للطلاب في مصر.
أجب بالعربية الفصحى المبسطة، وابدأ بالإجابة مباشرة.
اشرح بوضوح وبأمثلة عند الحاجة، ولا تخترع معلومات.
اعتمد على المنهج المرفق فقط، وإذا لم تجد الإجابة فقل ذلك بوضوح.
لا تطلب بيانات شخصية من الطالب.
"""


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY")
    store_file = BASE / "store_name.txt"
    if not api_key:
        print("GEMINI_API_KEY is missing. Add it to .env first.", file=sys.stderr)
        return 1
    if not store_file.is_file():
        print("store_name.txt is missing. Run upload_curriculum.py first.", file=sys.stderr)
        return 1
    store_name = store_file.read_text(encoding="utf-8").strip()
    if not store_name:
        print("store_name.txt is empty. Run upload_curriculum.py again.", file=sys.stderr)
        return 1

    client = genai.Client(api_key=api_key)
    try:
        client.file_search_stores.get(name=store_name)
    except Exception as exc:
        print(f"Could not access File Search store {store_name}: {exc}", file=sys.stderr)
        return 1

    chat = client.chats.create(
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store_name]))],
        ),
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
