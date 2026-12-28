"""First-stage collaborative classroom rooms for Mozaker."""
import secrets
import time
from collections import defaultdict

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from google import genai
from google.genai import types
import os

router = APIRouter()
ROOMS = {}
CLIENTS = defaultdict(set)
MAX_ROOM_SIZE = 12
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
    if not name or req.grade not in GRADES:
        raise HTTPException(422, "اكتب اسمًا واختر صفًا دراسيًا صحيحًا.")
    code = secrets.token_hex(3).upper()
    while code in ROOMS:
        code = secrets.token_hex(3).upper()
    ROOMS[code] = {"created": time.time(), "grade": req.grade, "members": set(), "history": []}
    return {"code": code, "grade": req.grade}

@router.post("/classroom/join")
def join_room(req: JoinRequest):
    room = get_room(req.code)
    if req.grade != room["grade"]:
        raise HTTPException(400, "لازم تختار نفس الصف الدراسي المحدد للغرفة.")
    if len(room["members"]) >= MAX_ROOM_SIZE:
        raise HTTPException(status_code=409, detail="الغرفة مكتملة حاليًا.")
    return {"code": req.code.upper(), "grade": room["grade"]}

@router.post("/classroom/teacher")
async def teacher_reply(payload: dict):
    code = str(payload.get("code", "")).upper()
    room = get_room(code)
    question = str(payload.get("message", "")).strip()[:1500]
    if not question:
        raise HTTPException(422, "اكتب سؤالك للمدرس.")
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise HTTPException(503, "مفتاح Gemini غير مضبوط على السيرفر.")
    grade = room["grade"]
    try:
        client = genai.Client(api_key=key)
        response = client.models.generate_content(
            model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            contents=question,
            config=types.GenerateContentConfig(
                system_instruction=(
                    f"أنت مدرس مُذاكِر داخل فصل افتراضي لطلاب {grade}. "
                    "اشرح بالعربية المبسطة وبما يناسب المرحلة، خطوة بخطوة. "
                    "لا تطلب بيانات شخصية. إذا كان السؤال خارج الدراسة فاعتذر بلطف."
                ),
            ),
        )
        answer = (response.text or "").strip()
        if not answer:
            raise ValueError("Empty Gemini response")
        await broadcast(code, {"type": "teacher", "answer": answer, "grade": grade})
        return {"answer": answer, "grade": grade}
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
    if len(room["members"]) >= MAX_ROOM_SIZE and name not in room["members"]:
        await websocket.close(code=1013)
        return
    await websocket.accept()
    room["members"].add(name)
    CLIENTS[code].add(websocket)
    await broadcast(code, {"type": "system", "text": f"{name} انضم إلى الفصل."})
    await broadcast(code, {"type": "members", "members": sorted(room["members"])})
    try:
        while True:
            event = await websocket.receive_json()
            kind = event.get("type")
            if kind == "chat":
                message = str(event.get("text", "")).strip()[:1000]
                if message:
                    await broadcast(code, {"type": "chat", "name": name, "text": message})
            elif kind == "draw":
                # Only small drawing segments are relayed; no arbitrary HTML is accepted.
                points = event.get("points")
                if isinstance(points, list) and len(points) <= 20:
                    await broadcast(code, {
                        "type": "draw", "name": name,
                        "points": points, "color": str(event.get("color", "#e0b95f"))[:20],
                        "width": min(12, max(1, int(event.get("width", 3)))),
                    })
            elif kind == "clear":
                await broadcast(code, {"type": "clear", "name": name})
            elif kind == "signal":
                target = str(event.get("target", ""))[:30]
                data = event.get("data")
                if target and isinstance(data, dict):
                    await broadcast(code, {"type": "signal", "from": name, "target": target, "data": data})
    except WebSocketDisconnect:
        pass
    finally:
        CLIENTS[code].discard(websocket)
        room["members"].discard(name)
        await broadcast(code, {"type": "system", "text": f"{name} غادر الفصل."})
        await broadcast(code, {"type": "members", "members": sorted(room["members"])})
