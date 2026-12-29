import json
import logging
import os
import random
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from classroom import router as classroom_router


# ============================================================
# Configuration
# ============================================================

BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(dotenv_path=os.path.join(BASE, ".env"))

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_CHAT_MESSAGE_CHARS = 4000
MAX_HISTORY_TURNS = 8
MAX_EXAM_QUESTIONS = 20

MAX_EXAM_WORKERS = max(1, int(os.getenv("EXAM_WORKERS", "2")))
MAX_ACTIVE_EXAMS = max(MAX_EXAM_WORKERS, int(os.getenv("MAX_ACTIVE_EXAMS", "10")))
MAX_STORED_JOBS = max(20, int(os.getenv("MAX_STORED_JOBS", "100")))
JOB_TTL_SECONDS = max(300, int(os.getenv("JOB_TTL_SECONDS", "3600")))

# Per-process, in-memory limits. Use a shared gateway/Redis for multi-worker deployments.
RATE_LIMIT_WINDOW = 60
RATE_LIMITS = {
    "chat": (int(os.getenv("CHAT_RATE_LIMIT", "20")), RATE_LIMIT_WINDOW),
    "ocr": (int(os.getenv("OCR_RATE_LIMIT", "8")), RATE_LIMIT_WINDOW),
    "exam": (int(os.getenv("EXAM_RATE_LIMIT", "5")), RATE_LIMIT_WINDOW),
}

ALLOWED_ORIGINS = [
    item.strip()
    for item in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,"
        "http://localhost:5500,http://127.0.0.1:5500",
    ).split(",")
    if item.strip()
]

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("mozaker.server")

_client = None
_client_lock = threading.Lock()


def get_client():
    """Create the Gemini client lazily so /health can work without a configured key."""
    global _client
    if _client is not None:
        return _client

    with _client_lock:
        if _client is None:
            api_key = os.getenv("GEMINI_API_KEY")
            if not api_key:
                raise RuntimeError("GEMINI_API_KEY is not configured")
            _client = genai.Client(api_key=api_key)
    return _client


# ============================================================
# Application lifecycle and shared resources
# ============================================================

EXAM_EXECUTOR: ThreadPoolExecutor | None = None
EXAM_SLOTS = threading.BoundedSemaphore(MAX_ACTIVE_EXAMS)

JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.RLock()

_RATE_EVENTS: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_RATE_LOCK = threading.Lock()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global EXAM_EXECUTOR
    EXAM_EXECUTOR = ThreadPoolExecutor(
        max_workers=MAX_EXAM_WORKERS,
        thread_name_prefix="mozaker-exam",
    )
    logger.info("Mozaker API started; exam_workers=%s", MAX_EXAM_WORKERS)
    try:
        yield
    finally:
        executor = EXAM_EXECUTOR
        EXAM_EXECUTOR = None
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=True)
        logger.info("Mozaker API stopped")


app = FastAPI(
    title="Mozaker API",
    version="2.0.0",
    lifespan=lifespan,
)

app.include_router(classroom_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


def enforce_rate_limit(request: Request, bucket: str) -> None:
    """Simple per-IP, per-process sliding-window limiter."""
    limit, window = RATE_LIMITS[bucket]
    host = request.client.host if request.client else "unknown"
    now = time.monotonic()
    key = (bucket, host)

    with _RATE_LOCK:
        events = _RATE_EVENTS[key]
        while events and now - events[0] >= window:
            events.popleft()

        if len(events) >= limit:
            retry_after = max(1, int(window - (now - events[0])))
            raise HTTPException(
                status_code=429,
                detail="طلبات كثيرة. حاول مرة أخرى بعد قليل.",
                headers={"Retry-After": str(retry_after)},
            )

        events.append(now)

        # Prevent the limiter dictionary from growing forever.
        if len(_RATE_EVENTS) > 5000:
            stale_before = now - window
            for old_key in list(_RATE_EVENTS.keys()):
                old_events = _RATE_EVENTS[old_key]
                while old_events and now - old_events[0] >= window:
                    old_events.popleft()
                if not old_events:
                    _RATE_EVENTS.pop(old_key, None)


# ============================================================
# Prompts and curriculum catalog
# ============================================================

SYSTEM_PROMPT = """
أنت مُذاكِر، مساعد مذاكرة للطلاب في مصر بمختلف المراحل الدراسية.
إذا سُئلت عن هويتك، قل: أنا مُذاكِر، مساعدك الدراسي الذكي من تطوير مشروع Adam².
لا تذكر أسماء النماذج أو مزودي الخدمة أو التقنيات الداخلية في إجاباتك، حتى لو سُئلت عنها؛ اكتفِ بتعريف نفسك كمساعد مُذاكِر.

أسلوب الإجابة:
- جاوب بالعربية الفصحى المبسطة.
- ابدأ الإجابة مباشرة بدون مقدمات.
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

# اعرض فقط ملفات المناهج الموجودة فعليًا داخل المستودع.
# أسماء الصفوف هنا مطابقة لرموز الملفات المتاحة، ولا نفترض وجود صفوف غير مرفوعة.
CURRICULUM_DIR = os.path.join(BASE, "data", "data", "texts")
CURRICULUM_FILES = {
    "الصف الأول الابتدائي": "arabic_g1.txt",
    "الصف الثالث الابتدائي": "arabic_g3.txt",
    "الصف الرابع الابتدائي": "arabic_g4.txt",
}
GRADE_SUBJECTS = {
    **{f"الصف {n} الابتدائي": ["اللغة العربية", "اللغة الإنجليزية", "الرياضيات", "العلوم", "الدراسات الاجتماعية", "تكنولوجيا المعلومات والاتصالات", "التربية الدينية"] for n in ("الأول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس")},
    **{f"الصف {n} الإعدادي": ["اللغة العربية", "اللغة الإنجليزية", "الرياضيات", "العلوم", "الدراسات الاجتماعية", "تكنولوجيا المعلومات والاتصالات", "التربية الدينية"] for n in ("الأول", "الثاني", "الثالث")},
    "الصف الأول الثانوي": ["اللغة العربية", "اللغة الإنجليزية", "الرياضيات", "الفيزياء", "الكيمياء", "الأحياء", "التاريخ", "الجغرافيا", "الفلسفة والمنطق"],
    "الصف الثاني الثانوي": ["اللغة العربية", "اللغة الإنجليزية", "الرياضيات", "الفيزياء", "الكيمياء", "الأحياء", "التاريخ", "الجغرافيا"],
    "الصف الثالث الثانوي": ["اللغة العربية", "اللغة الإنجليزية", "الرياضيات", "الفيزياء", "الكيمياء", "الأحياء", "التاريخ", "الجغرافيا"],
}
CATALOG = {grade: CURRICULUM_FILES.get(grade) for grade in GRADE_SUBJECTS}
OFFICIAL_BOOKS_URL = "https://studentbooks.moe.gov.eg/Books"
ACADEMIC_YEAR = "2026-2027"

KIND_TXT = {
    "mcq": "كل الأسئلة اختيار من متعدد (type = mcq).",
    "tf": "كل الأسئلة صح وغلط (type = tf).",
    "mix": "اخلط بين النوعين: اختيار من متعدد (mcq) وصح وغلط (tf).",
}


# ============================================================
# Common routes and request models
# ============================================================

class ChatReq(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_CHAT_MESSAGE_CHARS)
    history: list[dict[str, Any]] = Field(default_factory=list)


class ExamReq(BaseModel):
    grade: str
    subject: str = Field(default="اللغة العربية", max_length=100)
    term: str = Field(default="الترم الأول", max_length=30)
    topic: str = Field(default="", max_length=200)
    count: int = Field(ge=1, le=MAX_EXAM_QUESTIONS)
    kind: str = Field(default="mcq", max_length=10)


@app.get("/health")
def health():
    return {
        "ok": True,
        "service": "mozaker-api",
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
    }


@app.get("/catalog")
def catalog():
    return {
        "academic_year": ACADEMIC_YEAR,
        "grades": [{"name": grade, "subjects": subjects} for grade, subjects in GRADE_SUBJECTS.items()],
        "official_books_url": OFFICIAL_BOOKS_URL,
        "curriculum_status": "catalog_only",
        "notice": "قائمة الصفوف والمواد مبدئية. لم يتم بعد فهرسة الكتب الرسمية؛ لذلك لا تُعد الأسئلة المولدة موثقة من كتاب الوزارة.",
    }


# ============================================================
# Chat streaming
# ============================================================

@app.post("/chat_stream")
def chat_stream(req: ChatReq, request: Request):
    enforce_rate_limit(request, "chat")

    message = req.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="الرسالة لا يمكن أن تكون فارغة.")
    try:
        gemini_client = get_client()
    except RuntimeError:
        raise HTTPException(
            status_code=503,
            detail="خدمة المساعد الذكي غير مهيأة حاليًا. راجع إعدادات السيرفر.",
        )

    turns: list[list[str]] = []
    for item in req.history[-MAX_HISTORY_TURNS:]:
        if not isinstance(item, dict):
            continue
        role_value = item.get("role")
        role = "user" if role_value == "user" else "model"
        content = item.get("content", "")
        if not isinstance(content, str):
            continue
        content = content.strip()[:MAX_CHAT_MESSAGE_CHARS]
        if content:
            turns.append([role, content])

    turns.append(["user", message])

    # Gemini conversation history must start with user and alternate roles.
    while turns and turns[0][0] != "user":
        turns.pop(0)

    merged: list[list[str]] = []
    for role, content in turns:
        if merged and merged[-1][0] == role:
            merged[-1][1] += "\n" + content
        else:
            merged.append([role, content])

    contents = [
        types.Content(role=role, parts=[types.Part(text=content)])
        for role, content in merged
    ]

    def generate():
        last_chunk = None
        try:
            stream = gemini_client.models.generate_content_stream(
                model=MODEL,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                ),
            )
            for chunk in stream:
                last_chunk = chunk
                chunk_text = getattr(chunk, "text", None)
                if chunk_text:
                    yield chunk_text
        except Exception:
            logger.exception("Chat generation failed")
            # Keep the existing plain-text streaming contract.
            yield "\n\n[MOZAKER_ERROR]حدث خطأ أثناء إنشاء الرد. حاول مرة أخرى."
        finally:
            usage = getattr(last_chunk, "usage_metadata", None)
            if usage:
                logger.info(
                    "Chat token usage: %s",
                    getattr(usage, "total_token_count", "unknown"),
                )

    return StreamingResponse(
        generate(),
        media_type="text/plain; charset=utf-8",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


# ============================================================
# OCR - size limit + file signature validation
# ============================================================

def detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@app.post("/ocr")
def ocr(request: Request, file: UploadFile = File(...)):
    if request is not None:
        enforce_rate_limit(request, "ocr")

    try:
        data = file.file.read(MAX_IMAGE_BYTES + 1)
        if not data:
            raise HTTPException(status_code=400, detail="الملف فارغ.")
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="حجم الصورة أكبر من 8MB.")

        mime = detect_image_mime(data)
        if mime is None:
            raise HTTPException(
                status_code=415,
                detail="صيغة الصورة غير مدعومة. استخدم PNG أو JPG أو WEBP أو GIF.",
            )

        try:
            ocr_client = get_client()
        except RuntimeError:
            raise HTTPException(
                status_code=503,
                detail="خدمة المساعد الذكي غير مهيأة حاليًا. راجع إعدادات السيرفر.",
            )

        try:
            response = ocr_client.models.generate_content(
                model=MODEL,
                contents=[
                    types.Part.from_bytes(data=data, mime_type=mime),
                    OCR_PROMPT,
                ],
            )
            extracted_text = (response.text or "").strip()
        except Exception:
            logger.exception("OCR generation failed")
            raise HTTPException(
                status_code=502,
                detail="تعذر استخراج النص من الصورة حاليًا.",
            )

        if extracted_text == "لا_يوجد":
            extracted_text = ""
        return {"text": extracted_text}

    finally:
        try:
            file.file.close()
        except Exception:
            pass


# ============================================================
# Exam generation helpers
# ============================================================

def find_text(name: str | None) -> str | None:
    if not name:
        return None
    for folder in ("data/texts", "data/data/texts"):
        full_path = os.path.join(BASE, folder, name)
        if os.path.isfile(full_path):
            return full_path
    return None


def load_chunks(name: str | None) -> list[str]:
    full_path = find_text(name)
    if not full_path:
        # Without this, exams silently fall back to ungrounded generation.
        logger.warning("Curriculum file not found: %s (exam will not be grounded in the book)", name)
        return []

    try:
        with open(full_path, encoding="utf-8", errors="replace") as source_file:
            text = source_file.read()
    except OSError:
        logger.exception("Could not read curriculum file: %s", name)
        return []

    chunks = [text[index:index + 1500] for index in range(0, len(text), 1500)]
    return [chunk for chunk in chunks if len(chunk.strip()) > 200]


def pick_context(chunks: list[str], topic: str) -> str:
    if not chunks:
        return ""

    pool = chunks
    if topic:
        words = [word for word in topic.split() if len(word) > 2]
        if words:
            hits = [
                chunk for chunk in chunks
                if any(word.casefold() in chunk.casefold() for word in words)
            ]
            if hits:
                pool = hits

    return "\n---\n".join(random.sample(pool, min(3, len(pool))))


def parse_json(text: str | None) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Model returned empty JSON")

    cleaned = text.strip()
    cleaned = re.sub(r"^\s*```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```\s*$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        # Recover a JSON object if the model added surrounding prose.
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise
        parsed = json.loads(cleaned[start:end + 1])

    if not isinstance(parsed, dict):
        raise ValueError("Model JSON root must be an object")
    return parsed


def clean_question(question: Any, requested_kind: str) -> dict[str, Any] | None:
    if not isinstance(question, dict):
        return None

    question_type = question.get("type")
    question_text = question.get("q")
    choices_raw = question.get("choices")
    answer_raw = question.get("answer")

    if question_type not in ("mcq", "tf"):
        return None
    if requested_kind in ("mcq", "tf") and question_type != requested_kind:
        return None
    if not isinstance(question_text, str):
        return None

    question_text = question_text.strip()
    if not question_text or len(question_text) > 1000:
        return None

    if not isinstance(choices_raw, list):
        return None
    choices = [
        choice.strip() if isinstance(choice, str) else ""
        for choice in choices_raw
    ]

    if question_type == "tf":
        choices = ["صح", "غلط"]
        if isinstance(answer_raw, bool) or not isinstance(answer_raw, int) or answer_raw not in (0, 1):
            return None
        answer = int(answer_raw)
    else:
        if len(choices) != 4 or any(not choice or len(choice) > 500 for choice in choices):
            return None
        if len({choice.casefold() for choice in choices}) != 4:
            return None
        if isinstance(answer_raw, bool) or not isinstance(answer_raw, int):
            return None
        if answer_raw not in range(4):
            return None
        answer = answer_raw

    return {
        "type": question_type,
        "q": question_text,
        "choices": choices,
        "answer": answer,
    }


def make_batch(
    grade: str,
    subject: str,
    term: str,
    topic: str,
    kind: str,
    amount: int,
    context: str,
) -> list[dict[str, Any]]:
    topic_line = "الموضوع: " + topic if topic else "غطِّ موضوعات متنوعة."
    if context:
        source_text = "اعتمد على النص التالي من المنهج فقط:\\n" + context
    else:
        source_text = (
            "لا يوجد نص كتاب مفهرس لهذه المادة والصف حتى الآن. أنشئ أسئلة تدريب عامة "
            "مناسبة للمستوى، ولا تدّعِ أنها مقتبسة من كتاب الوزارة أو مطابقة حرفيًا للمنهج."
        )

    prompt = f"""اكتب {amount} أسئلة امتحان في مادة {subject} لطلاب {grade}، للفصل الدراسي {term}.
{topic_line}
{source_text}
{KIND_TXT[kind]}
أعد JSON فقط بهذا الشكل:
{{"questions":[{{"type":"mcq","q":"نص السؤال","choices":["أ","ب","ج","د"],"answer":0}}]}}
- mcq: أربعة اختيارات، وanswer رقم الإجابة الصحيحة من 0 إلى 3.
- tf: choices دائمًا ["صح","غلط"]، وanswer = 0 للصح أو 1 للغلط.
- بمستوى الصف المحدد، وكل سؤال له إجابة واحدة واضحة وصحيحة.
- لا تكرر السؤال بصياغة مختلفة.
- لا تضف شرحًا أو نصًا خارج JSON.
- نص عادي بدون رموز تنسيق."""

    response = get_client().models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.5,
        ),
    )

    payload = parse_json(response.text)
    raw_questions = payload.get("questions")
    if not isinstance(raw_questions, list):
        raise ValueError("Model response does not contain a questions list")

    cleaned_questions = []
    for raw_question in raw_questions:
        cleaned = clean_question(raw_question, kind)
        if cleaned is not None:
            cleaned_questions.append(cleaned)

    return cleaned_questions


# ============================================================
# Thread-safe job store
# ============================================================

def cleanup_jobs_locked(now: float | None = None) -> None:
    """Must be called while JOBS_LOCK is held."""
    current = now if now is not None else time.time()

    expired_ids = [
        job_id
        for job_id, job in JOBS.items()
        if job["status"] != "running"
        and current - job["updated_at"] > JOB_TTL_SECONDS
    ]
    for job_id in expired_ids:
        JOBS.pop(job_id, None)

    if len(JOBS) > MAX_STORED_JOBS:
        completed = sorted(
            (
                (job_id, job["updated_at"])
                for job_id, job in JOBS.items()
                if job["status"] != "running"
            ),
            key=lambda item: item[1],
        )
        excess = len(JOBS) - MAX_STORED_JOBS
        for job_id, _ in completed[:excess]:
            JOBS.pop(job_id, None)


def set_job_status(job_id: str, status: str) -> None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job is not None:
            job["status"] = status
            job["updated_at"] = time.time()


def run_job(job_id: str, grade: str, subject: str, term: str, topic: str, count: int, kind: str) -> None:
    seen: set[str] = set()
    failures = 0
    max_attempts = 5

    try:
        chunks = load_chunks(CATALOG.get(grade))
        if not chunks:
            logger.info("No indexed curriculum yet for grade=%s subject=%s; using clearly-labeled general practice", grade, subject)

        while failures < max_attempts:
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if job is None:
                    return
                current_count = len(job["questions"])

            if current_count >= count:
                break

            remaining = count - current_count
            batch_size = min(5, remaining)

            try:
                batch = make_batch(
                    grade,
                    subject,
                    term,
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

                    normalized = re.sub(
                        r"\s+", " ", question["q"].casefold()
                    ).strip()
                    if normalized in seen:
                        continue

                    seen.add(normalized)
                    job["questions"].append(question)
                    added += 1

                job["updated_at"] = time.time()

            if added == 0:
                failures += 1
            else:
                failures = 0

        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if job is None:
                return
            generated = len(job["questions"])
            if generated == count:
                job["status"] = "done"
            elif generated:
                job["status"] = "partial"
            else:
                job["status"] = "error"
            job["updated_at"] = time.time()

    except Exception:
        logger.exception("Unexpected exam job failure; job_id=%s", job_id)
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if job is not None:
                job["status"] = "partial" if job["questions"] else "error"
                job["updated_at"] = time.time()


def exam_future_finished(job_id: str, future) -> None:
    """Release capacity and convert uncaught worker failures into a visible state."""
    try:
        exception = future.exception()
        if exception is not None:
            logger.error(
                "Exam worker crashed; job_id=%s",
                job_id,
                exc_info=(type(exception), exception, exception.__traceback__),
            )
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if job is not None and job["status"] == "running":
                    job["status"] = "partial" if job["questions"] else "error"
                    job["updated_at"] = time.time()
    finally:
        EXAM_SLOTS.release()


# ============================================================
# Exam endpoints
# ============================================================

@app.post("/exam/start")
def exam_start(req: ExamReq, request: Request):
    enforce_rate_limit(request, "exam")

    if req.grade not in GRADE_SUBJECTS:
        available = "، ".join(GRADE_SUBJECTS) or "لا توجد صفوف متاحة"
        raise HTTPException(
            status_code=400,
            detail=f"الصف غير متاح. الصفوف الموجودة حاليًا: {available}.",
        )
    if req.subject not in GRADE_SUBJECTS[req.grade]:
        raise HTTPException(status_code=400, detail="المادة غير متاحة لهذا الصف.")
    if req.term not in ("الترم الأول", "الترم الثاني"):
        raise HTTPException(status_code=400, detail="الفصل الدراسي غير صحيح.")
    if req.kind not in KIND_TXT:
        raise HTTPException(status_code=400, detail="نوع الأسئلة غير معروف.")

    topic = req.topic.strip()[:80]
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(
            status_code=503,
            detail="خدمة المساعد الذكي غير مهيأة حاليًا. راجع إعدادات السيرفر.",
        )
    if EXAM_EXECUTOR is None:
        raise HTTPException(status_code=503, detail="خدمة إنشاء الامتحانات غير جاهزة.")

    if not EXAM_SLOTS.acquire(blocking=False):
        raise HTTPException(
            status_code=503,
            detail="السيرفر مشغول حاليًا. حاول بعد قليل.",
            headers={"Retry-After": "10"},
        )

    job_id = uuid.uuid4().hex
    now = time.time()

    try:
        with JOBS_LOCK:
            cleanup_jobs_locked(now)

            if len(JOBS) >= MAX_STORED_JOBS:
                # Do not evict running jobs just to accept another request.
                EXAM_SLOTS.release()
                raise HTTPException(
                    status_code=503,
                    detail="مساحة متابعة الامتحانات ممتلئة مؤقتًا. حاول بعد قليل.",
                )

            JOBS[job_id] = {
                "status": "running",
                "questions": [],
                "total": req.count,
                "created_at": now,
                "updated_at": now,
            }

        future = EXAM_EXECUTOR.submit(
            run_job,
            job_id,
            req.grade,
            req.subject,
            req.term,
            topic,
            req.count,
            req.kind,
        )
        future.add_done_callback(
            lambda completed_future: exam_future_finished(job_id, completed_future)
        )

    except HTTPException:
        # Slot was released above only in the full-store branch.
        raise
    except Exception:
        with JOBS_LOCK:
            JOBS.pop(job_id, None)
        EXAM_SLOTS.release()
        logger.exception("Could not schedule exam job")
        raise HTTPException(
            status_code=503,
            detail="تعذر بدء الامتحان حاليًا. حاول مرة أخرى.",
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

        questions = list(job["questions"])
        status = job["status"]
        total = job["total"]

    return {
        "status": status,
        "questions": questions,
        "done": len(questions),
        "total": total,
    }


# ============================================================
# Static frontend (keep this mount last so it does not shadow API routes)
# ============================================================

WEB = os.path.join(BASE, "web")
if os.path.isdir(WEB):
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
