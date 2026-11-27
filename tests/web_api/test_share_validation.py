"""Malformed snapshot payloads must be rejected before task construction."""
import pytest
from fastapi.testclient import TestClient
from web_api.app import app

@pytest.mark.parametrize("task", ["inverse", "system", "reduction"])
@pytest.mark.parametrize("problem", [None, [], "", 0, True])
def test_share_problem_must_be_an_object(task, problem, tmp_path, monkeypatch):
    monkeypatch.setenv("MATRIX_DATA_PATH", str(tmp_path / "shares.sqlite3"))
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/api/shares", json={"task": task, "problem": problem})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_share"
