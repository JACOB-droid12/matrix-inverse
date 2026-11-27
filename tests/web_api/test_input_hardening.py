"""Preview readiness agrees with the solver without rewriting learner input."""
import pytest
from fastapi.testclient import TestClient
from web_api.app import app


@pytest.fixture
def client():
    with TestClient(app) as instance:
        yield instance


def problem():
    return {"a": [["2", "1"], ["1", "3"]], "b": ["5", "7"], "labels": ["x", "y"]}


@pytest.mark.parametrize("field,row,column,value", [
    ("a", 0, 1, "abc"), ("a", 1, 0, "1/0"), ("b", 1, None, ""),
    ("a", 0, 0, "1e1001"), ("b", 0, None, "NaN"),
])
def test_invalid_numeric_previews_match_solve_error_location(client, field, row, column, value):
    raw = problem()
    if field == "a":
        raw[field][row][column] = value
    else:
        raw[field][row] = value
    preview = client.post("/api/input/preview-grid", json={"problem": raw, "revision": 7})
    solve = client.post("/api/inverse/jobs", json={**raw, "generation": 7})
    assert preview.status_code == solve.status_code == 422
    assert preview.json()["error"] == solve.json()["error"]
    detail = preview.json()["error"]
    assert detail["field"] == field and detail["row"] == row
    if column is not None:
        assert detail["column"] == column


@pytest.mark.parametrize("labels,index", [(["x", "x"], 1), (["x", " "], 1), (["", "y"], 0), (["x", "y" * 81], 1)])
def test_label_errors_identify_the_affected_column(client, labels, index):
    raw = {**problem(), "labels": labels}
    response = client.post("/api/input/preview-grid", json={"problem": raw, "revision": 1})
    assert response.status_code == 422
    assert response.json()["error"]["field"] == "labels"
    assert response.json()["error"]["column"] == index


@pytest.mark.parametrize("raw", [
    None, {}, {"a": [["1"]], "b": None, "labels": None},
    {"a": [["1"]], "b": ["2"], "labels": ["x"], "trusted": True},
    {"a": [[1]], "b": ["2"], "labels": ["x"]},
    {"a": [["1", "2"]], "b": ["2"], "labels": ["x"]},
])
def test_malformed_grid_previews_fail_with_a_diagnostic_not_a_server_error(client, raw):
    response = client.post("/api/input/preview-grid", json={"problem": raw, "revision": 1})
    assert response.status_code == 422
    assert response.json()["error"]["message"]


def test_exact_formats_and_multiscript_labels_remain_raw_and_valid(client):
    raw = {"a": [[" +.5 ", "3/-4"], ["1.2e-3", "-2"]],
           "b": [" 9/2 ", "+7"], "labels": ["未知数", "متغير🙂"]}
    response = client.post("/api/input/preview-grid", json={"problem": raw, "revision": 18})
    assert response.status_code == 200
    assert response.json()["problem"] == raw
    assert response.json()["revision"] == 18


def test_full_size_zero_system_is_valid_input_even_when_singular(client):
    raw = {"a": [["0"] * 20 for _ in range(20)], "b": ["0"] * 20,
           "labels": [f"x{i+1}" for i in range(20)]}
    response = client.post("/api/input/preview-grid", json={"problem": raw, "revision": 4})
    assert response.status_code == 200
    assert response.json()["problem"] == raw
