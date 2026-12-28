"""Gemini Live audio streaming helpers for Mozaker."""
import base64
import json
import logging
import os

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from curriculum import retrieve_context

log = logging.getLogger("mozaker.live")


def _live_config(room: dict, question_context: str) -> dict:
    grade = room["grade"]
    subject = room["subject"]
    term = room["term"]
    instruction = (
        f"أنت المدرس الخصوصي الصوتي في مُذاكِر لطالب واحد. الصف: {grade}. "
        f"المادة: {subject}. الفصل: {term}. "
        "تحدث بالعربية المصرية الواضحة وبسرعة هادئة. ابدأ من الأساسيات، "
        "قسّم الشرح إلى خطوات قصيرة، واستخدم أمثلة مناسبة للمرحلة. "
        "اسأل الطالب سؤال تحقق صغيرًا بعد الشرح، وانتظر إجابته. "
        "استمع للمقاطعة وتوقف عن الكلام فور أن يبدأ الطالب في التحدث. "
        "لا تدّعِ أن المعلومة من كتاب رسمي إلا إذا وردت في المقتطفات أدناه. "
        "إذا كانت المقتطفات متاحة فاعتمد عليها واذكر اسم الكتاب ورقم الصفحة شفهيًا. "
        "لا تطلب بيانات شخصية."
    )
    if question_context:
        instruction += "\nمقتطفات المنهج المطابقة:\n" + question_context
    else:
        instruction += "\nلا توجد مقتطفات كتاب مفهرسة لهذه المادة؛ اشرح بشكل تعليمي عام ولا تنسبه للوزارة."
    board_tools = [{
        "function_declarations": [
            {
                "name": "write_on_board",
                "description": "اكتب عنوانًا أو معادلة قصيرة على سبورة الطالب أثناء الشرح.",
                "parameters": {"type": "OBJECT", "properties": {
                    "x": {"type": "NUMBER", "description": "موضع أفقي من 0 إلى 1"},
                    "y": {"type": "NUMBER", "description": "موضع رأسي من 0 إلى 1"},
                    "text": {"type": "STRING", "description": "النص القصير"}
                }, "required": ["x", "y", "text"]}
            },
            {
                "name": "draw_line",
                "description": "ارسم خطًا توضيحيًا على السبورة.",
                "parameters": {"type": "OBJECT", "properties": {
                    "x1": {"type": "NUMBER"}, "y1": {"type": "NUMBER"},
                    "x2": {"type": "NUMBER"}, "y2": {"type": "NUMBER"}
                }, "required": ["x1", "y1", "x2", "y2"]}
            },
            {
                "name": "draw_circle",
                "description": "ارسم دائرة توضيحية على السبورة.",
                "parameters": {"type": "OBJECT", "properties": {
                    "x": {"type": "NUMBER"}, "y": {"type": "NUMBER"},
                    "r": {"type": "NUMBER"}
                }, "required": ["x", "y", "r"]}
            },
            {
                "name": "draw_rectangle",
                "description": "ارسم مستطيلاً توضيحيًا على السبورة.",
                "parameters": {"type": "OBJECT", "properties": {
                    "x": {"type": "NUMBER"}, "y": {"type": "NUMBER"},
                    "w": {"type": "NUMBER"}, "h": {"type": "NUMBER"}
                }, "required": ["x", "y", "w", "h"]}
            }
        ]
    }]
    instruction += (
        " عند شرح مسألة أو مفهوم بصري، استخدم أدوات السبورة المناسبة لكتابة "
        "المعادلات أو رسم الأشكال، ولا تستخدمها بلا داعٍ. اجعل الإحداثيات بين 0 و1."
    )
    return {
        "response_modalities": ["AUDIO"],
        "speech_config": {"language_code": "ar-EG"},
        "input_audio_transcription": {},
        "output_audio_transcription": {},
        "system_instruction": instruction,
        "tools": board_tools,
    }


async def run_live_session(websocket: WebSocket, room: dict) -> None:
    """Bridge browser PCM audio and Gemini Live over the official GenAI SDK."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        await websocket.close(code=1011, reason="GEMINI_API_KEY is not configured")
        return

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    model = os.getenv("GEMINI_LIVE_MODEL", "gemini-3.8-live")
    chunks = retrieve_context(
        room["grade"], room["subject"], room["term"],
        room.get("lesson", "") or "شرح أساسيات المادة", limit=5
    )
    context = "\n\n".join(
        f"{item.get('title')}، صفحة {item.get('page')}: {item.get('text', '')}"
        for item in chunks
    )
    config = _live_config(room, context)

    try:
        async with client.aio.live.connect(model=model, config=config) as session:
            await websocket.send_json({
                "type": "live_status",
                "status": "connected",
                "model": model,
                "sources": [
                    {"title": x.get("title"), "page": x.get("page"), "source_url": x.get("source_url")}
                    for x in chunks
                ],
            })

            async def browser_to_gemini():
                while True:
                    message = await websocket.receive_json()
                    kind = message.get("type")
                    if kind == "audio":
                        encoded = message.get("data", "")
                        if not isinstance(encoded, str) or len(encoded) > 90000:
                            continue
                        try:
                            pcm = base64.b64decode(encoded, validate=True)
                        except (ValueError, TypeError):
                            continue
                        if pcm:
                            await session.send_realtime_input(
                                audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
                            )
                    elif kind == "text":
                        text = str(message.get("text", "")).strip()[:1500]
                        if text:
                            await session.send_realtime_input(text=text)
                    elif kind == "stop":
                        break

            async def gemini_to_browser():
                # The SDK receive() iterator ends after each completed turn.
                # Re-enter it so the same socket supports a continuous dialogue.
                while True:
                    async for response in session.receive():
                        server_content = getattr(response, "server_content", None)
                        if server_content is None:
                            continue
                        if getattr(server_content, "interrupted", False):
                            await websocket.send_json({"type": "live_interrupted"})
                        input_transcription = getattr(server_content, "input_transcription", None)
                        if input_transcription and getattr(input_transcription, "text", None):
                            await websocket.send_json({
                                "type": "live_transcript",
                                "speaker": "student",
                                "text": input_transcription.text,
                            })
                        output_transcription = getattr(server_content, "output_transcription", None)
                        if output_transcription and getattr(output_transcription, "text", None):
                            await websocket.send_json({
                                "type": "live_transcript",
                                "speaker": "teacher",
                                "text": output_transcription.text,
                            })
                        model_turn = getattr(server_content, "model_turn", None)
                        if model_turn:
                            for part in (getattr(model_turn, "parts", None) or []):
                                inline = getattr(part, "inline_data", None)
                                data = getattr(inline, "data", None) if inline else None
                                if data:
                                    if isinstance(data, str):
                                        audio_b64 = data
                                    else:
                                        audio_b64 = base64.b64encode(data).decode("ascii")
                                    await websocket.send_json({"type": "live_audio", "data": audio_b64})
                        if getattr(server_content, "turn_complete", False):
                            await websocket.send_json({"type": "live_turn_complete"})

            import asyncio
            tasks = [
                asyncio.create_task(browser_to_gemini()),
                asyncio.create_task(gemini_to_browser()),
            ]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                exception = task.exception()
                if exception and not isinstance(exception, WebSocketDisconnect):
                    raise exception
    except WebSocketDisconnect:
        log.info("Browser disconnected from Gemini Live")
    except Exception:
        log.exception("Gemini Live session failed")
        try:
            await websocket.send_json({
                "type": "live_error",
                "message": "تعذر تشغيل جلسة Gemini Live. راجع إعدادات المفتاح والنموذج ثم حاول مرة أخرى.",
            })
        except Exception:
            pass
