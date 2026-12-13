import os
import sys
import time
import pymupdf
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"))
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

PDF = "data/arabic_g3.pdf"
OUT = "ocr_g3"
MODEL = "gemini-3.5-flash-lite"
os.makedirs(OUT, exist_ok=True)

PROMPT = """انسخ كل النص العربي الظاهر في هذه الصفحة كما هو بالضبط، بما فيه التشكيل.
- حافظ على ترتيب القراءة (من اليمين لليسار ومن أعلى لأسفل).
- لا تشرح ولا تضف شيئًا من عندك.
- الصور والرسومات: اكتب وصفًا قصيرًا جدًا بين قوسين مثل [صورة: ولد يقرأ].
- التمارين والجداول اكتبها بنفس ترتيبها.
- إذا كانت الصفحة بدون نص اكتب: [صفحة بدون نص]"""

doc = pymupdf.open(PDF)
start = int(sys.argv[1]) if len(sys.argv) > 1 else 1
end = int(sys.argv[2]) if len(sys.argv) > 2 else len(doc)
end = min(end, len(doc))

for n in range(start, end + 1):
    path = os.path.join(OUT, f"page_{n:03d}.txt")
    if os.path.exists(path):
        continue

    page = doc[n - 1]
    text = page.get_text().strip()

    if len(text) > 50:
        result = text
    else:
        pix = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5))
        img = pix.tobytes("png")
        for attempt in range(3):
            try:
                r = client.models.generate_content(
                    model=MODEL,
                    contents=[
                        types.Part.from_bytes(data=img, mime_type="image/png"),
                        PROMPT,
                    ],
                )
                result = r.text or ""
                break
            except Exception as e:
                print("retry page", n, e)
                time.sleep(10)
        else:
            print("FAILED page", n)
            continue

    with open(path, "w", encoding="utf-8") as f:
        f.write(result)
    print("page", n, "done")