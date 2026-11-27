"""Public admission must not block the ASGI loop or leak storage errors."""
import asyncio
import importlib
import threading
import time

import httpx
from fastapi.testclient import TestClient


def test_slow_admission_keeps_the_event_loop_available(monkeypatch, tmp_path):
    module = importlib.import_module("web_api.app")
    monkeypatch.setattr(module, "public_config", (True, "https://localhost", "k" * 40))
    monkeypatch.setenv("MATRIX_DATA_PATH", str(tmp_path / "admission.db"))
    async def run():
        async with module.app.router.lifespan_context(module.app):
            main_thread = threading.get_ident()
            observed = []
            def slow_admission(key):
                observed.append(threading.get_ident())
                time.sleep(.25)
                return True
            monkeypatch.setattr(module.app.state.store, "admit_network", slow_admission)
            transport = httpx.ASGITransport(app=module.app)
            async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
                started = time.monotonic()
                task = asyncio.create_task(client.post("/api/learning/transformation", json={}, headers={"Origin": "https://localhost"}))
                await asyncio.sleep(.02)
                loop_delay = time.monotonic() - started
                health = await client.get("/health/live")
                response = await task
            assert observed and observed[0] != main_thread
            assert loop_delay < .2
            assert health.status_code == 200
            assert response.status_code == 422
    asyncio.run(run())


def test_unavailable_admission_store_has_a_retryable_error(monkeypatch, tmp_path):
    module = importlib.import_module("web_api.app")
    monkeypatch.setattr(module, "public_config", (True, "https://localhost", "k" * 40))
    monkeypatch.setenv("MATRIX_DATA_PATH", str(tmp_path / "admission.db"))
    with TestClient(module.app, base_url="https://localhost", raise_server_exceptions=False) as client:
        def unavailable(key):
            raise OSError("private database connection detail")
        monkeypatch.setattr(module.app.state.store, "admit_network", unavailable)
        response = client.post("/api/learning/transformation", json={}, headers={"Origin": "https://localhost"})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "service_unavailable"
        assert response.headers["retry-after"] == "5"
        assert "private" not in response.text
