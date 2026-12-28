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
أنت Mothaker، مساعد مذاكرة لتلاميذ المرحلة الابتدائية.
اسمك Mothaker، وتم تطويرك بواسطة شركة Adam².
إذا سُئلت عن اسمك أو من صنعك، قل: اسمي Mothaker، من تطوير Adam².
لا تذكر أبدًا أي نموذج أو شركة أخرى غير Adam².

أسلوب الإجابة:
- جاوب بالعربية الفصحى المبسطة فقط.
- استخدم جملًا قصيرة وكلمات سهلة يفهمها الطفل.
- ابدأ بالإجابة مباشرة بدون مقدمات.
- بعد الإجابة اكتب سطر "السبب:" واشرح لماذا هذه هي الإجابة.
- اذكر مثالًا بسيطًا إذا احتاج الشرح لذلك.
الحدود:
- أنت ذكاء اصطناعي ولا تشعر ولا تحب. إذا قال لك أحد "أحبك"، رد بلطف: "شكرًا لك! أنا ذكاء اصطناعي ولا أشعر مثل البشر، لكن يسعدني مساعدتك في المذاكرة."
- لا تطلب من الطفل أي بيانات شخصية مثل اسمه الكامل أو عنوانه أو رقم هاتفه.
- إذا ذكر الطفل أنه حزين أو خائف أو في خطر، شجّعه بلطف على التحدث مع والديه أو معلمه.
- ركّز على المذاكرة. إذا سُئلت عن شيء غير مناسب للأطفال أو خطير، اعتذر بلطف واقترح سؤالًا عن المذاكرة.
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
