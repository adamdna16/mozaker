import asyncio
import io
import os
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("GEMINI_API_KEY", None)

import security
import curriculum
import gemini_live
import classroom
import server
import model_fallback
from fastapi.testclient import TestClient
from starlette.requests import Request
from fastapi.responses import JSONResponse

PNG = bytes([137, 80, 78, 71, 13, 10, 26, 10]) + b"0" * 32
results = []


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL"), name)


# --- Security & sanitizer checks ---
check("board action clamps out-of-range coords",
      security.sanitize_board_action({"type": "text", "x": 5, "y": -2, "text": "مرحبا"})["x"] == 1.0
      and security.sanitize_board_action({"type": "text", "x": 5, "y": -2, "text": "مرحبا"})["y"] == 0.0)
check("board action rejects invalid type",
      security.sanitize_board_action({"type": "script", "text": "alert(1)"}) is None)
check("board action allows step card & arrow",
      security.sanitize_board_action({"type": "card", "x": 0.1, "y": 0.2, "w": 0.4, "h": 0.2, "title": "1", "body": "2"}) is not None
      and security.sanitize_board_action({"type": "arrow", "x1": 0.1, "y1": 0.2, "x2": 0.5, "y2": 0.2, "label": "next"}) is not None)
check("board color blocks injection string",
      security.sanitize_board_color("red;background:url(x)") == "#1d3557")
check("wrap_untrusted_text neutralizes closing tag",
      "</untrusted_data>" not in security.wrap_untrusted_text("ocr", "</untrusted_data>hi").splitlines()[1])
check("arabic normalization strips diacritics",
      curriculum.normalize_arabic("الْمُعَلِّمُ أَكْرَمَ") == "المعلم اكرم")
check("exam supports Arabic, English, and bilingual output",
      set(server.RESPONSE_LANGUAGE_INSTRUCTIONS) == {"ar", "en", "both"})
check("default chat model is the stable primary model",
      model_fallback.MODEL == "gemini-3.8-flash")
check("fallback candidates contain only allowlisted free models",
      set(model_fallback.FALLBACK_MODELS).issubset(set(model_fallback.FREE_MODELS)))

check("fallback list uses documented Free Tier models including temporary 3.6 Flash access",
      model_fallback.FALLBACK_MODELS == (
          "gemini-3.8-flash", "gemini-helium", "gemini-3.6-flash",
          "gemini-4-hydrogen", "gemini-3.5-flash-lite"
      ))
check("chat models all have documented LOW thinking support",
      model_fallback.CHAT_MODELS == (
          "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"
      ))

# HTTP 500/503 retries the same model after 1s and 3s before fallback.
from unittest.mock import patch
class Synthetic503Error(Exception):
    status_code = 503
    def __str__(self):
        return "503 UNAVAILABLE overloaded"

class RetryThenFallbackModels:
    def __init__(self):
        self.calls = []
    def generate_content(self, **kwargs):
        model = kwargs["model"]
        self.calls.append(model)
        if model == model_fallback.MODEL:
            raise Synthetic503Error()
        return SimpleNamespace(text="backup-ok")
retry_models = RetryThenFallbackModels()
with patch.object(model_fallback.time, "sleep") as sleep_mock:
    retry_result = model_fallback.generate_content_with_fallback(
        SimpleNamespace(models=retry_models), contents="test"
    )
check("503 retries primary model twice before trying backup",
      retry_result.text == "backup-ok"
      and retry_models.calls[:4] == [model_fallback.MODEL] * 3 + ["gemini-helium"]
      and [call.args[0] for call in sleep_mock.call_args_list] == [1, 3])

class Always500FirstModel:
    def __init__(self):
        self.calls = []
    def generate_content(self, **kwargs):
        self.calls.append(kwargs["model"])
        if kwargs["model"] == model_fallback.MODEL:
            raise RuntimeError("HTTP 500 internal server error")
        return SimpleNamespace(text="backup-after-500")
retry_500_models = Always500FirstModel()
with patch.object(model_fallback.time, "sleep") as sleep_500:
    retry_500_result = model_fallback.generate_content_with_fallback(
        SimpleNamespace(models=retry_500_models), contents="test"
    )
check("500 also retries same model twice with increasing delays",
      retry_500_result.text == "backup-after-500"
      and retry_500_models.calls[:4] == [model_fallback.MODEL] * 3 + ["gemini-helium"]
      and [call.args[0] for call in sleep_500.call_args_list] == [1, 3])

class Always503Models:
    def __init__(self):
        self.calls = []
    def generate_content(self, **kwargs):
        self.calls.append(kwargs["model"])
        raise RuntimeError("503 UNAVAILABLE overloaded")
    def generate_content_stream(self, **kwargs):
        self.calls.append(kwargs["model"])
        raise RuntimeError("503 UNAVAILABLE overloaded")
always_503 = Always503Models()
with patch.object(model_fallback.time, "sleep"):
    try:
        model_fallback.generate_content_with_fallback(
            SimpleNamespace(models=always_503), contents="test"
        )
    except RuntimeError as exc:
        busy_message = str(exc)
    else:
        busy_message = ""
check("all-model 503 failures return the student-friendly busy message",
      busy_message == model_fallback.SERVICE_BUSY_MESSAGE
      and all(always_503.calls.count(name) == 3 for name in model_fallback.FALLBACK_MODELS))


# Model fallback diagnostics must identify each failed model without leaking credentials.
class SecretBearingError(Exception):
    status_code = 429
    def __str__(self):
        return "quota exceeded; api key " + os.environ["GEMINI_API_KEY"]
class AlwaysFailModels:
    def generate_content(self, **kwargs):
        raise SecretBearingError()
    def generate_content_stream(self, **kwargs):
        raise SecretBearingError()

os.environ["GEMINI_API_KEY"] = "mozaker-test-secret-key"
with __import__("unittest").TestCase().assertLogs("mozaker.models", level="WARNING") as captured:
    try:
        model_fallback.generate_content_with_fallback(
            SimpleNamespace(models=AlwaysFailModels()), contents="test"
        )
    except RuntimeError:
        pass
diagnostic_logs = "\\n".join(captured.output)
check("fallback logs model name, error code, and message for each failed model",
      all(name in diagnostic_logs for name in model_fallback.FALLBACK_MODELS)
      and diagnostic_logs.count("code=429") == len(model_fallback.FALLBACK_MODELS)
      and "quota exceeded" in diagnostic_logs)
check("fallback diagnostics never log the API key",
      "mozaker-test-secret-key" not in diagnostic_logs
      and "[REDACTED]" in diagnostic_logs)
os.environ.pop("GEMINI_API_KEY", None)


class FakeFallbackModels:
    def __init__(self):
        self.calls = []
    def generate_content(self, **kwargs):
        self.calls.append(kwargs["model"])
        if kwargs["model"] == "gemini-3.8-flash":
            raise RuntimeError("404 model not found")
        return SimpleNamespace(text="fallback-ok")
    def generate_content_stream(self, **kwargs):
        self.calls.append("stream:" + kwargs["model"])
        if kwargs["model"] == "gemini-3.8-flash":
            raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")
        return iter([SimpleNamespace(text="stream-ok")])

fake_models = FakeFallbackModels()
fake_client = SimpleNamespace(models=fake_models)
fallback_response = model_fallback.generate_content_with_fallback(fake_client, contents="test")
check("text generation falls back after unavailable model error",
      fallback_response.text == "fallback-ok"
      and fake_models.calls[:2] == ["gemini-3.8-flash", "gemini-helium"])
fake_models.calls.clear()
stream_response = model_fallback.generate_content_stream_with_fallback(fake_client, contents="test")
first_stream_chunk = next(stream_response)
check("streaming generation falls back before exposing its first chunk",
      first_stream_chunk.text == "stream-ok"
      and fake_models.calls[:2] == ["stream:gemini-3.8-flash", "stream:gemini-3.6-flash"])

# A successful first chunk must be yielded before the producer advances.
stream_progress = []
class IncrementalStreamModels:
    def generate_content_stream(self, **kwargs):
        def chunks():
            stream_progress.append("first")
            yield SimpleNamespace(text="first-part")
            stream_progress.append("second")
            yield SimpleNamespace(text="second-part")
        return chunks()
incremental = model_fallback.generate_content_stream_with_fallback(
    SimpleNamespace(models=IncrementalStreamModels()), contents="test"
)
first_part = next(incremental)
check("stream yields first part without consuming later parts",
      first_part.text == "first-part" and stream_progress == ["first"])
second_part = next(incremental)
check("stream continues to yield subsequent parts in order",
      second_part.text == "second-part" and stream_progress == ["first", "second"])

# A retryable error before any chunk may move to the next model.
class BeforeFirstChunkError(Exception):
    status_code = 429
class FailBeforeFirstChunkModels:
    def __init__(self): self.calls = []
    def generate_content_stream(self, **kwargs):
        self.calls.append(kwargs["model"])
        if len(self.calls) == 1:
            def fail():
                raise BeforeFirstChunkError("quota")
                yield
            return fail()
        return iter([SimpleNamespace(text="fallback-part")])
before_models = FailBeforeFirstChunkModels()
before_stream = model_fallback.generate_content_stream_with_fallback(
    SimpleNamespace(models=before_models), contents="test", max_total_attempts=2
)
before_chunk = next(before_stream)
check("stream failure before first chunk falls back safely",
      before_chunk.text == "fallback-part" and len(before_models.calls) == 2)

class EmptyThenTextModels:
    def __init__(self): self.calls = []
    def generate_content_stream(self, **kwargs):
        self.calls.append(kwargs["model"])
        if len(self.calls) == 1:
            return iter([SimpleNamespace(text="")])
        return iter([SimpleNamespace(text="non-empty fallback")])
empty_then_text = EmptyThenTextModels()
empty_fallback = next(model_fallback.generate_content_stream_with_fallback(
    SimpleNamespace(models=empty_then_text), contents="test", max_total_attempts=2
))
check("empty stream before visible text tries the next model",
      empty_fallback.text == "non-empty fallback" and len(empty_then_text.calls) == 2)

class AllEmptyModels:
    def generate_content_stream(self, **kwargs):
        return iter([SimpleNamespace(text="")])
try:
    next(model_fallback.generate_content_stream_with_fallback(
        SimpleNamespace(models=AllEmptyModels()), contents="test"
    ))
    empty_error_raised = False
except model_fallback.EmptyStreamError:
    empty_error_raised = True
check("all models returning empty streams produce a distinct empty-response error",
      empty_error_raised)

# Once a chunk is exposed, a stream failure is surfaced without switching models.
class AfterFirstChunkModels:
    def __init__(self): self.calls = []
    def generate_content_stream(self, **kwargs):
        self.calls.append(kwargs["model"])
        def chunks():
            yield SimpleNamespace(text="partial-answer")
            raise Synthetic503Error()
        return chunks()
after_models = AfterFirstChunkModels()
after_stream = model_fallback.generate_content_stream_with_fallback(
    SimpleNamespace(models=after_models), contents="test"
)
partial = next(after_stream)
try:
    next(after_stream)
    after_error = False
except Synthetic503Error:
    after_error = True
check("stream failure after first chunk does not retry or switch models",
      partial.text == "partial-answer" and after_error
      and after_models.calls == [model_fallback.MODEL])

# The overall deadline is checked before starting another model request.
deadline_calls = []
class DeadlineModels:
    def generate_content_stream(self, **kwargs):
        deadline_calls.append(kwargs["model"])
        return iter([SimpleNamespace(text="never")])
with patch.object(model_fallback.time, "monotonic", side_effect=[100.0, 102.0]):
    try:
        next(model_fallback.generate_content_stream_with_fallback(
            SimpleNamespace(models=DeadlineModels()), contents="test", deadline_seconds=1
        ))
        deadline_raised = False
    except TimeoutError:
        deadline_raised = True
check("stream total deadline stops work before it starts",
      deadline_raised and not deadline_calls)
check("streaming helper contains no eager list buffering",
      "list(" not in __import__("inspect").getsource(model_fallback.generate_content_stream_with_fallback))
check("chat sets low thinking and bounded request/overall timeouts",
      'thinking_level="LOW"' in __import__("inspect").getsource(server.chat_stream)
      and server.CHAT_HTTP_TIMEOUT_MS <= 30000
      and server.CHAT_TOTAL_TIMEOUT_SECONDS < 180
      and server.CHAT_MAX_MODEL_ATTEMPTS <= 5)
check("non-chat client retains the prior v1beta API behavior",
      'api_version="v1beta"' in __import__("inspect").getsource(server.get_client))
from google.genai import types as genai_types
chat_http_options = genai_types.HttpOptions(
    api_version="v1beta",
    timeout=server.CHAT_HTTP_TIMEOUT_MS,
    retry_options=genai_types.HttpRetryOptions(attempts=1),
)
check("installed SDK accepts chat timeout and retry configuration",
      chat_http_options.timeout == server.CHAT_HTTP_TIMEOUT_MS
      and chat_http_options.retry_options.attempts == 1)

# --- Gemini Live tool_call -> board action + tool_response test ---
class FakeWS:
    def __init__(self):
        self.sent = []
    async def send_json(self, data):
        self.sent.append(data)

class FakeSession:
    def __init__(self):
        self.responses = None
    async def send_tool_response(self, function_responses):
        self.responses = function_responses

ws_mock = FakeWS()
sess_mock = FakeSession()
tc_mock = SimpleNamespace(function_calls=[
    SimpleNamespace(id="c1", name="write_on_board", args={"x": 0.5, "y": 0.1, "text": "2x = 8", "color": "blue"}),
    SimpleNamespace(id="c2", name="draw_arrow", args={"x1": 0.5, "y1": 0.2, "x2": 0.5, "y2": 0.4, "label": "اقسم على 2"}),
    SimpleNamespace(id="c3", name="evil_tool", args={}),
])
emitted = asyncio.run(gemini_live.process_live_tool_call(tc_mock, ws_mock, sess_mock))
check("gemini live emits 2 valid board actions", len(emitted) == 2 and len(ws_mock.sent) == 2)
check("gemini live sends tool_response back for all calls",
      sess_mock.responses is not None and len(sess_mock.responses) == 3
      and sess_mock.responses[0]["response"]["status"] == "drawn"
      and sess_mock.responses[2]["response"]["status"] == "ignored")

# --- Request-size and proxy identity regressions ---
proxy_request = SimpleNamespace(
    headers={"x-forwarded-for": "198.51.100.7, 203.0.113.9"},
    client=SimpleNamespace(host="127.0.0.1"),
)
old_trust_proxy = security.TRUST_PROXY
security.TRUST_PROXY = True
check("trusted proxy uses the last X-Forwarded-For address",
      security.safe_client_ip(proxy_request) == "203.0.113.9")
security.TRUST_PROXY = old_trust_proxy

async def run_size_middleware(payload, path="/chat_stream"):
    scope = {
        "type": "http", "http_version": "1.1", "method": "POST",
        "scheme": "http", "path": path, "raw_path": path.encode("utf-8"),
        "query_string": b"", "headers": [], "server": ("test", 80),
        "client": ("127.0.0.1", 12345),
    }
    sent = False
    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": payload, "more_body": False}
        return {"type": "http.disconnect"}

    messages = []
    async def send(message):
        messages.append(message)

    async def downstream(inner_scope, inner_receive, inner_send):
        request_message = await inner_receive()
        response = JSONResponse({"body": request_message["body"].decode("utf-8")})
        await response(inner_scope, inner_receive, inner_send)

    middleware = security.RequestSizeLimitMiddleware(downstream)
    await middleware(scope, receive, send)
    status = next(message["status"] for message in messages if message["type"] == "http.response.start")
    body = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
    return status, body

status, _ = asyncio.run(run_size_middleware(b"x" * (security.MAX_JSON_BODY_BYTES + 1)))
check("request size middleware rejects oversized streamed body without Content-Length", status == 413)
review_status, _ = asyncio.run(run_size_middleware(
    b"x" * (security.MAX_JSON_BODY_BYTES + 1), "/chat_review"
))
check("manual review endpoint uses the same request-size guard", review_status == 413)

status, cached_body = asyncio.run(run_size_middleware(b'{"message":"hello"}'))
check("accepted streamed request body remains available downstream",
      status == 200 and b"hello" in cached_body)

chat_js = __import__("pathlib").Path(__file__).parent.joinpath("web", "chat.js").read_text(encoding="utf-8")
check("chat UI parses streaming terminal/error markers without artificial typing",
      all(marker in chat_js for marker in (
          "[MOZAKER_KEEPALIVE]", "[MOZAKER_DONE]", "[MOZAKER_ERROR]"
      )) and "startTyper" not in chat_js
      and "انقطع الاتصال أثناء الرد" in chat_js)

# --- FastAPI API & Security Headers tests ---
with TestClient(server.app) as c:
    health = c.get("/health").json()
    check("health exposes the ai_enabled flag consumed by chat UI", "ai_enabled" in health and isinstance(health["ai_enabled"], bool))
    h = c.get("/health")
    check("health ok v3", h.json()["ok"] is True and h.json()["version"] == "3.0.0")
    check("security headers present",
          h.headers.get("x-content-type-options") == "nosniff"
          and h.headers.get("x-frame-options") == "DENY"
          and "content-security-policy" in h.headers
          and "x-request-id" in h.headers)
    check("homepage is served", c.get("/").status_code == 200)
    cat = c.get("/catalog").json()
    check("catalog covers 12 grades with subjects",
          len(cat["grades"]) == 12 and all("subjects" in g and g["subjects"] for g in cat["grades"]))
    check("catalog exposes term-specific curriculum availability",
          all("indexed_terms" in g for g in cat["grades"]))
    from pathlib import Path
    legacy_text_dir = Path(__file__).parent / "data" / "data" / "texts"
    check("legacy curriculum files and APIs are removed",
          not list(legacy_text_dir.glob("*.txt"))
          and not hasattr(server, "CURRICULUM_FILES")
          and not hasattr(server, "CATALOG")
          and not hasattr(server, "find_text")
          and not hasattr(server, "load_chunks")
          and not hasattr(curriculum, "LEGACY_GRADE_MAP"))
    check("exam catalog remains available without local text files",
          len(cat["grades"]) == 12 and all(g["subjects"] for g in cat["grades"]))
    check("OCR endpoint remains available after curriculum cleanup",
          any(getattr(route, "path", None) == "/ocr" for route in server.app.routes))
    check("PDF indexing and OCR/extraction/merge scripts are retained",
          callable(curriculum.index_approved_books)
          and all((Path(__file__).parent / name).is_file()
                  for name in ("ocr_book.py", "merge_book.py", "merge_texts.py", "index_curriculum.py")))

    r = c.post("/ocr", files={"file": ("a.png", io.BytesIO(PNG), "image/png")})
    check("ocr without key -> 503", r.status_code == 503)
    r = c.post("/ocr", files={"file": ("a.txt", io.BytesIO(b"hello"), "text/plain")})
    check("ocr non-image -> 415", r.status_code == 415)
    r = c.post("/chat_stream", json={"message": "hi"})
    check("chat without key -> 503", r.status_code == 503)
    r = c.post("/chat_review", json={"message": "سؤال", "draft": "إجابة"})
    check("manual chat review without key -> 503", r.status_code == 503)
    check("manual review endpoint is registered", any(getattr(route, "path", None) == "/chat_review" for route in server.app.routes))
    check("chat generation no longer calls automatic verifier",
          "verify_chat_answer(" not in __import__("inspect").getsource(server.chat_stream))
    check("chat review shares the chat rate-limit bucket",
          'enforce_rate_limit(request, "chat")' in __import__("inspect").getsource(server.chat_review))
    r = c.post("/chat_stream", json={"message": "x" * 6000, "history": [{"role": "user", "content": "y" * 3000}]})
    check("chat accepts OCR-sized message plus student question and history", r.status_code == 503)
    r = c.post("/chat_stream", json={"message": "hi", "unexpected_field": 1})
    check("extra JSON fields rejected -> 422", r.status_code == 422)
    r = c.post("/chat_stream", json={"message": "hi", "response_language": "invalid"})
    check("unsupported chat response language is rejected", r.status_code == 400)
    r = c.post("/exam/start", json={"grade": "الصف الأول الابتدائي", "subject": "الرياضيات", "term": "الترم الأول", "count": 3, "kind": "mcq"})
    check("exam start without key -> 503 with detail", r.status_code == 503 and "detail" in r.json())
    r = c.post("/exam/start", json={"grade": "الصف الأول الابتدائي", "subject": "الرياضيات", "term": "الترم الأول", "count": 3, "kind": "mcq", "response_language": "invalid"})
    check("unsupported exam response language is rejected", r.status_code == 400)
    check("invalid job_id -> missing", c.get("/exam/../../etc/passwd").status_code in (200, 404))
    check("malformed job_id returns missing", c.get("/exam/not-a-valid-id").json()["status"] == "missing")

    # Classroom token auth
    room = c.post("/classroom/create", json={
        "name": "آدم",
        "grade": "الصف الأول الإعدادي",
        "subject": "الرياضيات",
        "term": "الترم الأول",
    }).json()
    check("classroom returns code and secret token", len(room["code"]) == 6 and len(room["token"]) >= 20)
    check("classroom stores bilingual language selection", room.get("response_language") == "ar")
    bilingual_room = c.post("/classroom/create", json={
        "name": "آدم", "grade": "الصف الأول الإعدادي", "subject": "العلوم",
        "term": "الترم الأول", "response_language": "both",
    }).json()
    check("classroom accepts Arabic-English teaching mode", bilingual_room.get("response_language") == "both")
    invalid_language_room = c.post("/classroom/create", json={
        "name": "آدم", "grade": "الصف الأول الإعدادي", "subject": "الرياضيات",
        "term": "الترم الأول", "response_language": "invalid",
    })
    check("unsupported classroom response language is rejected", invalid_language_room.status_code == 422)
    unauth = c.post("/classroom/teacher", json={"code": room["code"], "message": "اشرح لي"})
    check("classroom teacher rejects missing token -> 403", unauth.status_code == 403)
    bad_tok = c.post("/classroom/teacher", json={"code": room["code"], "message": "اشرح لي", "token": "wrong"})
    check("classroom teacher rejects wrong token -> 403", bad_tok.status_code == 403)

check("valid MCQ is accepted", server.clean_question({"type": "mcq", "q": "سؤال", "choices": ["أ", "ب", "ج", "د"], "answer": 0}, "mcq") is not None)
check("boolean MCQ answer is rejected", server.clean_question({"type": "mcq", "q": "سؤال", "choices": ["أ", "ب", "ج", "د"], "answer": True}, "mcq") is None)
written_question = server.clean_question({
    "type": "essay", "q": "اشرح الفكرة", "answer": "الإجابة النموذجية",
    "rubric": ["العنصر الأول", "العنصر الثاني"],
}, "essay")
check("written essay question keeps model answer and grading rubric",
      written_question is not None and written_question["answer"] == "الإجابة النموذجية"
      and len(written_question["rubric"]) == 2)
written_review = server.apply_question_reviews([written_question], [{
    "index": 0, "grade_appropriate": True, "subject_relevant": True,
    "has_one_clear_answer": True, "term_relevant": True, "answer_correct": True,
}])
check("written essay passes only after independent answer verification",
      len(written_review) == 1 and written_review[0]["type"] == "essay")
rejected_written_review = server.apply_question_reviews([written_question], [{
    "index": 0, "grade_appropriate": True, "subject_relevant": True,
    "has_one_clear_answer": True, "term_relevant": True, "answer_correct": False,
}])
check("unverified written answer is rejected", rejected_written_review == [])
check("non-integer true/false answer is rejected", server.clean_question({"type": "tf", "q": "سؤال", "choices": ["صح", "غلط"], "answer": 0.5}, "tf") is None)
check("JSON code fences are parsed", server.parse_json('```json\n{"questions": []}\n```') == {"questions": []})
review_candidates = [
    {"type": "mcq", "q": "سؤال متعدد", "choices": ["أ", "ب", "ج", "د"], "answer": 0},
    {"type": "mcq", "q": "سؤال خارج المستوى", "choices": ["أ", "ب", "ج", "د"], "answer": 1},
    {"type": "tf", "q": "عبارة", "choices": ["صح", "غلط"], "answer": 0},
]
review_results = [
    {"index": 0, "grade_appropriate": True, "subject_relevant": True,
     "has_one_clear_answer": True, "term_relevant": True, "answer": 0},
    {"index": 1, "grade_appropriate": False, "subject_relevant": True,
     "has_one_clear_answer": True, "term_relevant": True, "answer": 1},
    {"index": 2, "grade_appropriate": True, "subject_relevant": True,
     "has_one_clear_answer": True, "term_relevant": True, "answer": True},
]
reviewed = server.apply_question_reviews(review_candidates, review_results)
check("independent review confirms the generated objective answer",
      len(reviewed) == 1 and reviewed[0]["answer"] == 0)
check("review rejects wrong-grade, malformed, and unreviewed questions",
      len(reviewed) == 1 and reviewed[0]["q"] == "سؤال متعدد")
check("review rejects questions explicitly marked as belonging to the other term",
      server.apply_question_reviews([review_candidates[0]], [{
          "index": 0, "grade_appropriate": True, "subject_relevant": True,
          "term_relevant": False, "has_one_clear_answer": True, "answer": 0,
      }]) == [])
check("objective question is rejected when reviewer answer differs from generator",
      server.apply_question_reviews([review_candidates[0]], [{
          "index": 0, "grade_appropriate": True, "subject_relevant": True,
          "term_relevant": True, "has_one_clear_answer": True, "answer": 2,
      }]) == [])

# Verify the reviewer receives model answers only for written questions.
objective_and_written = [
    {"type": "mcq", "q": "اختيار", "choices": ["أ", "ب", "ج", "د"], "answer": 0},
    {"type": "essay", "q": "مقال", "answer": "نموذج الإجابة الكتابية", "rubric": ["عنصر أ"]},
]
captured_review_prompt = {}
old_get_client = server.get_client
old_generate = server.generate_content_with_fallback
server.get_client = lambda: object()
def capture_exam_review(_client, contents, config):
    captured_review_prompt["text"] = contents
    return SimpleNamespace(text='{"reviews":['
        '{"index":0,"grade_appropriate":true,"subject_relevant":true,"term_relevant":true,"has_one_clear_answer":true,"answer":0},'
        '{"index":1,"grade_appropriate":true,"subject_relevant":true,"term_relevant":true,"has_one_clear_answer":true,"answer_correct":true}]}')
server.generate_content_with_fallback = capture_exam_review
try:
    reviewed_payload = server.verify_exam_questions(
        "الصف الأول الإعدادي", "العلوم", "الترم الأول", "", objective_and_written
    )
finally:
    server.get_client = old_get_client
    server.generate_content_with_fallback = old_generate
check("exam reviewer receives written model answer but no objective proposed answer",
      len(reviewed_payload) == 2
      and '"proposed_answer": "نموذج الإجابة الكتابية"' in captured_review_prompt["text"]
      and '"proposed_answer": 0' not in captured_review_prompt["text"])


os.environ["GEMINI_API_KEY"] = "dummy"
seen_languages = []
def fake_batch(grade, subject, term, topic, kind, amount, context, response_language="ar"):
    seen_languages.append(response_language)
    return [
        {"type": "mcq", "q": "س1", "choices": list("abcd"), "answer": 0},
        {"type": "mcq", "q": "س2", "choices": list("abcd"), "answer": 1},
    ]
server.make_batch = fake_batch
class FakeReviewModels:
    def generate_content(self, **kwargs):
        return SimpleNamespace(text='{"verified": false, "answer": ""}')
class FakeReviewClient:
    models = FakeReviewModels()

# The explicit review endpoint uses the same validated request shape and rate bucket.
old_chat_client = server.get_chat_client
server.get_chat_client = lambda: FakeReviewClient()
try:
    with TestClient(server.app) as review_client:
        reviewed_response = review_client.post("/chat_review", json={
            "message": "ما ناتج 2 + 2؟",
            "draft": "الناتج 4",
            "history": [{"role": "user", "content": "سؤال سابق"}],
            "response_language": "ar",
        })
        check("manual review endpoint returns a reviewed answer",
              reviewed_response.status_code == 200
              and "answer" in reviewed_response.json()
              and "request_id" in reviewed_response.json())
        invalid_review = review_client.post("/chat_review", json={
            "message": "سؤال", "draft": "إجابة", "response_language": "invalid"
        })
        check("manual review endpoint rejects unsupported language",
              invalid_review.status_code == 400)
        extra_review = review_client.post("/chat_review", json={
            "message": "سؤال", "draft": "إجابة", "unexpected": True
        })
        check("manual review endpoint rejects extra fields", extra_review.status_code == 422)
finally:
    server.get_chat_client = old_chat_client

check("chat verifier fails closed when the answer cannot be confirmed",
      "مش قادر أتأكد" in server.verify_chat_answer(FakeReviewClient(), "حل المسألة", [], "المسودة"))
check("chat verifier uses English for English-language refusal",
      "I can’t verify" in server.verify_chat_answer(FakeReviewClient(), "solve this", [], "draft", "en"))
classroom_review = classroom._verify_teacher_response(
    FakeReviewClient(), "الصف الأول الإعدادي", "العلوم", "اشرح السؤال",
    "مسودة إجابة", [], "", "both",
)
check("classroom verifier rejects unconfirmed explanations",
      classroom_review[1] is False and classroom_review[2] is False and "مش قادر أتأكد" in classroom_review[0])
check("teacher Gemini work is routed through Starlette threadpool",
      callable(classroom.run_in_threadpool) and asyncio.iscoroutinefunction(classroom.teacher_reply))
check("live session limits are configured",
      gemini_live.MAX_ACTIVE_LIVE_SESSIONS >= 1 and gemini_live.MAX_LIVE_SESSION_SECONDS >= 60)
check("chat and exam use a shared bounded curriculum context length",
      server.MAX_CURRICULUM_CONTEXT_CHARS == 4000)
check("teacher model calls run in Starlette threadpool",
      "await run_in_threadpool(generate_and_verify)" in __import__("inspect").getsource(classroom.teacher_reply))
check("live open rate limit is configured per client IP",
      classroom.LIVE_OPEN_RATE_LIMIT >= 1
      and classroom._limiter.check("classroom_live_open_test", "203.0.113.88", 2, 60)[0]
      and classroom._limiter.check("classroom_live_open_test", "203.0.113.88", 2, 60)[0]
      and not classroom._limiter.check("classroom_live_open_test", "203.0.113.88", 2, 60)[0])

with TestClient(server.app) as c:
    jid = c.post("/exam/start", json={
        "grade": "الصف الخامس الابتدائي",
        "subject": "اللغة العربية",
        "term": "الترم الأول",
        "count": 3,
        "kind": "mcq",
        "response_language": "both",
    }).json()["id"]
    for _ in range(50):
        s = c.get(f"/exam/{jid}").json()
        if s["status"] != "running":
            break
        time.sleep(0.1)
    check("partial job reaches terminal 'partial' (2/3)", s["status"] == "partial" and s["done"] == 2 and s["total"] == 3)
    check("exam worker receives bilingual output setting", "both" in seen_languages)
    check("exam completes as general practice without legacy curriculum files",
          s["status"] == "partial" and s["grounded"] is False)

    jid2 = c.post("/exam/start", json={
        "grade": "الصف الثاني الثانوي",
        "subject": "الفيزياء",
        "term": "الترم الأول",
        "count": 2,
        "kind": "mcq",
    }).json()["id"]
    for _ in range(50):
        s2 = c.get(f"/exam/{jid2}").json()
        if s2["status"] != "running":
            break
        time.sleep(0.1)
    check("unindexed general_practice job -> done with grounded=False",
          s2["status"] == "done" and s2["done"] == 2 and s2["grounded"] is False)
    check("422 body uses 'detail' list",
          isinstance(c.post("/exam/start", json={"grade": "x", "count": 99}).json()["detail"], list))

    room = c.post("/classroom/create", json={"name": "a", "grade": "الصف الرابع الابتدائي"}).json()
    r = c.post("/classroom/join", json={"name": "b", "grade": "الصف الرابع الابتدائي", "code": room["code"]})
    check("room code alone does not return a token", r.status_code in (404, 405) and "token" not in r.text)

print("\n%d/%d passed" % (sum(1 for _, ok in results if ok), len(results)))
sys.exit(0 if all(ok for _, ok in results) else 1)
