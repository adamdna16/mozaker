"""Private one-student AI classroom rooms for Mozaker."""
import json
import secrets
import time
from collections import defaultdict
import os

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from google import genai
from google.genai import types
from curriculum import retrieve_context
from gemini_live import run_live_session

router = APIRouter()
ROOMS = {}
CLIENTS = defaultdict(set)
MAX_ROOM_SIZE = 1
ROOM_TTL = 6 * 60 * 60
GRADES = {
    "الصف الأول الابتدائي", "الصف الثاني الابتدائي", "الصف الثالث الابتدائي",
    "الصف الرابع الابتدائي", "الصف الخامس الابتدائي", "الصف السادس الابتدائي",
    "الصف الأول الإعدادي", "الصف الثاني الإعدادي", "الصف الثالث الإعدادي",
    "الصف الأول الثانوي", "الصف الثاني الثانوي", "الصف الثالث الثانوي",
}


class RoomRequest(BaseModel):
    name: str = Field(min_length=1, max_length=30)
    grade: str
    subject: str = Field(default="اللغة العربية", max_length=100)
    term: str = Field(default="الترم الأول", max_length=30)


class JoinRequest(RoomRequest):
    code: str = Field(min_length=6, max_length=6)


def clean_name(value):
    return " ".join(value.split())[:30]


def get_room(code):
    room = ROOMS.get(code.upper())
    if not room or time.time() - room["created"] > ROOM_TTL:
        ROOMS.pop(code.upper(), None)
        raise HTTPException(404, "الغرفة غير موجودة أو انتهت صلاحيتها.")
    return room


@router.post("/classroom/create")
def create_room(req: RoomRequest):
    name = clean_name(req.name)
    if not name or req.grade not in GRADES or req.term not in {"الترم الأول", "الترم الثاني"}:
        raise HTTPException(422, "اكتب اسمًا واختر صفًا وفصلًا دراسيًا صحيحًا.")
    if not req.subject.strip():
        raise HTTPException(422, "اختار المادة الدراسية.")
    code = secrets.token_hex(3).upper()
    while code in ROOMS:
        code = secrets.token_hex(3).upper()
    ROOMS[code] = {
        "created": time.time(),
        "grade": req.grade,
        "subject": req.subject.strip(),
        "term": req.term,
        "members": set(),
        "history": [],
    }
    return {"code": code, "grade": req.grade}


@router.post("/classroom/join")
def join_room(req: JoinRequest):
    room = get_room(req.code)
    if req.grade != room["grade"] or req.subject.strip() != room["subject"] or req.term != room["term"]:
        raise HTTPException(400, "لازم تختار نفس الصف والمادة والفصل الدراسي المحدد للحصة.")
    if len(room["members"]) >= MAX_ROOM_SIZE:
        raise HTTPException(status_code=409, detail="الجلسة مستخدمة بالفعل. كل حصة مخصصة لطالب واحد.")
    return {"code": req.code.upper(), "grade": room["grade"]}


@router.post("/classroom/teacher")
async def teacher_reply(payload: dict):
    code = str(payload.get("code", "")).upper()
    room = get_room(code)
    question = str(payload.get("message", "")).strip()[:1500]
    if not question:
        raise HTTPException(422, "اكتب سؤالك أو سجّله أولًا.")
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise HTTPException(503, "خدمة المدرس الذكي غير مهيأة على السيرفر.")
    grade = room["grade"]
    subject = room["subject"]
    term = room["term"]
    curriculum = retrieve_context(grade, subject, term, question, limit=4)
    curriculum_text = "\\n\\n".join(
        f"[{item.get('title')}، صفحة {item.get('page')}]\\n{item.get('text','')}"
        for item in curriculum
    )
    # Keep free-tier usage predictable: at most five teacher turns per room per minute.
    now = time.monotonic()
    calls = room.setdefault("teacher_calls", [])
    room["teacher_calls"] = [stamp for stamp in calls if now - stamp < 60]
    if len(room["teacher_calls"]) >= 5:
        raise HTTPException(429, "وصلت للحد المؤقت للأسئلة. استنى دقيقة وجرب تاني.")
    room["teacher_calls"].append(now)
    try:
        client = genai.Client(api_key=key)
        response = client.models.generate_content(
            model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            contents=question,
            config=types.GenerateContentConfig(
                system_instruction=(
                    f"أنت مدرس خصوصي ذكي داخل مُذاكِر لطالب واحد في {grade}، مادة {subject}، {term}. "
                    "اشرح بالعربية المصرية الواضحة وبما يناسب المرحلة، خطوة بخطوة. "
                    "ابدأ بالإجابة المباشرة ثم مثال بسيط عند الحاجة. "
                    "لا تفترض أن الطالب فهم؛ اختم بسؤال تحقق قصير أو اطلب منه تجربة خطوة بنفسه. "
                    "إذا كان السؤال غامضًا فاسأل سؤال توضيح واحدًا. "
                    "لا تطلب بيانات شخصية، ولا تجب عن أمور خارج الدراسة إلا باعتذار لطيف. "
                    "أعد النتيجة بصيغة JSON فقط دون Markdown: "
                    "{\\\"answer\\\":\\\"شرح واضح للطالب\\\",\\\"actions\\\":[...]} "
                    "actions اختياري ويمكن أن يحتوي عناصر من الأنواع: "
                    "{\\\"type\\\":\\\"text\\\",\\\"x\\\":0.1,\\\"y\\\":0.2,\\\"text\\\":\\\"عنوان\\\"}, "
                    "{\\\"type\\\":\\\"line\\\",\\\"x1\\\":0.1,\\\"y1\\\":0.2,\\\"x2\\\":0.8,\\\"y2\\\":0.2}, "
                    "{\\\"type\\\":\\\"circle\\\",\\\"x\\\":0.5,\\\"y\\\":0.5,\\\"r\\\":0.12}, "
                    "{\\\"type\\\":\\\"rect\\\",\\\"x\\\":0.1,\\\"y\\\":0.2,\\\"w\\\":0.4,\\\"h\\\":0.2}. "
                    "كل الإحداثيات نسب بين 0 و1. استخدم السبورة فقط إذا كان الرسم أو التنظيم البصري سيساعد فعلًا. "
                    + ("اعتمد على مقتطفات الكتاب التالية عند صلتها بالسؤال، ولا تخترع معلومات أو صفحات. اذكر اسم المصدر ورقم الصفحة في نهاية الشرح:\\n" + curriculum_text if curriculum_text else "لا توجد مقتطفات كتاب مفهرسة لهذه المادة والصف؛ وضح أن الشرح عام ولا تنسبه لكتاب الوزارة.")
                ),
            ),
        )
        raw = (response.text or "").strip()
        if not raw:
            raise ValueError("Empty teacher response")
        try:
            parsed = json.loads(raw)
            answer = str(parsed.get("answer", "")).strip()
            actions = parsed.get("actions", [])
        except (json.JSONDecodeError, AttributeError):
            answer, actions = raw, []
        if not answer:
            answer = raw
        safe_actions = []
        if isinstance(actions, list):
            for item in actions[:20]:
                if not isinstance(item, dict) or item.get("type") not in {"text", "line", "circle", "rect"}:
                    continue
                clean = {"type": item["type"]}
                for key in ("x", "y", "x1", "y1", "x2", "y2", "r", "w", "h"):
                    value = item.get(key)
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        clean[key] = max(0.0, min(1.0, float(value)))
                if item["type"] == "text":
                    clean["text"] = str(item.get("text", ""))[:120]
                    if clean["text"] and "x" in clean and "y" in clean:
                        safe_actions.append(clean)
                elif all(key in clean for key in ({"line": ("x1", "y1", "x2", "y2"), "circle": ("x", "y", "r"), "rect": ("x", "y", "w", "h")}[item["type"]])):
                    safe_actions.append(clean)
        await broadcast(code, {"type": "teacher", "answer": answer, "actions": safe_actions, "grade": grade})
        return {"answer": answer, "actions": safe_actions, "grade": grade, "sources": [{"title": x.get("title"), "page": x.get("page"), "source_url": x.get("source_url")} for x in curriculum]}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, "تعذر الحصول على رد المدرس الآن. حاول مرة أخرى.") from exc


async def broadcast(code, event):
    dead = []
    for socket in tuple(CLIENTS[code]):
        try:
            await socket.send_json(event)
        except Exception:
            dead.append(socket)
    for socket in dead:
        CLIENTS[code].discard(socket)


@router.websocket("/classroom/ws/{code}")
async def classroom_socket(websocket: WebSocket, code: str):
    code = code.upper()
    room = ROOMS.get(code)
    name = clean_name(websocket.query_params.get("name", "طالب"))
    grade = websocket.query_params.get("grade", "")
    if not room or time.time() - room["created"] > ROOM_TTL or grade != room["grade"]:
        await websocket.close(code=1008)
        return
    # A room is deliberately private: one learner and one AI teacher, no peer media.
    if room["members"]:
        await websocket.close(code=1013)
        return
    await websocket.accept()
    room["members"].add(name)
    CLIENTS[code].add(websocket)
    await websocket.send_json({"type": "system", "text": "اتصلت بحصتك الخاصة. المدرس لا يستمع إلا عندما تبدأ التسجيل."})
    try:
        while True:
            event = await websocket.receive_json()
            kind = event.get("type")
            if kind == "draw":
                points = event.get("points")
                if isinstance(points, list) and len(points) == 2:
                    await broadcast(code, {
                        "type": "draw",
                        "points": points,
                        "color": str(event.get("color", "#e0b95f"))[:20],
                        "width": min(12, max(1, int(event.get("width", 3)))),
                    })
            elif kind == "clear":
                await broadcast(code, {"type": "clear"})
    except WebSocketDisconnect:
        pass
    finally:
        CLIENTS[code].discard(websocket)
        room["members"].discard(name)


@router.websocket("/classroom/live/{code}")
async def classroom_live_socket(websocket: WebSocket, code: str):
    """Dedicated private Gemini Live audio stream for the single learner."""
    code = code.upper()
    room = ROOMS.get(code)
    grade = websocket.query_params.get("grade", "")
    name = clean_name(websocket.query_params.get("name", "طالب"))
    if (
        not room
        or time.time() - room["created"] > ROOM_TTL
        or grade != room["grade"]
        or name not in room["members"]
    ):
        await websocket.close(code=1008)
        return
    if room.get("live_active"):
        await websocket.close(code=1013)
        return
    room["live_active"] = True
    await websocket.accept()
    try:
        await run_live_session(websocket, room)
    finally:
        room["live_active"] = False
