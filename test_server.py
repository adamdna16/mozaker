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
import server
from fastapi.testclient import TestClient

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

# --- FastAPI API & Security Headers tests ---
with TestClient(server.app) as c:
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

    r = c.post("/ocr", files={"file": ("a.png", io.BytesIO(PNG), "image/png")})
    check("ocr without key -> 503", r.status_code == 503)
    r = c.post("/ocr", files={"file": ("a.txt", io.BytesIO(b"hello"), "text/plain")})
    check("ocr non-image -> 415", r.status_code == 415)
    r = c.post("/chat_stream", json={"message": "hi"})
    check("chat without key -> 503", r.status_code == 503)
    r = c.post("/chat_stream", json={"message": "hi", "unexpected_field": 1})
    check("extra JSON fields rejected -> 422", r.status_code == 422)
    r = c.post("/exam/start", json={"grade": "الصف الأول الابتدائي", "subject": "الرياضيات", "term": "الترم الأول", "count": 3, "kind": "mcq"})
    check("exam start without key -> 503 with detail", r.status_code == 503 and "detail" in r.json())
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
    unauth = c.post("/classroom/teacher", json={"code": room["code"], "message": "اشرح لي"})
    check("classroom teacher rejects missing token -> 403", unauth.status_code == 403)
    bad_tok = c.post("/classroom/teacher", json={"code": room["code"], "message": "اشرح لي", "token": "wrong"})
    check("classroom teacher rejects wrong token -> 403", bad_tok.status_code == 403)

check("valid MCQ is accepted", server.clean_question({"type": "mcq", "q": "سؤال", "choices": ["أ", "ب", "ج", "د"], "answer": 0}, "mcq") is not None)
check("boolean MCQ answer is rejected", server.clean_question({"type": "mcq", "q": "سؤال", "choices": ["أ", "ب", "ج", "د"], "answer": True}, "mcq") is None)
check("non-integer true/false answer is rejected", server.clean_question({"type": "tf", "q": "سؤال", "choices": ["صح", "غلط"], "answer": 0.5}, "tf") is None)
check("JSON code fences are parsed", server.parse_json('```json\n{"questions": []}\n```') == {"questions": []})

os.environ["GEMINI_API_KEY"] = "dummy"
def fake_batch(grade, subject, term, topic, kind, amount, context):
    return [
        {"type": "mcq", "q": "س1", "choices": list("abcd"), "answer": 0},
        {"type": "mcq", "q": "س2", "choices": list("abcd"), "answer": 1},
    ]
server.make_batch = fake_batch

with TestClient(server.app) as c:
    jid = c.post("/exam/start", json={
        "grade": "الصف الرابع الابتدائي",
        "subject": "اللغة العربية",
        "term": "الترم الأول",
        "count": 3,
        "kind": "mcq",
    }).json()["id"]
    for _ in range(50):
        s = c.get(f"/exam/{jid}").json()
        if s["status"] != "running":
            break
        time.sleep(0.1)
    check("partial job reaches terminal 'partial' (2/3)", s["status"] == "partial" and s["done"] == 2 and s["total"] == 3)
    check("curriculum legacy arabic file loaded", bool(server.load_chunks(server.CATALOG["الصف الرابع الابتدائي"])))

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
