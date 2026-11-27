"""Pure exact REF goal selection and accepted-transition validation for Task 20."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
import re
from typing import Literal, TypeAlias

from core.exact_numbers import check_rational_complexity
from core.exact_operations import (
    MAX_EXACT_MATRIX_COLUMNS,
    MAX_EXACT_MATRIX_ROWS,
    RationalMatrix,
    RowOperation,
    apply_operation,
    freeze_rational_matrix,
)
from core.job_control import CancellationToken
from core.learning_records import ApproximateStepMetadata


GoalKind: TypeAlias = Literal[
    "swap_for_pivot",
    "normalize_pivot",
    "clear_below_pivot",
    "move_contradiction",
    "normalize_contradiction",
    "clear_below_contradiction",
    "completed_unique",
    "completed_infinite",
    "completed_no_solution",
]
GoalProgressStatus: TypeAlias = Literal["correct-progress", "correct-no-progress"]

_GOAL_KINDS = frozenset({
    "swap_for_pivot",
    "normalize_pivot",
    "clear_below_pivot",
    "move_contradiction",
    "normalize_contradiction",
    "clear_below_contradiction",
    "completed_unique",
    "completed_infinite",
    "completed_no_solution",
})
_COMPLETION_KINDS = frozenset({
    "completed_unique",
    "completed_infinite",
    "completed_no_solution",
})
_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z", re.ASCII)
_DIGEST_ID_RE = re.compile(r"(?:ctx|goal):[0-9a-f]{64}\Z", re.ASCII)
_MAX_GENERATION_ID = (1 << 63) - 1
_CONTEXT_TAG = b"Task20-exact-goal-context\x00\x01"
_GOAL_TAG = b"Task20-exact-goal-id\x00\x01"

_PURPOSES = {
    "swap_for_pivot": "Place a nonzero coefficient in the next pivot position.",
    "normalize_pivot": "Make the current leading coefficient equal to one.",
    "clear_below_pivot": "Make one entry below the pivot equal to zero.",
    "move_contradiction": "Place a contradiction row before the zero rows.",
    "normalize_contradiction": "Make the contradiction row constant equal to one.",
    "clear_below_contradiction": "Make one lower contradiction constant equal to zero.",
    "completed_unique": "The system is in row echelon form with a unique classification.",
    "completed_infinite": "The system is in row echelon form with free variables.",
    "completed_no_solution": "The system is in row echelon form with a contradiction row.",
}


class StaleGoalContextError(ValueError):
    """A goal or hint belongs to another durable or displayed snapshot."""


class UnsupportedArithmeticModeError(ValueError):
    """Exact practice goals cannot be chosen from approximate arithmetic."""


def _check_cancellation_type(cancellation: object) -> CancellationToken | None:
    if cancellation is None:
        return None
    if not isinstance(cancellation, CancellationToken):
        raise TypeError("cancellation must be a CancellationToken or None.")
    return cancellation


def _check_cancel(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _stable_id(value: object, label: str) -> str:
    if type(value) is not str:
        raise TypeError(f"{label} must be text.")
    if not 1 <= len(value) <= 128:
        raise ValueError(f"{label} must be 1–128 canonical ASCII characters.")
    if _ID_RE.fullmatch(value) is None:
        raise ValueError(f"{label} must be 1–128 canonical ASCII characters.")
    return value


def _digest_id(value: object, prefix: str, label: str) -> str:
    if type(value) is not str:
        raise TypeError(f"{label} must be text.")
    if (
        len(value) != len(prefix) + 64
        or _DIGEST_ID_RE.fullmatch(value) is None
        or not value.startswith(prefix)
    ):
        raise ValueError(f"{label} must be a canonical {prefix[:-1]} digest ID.")
    return value


def _bounded_iterator(value: object, label: str) -> Iterator[object]:
    if isinstance(value, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a bounded iterable.")
    try:
        return iter(value)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a bounded iterable.") from None


def _freeze_ids(value: object, expected: int, label: str) -> tuple[str, ...]:
    iterator = _bounded_iterator(value, label)
    result: list[str] = []
    for index in range(expected + 1):
        try:
            item = next(iterator)
        except StopIteration:
            break
        if index >= expected:
            raise ValueError(f"{label} has more items than the accepted matrix dimension.")
        result.append(_stable_id(item, label))
    if len(result) != expected:
        raise ValueError(f"{label} count must match the accepted matrix dimension.")
    if len(set(result)) != len(result):
        raise ValueError(f"{label} values must be unique within their identity domain.")
    return tuple(result)


def _freeze_ids_range(
    value: object,
    label: str,
    *,
    minimum: int,
    maximum: int,
    cancellation: CancellationToken | None = None,
) -> tuple[str, ...]:
    iterator = _bounded_iterator(value, label)
    result: list[str] = []
    for index in range(maximum + 1):
        _check_cancel(cancellation)
        try:
            item = next(iterator)
        except StopIteration:
            break
        if index >= maximum:
            raise ValueError(f"{label} exceeds its accepted bound.")
        result.append(_stable_id(item, label))
    if len(result) < minimum:
        raise ValueError(f"{label} has too few items.")
    if len(set(result)) != len(result):
        raise ValueError(f"{label} values must be unique within their identity domain.")
    return tuple(result)


def _validate_generation(value: object) -> int:
    if type(value) is not int:
        raise TypeError("generation_id must be an integer, not a boolean.")
    if not 0 <= value <= _MAX_GENERATION_ID:
        raise ValueError("generation_id is outside the accepted nonnegative 63-bit range.")
    return value


def _u16(value: int) -> bytes:
    return value.to_bytes(2, "big", signed=False)


def _u32(value: int) -> bytes:
    return value.to_bytes(4, "big", signed=False)


def _hash_text(digest, value: str) -> None:
    encoded = value.encode("ascii")
    digest.update(_u32(len(encoded)))
    digest.update(encoded)


def _hash_optional_text(digest, value: str | None) -> None:
    if value is None:
        digest.update(b"\x00")
    else:
        digest.update(b"\x01")
        _hash_text(digest, value)


def _hash_integer(digest, value: int) -> None:
    sign = 1 if value < 0 else 0
    magnitude = abs(value)
    if magnitude == 0:
        encoded = b"\x00"
    else:
        encoded = magnitude.to_bytes((magnitude.bit_length() + 7) // 8, "big")
    digest.update(bytes((sign,)))
    digest.update(_u32(len(encoded)))
    digest.update(encoded)


def _context_id(
    snapshot: AcceptedExactSnapshot,
    cancellation: CancellationToken | None,
) -> str:
    _check_cancel(cancellation)
    digest = sha256()
    digest.update(_CONTEXT_TAG)

    digest.update(b"\x01")
    _check_cancel(cancellation)
    _hash_text(digest, snapshot.session_id)
    digest.update(b"\x02")
    _check_cancel(cancellation)
    _hash_text(digest, snapshot.branch_id)
    digest.update(b"\x03")
    _check_cancel(cancellation)
    _hash_optional_text(digest, snapshot.accepted_step_id)

    digest.update(b"\x04")
    digest.update(_u16(len(snapshot.matrix)))
    digest.update(_u16(len(snapshot.matrix[0])))

    digest.update(b"\x05")
    for row_id in snapshot.row_ids:
        _check_cancel(cancellation)
        _hash_text(digest, row_id)

    digest.update(b"\x06")
    for column_id in snapshot.column_ids:
        _check_cancel(cancellation)
        _hash_text(digest, column_id)

    digest.update(b"\x07")
    for row in snapshot.matrix:
        _check_cancel(cancellation)
        for value in row:
            _check_cancel(cancellation)
            _hash_integer(digest, value.numerator)
            _hash_integer(digest, value.denominator)

    return "ctx:" + digest.hexdigest()


def _goal_id(
    context_id: str,
    kind: GoalKind,
    target_row_id: str | None,
    source_row_id: str | None,
    column_id: str | None,
    objective: GoalObjective,
    cancellation: CancellationToken | None,
) -> str:
    digest = sha256()
    digest.update(_GOAL_TAG)

    _check_cancel(cancellation)
    _hash_text(digest, context_id)
    _check_cancel(cancellation)
    _hash_text(digest, kind)
    _check_cancel(cancellation)
    _hash_optional_text(digest, target_row_id)
    _check_cancel(cancellation)
    _hash_optional_text(digest, source_row_id)
    _check_cancel(cancellation)
    _hash_optional_text(digest, column_id)

    _check_cancel(cancellation)
    _hash_optional_text(digest, objective.column_id)
    _check_cancel(cancellation)
    _hash_optional_text(digest, objective.tracked_row_id)
    if objective.pivot_slot_index is None:
        digest.update(b"\x00")
    else:
        digest.update(b"\x01")
        digest.update(_u16(objective.pivot_slot_index))

    return "goal:" + digest.hexdigest()


@dataclass(frozen=True, slots=True)
class AcceptedExactSnapshot:
    """One bounded, immutable accepted exact matrix with stable semantic IDs."""

    session_id: str
    branch_id: str
    accepted_step_id: str | None
    result_id: str
    generation_id: int
    matrix: RationalMatrix
    row_ids: tuple[str, ...]
    column_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        session_id = _stable_id(self.session_id, "session_id")
        branch_id = _stable_id(self.branch_id, "branch_id")
        step_id = None if self.accepted_step_id is None else _stable_id(
            self.accepted_step_id, "accepted_step_id"
        )
        result_id = _stable_id(self.result_id, "result_id")
        generation_id = _validate_generation(self.generation_id)
        matrix = freeze_rational_matrix(self.matrix)
        if len(matrix[0]) < 2:
            raise ValueError("An augmented exact snapshot needs a variable and an RHS column.")
        row_ids = _freeze_ids(self.row_ids, len(matrix), "row_ids")
        column_ids = _freeze_ids(self.column_ids, len(matrix[0]), "column_ids")

        object.__setattr__(self, "session_id", session_id)
        object.__setattr__(self, "branch_id", branch_id)
        object.__setattr__(self, "accepted_step_id", step_id)
        object.__setattr__(self, "result_id", result_id)
        object.__setattr__(self, "generation_id", generation_id)
        object.__setattr__(self, "matrix", matrix)
        object.__setattr__(self, "row_ids", row_ids)
        object.__setattr__(self, "column_ids", column_ids)


@dataclass(frozen=True, slots=True)
class PivotPosition:
    """One discovered coefficient pivot, named by row/column identity and slot."""

    slot_index: int
    column_id: str
    row_id: str

    def __post_init__(self) -> None:
        if type(self.slot_index) is not int:
            raise TypeError("pivot slot must be an integer, not a boolean.")
        if self.slot_index < 0 or self.slot_index >= MAX_EXACT_MATRIX_ROWS:
            raise ValueError("pivot slot is outside the accepted row range.")
        object.__setattr__(self, "column_id", _stable_id(self.column_id, "column_id"))
        object.__setattr__(self, "row_id", _stable_id(self.row_id, "row_id"))


@dataclass(frozen=True, slots=True)
class GoalObjective:
    """An exact predicate stated with semantic IDs and any positional pivot slot."""

    kind: GoalKind
    column_id: str | None
    tracked_row_id: str | None
    pivot_slot_index: int | None

    def __post_init__(self) -> None:
        if type(self.kind) is not str:
            raise TypeError("objective kind must be text.")
        if self.kind not in _GOAL_KINDS:
            raise ValueError("objective kind is not a supported Task20 goal.")
        if self.column_id is not None:
            object.__setattr__(self, "column_id", _stable_id(self.column_id, "column_id"))
        if self.tracked_row_id is not None:
            object.__setattr__(self, "tracked_row_id", _stable_id(self.tracked_row_id, "tracked_row_id"))
        slot = self.pivot_slot_index
        if slot is not None:
            if type(slot) is not int:
                raise TypeError("pivot_slot_index must be an integer, not a boolean.")
            if not 0 <= slot < MAX_EXACT_MATRIX_ROWS:
                raise ValueError("pivot_slot_index is outside the accepted row range.")

        if self.kind == "swap_for_pivot":
            valid = self.column_id is not None and self.tracked_row_id is None and slot is not None
        elif self.kind == "move_contradiction":
            valid = self.column_id is None and self.tracked_row_id is not None and slot is not None
        elif self.kind in {
            "normalize_pivot",
            "clear_below_pivot",
            "normalize_contradiction",
            "clear_below_contradiction",
        }:
            valid = self.column_id is not None and self.tracked_row_id is not None and slot is None
        else:
            valid = self.column_id is None and self.tracked_row_id is None and slot is None
        if not valid:
            raise ValueError("objective references do not match its goal kind.")


def _freeze_fraction_row(
    value: object,
    expected: int,
    label: str,
    cancellation: CancellationToken | None,
) -> tuple[Fraction, ...]:
    iterator = _bounded_iterator(value, label)
    result: list[Fraction] = []
    for index in range(expected + 1):
        _check_cancel(cancellation)
        try:
            item = next(iterator)
        except StopIteration:
            break
        if index >= expected:
            raise ValueError(f"{label} exceeds the augmented-row width.")
        if type(item) is not Fraction:
            raise TypeError(f"{label} values must be exact Fractions.")
        result.append(check_rational_complexity(item))
    if len(result) != expected:
        raise ValueError(f"{label} width must match the augmented columns.")
    return tuple(result)


@dataclass(frozen=True, slots=True, init=False)
class ArithmeticEvidence:
    """Exact whole-row operands and results for one suggested row operation."""

    operation: RowOperation
    target_row_id: str
    source_row_id: str | None
    column_ids: tuple[str, ...]
    target_before: tuple[Fraction, ...]
    source_before: tuple[Fraction, ...] | None
    target_after: tuple[Fraction, ...]
    source_after: tuple[Fraction, ...] | None

    def __init__(
        self,
        *,
        operation: RowOperation,
        target_row_id: str,
        source_row_id: str | None,
        column_ids: Iterable[str],
        target_before: Iterable[Fraction],
        source_before: Iterable[Fraction] | None,
        target_after: Iterable[Fraction],
        source_after: Iterable[Fraction] | None,
        cancellation: CancellationToken | None = None,
    ) -> None:
        token = _check_cancellation_type(cancellation)
        _check_cancel(token)
        if type(operation) is not RowOperation:
            raise TypeError("evidence operation must be a RowOperation.")
        checked_operation = RowOperation(
            operation.kind,
            operation.target,
            operation.source,
            operation.factor,
        )
        target_id = _stable_id(target_row_id, "target_row_id")
        source_id = None if source_row_id is None else _stable_id(source_row_id, "source_row_id")
        ids = _freeze_ids_range(
            column_ids,
            "column_ids",
            minimum=2,
            maximum=MAX_EXACT_MATRIX_COLUMNS,
            cancellation=token,
        )
        target_input = _freeze_fraction_row(target_before, len(ids), "target_before", token)
        target_output = _freeze_fraction_row(target_after, len(ids), "target_after", token)

        if checked_operation.kind == "swap":
            if source_id is None or source_before is None or source_after is None:
                raise ValueError("swap evidence requires both affected rows.")
            source_input = _freeze_fraction_row(source_before, len(ids), "source_before", token)
            source_output = _freeze_fraction_row(source_after, len(ids), "source_after", token)
            valid = target_output == source_input and source_output == target_input
        elif checked_operation.kind == "scale":
            if source_id is not None or source_before is not None or source_after is not None:
                raise ValueError("scale evidence contains only its target row.")
            source_input = None
            source_output = None
            assert checked_operation.factor is not None
            valid = True
            for before_value, after_value in zip(target_input, target_output):
                _check_cancel(token)
                product = check_rational_complexity(before_value * checked_operation.factor)
                if product != after_value:
                    valid = False
        else:
            if source_id is None or source_before is None or source_after is not None:
                raise ValueError("replace evidence requires the unchanged source row.")
            source_input = _freeze_fraction_row(source_before, len(ids), "source_before", token)
            source_output = None
            assert checked_operation.factor is not None
            valid = True
            for before_value, source_value, after_value in zip(
                target_input, source_input, target_output
            ):
                _check_cancel(token)
                product = check_rational_complexity(source_value * checked_operation.factor)
                result = check_rational_complexity(before_value + product)
                if result != after_value:
                    valid = False
        _check_cancel(token)
        if not valid:
            raise ValueError("arithmetic evidence does not reproduce its exact row operation.")

        object.__setattr__(self, "operation", checked_operation)
        object.__setattr__(self, "target_row_id", target_id)
        object.__setattr__(self, "source_row_id", source_id)
        object.__setattr__(self, "column_ids", ids)
        object.__setattr__(self, "target_before", target_input)
        object.__setattr__(self, "source_before", source_input)
        object.__setattr__(self, "target_after", target_output)
        object.__setattr__(self, "source_after", source_output)


def _freeze_pivot_positions(value: object) -> tuple[PivotPosition, ...]:
    iterator = _bounded_iterator(value, "pivot_positions")
    result: list[PivotPosition] = []
    for index in range(MAX_EXACT_MATRIX_ROWS + 1):
        try:
            item = next(iterator)
        except StopIteration:
            break
        if index >= MAX_EXACT_MATRIX_ROWS:
            raise ValueError("pivot_positions exceeds the accepted row count.")
        if type(item) is not PivotPosition:
            raise TypeError("pivot_positions must contain PivotPosition records.")
        result.append(item)
    if len({item.slot_index for item in result}) != len(result):
        raise ValueError("pivot slots must be unique.")
    if len({item.column_id for item in result}) != len(result):
        raise ValueError("pivot columns must be unique.")
    return tuple(result)


@dataclass(frozen=True, slots=True)
class GoalPlan:
    """Full immutable controller-side plan; learner views must use HintView."""

    context_id: str
    goal_id: str
    result_id: str
    generation_id: int
    kind: GoalKind
    purpose: str
    target_row_id: str | None
    source_row_id: str | None
    column_id: str | None
    suggested_operation: RowOperation | None
    objective: GoalObjective
    arithmetic: ArithmeticEvidence | None
    pivot_positions: tuple[PivotPosition, ...] = ()
    free_column_ids: tuple[str, ...] = ()
    contradiction_row_id: str | None = None

    def __post_init__(self) -> None:
        _digest_id(self.context_id, "ctx:", "context_id")
        _digest_id(self.goal_id, "goal:", "goal_id")
        _stable_id(self.result_id, "result_id")
        _validate_generation(self.generation_id)
        if type(self.kind) is not str:
            raise TypeError("kind must be text.")
        if self.kind not in _GOAL_KINDS:
            raise ValueError("kind is not a supported Task20 goal.")
        if type(self.purpose) is not str:
            raise TypeError("purpose must be text.")
        if not self.purpose or len(self.purpose) > 512:
            raise ValueError("purpose must contain 1–512 characters.")
        for field_name in ("target_row_id", "source_row_id", "column_id", "contradiction_row_id"):
            value = getattr(self, field_name)
            if value is not None:
                object.__setattr__(self, field_name, _stable_id(value, field_name))
        if type(self.objective) is not GoalObjective or self.objective.kind != self.kind:
            raise TypeError("objective must be the matching GoalObjective record.")
        operation = self.suggested_operation
        evidence = self.arithmetic
        if operation is not None and type(operation) is not RowOperation:
            raise TypeError("suggested_operation must be a RowOperation or None.")
        if evidence is not None and type(evidence) is not ArithmeticEvidence:
            raise TypeError("arithmetic must be ArithmeticEvidence or None.")
        if self.kind in _COMPLETION_KINDS:
            if operation is not None or evidence is not None:
                raise ValueError("completion goals have no operation or arithmetic evidence.")
        elif operation is None or evidence is None:
            raise ValueError("an actionable goal needs an operation and exact evidence.")
        elif evidence.operation != operation:
            raise ValueError("arithmetic evidence must describe the suggested operation.")
        elif evidence.target_row_id != self.target_row_id:
            raise ValueError("arithmetic evidence target must match the goal target row.")
        elif evidence.source_row_id != self.source_row_id:
            raise ValueError("arithmetic evidence source must match the goal source row.")
        elif self.column_id is not None and self.column_id not in evidence.column_ids:
            raise ValueError("goal column must appear in the augmented arithmetic evidence.")

        if self.kind in {
            "normalize_pivot",
            "clear_below_pivot",
            "normalize_contradiction",
            "clear_below_contradiction",
        } and self.objective.tracked_row_id != self.target_row_id:
            raise ValueError("the tracked objective row must match the goal target row.")
        if self.kind in {"swap_for_pivot", "move_contradiction"}:
            if operation is None or operation.kind != "swap":
                raise ValueError("slot-based goals must suggest a row swap.")
            if self.objective.pivot_slot_index != operation.target:
                raise ValueError("the objective pivot slot must match the swap destination.")
        if self.kind == "move_contradiction" and self.objective.tracked_row_id != self.source_row_id:
            raise ValueError("the moved contradiction identity must match the swap source.")
        if self.objective.column_id != self.column_id:
            raise ValueError("objective and goal column identities must agree.")

        pivots = _freeze_pivot_positions(self.pivot_positions)
        free = _freeze_ids_range(
            self.free_column_ids,
            "free_column_ids",
            minimum=0,
            maximum=MAX_EXACT_MATRIX_COLUMNS - 1,
        )
        if set(free) & {item.column_id for item in pivots}:
            raise ValueError("a coefficient column cannot be both pivot and structurally free.")
        contradiction_kinds = {
            "move_contradiction",
            "normalize_contradiction",
            "clear_below_contradiction",
            "completed_no_solution",
        }
        if self.kind in contradiction_kinds and self.contradiction_row_id is None:
            raise ValueError("a contradiction goal needs the actual contradiction row.")
        if self.kind not in contradiction_kinds and self.contradiction_row_id is not None:
            raise ValueError("this goal kind cannot name a contradiction row.")
        object.__setattr__(self, "pivot_positions", pivots)
        object.__setattr__(self, "free_column_ids", free)


@dataclass(frozen=True, slots=True)
class GoalProgress:
    """Exact current-goal result and a freshly selected plan for the after-state."""

    status: GoalProgressStatus
    objective_met: bool
    explanation: str
    next_plan: GoalPlan

    def __post_init__(self) -> None:
        if type(self.status) is not str:
            raise TypeError("status must be text.")
        if self.status not in {
            "correct-progress",
            "correct-no-progress",
        }:
            raise ValueError("status must be correct-progress or correct-no-progress.")
        if type(self.objective_met) is not bool:
            raise TypeError("objective_met must be a boolean.")
        if (self.status == "correct-progress") != self.objective_met:
            raise ValueError("status and objective_met must describe the same outcome.")
        if type(self.explanation) is not str:
            raise TypeError("explanation must be text.")
        if not self.explanation or len(self.explanation) > 512:
            raise ValueError("explanation must contain 1–512 characters.")
        if type(self.next_plan) is not GoalPlan:
            raise TypeError("next_plan must be a GoalPlan.")


def _require_snapshot(value: object) -> AcceptedExactSnapshot:
    if type(value) is not AcceptedExactSnapshot:
        if type(value) is ApproximateStepMetadata:
            raise UnsupportedArithmeticModeError(
                "Approximate operation records cannot produce exact practice goals."
            )
        raise TypeError("snapshot must be an AcceptedExactSnapshot.")
    return value


def _row_is_contradiction(
    matrix: RationalMatrix,
    row_index: int,
    cancellation: CancellationToken | None,
) -> bool:
    for column_index in range(len(matrix[0]) - 1):
        _check_cancel(cancellation)
        if matrix[row_index][column_index] != 0:
            return False
    _check_cancel(cancellation)
    return matrix[row_index][-1] != 0


def _row_is_zero(
    matrix: RationalMatrix,
    row_index: int,
    cancellation: CancellationToken | None,
) -> bool:
    for value in matrix[row_index]:
        _check_cancel(cancellation)
        if value != 0:
            return False
    return True


def _objective_satisfied(
    objective: GoalObjective,
    matrix: RationalMatrix,
    row_ids: tuple[str, ...],
    column_ids: tuple[str, ...],
    cancellation: CancellationToken | None,
) -> bool:
    if objective.kind in _COMPLETION_KINDS:
        return False

    if objective.kind == "swap_for_pivot":
        assert objective.column_id is not None and objective.pivot_slot_index is not None
        column = column_ids.index(objective.column_id)
        return matrix[objective.pivot_slot_index][column] != 0

    if objective.kind == "move_contradiction":
        assert objective.tracked_row_id is not None and objective.pivot_slot_index is not None
        _check_cancel(cancellation)
        try:
            tracked_index = row_ids.index(objective.tracked_row_id)
        except ValueError:
            return False
        return (
            tracked_index == objective.pivot_slot_index
            and _row_is_contradiction(matrix, tracked_index, cancellation)
        )

    assert objective.column_id is not None and objective.tracked_row_id is not None
    _check_cancel(cancellation)
    try:
        row_index = row_ids.index(objective.tracked_row_id)
    except ValueError:
        return False
    column_index = column_ids.index(objective.column_id)
    value = matrix[row_index][column_index]
    if objective.kind in {"normalize_pivot", "normalize_contradiction"}:
        return value == 1
    return value == 0


def _evidence_for(
    snapshot: AcceptedExactSnapshot,
    operation: RowOperation,
    cancellation: CancellationToken | None,
) -> ArithmeticEvidence:
    after = apply_operation(snapshot.matrix, operation, cancellation=cancellation)
    source_before = None if operation.source is None else snapshot.matrix[operation.source]
    source_after = None if operation.source is None else after[operation.source]
    return ArithmeticEvidence(
        operation=operation,
        target_row_id=snapshot.row_ids[operation.target],
        source_row_id=(
            None if operation.source is None else snapshot.row_ids[operation.source]
        ),
        column_ids=snapshot.column_ids,
        target_before=snapshot.matrix[operation.target],
        source_before=source_before,
        target_after=after[operation.target],
        source_after=source_after if operation.kind == "swap" else None,
        cancellation=cancellation,
    )


def _build_plan(
    snapshot: AcceptedExactSnapshot,
    kind: GoalKind,
    objective: GoalObjective,
    *,
    target_row_id: str | None,
    source_row_id: str | None,
    column_id: str | None,
    operation: RowOperation | None,
    pivots: tuple[PivotPosition, ...],
    free_columns: tuple[str, ...],
    contradiction_row_id: str | None,
    cancellation: CancellationToken | None,
) -> GoalPlan:
    _check_cancel(cancellation)
    context_id = _context_id(snapshot, cancellation)
    evidence = None if operation is None else _evidence_for(snapshot, operation, cancellation)

    if operation is not None:
        after_matrix = apply_operation(snapshot.matrix, operation, cancellation=cancellation)
        after_row_ids = list(snapshot.row_ids)
        if operation.kind == "swap":
            assert operation.source is not None
            after_row_ids[operation.target], after_row_ids[operation.source] = (
                after_row_ids[operation.source],
                after_row_ids[operation.target],
            )
        if not _objective_satisfied(
            objective,
            after_matrix,
            tuple(after_row_ids),
            snapshot.column_ids,
            cancellation,
        ):
            raise ArithmeticError("generated operation did not satisfy its declared goal.")

    goal_id = _goal_id(
        context_id,
        kind,
        target_row_id,
        source_row_id,
        column_id,
        objective,
        cancellation,
    )
    return GoalPlan(
        context_id=context_id,
        goal_id=goal_id,
        result_id=snapshot.result_id,
        generation_id=snapshot.generation_id,
        kind=kind,
        purpose=_PURPOSES[kind],
        target_row_id=target_row_id,
        source_row_id=source_row_id,
        column_id=column_id,
        suggested_operation=operation,
        objective=objective,
        arithmetic=evidence,
        pivot_positions=pivots,
        free_column_ids=free_columns,
        contradiction_row_id=contradiction_row_id,
    )


def choose_goal(
    snapshot: AcceptedExactSnapshot,
    *,
    cancellation: CancellationToken | None = None,
) -> GoalPlan:
    """Return the first unmet deterministic REF obligation from an exact snapshot."""

    token = _check_cancellation_type(cancellation)
    _check_cancel(token)
    accepted = _require_snapshot(snapshot)
    matrix = accepted.matrix
    row_ids = accepted.row_ids
    column_ids = accepted.column_ids
    row_count = len(matrix)
    coefficient_count = len(matrix[0]) - 1
    pivot_slot = 0
    pivots: list[PivotPosition] = []
    free_columns: list[str] = []

    for column_index in range(coefficient_count):
        _check_cancel(token)
        candidate: int | None = None
        for row_index in range(pivot_slot, row_count):
            _check_cancel(token)
            if matrix[row_index][column_index] != 0:
                candidate = row_index
                break
        if candidate is None:
            free_columns.append(column_ids[column_index])
            continue

        column_id = column_ids[column_index]
        if candidate > pivot_slot:
            operation = RowOperation("swap", pivot_slot, candidate)
            objective = GoalObjective("swap_for_pivot", column_id, None, pivot_slot)
            return _build_plan(
                accepted,
                "swap_for_pivot",
                objective,
                target_row_id=row_ids[pivot_slot],
                source_row_id=row_ids[candidate],
                column_id=column_id,
                operation=operation,
                pivots=tuple(pivots),
                free_columns=tuple(free_columns),
                contradiction_row_id=None,
                cancellation=token,
            )

        pivot_row_id = row_ids[pivot_slot]
        pivots.append(PivotPosition(pivot_slot, column_id, pivot_row_id))
        pivot_value = matrix[pivot_slot][column_index]
        if pivot_value != 1:
            factor = check_rational_complexity(Fraction(1, 1) / pivot_value)
            operation = RowOperation("scale", pivot_slot, factor=factor)
            objective = GoalObjective(
                "normalize_pivot", column_id, pivot_row_id, None
            )
            return _build_plan(
                accepted,
                "normalize_pivot",
                objective,
                target_row_id=pivot_row_id,
                source_row_id=None,
                column_id=column_id,
                operation=operation,
                pivots=tuple(pivots),
                free_columns=tuple(free_columns),
                contradiction_row_id=None,
                cancellation=token,
            )

        for target_index in range(pivot_slot + 1, row_count):
            _check_cancel(token)
            target_value = matrix[target_index][column_index]
            if target_value != 0:
                target_row_id = row_ids[target_index]
                operation = RowOperation(
                    "replace",
                    target_index,
                    pivot_slot,
                    check_rational_complexity(-target_value),
                )
                objective = GoalObjective(
                    "clear_below_pivot", column_id, target_row_id, None
                )
                return _build_plan(
                    accepted,
                    "clear_below_pivot",
                    objective,
                    target_row_id=target_row_id,
                    source_row_id=pivot_row_id,
                    column_id=column_id,
                    operation=operation,
                    pivots=tuple(pivots),
                    free_columns=tuple(free_columns),
                    contradiction_row_id=None,
                    cancellation=token,
                )
        pivot_slot += 1

    # Once all coefficient columns are scanned, the rows below the pivot
    # cursor have zero coefficients. Move every contradiction ahead of zeros
    # by deterministic adjacent swaps, preserving each group’s row order.
    tail_kind: list[str] = []
    for row_index in range(pivot_slot, row_count):
        _check_cancel(token)
        if _row_is_contradiction(matrix, row_index, token):
            tail_kind.append("contradiction")
        else:
            tail_kind.append("zero")

    seen_zero = False
    for offset, row_kind in enumerate(tail_kind):
        _check_cancel(token)
        if row_kind == "zero":
            seen_zero = True
        elif seen_zero:
            target_index = pivot_slot + offset - 1
            source_index = pivot_slot + offset
            tracked_contradiction_id = row_ids[source_index]
            operation = RowOperation("swap", target_index, source_index)
            objective = GoalObjective(
                "move_contradiction",
                None,
                tracked_contradiction_id,
                target_index,
            )
            return _build_plan(
                accepted,
                "move_contradiction",
                objective,
                target_row_id=row_ids[target_index],
                source_row_id=tracked_contradiction_id,
                column_id=None,
                operation=operation,
                pivots=tuple(pivots),
                free_columns=tuple(free_columns),
                contradiction_row_id=tracked_contradiction_id,
                cancellation=token,
            )

    contradiction_offsets = [
        offset for offset, row_kind in enumerate(tail_kind)
        if row_kind == "contradiction"
    ]
    if contradiction_offsets:
        contradiction_index = pivot_slot + contradiction_offsets[0]
        contradiction_row_id = row_ids[contradiction_index]
        rhs_column_id = column_ids[-1]
        rhs_value = matrix[contradiction_index][-1]
        if rhs_value != 1:
            factor = check_rational_complexity(Fraction(1, 1) / rhs_value)
            operation = RowOperation("scale", contradiction_index, factor=factor)
            objective = GoalObjective(
                "normalize_contradiction",
                rhs_column_id,
                contradiction_row_id,
                None,
            )
            return _build_plan(
                accepted,
                "normalize_contradiction",
                objective,
                target_row_id=contradiction_row_id,
                source_row_id=None,
                column_id=rhs_column_id,
                operation=operation,
                pivots=tuple(pivots),
                free_columns=tuple(free_columns),
                contradiction_row_id=contradiction_row_id,
                cancellation=token,
            )

        for target_index in range(contradiction_index + 1, row_count):
            _check_cancel(token)
            target_value = matrix[target_index][-1]
            if target_value != 0:
                target_row_id = row_ids[target_index]
                operation = RowOperation(
                    "replace",
                    target_index,
                    contradiction_index,
                    check_rational_complexity(-target_value),
                )
                objective = GoalObjective(
                    "clear_below_contradiction",
                    rhs_column_id,
                    target_row_id,
                    None,
                )
                return _build_plan(
                    accepted,
                    "clear_below_contradiction",
                    objective,
                    target_row_id=target_row_id,
                    source_row_id=contradiction_row_id,
                    column_id=rhs_column_id,
                    operation=operation,
                    pivots=tuple(pivots),
                    free_columns=tuple(free_columns),
                    contradiction_row_id=contradiction_row_id,
                    cancellation=token,
                )

        kind: GoalKind = "completed_no_solution"
        final_contradiction_row = contradiction_row_id
    else:
        final_contradiction_row = None
        kind = "completed_infinite" if free_columns else "completed_unique"

    objective = GoalObjective(kind, None, None, None)
    return _build_plan(
        accepted,
        kind,
        objective,
        target_row_id=None,
        source_row_id=None,
        column_id=None,
        operation=None,
        pivots=tuple(pivots),
        free_columns=tuple(free_columns),
        contradiction_row_id=final_contradiction_row,
        cancellation=token,
    )


def _validate_plan_for_snapshot(
    snapshot: AcceptedExactSnapshot,
    plan: GoalPlan,
    cancellation: CancellationToken | None = None,
) -> GoalPlan:
    if type(plan) is not GoalPlan:
        raise TypeError("plan must be a GoalPlan.")
    expected = choose_goal(snapshot, cancellation=cancellation)
    if plan != expected:
        raise StaleGoalContextError("Goal plan is stale or does not match the accepted snapshot.")
    return plan


def _validate_after_snapshot(
    before: AcceptedExactSnapshot,
    operation: RowOperation,
    after: AcceptedExactSnapshot,
    cancellation: CancellationToken | None,
) -> None:
    if type(after) is not AcceptedExactSnapshot:
        raise TypeError("after must be an AcceptedExactSnapshot.")
    row_count = len(before.matrix)
    if operation.target >= row_count or (
        operation.source is not None and operation.source >= row_count
    ):
        raise IndexError("operation row index is outside the accepted snapshot.")
    if after.session_id != before.session_id:
        raise ValueError("before and after must belong to the same session.")
    if after.column_ids != before.column_ids:
        raise ValueError("row operations must preserve stable column identities.")
    if len(after.matrix) != len(before.matrix) or len(after.matrix[0]) != len(before.matrix[0]):
        raise ValueError("row operations must preserve matrix dimensions.")
    if after.accepted_step_id is None or after.accepted_step_id == before.accepted_step_id:
        raise ValueError("after must identify a newly accepted direct operation.")

    expected_matrix = apply_operation(before.matrix, operation, cancellation=cancellation)
    if expected_matrix != after.matrix:
        raise ValueError("after matrix does not equal the accepted exact row operation.")

    expected_row_ids = list(before.row_ids)
    if operation.kind == "swap":
        assert operation.source is not None
        expected_row_ids[operation.target], expected_row_ids[operation.source] = (
            expected_row_ids[operation.source],
            expected_row_ids[operation.target],
        )
    if tuple(expected_row_ids) != after.row_ids:
        raise ValueError("after row IDs do not follow the exact row-operation permutation.")


def evaluate_goal_transition(
    before: AcceptedExactSnapshot,
    plan: GoalPlan,
    operation: RowOperation,
    after: AcceptedExactSnapshot,
    *,
    cancellation: CancellationToken | None = None,
) -> GoalProgress:
    """Validate an accepted exact operation and measure only its current REF goal."""

    token = _check_cancellation_type(cancellation)
    _check_cancel(token)
    accepted_before = _require_snapshot(before)
    _validate_plan_for_snapshot(accepted_before, plan, token)
    if type(operation) is not RowOperation:
        raise TypeError("operation must be a RowOperation.")
    checked_operation = RowOperation(
        operation.kind,
        operation.target,
        operation.source,
        operation.factor,
    )
    accepted_after = _require_snapshot(after)
    _validate_after_snapshot(accepted_before, checked_operation, accepted_after, token)

    # Completion is a descriptive REF/classification state. It was already
    # achieved before this call, so a later operation cannot earn it again,
    # even when the resulting state still has the same classification.
    if plan.kind in _COMPLETION_KINDS:
        next_plan = choose_goal(accepted_after, cancellation=token)
        return GoalProgress(
            "correct-no-progress",
            False,
            "This state already met the REF objective; the operation adds no new REF progress.",
            next_plan,
        )

    objective_met = _objective_satisfied(
        plan.objective,
        accepted_after.matrix,
        accepted_after.row_ids,
        accepted_after.column_ids,
        token,
    )
    next_plan = choose_goal(accepted_after, cancellation=token)
    if objective_met:
        return GoalProgress(
            "correct-progress",
            True,
            "This valid operation met the current REF objective.",
            next_plan,
        )

    if accepted_after.matrix == accepted_before.matrix:
        explanation = "This valid identity operation made no matrix change, so it adds no REF progress."
    else:
        explanation = "This valid operation was accepted, but it did not meet this REF goal; a new goal is selected for the updated state."
    return GoalProgress("correct-no-progress", False, explanation, next_plan)


__all__ = [
    "AcceptedExactSnapshot",
    "ArithmeticEvidence",
    "GoalKind",
    "GoalObjective",
    "GoalPlan",
    "GoalProgress",
    "GoalProgressStatus",
    "PivotPosition",
    "StaleGoalContextError",
    "UnsupportedArithmeticModeError",
    "choose_goal",
    "evaluate_goal_transition",
]
