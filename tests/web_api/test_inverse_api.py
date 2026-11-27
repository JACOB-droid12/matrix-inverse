"""Focused contract tests for the browser matrix-inverse API."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from web_api.app import app
from core.inverse_solver import solve_inverse_system
from web_api.serialization import operation_dto


@pytest.fixture
def client():
    # TestClient's lifespan owns Jobs and closes spawned Windows workers cleanly.
    with TestClient(app) as test_client:
        yield test_client


def payload(a, b, labels=None, generation=17):
    return {"a": a, "b": b, "labels": labels or [f"x{i+1}" for i in range(len(a))], "generation": generation}


def wait_for(client, job_id, *, terminal=("succeeded", "failed", "cancelled"), timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        status = response.json()
        if status["state"] in terminal:
            return status
        time.sleep(0.04)
    pytest.fail(f"Job {job_id} did not finish within {timeout}s")


def solve(client, problem):
    response = client.post("/api/inverse/jobs", json=problem)
    assert response.status_code == 202, response.text
    status = response.json()
    assert status["generation"] == problem["generation"]
    done = wait_for(client, status["id"])
    assert done["state"] == "succeeded", done
    return status["id"]


@pytest.mark.parametrize("a,b", [
    ([["5"]], ["10"]),
    ([["0", "1"], ["2", "3"]], ["4", "5"]),  # signed entries and a required row swap
    ([["2", "1"], ["1", "3"]], ["1/3", "7/5"]),  # rational input and output
])
def test_result_and_entire_trace_match_direct_exact_solver(client, a, b):
    problem = payload(a, b)
    job_id = solve(client, problem)
    expected = solve_inverse_system(a, b)
    result_response = client.get(f"/api/inverse/jobs/{job_id}/result")
    assert result_response.status_code == 200
    result = result_response.json()
    assert result["status"] == expected.status
    assert result["generation"] == problem["generation"]
    assert result["a"] == [[str(v) for v in row] for row in expected.original_matrix]
    assert result["b"] == [str(v) for v in expected.right_hand_side]
    assert result["initial"] == [[str(v) for v in row] for row in expected.initial_augmented_matrix]
    assert result["final"] == [[str(v) for v in row] for row in expected.final_transformed_matrix]
    assert result["inverse"] == [[str(v) for v in row] for row in expected.inverse]
    assert result["solution"] == [str(v) for v in expected.solution]
    assert result["aInverse"] == [[str(v) for v in row] for row in expected.coefficient_identity_product]
    assert result["inverseA"] == [[str(v) for v in row] for row in expected.reverse_identity_product]
    assert result["traceCount"] == len(expected.operations)
    trace_response = client.get(f"/api/inverse/jobs/{job_id}/trace", params={"start": 0, "count": 32})
    assert trace_response.status_code == 200
    trace = trace_response.json()
    expected_records = [operation_dto(record, index) for index, record in enumerate(expected.operations, 1)]
    assert trace == {"start": 0, "next": len(expected.operations), "total": len(expected.operations), "operations": expected_records}


def test_representative_20_by_20_has_known_exact_solution_within_budget(client):
    # A well-conditioned, sparse triangular system keeps this a useful maximum-size
    # integration case while making its exact solution and expected trace affordable.
    n = 20
    a = [["0" for _ in range(n)] for _ in range(n)]
    x = [str(i - 7) for i in range(n)]
    for i in range(n):
        a[i][i] = "2"
        if i:
            a[i][i - 1] = "-1"
        if i + 1 < n:
            a[i][i + 1] = "1"
    b = [str(sum(int(a[i][j]) * int(x[j]) for j in range(n))) for i in range(n)]
    job_id = solve(client, payload(a, b, generation=2048))
    result = client.get(f"/api/inverse/jobs/{job_id}/result")
    assert result.status_code == 200
    data = result.json()
    assert data["size"] == 20
    assert data["status"] == "invertible"
    assert data["solution"] == x
    assert data["product"] == b
    assert data["aInverse"] == [["1" if i == j else "0" for j in range(n)] for i in range(n)]
    assert data["inverseA"] == data["aInverse"]


@pytest.mark.parametrize("b,kind", [(["3", "6"], "infinite"), (["3", "7"], "no_solution")])
def test_singular_classification_distinguishes_infinite_and_inconsistent(client, b, kind):
    job_id = solve(client, payload([["1", "2"], ["2", "4"]], b))
    result = client.get(f"/api/inverse/jobs/{job_id}/result").json()
    assert result["status"] == "singular"
    assert result["inverse"] is None and result["solution"] is None
    response = client.post(f"/api/inverse/jobs/{job_id}/classify")
    assert response.status_code == 202, response.text
    class_job = response.json()
    assert wait_for(client, class_job["id"])["state"] == "succeeded"
    classified = client.get(f"/api/classification/jobs/{class_job['id']}/result")
    assert classified.status_code == 200
    assert classified.json()["kind"] == kind


@pytest.mark.parametrize("body", [
    {"a": [[1]], "b": ["1"], "labels": ["x"]},  # numeric JSON must be rejected, never coerced
    {"a": [[True]], "b": ["1"], "labels": ["x"]},
    {"a": [["1"]], "b": ["1"], "labels": ["x"], "generation": True},
    {"a": [["1"]], "b": ["1"], "labels": ["x"], "extra": 1},
])
def test_schema_rejects_non_string_cells_and_unknown_fields(client, body):
    response = client.post("/api/inverse/jobs", json=body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"


def test_ragged_dimensions_and_invalid_cell_report_coordinates(client):
    ragged = client.post("/api/inverse/jobs", json=payload([["1", "2"], ["3"]], ["4", "5"]))
    assert ragged.status_code == 422
    invalid = client.post("/api/inverse/jobs", json=payload([["1", "2"], ["3", "not-a-number"]], ["4", "5"]))
    assert invalid.status_code == 422
    error = invalid.json()["error"]
    assert error["code"] == "invalid_input"
    assert error["field"] == "a" and error["row"] == 1 and error["column"] == 1
    assert error["message"].startswith("A row 2, column 2:")


def test_duplicate_and_blank_labels_are_rejected_with_column(client):
    for labels in (["x", "x"], ["x", "   "]):
        response = client.post("/api/inverse/jobs", json=payload([["1", "0"], ["0", "1"]], ["1", "2"], labels))
        assert response.status_code == 422
        assert response.json()["error"]["field"] == "labels"
        assert response.json()["error"]["column"] == 1


def test_rhs_error_identifies_vector_row_without_a_matrix_column(client):
    response = client.post("/api/inverse/jobs", json=payload([["1", "0"], ["0", "1"]], ["1", "not-a-number"]))
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["field"] == "b" and error["row"] == 1
    assert "column" not in error


def test_request_body_size_limit_is_enforced_before_json_parsing(client):
    response = client.post("/api/inverse/jobs", content=b" " * (512 * 1024 + 1), headers={"content-type": "application/json"})
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"


def test_unknown_expired_jobs_and_result_not_ready_have_contract_statuses(client):
    missing = client.get("/api/inverse/jobs/not-a-job/result")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "job_missing"
    created = client.post("/api/inverse/jobs", json=payload([["1"]], ["2"])).json()
    not_ready = client.get(f"/api/inverse/jobs/{created['id']}/result")
    assert not_ready.status_code == 409
    assert not_ready.json()["error"]["code"] == "not_ready"
    assert wait_for(client, created["id"])["state"] == "succeeded"
    job = client.app.state.jobs.get(created["id"])
    job.created -= 1201
    expired = client.get(f"/api/jobs/{created['id']}")
    assert expired.status_code == 404
    assert expired.json()["error"]["code"] == "job_missing"


def test_busy_and_explicit_cancellation_work_for_spawned_job(client):
    n = 20
    a = [["1" if i == j else "0" for j in range(n)] for i in range(n)]
    started = client.post("/api/inverse/jobs", json=payload(a, ["1"] * n))
    assert started.status_code == 202
    job_id = started.json()["id"]
    busy = client.post("/api/inverse/jobs", json=payload([["1"]], ["1"]))
    assert busy.status_code == 409
    assert busy.json()["error"]["code"] == "busy"
    cancelled = client.post(f"/api/jobs/{job_id}/cancel")
    assert cancelled.status_code == 200
    terminal = wait_for(client, job_id)
    assert terminal["state"] == "cancelled"
    result = client.get(f"/api/inverse/jobs/{job_id}/result")
    assert result.status_code == 409


def test_trace_pagination_has_contiguous_indices_and_rejects_out_of_range(client):
    problem = payload([["0", "1"], ["2", "3"]], ["4", "5"])
    job_id = solve(client, problem)
    whole = client.get(f"/api/inverse/jobs/{job_id}/trace", params={"count": 32}).json()
    assert whole["total"] > 2
    first = client.get(f"/api/inverse/jobs/{job_id}/trace", params={"start": 0, "count": 2}).json()
    second = client.get(f"/api/inverse/jobs/{job_id}/trace", params={"start": first["next"], "count": 2}).json()
    assert first["next"] == 2
    assert [r["index"] for r in first["operations"] + second["operations"]] == list(range(1, first["next"] + len(second["operations"]) + 1))
    assert first["operations"] + second["operations"] == whole["operations"][:4]
    beyond = client.get(f"/api/inverse/jobs/{job_id}/trace", params={"start": whole["total"] + 1})
    assert beyond.status_code == 422
    assert beyond.json()["error"]["code"] == "invalid_cursor"
    for params in ({"count": 0}, {"count": 33}, {"start": -1}):
        invalid = client.get(f"/api/inverse/jobs/{job_id}/trace", params=params)
        assert invalid.status_code == 422


def test_decimal_is_presentation_only_and_report_snapshot_is_verified(client):
    problem = payload([["3", "1"], ["1", "2"]], ["1", "0"], ["u", "v"])
    job_id = solve(client, problem)
    exact_result = client.get(f"/api/inverse/jobs/{job_id}/result").json()
    decimal_result_response = client.get(f"/api/inverse/jobs/{job_id}/result", params={"display": "decimal", "precision": 5})
    assert decimal_result_response.status_code == 200
    decimal_result = decimal_result_response.json()
    assert decimal_result["inverse"] != exact_result["inverse"]
    assert decimal_result["a"] == exact_result["a"]
    assert decimal_result["solution"] == ["0.4", "-0.2"]
    assert decimal_result["aInverse"] == exact_result["aInverse"]
    assert decimal_result["inverseA"] == exact_result["inverseA"]
    exact_trace = client.get(f"/api/inverse/jobs/{job_id}/trace", params={"count": 32}).json()["operations"]
    decimal_trace = client.get(f"/api/inverse/jobs/{job_id}/trace", params={"count": 32, "display": "decimal", "precision": 5}).json()["operations"]
    assert [r["factor"] for r in decimal_trace] == [r["factor"] for r in exact_trace]
    assert [r["description"] for r in decimal_trace] == [r["description"] for r in exact_trace]
    report = client.get(f"/api/inverse/jobs/{job_id}/report", params={"display": "decimal", "precision": 5})
    assert report.status_code == 200
    text = report.text
    assert "Display: decimal, 5 significant digits; all verification remains exact." in text
    assert "Exact solution: u=2/5, v=-1/5" in text
    assert "Verified exactly: A A^-1 = I, A^-1 A = I, and AX = B." in text
