"""Route-level contracts for equation input, random generation, and practice."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from web_api.app import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _solve(client: TestClient, a: list[list[str]], b: list[str]) -> str:
    response = client.post("/api/inverse/jobs", json={
        "a": a, "b": b, "labels": [f"x{i + 1}" for i in range(len(a))], "generation": 41,
    })
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        status = client.get(f"/api/jobs/{job_id}")
        assert status.status_code == 200
        data = status.json()
        if data["state"] in {"succeeded", "failed", "cancelled"}:
            assert data["state"] == "succeeded", data
            return job_id
        time.sleep(0.04)
    pytest.fail("Inverse job did not finish within 10 seconds.")


def test_equation_route_normalizes_exactly_and_returns_global_term_spans(client):
    source = "2x + y = 5\n\n3y = x + 7"
    response = client.post("/api/input/parse-equations", json={
        "source": source, "variables": ["x", "y"], "revision": 23,
    })
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["problem"] == {"a": [["2", "1"], ["-1", "3"]],
                                  "b": ["5", "7"], "labels": ["x", "y"]}
    assert payload["revision"] == 23
    second_row = [term for term in payload["terms"] if term["row"] == 1]
    assert second_row and all(term["line"] == 3 for term in second_row)
    assert all(0 <= term["start"] < term["end"] <= len(source) for term in payload["terms"])
    assert all(source[term["start"]:term["end"]] for term in payload["terms"])


def test_equation_route_preserves_useful_errors_and_rejects_unknown_keys(client):
    invalid = client.post("/api/input/parse-equations", json={
        "source": "x*y=1", "variables": ["x"],
    })
    assert invalid.status_code == 422
    error = invalid.json()["error"]
    assert error["code"] == "invalid_equation"
    assert error["line"] == 1 and error["reason"] == "nonlinear"
    extra = client.post("/api/input/parse-equations", json={
        "source": "x=1", "variables": ["x"], "trustedProblem": {"a": [["99"]]},
    })
    assert extra.status_code == 422


def test_grid_preview_echoes_one_canonical_problem_at_requested_revision(client):
    problem = {"a": [["1/2", "0"], ["-3", "4"]],
               "b": ["2", "5"], "labels": ["left", "right"]}
    response = client.post("/api/input/preview-grid", json={"problem": problem, "revision": 3})
    assert response.status_code == 200, response.text
    assert response.json() == {"problem": problem, "revision": 3,
                               "terms": [], "variables": ["left", "right"]}


@pytest.mark.parametrize("kind", ["unique", "infinite", "no_solution"])
def test_random_generation_route_is_reproducible_and_reports_verified_kind(client, kind):
    options = {"size": 3, "type": kind, "number_style": "fraction",
               "difficulty": "intermediate", "seed": 71}
    first = client.post("/api/input/generate", json=options)
    second = client.post("/api/input/generate", json=options)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    result = first.json()
    assert result["classification"]["kind"] == kind
    assert result["recipe"]["options"] == options
    assert len(result["problem"]["a"]) == 3
    assert "expected_solution" not in result and "solution" not in result


def test_random_generation_route_rejects_unbounded_options(client):
    for options in (
        {"size": 21, "type": "unique", "seed": 1},
        {"type": [], "size": 2},
        {"number_style": {}, "size": 2},
        {"difficulty": ["challenge"], "size": 2},
        {"unexpected": "field"},
    ):
        response = client.post("/api/input/generate", json=options)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_generation"


def test_maximum_size_generation_reuses_verified_exact_outcome(client):
    response = client.post("/api/input/generate", json={
        "size": 20, "type": "infinite", "number_style": "fraction",
        "difficulty": "challenge", "seed": 90210,
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert len(result["problem"]["a"]) == 20
    assert all(len(row) == 20 for row in result["problem"]["a"])
    assert len(result["problem"]["b"]) == len(result["problem"]["labels"]) == 20
    assert result["classification"] == {"kind": "infinite"}


def test_graph_route_uses_exact_classification_and_clips_drawable_segments(client):
    problem = {"a": [["1", "1"], ["1", "-1"]], "b": ["20", "0"], "labels": ["x", "y"]}
    response = client.post("/api/learning/graph", json={"problem": problem})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["classification"] == {"kind": "unique"}
    assert result["intersection"]["x"] == "10"
    assert result["intersection"]["y"] == "10"
    assert result["offscreen"] is False
    assert all(-10 <= coord <= 10 for segment in result["segments"]
               for point in segment.get("points", []) for coord in point)
    unsupported = client.post("/api/learning/graph", json={"problem": {
        "a": [["1", "0", "0"], ["0", "1", "0"]], "b": ["1", "2"],
        "labels": ["x", "y", "z"],
    }})
    assert unsupported.status_code == 422


@pytest.mark.parametrize("a,b,kind", [("2", "3", "unique"), ("1", "3", "no_solution"), ("1", "2", "infinite")])
def test_what_if_route_returns_problem_and_matching_graph_state(client, a, b, kind):
    response = client.post("/api/learning/what-if", json={"a": a, "b": b})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["problem"] == {"a": [["1", "1"], ["1", a]], "b": ["2", b], "labels": ["x", "y"]}
    assert result["controls"] == {"a": a, "b": b}
    assert result["graph"]["classification"] == {"kind": kind}


def test_mistake_routes_keep_catalog_answer_free_until_correct_repair_or_hint(client):
    catalog = client.get("/api/learning/mistakes")
    assert catalog.status_code == 200
    exercises = catalog.json()["exercises"]
    assert exercises and all(item["trust_label"] == "intentionally incorrect work" for item in exercises)
    assert all("correct_after" not in item and "revealed_row" not in item for item in exercises)
    assert {item["id"] for item in exercises} >= {
        "identity-update", "subtraction-sign", "wrong-row", "zero-scaling",
        "singular-as-inverse", "inverse-vs-solutions",
    }

    base = {"id": "identity-update", "row": 1, "column": 2, "value": "0"}
    wrong = client.post("/api/learning/mistakes/check", json=base)
    assert wrong.status_code == 200
    assert wrong.json() == {"verdict": "try_again"}
    right = client.post("/api/learning/mistakes/check", json={**base, "value": "-1"})
    assert right.status_code == 200
    assert right.json() == {"verdict": "correct", "revealed_row": ["0", "1", "-1", "1"], "row": 1}
    hint = client.post("/api/learning/mistakes/check", json={**base, "hint": True})
    assert hint.status_code == 200
    assert hint.json()["verdict"] == "hint" and "revealed_row" in hint.json()
    concept = client.post("/api/learning/mistakes/check", json={
        "id": "inverse-vs-solutions", "row": 1, "column": 2, "value": "-2",
    })
    assert concept.status_code == 200 and concept.json()["verdict"] == "correct"


def test_inverse_goal_route_tracks_revision_and_does_not_claim_completion(client):
    job_id = _solve(client, [["2", "0"], ["0", "1"]], ["0", "0"])
    created = client.post("/api/explorations", json={"jobId": job_id})
    assert created.status_code == 201, created.text
    branch_id = created.json()["id"]
    goal = client.get(f"/api/explorations/{branch_id}/goal", params={"revision": 0})
    assert goal.status_code == 200, goal.text
    assert goal.json()["status"] == "working"
    suggestion = goal.json()["suggestion"]
    assert suggestion == {"kind": "scale", "target": 0, "source": None, "factor": "1/2"}

    preview = client.post(f"/api/explorations/{branch_id}/preview", json={
        "revision": 0, "operation": suggestion,
    })
    assert preview.status_code == 200, preview.text
    applied = client.post(f"/api/explorations/{branch_id}/apply", json={
        "revision": 0, "token": preview.json()["token"],
    })
    assert applied.status_code == 200, applied.text
    stale = client.get(f"/api/explorations/{branch_id}/goal", params={"revision": 0})
    assert stale.status_code == 409
    current = client.get(f"/api/explorations/{branch_id}/goal", params={"revision": 1})
    assert current.status_code == 200
    assert current.json()["status"] == "identity_reached"
    assert current.json()["suggestion"] is None

    singular_job = _solve(client, [["1", "2"], ["2", "4"]], ["0", "0"])
    singular_branch = client.post("/api/explorations", json={"jobId": singular_job})
    assert singular_branch.status_code == 201
    singular_goal = client.get(
        f"/api/explorations/{singular_branch.json()['id']}/goal", params={"revision": 0}
    )
    assert singular_goal.status_code == 200
    assert singular_goal.json()["status"] == "singular"
    assert singular_goal.json()["suggestion"] is None


def test_practice_routes_hide_after_values_retry_then_apply_once(client):
    job_id = _solve(client, [["1", "1"], ["0", "1"]], ["2", "3"])
    created = client.post("/api/explorations", json={"jobId": job_id})
    assert created.status_code == 201, created.text
    branch_id = created.json()["id"]
    operation = {"kind": "replace", "target": 0, "source": 1, "factor": "-1"}
    goal_response = client.post(f"/api/explorations/{branch_id}/practice-preview", json={
        "revision": 0, "operation": operation,
    })
    assert goal_response.status_code == 200, goal_response.text
    goal = goal_response.json()
    assert goal["affectedRows"] == [0] and goal["columnCount"] == 4
    assert goal["noProgress"] is False
    assert not ({"after", "before", "answer", "expected"} & set(goal))

    hint = client.post(f"/api/explorations/{branch_id}/practice-hint", json={
        "revision": 0, "token": goal["token"], "level": 2,
    })
    assert hint.status_code == 200
    assert "arithmetic" not in hint.json()

    wrong = client.post(f"/api/explorations/{branch_id}/practice-submit", json={
        "revision": 0, "token": goal["token"], "answers": [["1", "0", "1", "0"]],
    })
    assert wrong.status_code == 200
    assert wrong.json()["correct"] is False
    assert any(item["category"] == "identity_block_unchanged" for item in wrong.json()["diagnostics"])
    assert client.get(f"/api/explorations/{branch_id}").json()["revision"] == 0

    correct = client.post(f"/api/explorations/{branch_id}/practice-submit", json={
        "revision": 0, "token": goal["token"], "answers": [["1", "0", "1", "-1"]],
    })
    assert correct.status_code == 200
    assert correct.json()["correct"] is True
    assert correct.json()["state"]["revision"] == 1
    stale = client.post(f"/api/explorations/{branch_id}/practice-submit", json={
        "revision": 0, "token": goal["token"], "answers": [["1", "0", "1", "-1"]],
    })
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "stale_preview"
