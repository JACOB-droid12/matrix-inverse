"""Pure, bounded graph, what-if, and inverse-mistake learning services."""
from __future__ import annotations

from fractions import Fraction
from typing import Any

from core.exact_solver import solve_exact
from core.exact_numbers import parse_exact


_LOW, _HIGH = Fraction(-10), Fraction(10)
_MAX_CONTROL = Fraction(1000)


class LearningToolError(ValueError):
    """Invalid graph, what-if, or mistake-exercise input."""
    def __init__(self, message: str) -> None:
        super().__init__(message[:512])
        self.detail = {"code": "invalid_learning_input", "message": str(self)[:512]}


def _fraction(value: Any, name: str) -> Fraction:
    if type(value) is not str or len(value) > 256:
        raise LearningToolError(f"{name} must be an exact numeric string.")
    try:
        return parse_exact(value)
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise LearningToolError(f"{name} is invalid: {exc}") from exc


def _text(value: Fraction) -> str:
    return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"


def _problem(problem: Any) -> tuple[list[list[Fraction]], list[Fraction], list[str]]:
    if not isinstance(problem, dict):
        raise LearningToolError("Problem must be a validated problem object.")
    a, b, labels = problem.get("a"), problem.get("b"), problem.get("labels")
    if not isinstance(a, list) or len(a) != 2 or any(not isinstance(row, list) or len(row) != 2 for row in a):
        raise LearningToolError("Graph view supports exactly two equations and two variables.")
    if not isinstance(b, list) or len(b) != 2:
        raise LearningToolError("Graph view needs one exact constant per equation.")
    if not isinstance(labels, list) or len(labels) != 2 or any(type(v) is not str for v in labels):
        raise LearningToolError("Graph view needs two variable labels.")
    return ([[ _fraction(value, f"A[{r},{c}]") for c, value in enumerate(row)]
             for r, row in enumerate(a)],
            [_fraction(value, f"B[{r}]") for r, value in enumerate(b)], list(labels))


def _clip_line(a: Fraction, b: Fraction, c: Fraction, row: int) -> dict[str, Any]:
    if not a and not b:
        return {"row": row, "degenerate": "all" if not c else "empty"}
    points: set[tuple[Fraction, Fraction]] = set()
    for x in (_LOW, _HIGH):
        if b:
            y = (c - a * x) / b
            if _LOW <= y <= _HIGH:
                points.add((x, y))
    for y in (_LOW, _HIGH):
        if a:
            x = (c - b * y) / a
            if _LOW <= x <= _HIGH:
                points.add((x, y))
    ordered = sorted(points, key=lambda p: p[0] * b - p[1] * a)
    # A line touching a viewport corner has one point; retain it as a one-point
    # segment so the drawing layer can render the exact boundary contact.
    return {"row": row, "points": [[float(x), float(y)] for x, y in ordered]}


def graph_system(problem: dict[str, Any]) -> dict[str, Any]:
    """Classify and clip a 2×2 exact system; floats are used only for drawing."""
    a, b, labels = _problem(problem)
    augmented = [a[r] + [b[r]] for r in range(2)]
    try:
        verified = solve_exact(augmented)
    except (TypeError, ValueError, ArithmeticError) as exc:
        raise LearningToolError(f"The exact graph classification could not be verified: {exc}") from exc
    if not verified.verification.verified:
        raise LearningToolError("The exact graph classification did not pass its verification check.")
    kind = verified.kind
    segments = [_clip_line(a[r][0], a[r][1], b[r], r) for r in range(2)]
    intersection: dict[str, Any]
    offscreen = False
    if kind == "unique":
        determinant = a[0][0] * a[1][1] - a[0][1] * a[1][0]
        x = (b[0] * a[1][1] - a[0][1] * b[1]) / determinant
        y = (a[0][0] * b[1] - b[0] * a[1][0]) / determinant
        intersection = {"kind": "point", "x": _text(x), "y": _text(y), "labels": labels}
        offscreen = not (_LOW <= x <= _HIGH and _LOW <= y <= _HIGH)
    elif kind == "no_solution":
        intersection = {"kind": "none"}
    else:
        nondegenerate = [(a[r][0], a[r][1], b[r]) for r in range(2)
                         if a[r][0] or a[r][1]]
        if not nondegenerate:
            intersection = {"kind": "plane"}
        elif len(nondegenerate) == 1:
            intersection = {"kind": "line"}
        else:
            p, q = nondegenerate
            intersection = {"kind": "coincident" if p[0] * q[1] == q[0] * p[1]
                            and p[0] * q[2] == q[0] * p[2]
                            and p[1] * q[2] == q[1] * p[2] else "line"}
    return {"segments": segments, "classification": {"kind": kind},
            "intersection": intersection, "offscreen": offscreen}


def _control(value: Any, name: str) -> tuple[Fraction, str]:
    if type(value) is not str or not 1 <= len(value) <= 32:
        raise LearningToolError(f"{name} must be a canonical integer or rational string.")
    fraction = _fraction(value, name)
    if abs(fraction) > _MAX_CONTROL or fraction.denominator > 1000:
        raise LearningToolError(f"{name} must be within ±1000 with denominator at most 1000.")
    canonical = _text(fraction)
    if value != canonical:
        raise LearningToolError(f"{name} must use canonical exact form, such as 2, -1/2, or 3/4.")
    return fraction, canonical


def what_if(a: str, b: str) -> dict[str, Any]:
    """Build x+y=2, x+a*y=b and return exact linked graph metadata."""
    av, at = _control(a, "a")
    bv, bt = _control(b, "b")
    problem = {"a": [["1", "1"], ["1", _text(av)]],
               "b": ["2", _text(bv)], "labels": ["x", "y"]}
    return {"problem": problem, "controls": {"a": at, "b": bt}, "graph": graph_system(problem)}


# The internal repair records are deliberately separate from solver traces and
# the public answer-free catalog. Columns 2 and 3 are the identity block.
_EXERCISES = {
    "identity-update": {
        "title": "Update the whole row",
        "prompt": "The row operation changes every entry in the augmented row. Find the first cell that does not follow the stated operation.",
        "before": [["1", "1", "1", "0"], ["1", "2", "0", "1"]],
        "operation": "R2 ← R2 − R1",
        "faulty_after": [["1", "1", "1", "0"], ["0", "1", "0", "1"]],
        "correct_after": [["1", "1", "1", "0"], ["0", "1", "-1", "1"]],
        "first": (1, 2),
    },
    "subtraction-sign": {
        "title": "Check the subtraction sign",
        "prompt": "Apply the row operation to the coefficient and identity entries. Find the first incorrect cell.",
        "before": [["1", "2", "1", "0"], ["2", "1", "0", "1"]],
        "operation": "R2 ← R2 − 2R1",
        "faulty_after": [["1", "2", "1", "0"], ["0", "3", "-2", "1"]],
        "correct_after": [["1", "2", "1", "0"], ["0", "-3", "-2", "1"]],
        "first": (1, 1),
    },
    "wrong-row": {
        "title": "Update the target row",
        "prompt": "The operation names a target row. Find the first cell that should change in that target.",
        "before": [["1", "1", "1", "0"], ["1", "2", "0", "1"]],
        "operation": "R2 ← R2 − R1",
        "faulty_after": [["0", "-1", "1", "-1"], ["1", "2", "0", "1"]],
        "correct_after": [["1", "1", "1", "0"], ["0", "1", "-1", "1"]],
        "first": (0, 0),
    },
    "zero-scaling": {
        "title": "A row cannot be scaled by zero",
        "prompt": "Scaling a row by zero loses information. Repair the first entry in the row that should have been preserved.",
        "before": [["1", "1", "1", "0"], ["1", "2", "0", "1"]],
        "operation": "R2 ← 0R2 (zero scaling is invalid)",
        "faulty_after": [["1", "1", "1", "0"], ["0", "0", "0", "0"]],
        "correct_after": [["1", "1", "1", "0"], ["1", "2", "0", "1"]],
        "first": (1, 0),
    },
    "singular-as-inverse": {
        "title": "A zero pivot cannot become one",
        "prompt": "The coefficient rows are dependent. Find the first cell that was changed as if a zero pivot could be scaled into an inverse pivot.",
        "before": [["1", "2", "1", "0"], ["2", "4", "0", "1"]],
        "operation": "R2 ← R2 − 2R1, then divide the zero pivot by zero",
        "faulty_after": [["1", "2", "1", "0"], ["0", "1", "-2", "1"]],
        "correct_after": [["1", "2", "1", "0"], ["0", "0", "-2", "1"]],
        "first": (1, 1),
    },
    "inverse-vs-solutions": {
        "title": "No inverse does not mean no solutions",
        "prompt": "A singular coefficient matrix has no inverse, but AX=B may still have solutions. Find the first identity entry incorrectly erased as if this were an ordinary right-hand side.",
        "before": [["1", "2", "1", "0"], ["2", "4", "0", "1"]],
        "operation": "R2 ← R2 − 2R1",
        "faulty_after": [["1", "2", "1", "0"], ["0", "0", "0", "0"]],
        "correct_after": [["1", "2", "1", "0"], ["0", "0", "-2", "1"]],
        "first": (1, 2),
    },
}


def mistake_catalog() -> list[dict[str, Any]]:
    """Return curated answer-free `[A | I]` exercise cards."""
    return [{"id": key, "title": value["title"], "prompt": value["prompt"],
             "before": [list(row) for row in value["before"]],
             "operation": value["operation"],
             "faulty_after": [list(row) for row in value["faulty_after"]],
             "trust_label": "intentionally incorrect work"}
            for key, value in _EXERCISES.items()]


def check_mistake(id: str, row: int, column: int, value: str,
                  hint: bool = False) -> dict[str, Any]:
    """Check a first-error repair; expose the correct row only on success/hint."""
    if type(id) is not str or id not in _EXERCISES:
        raise LearningToolError("Unknown mistake exercise.")
    if type(row) is not int or type(column) is not int or not (0 <= row < 2 and 0 <= column < 4):
        raise LearningToolError("Select a row and column in the displayed 2×4 augmented matrix.")
    if type(hint) is not bool:
        raise LearningToolError("Hint must be a boolean.")
    submitted = _fraction(value, "Repair value")
    exercise = _EXERCISES[id]
    target = tuple(exercise["first"])
    is_correct = (row, column) == target and submitted == Fraction(exercise["correct_after"][row][column])
    correct_row = list(exercise["correct_after"][target[0]])
    if hint:
        return {"verdict": "hint", "revealed_row": correct_row, "row": target[0]}
    if (row, column) != target:
        return {"verdict": "wrong_cell"}
    if not is_correct:
        return {"verdict": "try_again"}
    return {"verdict": "correct", "revealed_row": correct_row, "row": target[0]}


__all__ = ["LearningToolError", "graph_system", "what_if", "mistake_catalog", "check_mistake"]
