"""Answer-free projection of validated lesson content supported by inverse mode."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from core.lesson_catalog import LessonCatalogError, parse_lesson_catalog

_CATALOG_PATH = Path(__file__).resolve().parents[1] / "content" / "lessons.json"


@lru_cache(maxsize=1)
def eligible_lessons() -> list[dict]:
    try:
        catalog = parse_lesson_catalog(_CATALOG_PATH.read_bytes())
    except (OSError, LessonCatalogError) as exc:
        raise RuntimeError("The curated lesson catalogue could not be loaded or validated.") from exc
    result: list[dict] = []
    for lesson in catalog.lessons:
        # This web mode teaches square-matrix inversion and has no back-substitution path.
        if lesson.id == "back-substitution":
            continue
        for entry in lesson.entries:
            rows = entry.augmented_rows
            if not rows or len(rows) != len(rows[0]) - 1:
                continue
            n = len(rows)
            result.append({
                "id": entry.id,
                "lessonId": lesson.id,
                "lessonTitle": lesson.title,
                "title": entry.title,
                "concept": lesson.concept_text,
                "prompt": entry.prompt,
                "activity": entry.activity,
                "problem": {"a": [list(row[:n]) for row in rows], "b": [row[n] for row in rows]},
                "augmentedRows": [list(row) for row in rows],
                "objectiveIds": list(entry.objective_ids),
            })
    return result


def lesson_list() -> dict:
    """Return eligible exact exercises without expected answers or grading claims."""
    return {"lessons": [dict(item, problem=dict(item["problem"])) for item in eligible_lessons()]}

