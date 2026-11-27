from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from web_api.app import app


@pytest.fixture
def client():
    with TestClient(app) as value:
        yield value


def _wait(client, key):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        status = client.get(f"/api/jobs/{key}").json()
        if status["state"] in {"succeeded", "failed", "cancelled"}:
            return status
        time.sleep(.03)
    pytest.fail("calculation did not finish")


def _inverse(client, a, b, generation=4):
    payload = {"a": a, "b": b, "labels": [f"x{i+1}" for i in range(len(a))], "generation": generation}
    started = client.post("/api/inverse/jobs", json=payload)
    assert started.status_code == 202, started.text
    key = started.json()["id"]
    assert _wait(client, key)["state"] == "succeeded"
    return key


def test_clipboard_parse_preserves_exact_raw_values_and_falls_back_labels(client):
    response = client.post("/api/clipboard/parse", json={"text": "1/3\t-2\t5\n0\t4/7\t9", "labels": ["u"]})
    assert response.status_code == 200, response.text
    assert response.json() == {"problem": {"a": [["1/3", "-2"], ["0", "4/7"]], "b": ["5", "9"], "labels": ["x1", "x2"]}, "rows": 2, "columns": 3}


def test_clipboard_parse_accepts_rectangular_and_rejects_invalid_exact_input(client):
    nonsquare = client.post("/api/clipboard/parse", json={"text": "1\t2\n3\t4"})
    assert nonsquare.status_code == 200
    assert nonsquare.json()["problem"] == {"a": [["1"], ["3"]], "b": ["2", "4"], "labels": ["x1"]}
    invalid = client.post("/api/clipboard/parse", json={"text": "1\tbad\t3"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["column"] == 1


def test_inverse_summaries_and_classification_trace_keep_operation_dto_contract(client):
    key = _inverse(client, [["1", "2"], ["2", "4"]], ["3", "6"])
    page = client.get(f"/api/inverse/jobs/{key}/summaries", params={"start": 0, "count": 100})
    assert page.status_code == 200
    data = page.json()
    assert data["total"] == len(data["operations"])
    assert all(set(op) == {"id", "index", "kind", "description", "pivotRow", "pivotCol"} for op in data["operations"])

    started = client.post(f"/api/inverse/jobs/{key}/classify")
    assert started.status_code == 202
    class_id = started.json()["id"]
    assert _wait(client, class_id)["state"] == "succeeded"
    summary = client.get(f"/api/classification/jobs/{class_id}/result").json()
    assert summary["parentJobId"] == key and summary["jobId"] == class_id
    assert summary["initial"][0] == ["1", "2", "3"]
    assert summary["final"][-1] == ["0", "0", "0"]
    assert summary["traceCount"] >= 0
    derivation = summary["derivation"]
    assert derivation["particular"]["freeAssignments"] == [{"column": 1, "value": "0"}]
    first_substitution = derivation["particular"]["steps"][0]
    assert {"variableIndex", "rowIndex", "pivot", "constant", "knownTerms", "remainingNumerator", "answer"} == first_substitution.keys()
    assert first_substitution["knownTerms"]
    assert set(first_substitution["knownTerms"][0]) == {"variableIndex", "coefficient", "value", "product"}
    trace = client.get(f"/api/classification/jobs/{class_id}/trace", params={"start": 0, "count": 32})
    assert trace.status_code == 200
    assert trace.json()["total"] == summary["traceCount"]
    for record in trace.json()["operations"]:
        assert record["kind"] in {"swap", "scale", "replace"}
        assert {"target", "source", "factor", "description", "explanation", "before", "after", "affectedRows", "affectedCells", "pivotRow", "pivotCol"} <= record.keys()


def test_report_association_rejects_a_classification_from_another_problem(client):
    first = _inverse(client, [["1", "2"], ["2", "4"]], ["3", "6"], 1)
    second = _inverse(client, [["1", "2"], ["2", "4"]], ["3", "7"], 2)
    class_id = client.post(f"/api/inverse/jobs/{first}/classify").json()["id"]
    assert _wait(client, class_id)["state"] == "succeeded"
    mismatch = client.get(f"/api/inverse/jobs/{second}/report", params={"classificationJobId": class_id})
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "classification_mismatch"
    answer = client.get(f"/api/inverse/jobs/{first}/report", params={"format": "answer"})
    assert answer.status_code == 200 and "MATRIX INVERSE" not in answer.text
    report = client.get(f"/api/inverse/jobs/{first}/report", params={"classificationJobId": class_id})
    assert report.status_code == 200
    assert "Recorded [A | B] row operations" in report.text
    assert "infinitely many" in report.text.lower() or "complete family" in report.text.lower()
    assert "Use Gaussian classification to determine" not in report.text
    answer = client.get(f"/api/inverse/jobs/{first}/report", params={"format": "answer", "classificationJobId": class_id})
    assert answer.status_code == 200
    assert "Infinitely many solutions" in answer.text
    assert "x1 = 3 − (2)t" in answer.text
    assert "x2 = t" in answer.text


def test_answer_report_includes_completed_contradiction(client):
    key = _inverse(client, [["1", "2"], ["2", "4"]], ["3", "7"], 3)
    class_id = client.post(f"/api/inverse/jobs/{key}/classify").json()["id"]
    assert _wait(client, class_id)["state"] == "succeeded"
    answer = client.get(f"/api/inverse/jobs/{key}/report", params={"format": "answer", "classificationJobId": class_id})
    assert answer.status_code == 200
    assert "No solution" in answer.text
    assert "0 =" in answer.text
