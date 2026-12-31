"""Exercise incremental /chat_stream delivery through real Uvicorn."""
import os
import socket
import threading
import time
from types import SimpleNamespace

import httpx
import uvicorn

import server


def test_chat_stream_delivers_chunks_before_generation_finishes():
    os.environ["GEMINI_API_KEY"] = "uvicorn-regression-test"

    class FakeGeminiModels:
        def generate_content_stream(self, **kwargs):
            def chunks():
                yield SimpleNamespace(text="أول جزء")
                time.sleep(0.35)
                yield SimpleNamespace(text=" وثاني جزء")
            return chunks()

    fake_client = SimpleNamespace(models=FakeGeminiModels())
    server.get_chat_client = lambda: fake_client
    server.verify_chat_answer = lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("chat generation must not run automatic review")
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

        with httpx.Client(timeout=10) as client:
            with client.stream(
                "POST",
                f"http://{host}:{port}/chat_stream",
                json={"message": "اختبر الرد", "response_language": "ar"},
            ) as response:
                assert response.status_code == 200
                assert response.headers.get("x-request-id")
                chunks = response.iter_text()
                started = time.monotonic()
                first = next(chunks)
                first_elapsed = time.monotonic() - started
                assert first == "أول جزء", repr(first)
                assert first_elapsed < 0.30, f"first chunk was buffered for {first_elapsed:.3f}s"
                remainder = "".join(chunks)
                assert " وثاني جزء" in remainder
                assert "[MOZAKER_DONE]" in remainder
    finally:
        uvicorn_server.should_exit = True
        thread.join(timeout=10)
        sock.close()


if __name__ == "__main__":
    test_chat_stream_delivers_chunks_before_generation_finishes()
    print("PASS real Uvicorn delivers first chat chunk before generation finishes")
