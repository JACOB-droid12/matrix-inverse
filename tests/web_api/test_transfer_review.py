from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from web_api.app import app


@pytest.fixture
def client():
    with TestClient(app) as value:
        yield value


def _wait(client: TestClient, key: str) -> None:
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{key}")
        assert response.status_code == 200
        state = response.json()["state"]
        if state in {"succeeded", "failed", "cancelled"}:
            assert state == "succeeded", response.text
            return
        time.sleep(.03)
    pytest.fail("calculation did not finish")


def test_classification_api_keeps_multiple_free_variable_basis_orientation(client: TestClient):
    started = client.post("/api/inverse/jobs", json={
        "a": [["1", "2", "3"], ["2", "4", "6"], ["0", "0", "0"]],
        "b": ["4", "8", "0"],
        "labels": ["u", "v", "t1"],
        "generation": 91,
    })
    assert started.status_code == 202, started.text
    inverse_id = started.json()["id"]
    _wait(client, inverse_id)

    classify = client.post(f"/api/inverse/jobs/{inverse_id}/classify")
    assert classify.status_code == 202, classify.text
    classification_id = classify.json()["id"]
    _wait(client, classification_id)

    summary = client.get(f"/api/classification/jobs/{classification_id}/result").json()
    assert summary["parentJobId"] == inverse_id
    assert summary["kind"] == "infinite"
    assert summary["freeColumns"] == [1, 2]
    assert summary["particular"] == ["4", "0", "0"]
    assert summary["basis"] == [["-2", "1", "0"], ["-3", "0", "1"]]
    assert [trace["freeAssignments"] for trace in summary["derivation"]["basis"]] == [
        [{"column": 1, "value": "1"}, {"column": 2, "value": "0"}],
        [{"column": 1, "value": "0"}, {"column": 2, "value": "1"}],
    ]

    answer = client.get(f"/api/inverse/jobs/{inverse_id}/report", params={
        "format": "answer", "classificationJobId": classification_id,
    })
    assert answer.status_code == 200, answer.text
    assert "u = 4 − (2)parameter_t1 − (3)t2" in answer.text
    assert "v = parameter_t1" in answer.text
    assert "t1 = t2" in answer.text
