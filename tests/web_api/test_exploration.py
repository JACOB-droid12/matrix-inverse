from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from web_api.app import app


@pytest.fixture
def client():
    with TestClient(app) as value:
        yield value


def _inverse(client):
    started = client.post("/api/inverse/jobs", json={
        "a": [["1", "1"], ["0", "1"]], "b": ["2", "3"], "labels": ["x", "y"], "generation": 1,
    })
    assert started.status_code == 202
    key = started.json()["id"]
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        status = client.get(f"/api/jobs/{key}").json()
        if status["state"] != "running":
            assert status["state"] == "succeeded", status
            return key
        time.sleep(.03)
    pytest.fail("inverse job did not finish")


def _create(client):
    response = client.post("/api/explorations", json={"jobId": _inverse(client)})
    assert response.status_code == 201, response.text
    return response.json()


def test_preview_apply_is_single_use_exact_and_undoable(client):
    branch = _create(client)
    assert branch["matrix"] == [["1", "1", "1", "0"], ["0", "1", "0", "1"]]
    preview = client.post(f"/api/explorations/{branch['id']}/preview", json={
        "revision": 0, "operation": {"kind": "replace", "target": 0, "source": 1, "factor": "-1"},
    })
    assert preview.status_code == 200
    data = preview.json()
    assert data["before"] == branch["matrix"]
    assert data["after"] == [["1", "0", "1", "-1"], ["0", "1", "0", "1"]]
    assert data["description"]
    applied = client.post(f"/api/explorations/{branch['id']}/apply", json={"revision": 0, "token": data["token"]})
    assert applied.status_code == 200
    assert applied.json()["complete"] is True
    assert applied.json()["revision"] == 1
    duplicate = client.post(f"/api/explorations/{branch['id']}/apply", json={"revision": 0, "token": data["token"]})
    assert duplicate.status_code == 409
    assert client.get(f"/api/explorations/{branch['id']}").json()["operations"] == [
        {"kind": "replace", "target": 0, "source": 1, "factor": "-1"}
    ]
    undone = client.post(f"/api/explorations/{branch['id']}/undo", json={"revision": 1})
    assert undone.status_code == 200
    assert undone.json()["matrix"] == branch["matrix"]
    assert undone.json()["revision"] == 2


def test_stale_preview_invalid_zero_scale_and_illegal_saved_replay_rejected(client):
    branch = _create(client)
    stale = client.post(f"/api/explorations/{branch['id']}/preview", json={
        "revision": 9, "operation": {"kind": "scale", "target": 0, "factor": "2"},
    })
    assert stale.status_code == 409
    zero = client.post(f"/api/explorations/{branch['id']}/preview", json={
        "revision": 0, "operation": {"kind": "scale", "target": 0, "factor": "0"},
    })
    assert zero.status_code == 422
    bad_replay = client.post("/api/explorations", json={"jobId": branch["jobId"], "operations": [
        {"kind": "swap", "target": 0, "source": 0, "factor": None},
    ]})
    assert bad_replay.status_code == 422
    assert bad_replay.json()["error"]["code"] == "invalid_operation"


def test_saved_legal_operations_are_replayed_from_initial_not_trusted_matrix(client):
    job = _inverse(client)
    created = client.post("/api/explorations", json={"jobId": job, "operations": [
        {"kind": "replace", "target": 0, "source": 1, "factor": "-1"},
    ]})
    assert created.status_code == 201, created.text
    state = created.json()
    assert state["complete"]
    assert state["matrix"] == [["1", "0", "1", "-1"], ["0", "1", "0", "1"]]


def test_singular_completed_inverse_job_can_start_incomplete_branch(client):
    started = client.post("/api/inverse/jobs", json={
        "a": [["1", "2"], ["2", "4"]], "b": ["3", "6"], "labels": ["x", "y"], "generation": 2,
    })
    assert started.status_code == 202
    job_id = started.json()["id"]
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        status = client.get(f"/api/jobs/{job_id}").json()
        if status["state"] != "running":
            assert status["state"] == "succeeded", status
            break
        time.sleep(.03)
    else:
        pytest.fail("singular inverse job did not finish")
    response = client.post("/api/explorations", json={"jobId": job_id})
    assert response.status_code == 201, response.text
    assert response.json()["complete"] is False
    assert response.json()["matrix"] == [["1", "2", "1", "0"], ["2", "4", "0", "1"]]


def test_portable_operation_limit_is_128_and_factor_wire_is_bounded(client):
    job_id = _inverse(client)
    operation = {"kind": "scale", "target": 0, "factor": "1"}
    too_many = client.post("/api/explorations", json={"jobId": job_id, "operations": [operation] * 129})
    assert too_many.status_code == 422
    assert "128" in too_many.json()["error"]["message"]

    created = client.post("/api/explorations", json={"jobId": job_id, "operations": [operation] * 128})
    assert created.status_code == 201, created.text
    branch = created.json()
    at_limit = client.post(f"/api/explorations/{branch['id']}/preview", json={
        "revision": 0, "operation": operation,
    })
    assert at_limit.status_code == 413

    oversized_canonical = client.post(f"/api/explorations/{_create(client)['id']}/preview", json={
        "revision": 0, "operation": {"kind": "scale", "target": 0, "factor": "1e-255"},
    })
    assert oversized_canonical.status_code == 422
    assert oversized_canonical.json()["error"]["code"] == "invalid_factor"

