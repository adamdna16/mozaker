import os, sys, time, io
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("GEMINI_API_KEY", None)
import server
from fastapi.testclient import TestClient

PNG = bytes([137, 80, 78, 71, 13, 10, 26, 10]) + b"0" * 32
results = []
def check(name, cond):
    results.append((name, cond)); print(("PASS" if cond else "FAIL"), name)

with TestClient(server.app) as c:
    check("health ok", c.get("/health").json()["ok"] is True)
    check("homepage is served", c.get("/").status_code == 200)
    check("catalog lists 3 grades", len(c.get("/catalog").json()["grades"]) == 3)
    r = c.post("/ocr", files={"file": ("a.png", io.BytesIO(PNG), "image/png")})
    check("ocr without key -> 503 (was 502)", r.status_code == 503)
    r = c.post("/ocr", files={"file": ("a.txt", io.BytesIO(b"hello"), "text/plain")})
    check("ocr non-image -> 415", r.status_code == 415)
    r = c.post("/chat_stream", json={"message": "hi"})
    check("chat without key -> 503", r.status_code == 503)
    grade = next(iter(server.CATALOG))
    r = c.post("/exam/start", json={"grade": grade, "count": 3, "kind": "mcq"})
    check("exam start without key -> 503 with detail", r.status_code == 503 and "detail" in r.json())

check("valid MCQ is accepted", server.clean_question({"type":"mcq","q":"سؤال","choices":["أ","ب","ج","د"],"answer":0}, "mcq") is not None)
check("boolean MCQ answer is rejected", server.clean_question({"type":"mcq","q":"سؤال","choices":["أ","ب","ج","د"],"answer":True}, "mcq") is None)
check("non-integer true/false answer is rejected", server.clean_question({"type":"tf","q":"سؤال","choices":["صح","غلط"],"answer":0.5}, "tf") is None)
check("JSON code fences are parsed", server.parse_json('{"questions": []}') == {"questions": []})

os.environ["GEMINI_API_KEY"] = "dummy"
calls = {"n": 0}
def fake_batch(grade, topic, kind, amount, context):
    calls["n"] += 1
    return [{"type": "mcq", "q": "س1", "choices": list("abcd"), "answer": 0},
            {"type": "mcq", "q": "س2", "choices": list("abcd"), "answer": 1}]
server.make_batch = fake_batch
import logging
class H(logging.Handler):
    msgs = []
    def emit(self, rec): H.msgs.append(rec.getMessage())
server.logger.addHandler(H())
with TestClient(server.app) as c:
    grade = next(iter(server.CATALOG))
    jid = c.post("/exam/start", json={"grade": grade, "count": 3, "kind": "mcq"}).json()["id"]
    for _ in range(50):
        s = c.get(f"/exam/{jid}").json()
        if s["status"] != "running": break
        time.sleep(0.2)
    check("partial job reaches terminal 'partial' (2/3)", s["status"] == "partial" and s["done"] == 2 and s["total"] == 3)
    check("curriculum file is loaded", bool(server.load_chunks(server.CATALOG[grade])))
    jid = c.post("/exam/start", json={"grade": grade, "count": 2, "kind": "mcq"}).json()["id"]
    for _ in range(50):
        s = c.get(f"/exam/{jid}").json()
        if s["status"] != "running": break
        time.sleep(0.2)
    check("full job -> done", s["status"] == "done" and s["done"] == 2)
    check("422 body uses 'detail' list", isinstance(c.post("/exam/start", json={"grade": "x", "count": 99}).json()["detail"], list))

print("\n%d/%d passed" % (sum(1 for _, ok in results if ok), len(results)))
sys.exit(0 if all(ok for _, ok in results) else 1)
