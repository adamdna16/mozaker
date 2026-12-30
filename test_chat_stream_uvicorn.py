"""Regression test: exercise /chat_stream through a real Uvicorn HTTP server."""
import os
import socket
import threading
import time
from types import SimpleNamespace

import httpx
import uvicorn

import server


def test_chat_stream_returns_body_through_uvicorn():
    # Keep the route and all real ASGI middleware, but replace the external model.
    os.environ["GEMINI_API_KEY"] = "uvicorn-regression-test"
    class FakeGeminiModels:
        def generate_content_stream(self, **kwargs):
            return iter([SimpleNamespace(text="اختبار إجابة الشات")])

    fake_gemini_client = SimpleNamespace(models=FakeGeminiModels())
    server.get_client = lambda: fake_gemini_client
    server.verify_chat_answer = lambda client, question, history, draft, language: (
        draft + " بعد المراجعة"
    )

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    host, port = sock.getsockname()

    uvicorn_server = uvicorn.Server(
        uvicorn.Config(server.app, log_level="critical", lifespan="on")
    )
    thread = threading.Thread(
        target=lambda: uvicorn_server.run(sockets=[sock]),
        daemon=True,
    )
    thread.start()

    try:
        deadline = time.monotonic() + 10
        while not uvicorn_server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert uvicorn_server.started, "Uvicorn did not start"

        response = httpx.post(
            f"http://{host}:{port}/chat_stream",
            json={"message": "اختبر الرد", "response_language": "ar"},
            timeout=10,
        )
        assert response.status_code == 200, response.text
        assert response.text.strip() == "اختبار إجابة الشات بعد المراجعة"
    finally:
        uvicorn_server.should_exit = True
        thread.join(timeout=10)
        sock.close()


if __name__ == "__main__":
    test_chat_stream_returns_body_through_uvicorn()
    print("PASS real Uvicorn /chat_stream returns a non-empty fake-client response")
