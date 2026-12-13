import json
import logging
import os
import random
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(dotenv_path=os.path.join(BASE, ".env"))

logger = logging.getLogger("mozaker.server")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
MAX_CHAT_MESSAGE_CHARS = 4000
MAX_HISTORY_MESSAGES = 8
MAX_HISTORY_ITEM_CHARS = 4000
MAX_OCR_BYTES = 8 * 1024 * 1024
MAX_OCR_OUTPUT_CHARS = 20000

# In-memory jobs are suitable for a single-process prototype, not multi-worker
# production deployments. See notes after the code.
MAX_WORKERS = max(1, int(os.getenv("EXAM_MAX_WORKERS", "2")))
MAX_ACTIVE_JOBS = max(MAX_WORKERS, int(os.getenv("EXAM_MAX_ACTIVE_JOBS", "10")))
MAX_STORED_JOBS = max(50, int(os.getenv("EXAM_MAX_STORED_JOBS", "100")))
JOB_TTL_SECONDS = max(60, int(os.getenv("EXAM_JOB_TTL_SECONDS", "3600")))

api_key = os.getenv("GEMINI_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None


def get_client():
    """Return the Gemini client or fail with a controlled service error."""
    if client is None:
        raise HTTPException(
            status_code=503,
            detail="خدمة الذكاء الاصطناعي غير مهيأة. تحقق من GEMINI_API_KEY.",
        )
    return client


SYSTEM_PROMPT = """
أنت Mothaker، مساعد مذاكرة لطلاب الثانوية العامة في مصر.
اسمك Mothaker، وتم تطويرك بواسطة شركة Adam².
إذا سُئلت عن اسمك أو من صنعك، قل: اسمي Mothaker، من تطوير Adam².
لا تدّعِ أنك نموذج أو خدمة أخرى.

أسلوب الإجابة:
- جاوب بالعربية الفصحى المبسطة.
- ابدأ بالإجابة مباشرة بدون مقدمات.
- اشرح بوضوح وبترتيب، وأضف مثالًا أو خطوات عند الحاجة فقط.
- الأسئلة الاجتماعية العادية رد عليها بجملة قصيرة ولطيفة.
- اكتب نصًا عاديًا قدر الإمكان.

الصدق:
- إذا لم تكن متأكدًا قل "غير متأكد" ولا تخمن.
- لا تخترع معلومات أو أرقامًا.

الحدود:
- أنت ذكاء اصطناعي ولا تشعر ولا تحب.
- لا تطلب من الطالب بيانات شخصية مثل اسمه الكامل أو عنوانه أو رقم هاتفه.
- إذا ذكر الطالب أنه حزين أو تحت ضغط شديد أو في خطر، شجّعه بلطف على التحدث مع أهله أو معلمه أو شخص يثق به.
- ركّز على المذاكرة، وارفض المساعدة في الطلبات الخطيرة أو غير المناسبة.
"""

OCR_PROMPT = (
    "انسخ كل النص الظاهر في هذه الصورة كما هو بالضبط، بدون شرح أو إضافة. "
    "إذا لم يكن فيها نص واضح اكتب كلمة واحدة فقط: لا_يوجد"
)

CATALOG = {
    "الصف الأول الثانوي": "arabic_s1.txt",
    "الصف الثاني الثانوي": "arabic_s2.txt",
    "الصف الثالث الثانوي": "arabic_s3.txt",
}

KIND_TXT = {
    "mcq": "كل الأسئلة اختيار من متعدد (type = mcq).",
    "tf": "كل الأسئلة صح وغلط (type = tf).",
    "mix": "اخلط بين النوعين: اختيار من متعدد (mcq) وصح وغلط (tf).",
}

app = FastAPI(title="Mozaker API")

# Configure exact browser origins with CORS_ORIGINS in .env.
# CORS is NOT authentication and does not protect the API from direct clients.
_default_origins = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8000,http://127.0.0.1:8000"
cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", _default_origins).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


# ---------------------------------------------------------------------------
# General endpoints
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    # Do not reveal secrets, environment variables, or internal exception details.
    return {"ok": True, "ai_configured": client is not None}


@app.get("/catalog")
def catalog():
    return {"grades": list(CATALOG.keys())}


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------

class ChatReq(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_CHAT_MESSAGE_CHARS)
    history: list[dict] = Field(default_factory=list, max_length=50)


def build_chat_contents(req: ChatReq):
    message = req.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="اكتب رسالة أولًا.")

    turns = []
    for item in req.history[-MAX_HISTORY_MESSAGES:]:
        if not isinstance(item, dict):
            continue

        raw_role = item.get("role")
        if raw_role == "user":
            role = "user"
        elif raw_role in ("model", "assistant"):
            role = "model"
        else:
            continue

        raw_content = item.get("content", "")
        if not isinstance(raw_content, str):
            continue

        content = raw_content.strip()[:MAX_HISTORY_ITEM_CHARS]
        if content:
            turns.append([role, content])

    turns.append(["user", message])

    # Gemini conversation contents must begin with a user turn and should not
    # contain adjacent turns from the same role.
    while turns and turns[0][0] != "user":
        turns.pop(0)

    merged = []
    for role, content in turns:
        if merged and merged[-1][0] == role:
            merged[-1][1] += "\n" + content
        else:
            merged.append([role, content])

    return [
        types.Content(role=role, parts=[types.Part(text=content)])
        for role, content in merged
    ]


@app.post("/chat_stream")
def chat_stream(req: ChatReq):
    ai = get_client()
    contents = build_chat_contents(req)

    def generate():
        last_chunk = None
        try:
            stream = ai.models.generate_content_stream(
                model=MODEL,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT
                ),
            )
            for chunk in stream:
                last_chunk = chunk
                chunk_text = getattr(chunk, "text", None)
                if chunk_text:
                    yield chunk_text

            usage = getattr(last_chunk, "usage_metadata", None)
            if usage is not None:
                logger.info(
                    "Chat generation completed; total_tokens=%s",
                    getattr(usage, "total_token_count", "unknown"),
                )
        except Exception:
            # The response may already have started, so returning an HTTP error
            # is no longer possible. Log details server-side, not to the client.
            logger.exception("Chat streaming failed")

    return StreamingResponse(
        generate(),
        media_type="text/plain; charset=utf-8",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# OCR
# ---------------------------------------------------------------------------

_IMAGE_SIGNATURES = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/webp": (b"RIFF",),
}


def detect_image_mime(data: bytes):
    """Check actual file signatures instead of trusting the browser MIME header."""
    if data.startswith(_IMAGE_SIGNATURES["image/jpeg"][0]):
        return "image/jpeg"
    if data.startswith(_IMAGE_SIGNATURES["image/png"][0]):
        return "image/png"
    if (
        len(data) >= 12
        and data.startswith(b"RIFF")
        and data[8:12] == b"WEBP"
    ):
        return "image/webp"
    return None


@app.post("/ocr")
def ocr(file: UploadFile = File(...)):
    ai = get_client()

    try:
        # Read at most limit + 1 bytes to avoid loading an arbitrarily large file.
        data = file.file.read(MAX_OCR_BYTES + 1)
    except Exception:
        logger.exception("Failed to read uploaded OCR file")
        return JSONResponse({"error": "could not read file"}, status_code=400)
    finally:
        try:
            file.file.close()
        except Exception:
            pass

    if not data:
        return JSONResponse({"error": "empty file"}, status_code=400)
    if len(data) > MAX_OCR_BYTES:
        return JSONResponse({"error": "too big"}, status_code=413)

    detected_mime = detect_image_mime(data)
    if detected_mime is None:
        return JSONResponse({"error": "unsupported or invalid image"}, status_code=415)

    declared_mime = (file.content_type or "").lower().split(";")[0].strip()
    if declared_mime and declared_mime != detected_mime:
        return JSONResponse({"error": "image type mismatch"}, status_code=415)

    try:
        result = ai.models.generate_content(
            model=MODEL,
            contents=[
                types.Part.from_bytes(data=data, mime_type=detected_mime),
                OCR_PROMPT,
            ],
        )
        extracted_text = (result.text or "").strip()
    except Exception:
        logger.exception("OCR generation failed")
        return JSONResponse({"error": "ocr failed"}, status_code=502)

    if extracted_text == "لا_يوجد":
        extracted_text = ""

    return {"text": extracted_text[:MAX_OCR_OUTPUT_CHARS]}


# ---------------------------------------------------------------------------
# Exam generation
# ---------------------------------------------------------------------------

class ExamReq(BaseModel):
    grade: str = Field(min_length=1, max_length=50)
    topic: str = Field(default="", max_length=80)
    count: int = Field(ge=1, le=20)
    kind: Literal["mcq", "tf", "mix"] = "mcq"


JOBS = {}
JOBS_LOCK = threading.RLock()
JOB_SLOTS = threading.BoundedSemaphore(MAX_ACTIVE_JOBS)
EXAM_EXECUTOR = ThreadPoolExecutor(
    max_workers=MAX_WORKERS,
    thread_name_prefix="mozaker-exam",
)


def find_text(name):
    if not name:
        return None

    # Only catalog-controlled filenames should reach this function.
    for folder in ("data/texts", "data/data/texts"):
        full_path = os.path.join(BASE, folder, name)
        if os.path.isfile(full_path):
            return full_path
    return None


def load_chunks(name):
    full_path = find_text(name)
    if not full_path:
        return []

    try:
        with open(full_path, "r", encoding="utf-8", errors="replace") as file:
            text = file.read()
    except OSError:
        logger.exception("Could not load curriculum file: %s", name)
        return []

    chunks = [
        text[index:index + 1500]
        for index in range(0, len(text), 1500)
    ]
    return [chunk for chunk in chunks if len(chunk.strip()) > 200]


def pick_context(chunks, topic):
    if not chunks:
        return ""

    pool = chunks
    if topic:
        words = [word for word in topic.split() if len(word) > 2]
        if words:
            hits = [
                chunk for chunk in chunks
                if any(word in chunk for word in words)
            ]
            if hits:
                pool = hits

    return "\n---\n".join(random.sample(pool, min(3, len(pool))))


def parse_json(raw_text):
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("The model returned an empty response")

    text = raw_text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    data = json.loads(text)

    if not isinstance(data, dict):
        raise ValueError("The model response must be a JSON object")
    return data


def clean(question, kind):
    if not isinstance(question, dict):
        return None

    question_type = question.get("type")
    question_text = question.get("q")
    choices = question.get("choices")
    answer = question.get("answer")

    if not isinstance(question_text, str):
        return None
    question_text = question_text.strip()
    if not question_text or len(question_text) > 2000:
        return None

    # bool is a subclass of int in Python; reject it explicitly.
    # Accept only integer values (or digit-only strings), not floats like 1.7.
    if isinstance(answer, bool):
        return None
    if isinstance(answer, int):
        pass
    elif isinstance(answer, str) and re.fullmatch(r"\d+", answer.strip()):
        answer = int(answer.strip())
    else:
        return None

    if question_type == "tf":
        if answer not in (0, 1):
            return None
        normalized_choices = ["صح", "غلط"]
    elif question_type == "mcq":
        if not isinstance(choices, list) or len(choices) != 4:
            return None
        if not all(isinstance(choice, str) for choice in choices):
            return None
        normalized_choices = [choice.strip() for choice in choices]
        if not all(normalized_choices) or any(len(c) > 500 for c in normalized_choices):
            return None
        if answer not in range(4):
            return None
    else:
        return None

    if kind in ("mcq", "tf") and question_type != kind:
        return None

    return {
        "type": question_type,
        "q": question_text,
        "choices": normalized_choices,
        "answer": answer,
    }


def make_batch(grade, topic, kind, count, context):
    topic_line = "الموضوع: " + topic if topic else "غطِّ موضوعات متنوعة."
    if context:
        source_text = "اعتمد على النص التالي من المنهج فقط:\n" + context
    else:
        source_text = (
            "التزم بمستوى منهج اللغة العربية لهذه المرحلة "
            "وبأسلوب امتحانات الثانوية."
        )

    prompt = f"""اكتب {count} أسئلة امتحان في اللغة العربية لطلاب {grade}.
{topic_line}
{source_text}
{KIND_TXT[kind]}
أعد JSON فقط بهذا الشكل:
{{"questions":[{{"type":"mcq","q":"نص السؤال","choices":["أ","ب","ج","د"],"answer":0}}]}}
- mcq: أربعة اختيارات، وanswer رقم الإجابة الصحيحة من 0 إلى 3.
- tf: choices دائمًا ["صح","غلط"]، وanswer = 0 للصح أو 1 للغلط.
- بمستوى امتحانات الثانوية العامة، وكل سؤال له إجابة واحدة واضحة وصحيحة.
- أعد عدد الأسئلة المطلوب قدر الإمكان.
- نص عادي بدون رموز تنسيق."""

    result = get_client().models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.7,
        ),
    )

    data = parse_json(result.text)
    raw_questions = data.get("questions")
    if not isinstance(raw_questions, list):
        raise ValueError("The model response has no questions list")

    cleaned = []
    for raw_question in raw_questions:
        normalized = clean(raw_question, kind)
        if normalized:
            cleaned.append(normalized)
    return cleaned


def _job_question_count(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        return len(job["questions"]) if job else 0


def _set_job_status(job_id, status, error=None):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job is not None:
            job["status"] = status
            if error:
                job["error"] = error


def run_job(job_id, grade, topic, count, kind):
    seen = set()
    failures = 0

    try:
        chunks = load_chunks(CATALOG.get(grade, ""))

        while _job_question_count(job_id) < count and failures < 4:
            remaining = count - _job_question_count(job_id)
            batch_size = min(5, remaining)

            try:
                batch = make_batch(
                    grade,
                    topic,
                    kind,
                    batch_size,
                    pick_context(chunks, topic),
                )
            except Exception:
                logger.exception("Exam batch generation failed; job_id=%s", job_id)
                failures += 1
                continue

            added = 0
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if job is None:
                    return

                for question in batch:
                    if len(job["questions"]) >= count:
                        break

                    # Normalize whitespace/case for a more reliable duplicate check.
                    fingerprint = " ".join(question["q"].casefold().split())
                    if fingerprint in seen:
                        continue

                    seen.add(fingerprint)
                    job["questions"].append(question)
                    added += 1

            if added == 0:
                failures += 1

        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if job is None:
                return

            generated = len(job["questions"])
            if generated == count:
                job["status"] = "done"
                job.pop("error", None)
            elif generated:
                job["status"] = "partial"
                job["error"] = "تعذر توليد العدد الكامل من الأسئلة."
            else:
                job["status"] = "error"
                job["error"] = "تعذر توليد الأسئلة. حاول مرة أخرى."

    except Exception:
        logger.exception("Unexpected exam job failure; job_id=%s", job_id)
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if job is not None:
                if job["questions"]:
                    job["status"] = "partial"
                    job["error"] = "حدث خطأ بعد توليد بعض الأسئلة."
                else:
                    job["status"] = "error"
                    job["error"] = "حدث خطأ أثناء إنشاء الامتحان."


def cleanup_jobs_locked():
    """Remove expired finished jobs and enforce a storage cap."""
    now = time.monotonic()

    expired_ids = [
        job_id
        for job_id, job in JOBS.items()
        if job["status"] != "running"
        and now - job["created_at"] > JOB_TTL_SECONDS
    ]
    for job_id in expired_ids:
        JOBS.pop(job_id, None)

    if len(JOBS) > MAX_STORED_JOBS:
        finished = sorted(
            (
                (job_id, job)
                for job_id, job in JOBS.items()
                if job["status"] != "running"
            ),
            key=lambda item: item[1]["created_at"],
        )
        excess = len(JOBS) - MAX_STORED_JOBS
        for job_id, _ in finished[:excess]:
            JOBS.pop(job_id, None)


@app.post("/exam/start")
def exam_start(req: ExamReq):
    if req.grade not in CATALOG:
        raise HTTPException(status_code=400, detail="الصف ده مش موجود.")

    topic = req.topic.strip()
    if not JOB_SLOTS.acquire(blocking=False):
        raise HTTPException(
            status_code=503,
            detail="السيرفر مشغول حاليًا. حاول بعد قليل.",
        )

    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        cleanup_jobs_locked()
        JOBS[job_id] = {
            "status": "running",
            "questions": [],
            "total": req.count,
            "created_at": time.monotonic(),
        }

    try:
        future = EXAM_EXECUTOR.submit(
            run_job,
            job_id,
            req.grade,
            topic,
            req.count,
            req.kind,
        )

        # Release the slot even if the worker raises unexpectedly.
        def release_slot(completed_future):
            try:
                exception = completed_future.exception()
                if exception is not None:
                    logger.error(
                        "Exam worker crashed; job_id=%s",
                        job_id,
                        exc_info=(
                            type(exception),
                            exception,
                            exception.__traceback__,
                        ),
                    )
                    _set_job_status(
                        job_id,
                        "error",
                        "حدث خطأ غير متوقع أثناء إنشاء الامتحان.",
                    )
            finally:
                JOB_SLOTS.release()

        future.add_done_callback(release_slot)
    except Exception:
        with JOBS_LOCK:
            JOBS.pop(job_id, None)
        JOB_SLOTS.release()
        logger.exception("Could not schedule exam job")
        raise HTTPException(
            status_code=503,
            detail="تعذر بدء إنشاء الامتحان حاليًا.",
        )

    return {"id": job_id}


@app.get("/exam/{job_id}")
def exam_status(job_id: str):
    with JOBS_LOCK:
        cleanup_jobs_locked()
        job = JOBS.get(job_id)

        if job is None:
            return {
                "status": "missing",
                "questions": [],
                "done": 0,
                "total": 0,
            }

        # Return a snapshot so the response is not reading a list while a
        # worker is appending to it.
        questions = list(job["questions"])
        response = {
            "status": job["status"],
            "questions": questions,
            "done": len(questions),
            "total": job["total"],
        }
        if job.get("error"):
            response["error"] = job["error"]
        return response


# ---------------------------------------------------------------------------
# Static website (must remain last so it does not shadow API routes)
# ---------------------------------------------------------------------------

WEB = os.path.join(BASE, "web")
if os.path.isdir(WEB):
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
