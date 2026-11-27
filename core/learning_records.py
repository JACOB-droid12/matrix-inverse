"""Immutable exact operation records and adapters for approximate legacy steps."""

from __future__ import annotations

import math
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from threading import Lock
from typing import Literal, TypeAlias

from core.exact_operations import (
    DEFAULT_MATRIX_POLICY,
    MatrixValidationPolicy,
    RationalMatrix,
    RowOperation,
    apply_operation,
    freeze_rational_matrix,
)
from core.job_control import CancellationToken
from core.step_recorder import Step


MAX_OPERATION_ID_LENGTH = 128
ApproximateValue: TypeAlias = int | float
ApproximateMatrix: TypeAlias = tuple[tuple[ApproximateValue, ...], ...]
FactorSemantics: TypeAlias = Literal["none", "multiplier", "divisor", "opaque"]


def _check_cancel(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _validate_operation_id(value: object) -> str:
    if type(value) is not str:
        raise TypeError("An operation ID must be text.")
    if not value.strip():
        raise ValueError("An operation ID must not be blank.")
    if len(value) > MAX_OPERATION_ID_LENGTH:
        raise ValueError(
            f"An operation ID may contain at most {MAX_OPERATION_ID_LENGTH} characters."
        )
    return value


def _validate_optional_index(name: str, value: object, upper_bound: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer index or None.")
    if not 0 <= value < upper_bound:
        raise IndexError(f"{name} {value!r} is outside the recorded matrix.")
    return value


@dataclass(frozen=True, slots=True, init=False)
class RecordedOperation:
    """One validated exact transition with immutable, derived change metadata."""

    operation_id: str
    operation: RowOperation
    matrix_before: RationalMatrix
    matrix_after: RationalMatrix
    affected_cells: tuple[tuple[int, int], ...]
    affected_rows: tuple[int, ...]
    pivot_row: int | None
    pivot_col: int | None
    matrix_policy: MatrixValidationPolicy

    def __init__(
        self,
        *,
        operation_id: str,
        operation: RowOperation,
        matrix_before: Iterable[Iterable[Fraction]],
        matrix_after: Iterable[Iterable[Fraction]],
        pivot_row: int | None = None,
        pivot_col: int | None = None,
        cancellation: CancellationToken | None = None,
        matrix_policy: MatrixValidationPolicy = DEFAULT_MATRIX_POLICY,
    ) -> None:
        stable_id = _validate_operation_id(operation_id)
        if not isinstance(operation, RowOperation):
            raise TypeError("A recorded exact operation needs a RowOperation.")
        if type(matrix_policy) is not MatrixValidationPolicy:
            raise TypeError("matrix_policy must be a MatrixValidationPolicy.")
        before = freeze_rational_matrix(
            matrix_before, cancellation=cancellation, policy=matrix_policy
        )
        after = freeze_rational_matrix(
            matrix_after, cancellation=cancellation, policy=matrix_policy
        )
        if len(before) != len(after) or len(before[0]) != len(after[0]):
            raise ValueError("An operation record needs matching before and after dimensions.")

        expected = apply_operation(
            before, operation, cancellation=cancellation, policy=matrix_policy
        )
        if expected != after:
            raise ValueError("The recorded after-snapshot does not match its row operation.")

        checked_pivot_row = _validate_optional_index("pivot row", pivot_row, len(before))
        checked_pivot_col = _validate_optional_index("pivot column", pivot_col, len(before[0]))
        _check_cancel(cancellation)

        changed_cells = tuple(
            (row_index, column_index)
            for row_index, (before_row, after_row) in enumerate(zip(before, after))
            for column_index, (before_value, after_value) in enumerate(zip(before_row, after_row))
            if before_value != after_value
        )
        changed_rows = tuple(dict.fromkeys(row for row, _column in changed_cells))

        object.__setattr__(self, "operation_id", stable_id)
        object.__setattr__(self, "operation", operation)
        object.__setattr__(self, "matrix_before", before)
        object.__setattr__(self, "matrix_after", after)
        object.__setattr__(self, "affected_cells", changed_cells)
        object.__setattr__(self, "affected_rows", changed_rows)
        object.__setattr__(self, "pivot_row", checked_pivot_row)
        object.__setattr__(self, "pivot_col", checked_pivot_col)
        object.__setattr__(self, "matrix_policy", matrix_policy)

    @property
    def id(self) -> str:
        """Common presentation-protocol alias for the stable operation ID."""

        return self.operation_id


class OperationRecorder:
    """Preview pure operations and atomically publish validated exact records."""

    def __init__(
        self,
        matrix: Iterable[Iterable[Fraction]],
        *,
        cancellation: CancellationToken | None = None,
        matrix_policy: MatrixValidationPolicy = DEFAULT_MATRIX_POLICY,
    ) -> None:
        if type(matrix_policy) is not MatrixValidationPolicy:
            raise TypeError("matrix_policy must be a MatrixValidationPolicy.")
        initial = freeze_rational_matrix(
            matrix, cancellation=cancellation, policy=matrix_policy
        )
        self._matrix_policy = matrix_policy
        self._state: tuple[RationalMatrix, tuple[RecordedOperation, ...]] = (initial, ())
        self._lock = Lock()

    @property
    def current_matrix(self) -> RationalMatrix:
        return self._state[0]

    @property
    def operations(self) -> tuple[RecordedOperation, ...]:
        return self._state[1]

    @property
    def matrix_policy(self) -> MatrixValidationPolicy:
        return self._matrix_policy

    def preview(
        self,
        operation: RowOperation,
        *,
        cancellation: CancellationToken | None = None,
    ) -> RationalMatrix:
        """Compute the next matrix without changing recorder state."""

        _check_cancel(cancellation)
        with self._lock:
            current = self._state[0]
            return apply_operation(
                current,
                operation,
                cancellation=cancellation,
                policy=self._matrix_policy,
            )

    def commit(
        self,
        operation: RowOperation,
        *,
        operation_id: str | None = None,
        pivot_row: int | None = None,
        pivot_col: int | None = None,
        cancellation: CancellationToken | None = None,
    ) -> RecordedOperation:
        """Publish a record only after the complete transition has validated."""

        _check_cancel(cancellation)
        supplied_id = _validate_operation_id(operation_id) if operation_id is not None else None
        with self._lock:
            _check_cancel(cancellation)
            before, history = self._state
            if supplied_id is not None and any(
                record.operation_id == supplied_id for record in history
            ):
                raise ValueError(f"Operation ID {supplied_id!r} is already recorded.")

            after = apply_operation(
                before,
                operation,
                cancellation=cancellation,
                policy=self._matrix_policy,
            )
            stable_id = supplied_id if supplied_id is not None else str(uuid.uuid4())
            if any(record.operation_id == stable_id for record in history):
                raise ValueError(f"Operation ID {stable_id!r} is already recorded.")
            record = RecordedOperation(
                operation_id=stable_id,
                operation=operation,
                matrix_before=before,
                matrix_after=after,
                pivot_row=pivot_row,
                pivot_col=pivot_col,
                cancellation=cancellation,
                matrix_policy=self._matrix_policy,
            )
            next_state = (record.matrix_after, history + (record,))

            # The state tuple is the single publication point. Cancellation or
            # validation failures above leave both matrix and history untouched.
            _check_cancel(cancellation)
            self._state = next_state
            return record


def _approximate_iterator(value: object, label: str) -> Iterator[object]:
    if isinstance(value, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a matrix of finite numeric values.")
    try:
        return iter(value)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a matrix of finite numeric values.") from None


def _freeze_approximate_matrix(matrix: object, label: str) -> ApproximateMatrix:
    """Copy legacy numeric snapshots without imposing exact-matrix limits."""

    rows: list[tuple[ApproximateValue, ...]] = []
    width: int | None = None
    for row_index, raw_row in enumerate(_approximate_iterator(matrix, label)):
        cells: list[ApproximateValue] = []
        for value in _approximate_iterator(raw_row, f"{label} row {row_index + 1}"):
            if type(value) not in (int, float):
                raise TypeError(f"{label} cells must remain integers or floats.")
            if type(value) is float and not math.isfinite(value):
                raise ValueError(f"{label} cells must be finite.")
            cells.append(value)
        if not cells:
            raise ValueError(f"{label} rows must contain at least one column.")
        if width is None:
            width = len(cells)
        elif len(cells) != width:
            raise ValueError(f"{label} must be rectangular.")
        rows.append(tuple(cells))
    if not rows:
        raise ValueError(f"{label} must contain at least one row.")
    return tuple(rows)


def _step_index(name: str, value: object, bound: int) -> int | None:
    return _validate_optional_index(name, value, bound)


def _factor_semantics(operation_type: str, factor: object) -> FactorSemantics:
    if factor is None:
        return "none"
    if operation_type == "divide":
        return "divisor"
    if operation_type in {"scale", "replace"}:
        return "multiplier"
    return "opaque"


@dataclass(frozen=True, slots=True)
class ApproximateStepMetadata:
    """Read-only presentation metadata copied from a legacy float ``Step``."""

    id: str
    kind: str
    description: str
    matrix_before: ApproximateMatrix
    matrix_after: ApproximateMatrix
    pivot_row: int | None
    pivot_col: int | None
    source_row: int | None
    target_row: int | None
    factor: ApproximateValue | None
    factor_semantics: FactorSemantics
    affected_rows: tuple[int, ...]
    affected_cells: tuple[tuple[int, int], ...]
    certified_zero_columns: tuple[int, ...]
    mode: Literal["approximate"] = "approximate"


def adapt_approximate_step(step: Step, *, step_id: str) -> ApproximateStepMetadata:
    """Adapt a float ``Step`` for shared rendering while requiring stable ID ownership.

    The adapter copies finite integer/float facts as-is. In particular, legacy
    ``divide`` factors remain divisors and are never converted to reciprocals.
    The trusted result or session that owns the step supplies ``step_id``.
    """

    stable_id = _validate_operation_id(step_id)
    if not isinstance(step, Step):
        raise TypeError("The approximate adapter requires a legacy Step.")
    if type(step.operation_type) is not str or not step.operation_type:
        raise ValueError("A legacy Step needs a nonempty operation type.")
    if type(step.description) is not str:
        raise TypeError("A legacy Step description must be text.")

    before = _freeze_approximate_matrix(step.matrix_before, "Approximate before-snapshot")
    after = _freeze_approximate_matrix(step.matrix_after, "Approximate after-snapshot")
    if len(before) != len(after) or len(before[0]) != len(after[0]):
        raise ValueError("Approximate before and after snapshots need matching dimensions.")

    rows, columns = len(before), len(before[0])
    pivot_row = _step_index("pivot row", step.pivot_row, rows)
    pivot_col = _step_index("pivot column", step.pivot_col, columns)
    source_row = _step_index("source row", step.source_row, rows)
    target_row = _step_index("target row", step.target_row, rows)
    factor = step.factor
    if factor is not None:
        if type(factor) not in (int, float):
            raise TypeError("A legacy Step factor must remain an integer, float, or None.")
        if type(factor) is float and not math.isfinite(factor):
            raise ValueError("A legacy Step factor must be finite.")

    affected_rows: list[int] = []
    for row in step.affected_rows:
        checked_row = _step_index("affected row", row, rows)
        assert checked_row is not None
        affected_rows.append(checked_row)

    affected_cells: list[tuple[int, int]] = []
    for cell in step.affected_cells:
        if not isinstance(cell, (tuple, list)) or len(cell) != 2:
            raise ValueError("A legacy affected cell must be a row/column pair.")
        row = _step_index("affected-cell row", cell[0], rows)
        column = _step_index("affected-cell column", cell[1], columns)
        assert row is not None and column is not None
        affected_cells.append((row, column))

    certified_columns: list[int] = []
    if step.certified_zero_columns:
        if target_row is None:
            raise ValueError("Certified zero columns need a valid target row.")
        for column in step.certified_zero_columns:
            checked_column = _step_index("certified zero column", column, columns)
            assert checked_column is not None
            if after[target_row][checked_column] != 0:
                raise ValueError("A certified zero column is nonzero in the after-snapshot.")
            if checked_column not in certified_columns:
                certified_columns.append(checked_column)

    return ApproximateStepMetadata(
        id=stable_id,
        kind=step.operation_type,
        description=step.description,
        matrix_before=before,
        matrix_after=after,
        pivot_row=pivot_row,
        pivot_col=pivot_col,
        source_row=source_row,
        target_row=target_row,
        factor=factor,
        factor_semantics=_factor_semantics(step.operation_type, factor),
        affected_rows=tuple(affected_rows),
        affected_cells=tuple(affected_cells),
        certified_zero_columns=tuple(certified_columns),
    )


__all__ = [
    "ApproximateMatrix",
    "ApproximateStepMetadata",
    "ApproximateValue",
    "FactorSemantics",
    "MAX_OPERATION_ID_LENGTH",
    "OperationRecorder",
    "RecordedOperation",
    "adapt_approximate_step",
]
