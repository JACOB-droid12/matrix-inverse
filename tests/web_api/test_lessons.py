from fastapi.testclient import TestClient

from web_api.app import app


def test_curated_lessons_include_only_supported_square_inverse_exercises():
    with TestClient(app) as client:
        response = client.get("/api/lessons")
    assert response.status_code == 200, response.text
    lessons = response.json()["lessons"]
    assert lessons
    assert all(item["lessonId"] != "back-substitution" for item in lessons)
    for item in lessons:
        a = item["problem"]["a"]
        b = item["problem"]["b"]
        n = len(a)
        assert n > 0 and len(b) == n and all(len(row) == n for row in a)
        assert len(item["augmentedRows"]) == n
        assert len(item["concept"]) > 0 and len(item["prompt"]) > 0
        assert "expected" not in item and "solution" not in item and "graded" not in item


def test_curated_lessons_do_not_claim_completion_or_return_answer_key():
    with TestClient(app) as client:
        response = client.get("/api/lessons")
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"lessons"}
    assert all(set(entry) == {"id", "lessonId", "lessonTitle", "title", "concept", "prompt", "activity", "problem", "augmentedRows", "objectiveIds"}
               for entry in data["lessons"])
