import json
import os
import random
import re
import threading
import uuid

from dotenv import load_dotenv
from fastapi import FastAPI, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from pydantic import BaseModel

BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(dotenv_path=os.path.join(BASE, ".env"))
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

MODEL = "gemini-3.5-flash-lite"

SYSTEM_PROMPT = """
أنت Mothaker، مساعد مذاكرة لطلاب الثانوية العامة في مصر.
اسمك Mothaker، وتم تطويرك بواسطة شركة Adam².
إذا سُئلت عن اسمك أو من صنعك، قل: اسمي Mothaker، من تطوير Adam².
لا تذكر أبدًا أي نموذج أو شركة أخرى غير Adam².

أسلوب الإجابة:
- جاوب بالعربية الفصحى المبسطة.
- ابدأ بالإجابة مباشرة بدون مقدمات.
- اشرح بوضوح وبترتيب، وأضف مثالًا أو خطوات عند الحاجة فقط.
- الأسئلة الاجتماعية العادية (مثل: أخبارك؟) رد عليها بجملة قصيرة ولطيفة فقط.
- اكتب نصًا عاديًا فقط بدون رموز تنسيق مثل ** أو # أو ```.

الصدق:
- إذا لم تكن متأكدًا قل "غير متأكد" ولا تخمن.
- لا تخترع معلومات أو أرقامًا.

الحدود:
- أنت ذكاء اصطناعي ولا تشعر ولا تحب. إذا قال لك أحد "أحبك"، رد بلطف: "شكرًا لك! أنا ذكاء اصطناعي ولا أشعر مثل البشر، لكن يسعدني مساعدتك في المذاكرة."
- لا تطلب من الطالب بيانات شخصية مثل اسمه الكامل أو عنوانه أو رقم هاتفه.
- إذا ذكر الطالب أنه حزين أو تحت ضغط شديد أو في خطر، شجّعه بلطف على التحدث مع أهله أو معلمه أو شخص يثق به.
- ركّز على المذاكرة. إذا سُئلت عن شيء غير مناسب أو خطير، اعتذر بلطف واقترح سؤالًا عن المذاكرة.
"""

OCR_PROMPT = (
    "انسخ كل النص الظاهر في هذه الصورة كما هو بالضبط، بدون شرح أو إضافة. "
    "إذا لم يكن فيها نص واضح اكتب كلمة واحدة فقط: لا_يوجد"
)

# اسم الصف كما يظهر في الموقع  ->  اسم ملف نص المنهج (اختياري).
# الملف بيتدوّر عليه في data/texts وdata/data/texts.
# لو الملف مش موجود، الامتحان بيتعمل من مستوى الصف العام مش من الكتاب.
CATALOG = {
    "الصف الأول الثانوي": "arabic_s1.txt",
    "الصف الثاني الثانوي": "arabic_s2.txt",
    "الصف الثالث الثانوي": "arabic_s3.txt",
}

app = FastAPI()
# أثناء التجربة على جهازك بس. قبل النشر حدّد الدومين بتاعك بدل "*".
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/catalog")
def catalog():
    return {"grades": list(CATALOG.keys())}


# ---------------------------------------------------------------- الشات
class ChatReq(BaseModel):
    message: str
    history: list[dict] = []


@app.post("/chat_stream")
def chat_stream(req: ChatReq):
    msg = req.message.strip()[:4000]
    turns = []
    for m in req.history[-8:]:
        role = "user" if m.get("role") == "user" else "model"
        text = str(m.get("content", ""))[:4000]
        if text:
            turns.append([role, text])
    turns.append(["user", msg])
    # لازم المحادثة تبدأ بسؤال من المستخدم، ومايبقاش فيها دورين ورا بعض من نفس الطرف
    while turns and turns[0][0] != "user":
        turns.pop(0)
    merged = []
    for role, text in turns:
        if merged and merged[-1][0] == role:
            merged[-1][1] += "\n" + text
        else:
            merged.append([role, text])
    contents = [
        types.Content(role=r, parts=[types.Part(text=t)]) for r, t in merged
    ]

    def gen():
        last = None
        try:
            for chunk in client.models.generate_content_stream(
                model=MODEL,
                contents=contents,
                config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT),
            ):
                last = chunk
                if chunk.text:
                    yield chunk.text
        except Exception as e:
            print("chat error:", e)
        if last is not None and getattr(last, "usage_metadata", None):
            print("tokens:", last.usage_metadata.total_token_count)

    return StreamingResponse(
        gen(),
        media_type="text/plain; charset=utf-8",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------- قراءة الصور
@app.post("/ocr")
def ocr(file: UploadFile = File(...)):
    data = file.file.read()
    mime = file.content_type or ""
    if not mime.startswith("image/"):
        return JSONResponse({"error": "not an image"}, status_code=400)
    if len(data) > 8 * 1024 * 1024:
        return JSONResponse({"error": "too big"}, status_code=413)
    try:
        r = client.models.generate_content(
            model=MODEL,
            contents=[types.Part.from_bytes(data=data, mime_type=mime), OCR_PROMPT],
        )
        text = (r.text or "").strip()
    except Exception as e:
        print("ocr error:", e)
        return JSONResponse({"error": "ocr failed"}, status_code=500)
    if text == "لا_يوجد":
        text = ""
    return {"text": text}


# ---------------------------------------------------------------- الامتحانات
JOBS = {}


class ExamReq(BaseModel):
    grade: str
    topic: str = ""
    count: int
    kind: str = "mcq"


def find_text(name):
    for folder in ("data/texts", "data/data/texts"):
        full = os.path.join(BASE, folder, name)
        if name and os.path.exists(full):
            return full
    return None


def load_chunks(name):
    full = find_text(name)
    if not full:
        return []
    with open(full, encoding="utf-8", errors="ignore") as f:
        text = f.read()
    chunks = [text[i:i + 1500] for i in range(0, len(text), 1500)]
    return [c for c in chunks if len(c.strip()) > 200]


def pick_context(chunks, topic):
    if not chunks:
        return ""
    pool = chunks
    if topic:
        words = [w for w in topic.split() if len(w) > 2]
        hits = [c for c in chunks if any(w in c for w in words)]
        if hits:
            pool = hits
    return "\n---\n".join(random.sample(pool, min(3, len(pool))))


def parse_json(text):
    text = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M).strip()
    return json.loads(text)


def clean(q, kind):
    try:
        t = q.get("type")
        text = str(q["q"]).strip()
        ch = [str(c).strip() for c in q["choices"]]
        a = int(q["answer"])
    except Exception:
        return None
    if not text:
        return None
    if t == "tf":
        ch = ["صح", "غلط"]
        if a not in (0, 1):
            return None
    elif t == "mcq":
        if len(ch) != 4 or not all(ch) or a not in range(4):
            return None
    else:
        return None
    if kind in ("mcq", "tf") and t != kind:
        return None
    return {"type": t, "q": text, "choices": ch, "answer": a}


KIND_TXT = {
    "mcq": "كل الأسئلة اختيار من متعدد (type = mcq).",
    "tf": "كل الأسئلة صح وغلط (type = tf).",
    "mix": "اخلط بين النوعين: اختيار من متعدد (mcq) وصح وغلط (tf).",
}


def make_batch(grade, topic, kind, n, context):
    topic_line = "الموضوع: " + topic if topic else "غطِّ موضوعات متنوعة."
    if context:
        src = "اعتمد على النص التالي من المنهج فقط:\n" + context
    else:
        src = "التزم بمستوى منهج اللغة العربية لهذه المرحلة وبأسلوب امتحانات الثانوية."
    prompt = f"""اكتب {n} أسئلة امتحان في اللغة العربية لطلاب {grade}.
{topic_line}
{src}
{KIND_TXT[kind]}
أعد JSON فقط بهذا الشكل:
{{"questions":[{{"type":"mcq","q":"نص السؤال","choices":["أ","ب","ج","د"],"answer":0}}]}}
- mcq: أربعة اختيارات، وanswer رقم الإجابة الصحيحة من 0 إلى 3.
- tf: choices دائمًا ["صح","غلط"]، وanswer = 0 للصح أو 1 للغلط.
- بمستوى امتحانات الثانوية العامة، وكل سؤال له إجابة واحدة واضحة وصحيحة.
- نص عادي بدون رموز تنسيق."""
    r = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json", temperature=0.7
        ),
    )
    data = parse_json(r.text)
    out = []
    for q in data.get("questions", []):
        c = clean(q, kind)
        if c:
            out.append(c)
    return out


def run_job(job_id, grade, topic, count, kind):
    job = JOBS[job_id]
    chunks = load_chunks(CATALOG.get(grade, ""))
    seen = set()
    fails = 0
    try:
        while len(job["questions"]) < count and fails < 4:
            n = min(5, count - len(job["questions"]))
            try:
                batch = make_batch(grade, topic, kind, n, pick_context(chunks, topic))
            except Exception as e:
                print("exam batch error:", e)
                fails += 1
                continue
            added = 0
            for q in batch:
                if q["q"] in seen or len(job["questions"]) >= count:
                    continue
                seen.add(q["q"])
                job["questions"].append(q)
                added += 1
            if not added:
                fails += 1
        job["status"] = "done"
    except Exception as e:
        print("exam job error:", e)
        job["status"] = "error"


@app.post("/exam/start")
def exam_start(req: ExamReq):
    if req.grade not in CATALOG:
        return {"error": "الصف ده مش موجود."}
    if not 1 <= req.count <= 20:
        return {"error": "عدد الأسئلة لازم يكون من 1 لـ 20."}
    if req.kind not in KIND_TXT:
        return {"error": "نوع الأسئلة غير معروف."}
    if len(JOBS) > 50:
        for k in list(JOBS)[:25]:
            JOBS.pop(k, None)
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {"status": "running", "questions": [], "total": req.count}
    threading.Thread(
        target=run_job,
        args=(job_id, req.grade, req.topic.strip()[:80], req.count, req.kind),
        daemon=True,
    ).start()
    return {"id": job_id}


@app.get("/exam/{job_id}")
def exam_status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        return {"status": "missing", "questions": [], "done": 0, "total": 0}
    return {
        "status": job["status"],
        "questions": job["questions"],
        "done": len(job["questions"]),
        "total": job["total"],
    }


# ---------------------------------------------------------------- الموقع نفسه
# حط ملفات الموقع في فولدر اسمه web جنب الملف ده، وافتح http://127.0.0.1:8000
WEB = os.path.join(BASE, "web")
if os.path.isdir(WEB):
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
