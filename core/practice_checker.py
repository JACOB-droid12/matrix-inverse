"""Bounded pure exact checking for one explicit practice submission.

This module compares a learner's entered augmented rows with a hypothetical
exact operation.  Its proposed objective result is local evidence only; it is
not an accepted history step or a receipt that authorizes persistence.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from typing import Final, Literal, TypeAlias

from core.exact_numbers import (
    MAX_EXACT_TEXT_CHARS,
    ExactNumberLimitError,
    check_rational_complexity,
    parse_exact,
)
from core.exact_operations import (
    MAX_EXACT_MATRIX_COLUMNS,
    MAX_EXACT_MATRIX_ROWS,
    RowOperation,
    apply_operation,
    freeze_rational_matrix,
)
from core.job_control import CancellationToken
from core.learning_goals import (
    AcceptedExactSnapshot,
    GoalKind,
    GoalObjective,
    choose_goal,
)
from core.session_document import SessionAttemptSubmission, SessionEnteredRow


MAX_PRACTICE_ROWS: Final = 2
MAX_PRACTICE_DIAGNOSTIC_CHARS: Final = 512
_CELL_ISSUES: Final = frozenset({
    "match",
    "wrong-value",
    "invalid-number",
    "missing-row",
    "duplicate-row",
    "wrong-width",
})
_OUTCOME_EXPLANATIONS: Final = {
    "invalid-operation": "This row operation cannot be checked for the current matrix.",
    "arithmetic-error": "The submitted rows do not fully match this exact row operation.",
    "correct-progress": "The exact rows are correct and would meet the current objective.",
    "correct-no-progress": "The exact rows are correct, but would not add current objective progress.",
}


PracticeOutcomeKind: TypeAlias = Literal[
    "invalid-operation",
    "arithmetic-error",
    "correct-progress",
    "correct-no-progress",
]


class PracticeInputLimitError(ValueError):
    """A practice-answer iterable exceeded its explicit bounded domain."""


@dataclass(frozen=True, slots=True)
class PracticeCellFeedback:
    """One bounded comparison at a BEFORE row and augmented-column position."""

    row_index: int
    row_id: str
    column_index: int
    column_id: str
    raw_text: str | None
    parsed_value: Fraction | None
    expected_value: Fraction
    matches: bool | None
    issue: str

    def __post_init__(self) -> None:
        if type(self.row_index) is not int or self.row_index < 0:
            raise TypeError("feedback row_index must be a nonnegative integer.")
        if type(self.row_id) is not str or not 1 <= len(self.row_id) <= 128:
            raise ValueError("feedback row_id must be bounded text.")
        if type(self.column_index) is not int or self.column_index < 0:
            raise TypeError("feedback column_index must be a nonnegative integer.")
        if type(self.column_id) is not str or not 1 <= len(self.column_id) <= 128:
            raise ValueError("feedback column_id must be bounded text.")
        if self.raw_text is not None and (
            type(self.raw_text) is not str or len(self.raw_text) > MAX_EXACT_TEXT_CHARS
        ):
            raise ValueError("feedback raw_text must be at most 256 characters or None.")
        if self.parsed_value is not None:
            check_rational_complexity(self.parsed_value)
        check_rational_complexity(self.expected_value)
        if self.matches is not None and type(self.matches) is not bool:
            raise TypeError("feedback matches must be a boolean or None.")
        if type(self.issue) is not str or self.issue not in _CELL_ISSUES:
            raise ValueError("feedback issue is not a supported fixed code.")
        if (self.matches is True and self.issue != "match") or (
            self.matches is False and self.issue != "wrong-value"
        ) or (
            self.matches is None and self.issue not in {
                "invalid-number", "missing-row", "duplicate-row", "wrong-width"
            }
        ):
            raise ValueError("feedback issue and comparison result must agree.")


@dataclass(frozen=True, slots=True)
class PracticeCheckResult:
    """Immutable bounded feedback; it carries no candidate matrix or authority."""

    status: str
    operation: RowOperation | None
    goal_kind: GoalKind | None
    proposed_progress: bool
    cell_feedback: tuple[PracticeCellFeedback, ...]
    issues: tuple[str, ...]
    explanation: str

    def __post_init__(self) -> None:
        if type(self.status) is not str or self.status not in _OUTCOME_EXPLANATIONS:
            raise ValueError("status is not a supported practice-check outcome.")
        if self.operation is not None and type(self.operation) is not RowOperation:
            raise TypeError("operation must be a validated RowOperation or None.")
        if self.goal_kind is not None and type(self.goal_kind) is not str:
            raise TypeError("goal_kind must be text or None.")
        if type(self.proposed_progress) is not bool:
            raise TypeError("proposed_progress must be a boolean.")
        if type(self.cell_feedback) is not tuple or len(self.cell_feedback) > 2 * MAX_EXACT_MATRIX_COLUMNS:
            raise ValueError("cell_feedback exceeds the exact checker bound.")
        if any(type(item) is not PracticeCellFeedback for item in self.cell_feedback):
            raise TypeError("cell_feedback must contain validated feedback records.")
        if type(self.issues) is not tuple or len(self.issues) > 8:
            raise ValueError("issues must be a bounded tuple of fixed codes.")
        if any(type(issue) is not str or issue not in _CELL_ISSUES | {
            "invalid-factor", "zero-scale", "invalid-row", "invalid-operation",
            "unexpected-row", "missing-row", "duplicate-row", "wrong-width",
        } for issue in self.issues):
            raise ValueError("issues contains an unsupported fixed code.")
        if type(self.explanation) is not str or not 1 <= len(self.explanation) <= MAX_PRACTICE_DIAGNOSTIC_CHARS:
            raise ValueError("explanation must contain 1–512 characters.")
        if self.status in {"invalid-operation", "arithmetic-error", "correct-no-progress"} and self.proposed_progress:
            raise ValueError("only correct-progress may propose objective progress.")
        if self.status == "correct-progress" and not self.proposed_progress:
            raise ValueError("correct-progress must propose objective progress.")
        if self.status == "invalid-operation" and (
            self.operation is not None or self.goal_kind is not None or self.cell_feedback
        ):
            raise ValueError("invalid operations cannot return expected-cell evidence.")
        if self.status != "invalid-operation" and self.operation is None:
            raise ValueError("a valid-operation outcome needs its validated operation.")
        if self.status == "arithmetic-error" and (
            self.goal_kind is None or not self.issues
        ):
            raise ValueError("arithmetic errors need a goal and a fixed diagnostic.")
        if self.status in {"correct-progress", "correct-no-progress"} and (
            self.goal_kind is None
            or self.issues
            or not self.cell_feedback
            or any(item.matches is not True for item in self.cell_feedback)
        ):
            raise ValueError("correct outcomes need fully matching feedback and no diagnostics.")


PracticeAttemptResult: TypeAlias = PracticeCheckResult


def _check_cancel(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _bounded_iterator(value: object, label: str) -> Iterator[object]:
    if isinstance(value, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a bounded iterable.")
    try:
        return iter(value)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a bounded iterable.") from None


def _validated_before(
    before: object,
    cancellation: CancellationToken | None,
) -> AcceptedExactSnapshot:
    if type(before) is not AcceptedExactSnapshot:
        raise TypeError("before must be an AcceptedExactSnapshot.")
    _check_cancel(cancellation)
    matrix = freeze_rational_matrix(before.matrix, cancellation=cancellation)
    _check_cancel(cancellation)
    # Reconstructing the record revalidates stable IDs and dimension matches,
    # including objects manufactured by bypassing the frozen dataclass.
    result = AcceptedExactSnapshot(
        before.session_id,
        before.branch_id,
        before.accepted_step_id,
        before.result_id,
        before.generation_id,
        matrix,
        before.row_ids,
        before.column_ids,
    )
    if len(result.matrix) > MAX_EXACT_MATRIX_ROWS or len(result.matrix[0]) > MAX_EXACT_MATRIX_COLUMNS:
        raise PracticeInputLimitError("The accepted matrix exceeds the practice checker limit.")
    _check_cancel(cancellation)
    return result


def _validated_submission(
    submission: object,
    row_count: int,
    cancellation: CancellationToken | None,
) -> tuple[RowOperation | None, tuple[str, ...]]:
    if type(submission) is not SessionAttemptSubmission:
        raise TypeError("submission must be a SessionAttemptSubmission.")
    _check_cancel(cancellation)

    kind = submission.kind
    target = submission.target
    source = submission.source
    factor_text = submission.factor_text
    if type(kind) is not str or kind not in {"swap", "scale", "replace"}:
        return None, ("invalid-operation",)
    if type(target) is not int or target < 0:
        raise ValueError("submission target must be a nonnegative integer.")
    if target >= row_count:
        return None, ("invalid-row",)

    factor: Fraction | None = None
    if kind == "swap":
        if type(source) is not int or source < 0:
            raise ValueError("swap source must be a nonnegative integer.")
        if source >= row_count:
            return None, ("invalid-row",)
        if source == target or factor_text is not None:
            return None, ("invalid-operation",)
    elif kind == "scale":
        if source is not None:
            return None, ("invalid-operation",)
        if type(factor_text) is not str:
            return None, ("invalid-factor",)
        try:
            factor = parse_exact(factor_text)
        except ExactNumberLimitError:
            raise
        except ValueError:
            return None, ("invalid-factor",)
        if factor == 0:
            return None, ("zero-scale",)
    else:
        if type(source) is not int or source < 0:
            raise ValueError("replace source must be a nonnegative integer.")
        if source >= row_count:
            return None, ("invalid-row",)
        if source == target or type(factor_text) is not str:
            return None, ("invalid-operation",)
        try:
            factor = parse_exact(factor_text)
        except ExactNumberLimitError:
            raise
        except ValueError:
            return None, ("invalid-factor",)

    try:
        operation = RowOperation(kind, target, source, factor)
    except (TypeError, ValueError):
        return None, ("invalid-operation",)
    return operation, ()


def _read_rows(
    submitted_rows: Iterable[SessionEnteredRow],
    cancellation: CancellationToken | None,
) -> tuple[tuple[int, tuple[str, ...]], ...]:
    iterator = _bounded_iterator(submitted_rows, "submitted_rows")
    rows: list[tuple[int, tuple[str, ...]]] = []
    for row_position in range(MAX_PRACTICE_ROWS + 1):
        _check_cancel(cancellation)
        try:
            raw_row = next(iterator)
        except StopIteration:
            break
        if row_position >= MAX_PRACTICE_ROWS:
            raise PracticeInputLimitError("At most two entered rows may be checked per operation.")
        if type(raw_row) is not SessionEnteredRow:
            raise TypeError("each submitted row must be a SessionEnteredRow.")
        row_index = raw_row.row
        if type(row_index) is not int or row_index < 0:
            raise ValueError("entered row index must be a nonnegative integer.")
        cells_iterator = _bounded_iterator(raw_row.cells, "entered row cells")
        cells: list[str] = []
        for cell_index in range(MAX_EXACT_MATRIX_COLUMNS + 1):
            _check_cancel(cancellation)
            try:
                raw_cell = next(cells_iterator)
            except StopIteration:
                break
            if cell_index >= MAX_EXACT_MATRIX_COLUMNS:
                raise PracticeInputLimitError("At most 21 augmented cells may be checked per row.")
            if type(raw_cell) is not str:
                raise TypeError("entered cell values must be text.")
            if len(raw_cell) > MAX_EXACT_TEXT_CHARS:
                # Delegate to the accepted parser so its canonical resource
                # exception and budget name remain consistent.
                parse_exact(raw_cell)
            cells.append(raw_cell)
        rows.append((row_index, tuple(cells)))
    _check_cancel(cancellation)
    return tuple(rows)


def _append_issue(issues: list[str], issue: str) -> None:
    if issue not in issues:
        issues.append(issue)


def _feedback_for_rows(
    before: AcceptedExactSnapshot,
    operation: RowOperation,
    candidate: tuple[tuple[Fraction, ...], ...],
    submitted_rows: tuple[tuple[int, tuple[str, ...]], ...],
    cancellation: CancellationToken | None,
) -> tuple[tuple[PracticeCellFeedback, ...], tuple[str, ...], bool]:
    required = (operation.target, operation.source) if operation.kind == "swap" else (operation.target,)
    assert all(index is not None for index in required)
    required_slots = tuple(int(index) for index in required)
    scoped: dict[int, list[tuple[str, ...]]] = {}
    issues: list[str] = []
    for row_index, cells in submitted_rows:
        _check_cancel(cancellation)
        if row_index not in required_slots:
            _append_issue(issues, "unexpected-row")
            continue
        scoped.setdefault(row_index, []).append(cells)
    for row_index in required_slots:
        _check_cancel(cancellation)
        occurrences = scoped.get(row_index, [])
        if not occurrences:
            _append_issue(issues, "missing-row")
        elif len(occurrences) > 1:
            _append_issue(issues, "duplicate-row")
        elif len(occurrences[0]) != len(before.matrix[0]):
            _append_issue(issues, "wrong-width")

    feedback: list[PracticeCellFeedback] = []
    all_match = True
    width = len(before.matrix[0])
    for row_index in required_slots:
        _check_cancel(cancellation)
        occurrences = scoped.get(row_index, [])
        duplicate = len(occurrences) > 1
        missing = not occurrences
        cells = () if missing else occurrences[0]
        for column_index in range(width):
            _check_cancel(cancellation)
            expected = candidate[row_index][column_index]
            raw_text = None if missing or duplicate or column_index >= len(cells) else cells[column_index]
            parsed: Fraction | None = None
            if duplicate:
                matches: bool | None = None
                issue = "duplicate-row"
                all_match = False
            elif missing:
                matches = None
                issue = "missing-row"
                all_match = False
            elif column_index >= len(cells):
                matches = None
                issue = "wrong-width"
                all_match = False
            else:
                try:
                    parsed = parse_exact(raw_text)
                except ExactNumberLimitError:
                    raise
                except ValueError:
                    matches = None
                    issue = "invalid-number"
                    _append_issue(issues, issue)
                    all_match = False
                else:
                    matches = parsed == expected
                    issue = "match" if matches else "wrong-value"
                    if not matches:
                        _append_issue(issues, issue)
                        all_match = False
            feedback.append(PracticeCellFeedback(
                row_index=row_index,
                row_id=before.row_ids[row_index],
                column_index=column_index,
                column_id=before.column_ids[column_index],
                raw_text=raw_text,
                parsed_value=parsed,
                expected_value=expected,
                matches=matches,
                issue=issue,
            ))
    _check_cancel(cancellation)
    return tuple(feedback), tuple(issues), all_match and not issues


def _objective_met(
    objective: GoalObjective,
    matrix: tuple[tuple[Fraction, ...], ...],
    row_ids: tuple[str, ...],
    column_ids: tuple[str, ...],
    cancellation: CancellationToken | None,
) -> bool:
    """Evaluate the public objective fields without constructing accepted-after."""

    _check_cancel(cancellation)
    if objective.kind in {
        "completed_unique",
        "completed_infinite",
        "completed_no_solution",
    }:
        return False
    if objective.kind == "swap_for_pivot":
        assert objective.column_id is not None and objective.pivot_slot_index is not None
        column_index = column_ids.index(objective.column_id)
        _check_cancel(cancellation)
        return matrix[objective.pivot_slot_index][column_index] != 0
    if objective.kind == "move_contradiction":
        assert objective.tracked_row_id is not None and objective.pivot_slot_index is not None
        try:
            row_index = row_ids.index(objective.tracked_row_id)
        except ValueError:
            return False
        if row_index != objective.pivot_slot_index:
            return False
        for value in matrix[row_index][:-1]:
            _check_cancel(cancellation)
            if value != 0:
                return False
        _check_cancel(cancellation)
        return matrix[row_index][-1] != 0

    assert objective.column_id is not None and objective.tracked_row_id is not None
    try:
        row_index = row_ids.index(objective.tracked_row_id)
    except ValueError:
        return False
    column_index = column_ids.index(objective.column_id)
    value = matrix[row_index][column_index]
    _check_cancel(cancellation)
    if objective.kind in {"normalize_pivot", "normalize_contradiction"}:
        return value == 1
    return value == 0


def _result(
    status: str,
    operation: RowOperation | None,
    goal_kind: GoalKind | None,
    proposed_progress: bool,
    cell_feedback: tuple[PracticeCellFeedback, ...] = (),
    issues: tuple[str, ...] = (),
) -> PracticeCheckResult:
    return PracticeCheckResult(
        status=status,
        operation=operation,
        goal_kind=goal_kind,
        proposed_progress=proposed_progress,
        cell_feedback=cell_feedback,
        issues=issues,
        explanation=_OUTCOME_EXPLANATIONS[status],
    )


def check_attempt(
    before: AcceptedExactSnapshot,
    submission: SessionAttemptSubmission,
    submitted_rows: Iterable[SessionEnteredRow],
    *,
    cancellation: CancellationToken | None = None,
) -> PracticeCheckResult:
    """Check exact submitted rows for one raw session operation proposal.

    The result's ``proposed_progress`` is a prediction over the current public
    objective only. A trusted host must recheck freshness, commit through the
    accepted history path, and reevaluate the actual accepted after-state.
    """

    if cancellation is not None and not isinstance(cancellation, CancellationToken):
        raise TypeError("cancellation must be a CancellationToken or None.")
    _check_cancel(cancellation)
    accepted_before = _validated_before(before, cancellation)
    operation, operation_issues = _validated_submission(
        submission,
        len(accepted_before.matrix),
        cancellation,
    )
    if operation is None:
        return _result("invalid-operation", None, None, False, issues=operation_issues)

    plan = choose_goal(accepted_before, cancellation=cancellation)
    candidate = apply_operation(accepted_before.matrix, operation, cancellation=cancellation)
    candidate_row_ids = list(accepted_before.row_ids)
    if operation.kind == "swap":
        assert operation.source is not None
        candidate_row_ids[operation.target], candidate_row_ids[operation.source] = (
            candidate_row_ids[operation.source],
            candidate_row_ids[operation.target],
        )
    rows = _read_rows(submitted_rows, cancellation)
    feedback, issues, answers_match = _feedback_for_rows(
        accepted_before,
        operation,
        candidate,
        rows,
        cancellation,
    )
    if not answers_match:
        return _result(
            "arithmetic-error",
            operation,
            plan.kind,
            False,
            feedback,
            issues,
        )

    proposed_progress = _objective_met(
        plan.objective,
        candidate,
        tuple(candidate_row_ids),
        accepted_before.column_ids,
        cancellation,
    )
    status = "correct-progress" if proposed_progress else "correct-no-progress"
    return _result(status, operation, plan.kind, proposed_progress, feedback)


__all__ = [
    "MAX_PRACTICE_DIAGNOSTIC_CHARS",
    "MAX_PRACTICE_ROWS",
    "PracticeAttemptResult",
    "PracticeCellFeedback",
    "PracticeCheckResult",
    "PracticeInputLimitError",
    "PracticeOutcomeKind",
    "check_attempt",
]
