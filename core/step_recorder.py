"""Small, dependency-free helpers for recording elementary row operations.

The visual pages can use :class:`Step` objects later without having to know
how a row operation was calculated.  Every step stores complete matrix
snapshots.  A snapshot is copied at the time it is recorded, so changing one
step cannot change the solver's matrix or another step.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable


class NumericalError(ArithmeticError):
    """An elementary row operation produced a non-finite value."""


Matrix = list[list[float]]


def _copy_matrix(matrix: Iterable[Iterable[float]]) -> Matrix:
    """Return a plain nested-list copy without sharing rows or cells."""

    return [list(row) for row in matrix]


def _validate_matrix(matrix: Matrix) -> None:
    """Check that an operation has a rectangular, finite matrix to mutate."""

    if not isinstance(matrix, list) or not matrix:
        raise ValueError("A matrix must contain at least one row.")
    width = len(matrix[0])
    if width == 0:
        raise ValueError("A matrix must contain at least one column.")
    for row_index, row in enumerate(matrix):
        if not isinstance(row, list) or len(row) != width:
            raise ValueError(
                f"Row {row_index + 1} has a different number of columns."
            )
        for value in row:
            if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                raise NumericalError("A row operation requires finite numeric values.")


def _validate_row(matrix: Matrix, row: int) -> None:
    if not isinstance(row, int) or isinstance(row, bool) or not 0 <= row < len(matrix):
        raise IndexError(f"Row index {row!r} is outside the matrix.")


def _changed_cells(before: Matrix, after: Matrix) -> list[tuple[int, int]]:
    """Return exact coordinates whose stored values changed."""

    changed: list[tuple[int, int]] = []
    for row_index, (before_row, after_row) in enumerate(zip(before, after)):
        for column_index, (before_value, after_value) in enumerate(
            zip(before_row, after_row)
        ):
            if before_value != after_value:
                changed.append((row_index, column_index))
    return changed


def _changed_rows(cells: list[tuple[int, int]]) -> list[int]:
    rows: list[int] = []
    for row, _ in cells:
        if row not in rows:
            rows.append(row)
    return rows


@dataclass
class Step:
    """One recorded elementary row operation and its complete matrix state."""

    operation_type: str
    description: str
    matrix_before: Matrix
    matrix_after: Matrix
    pivot_row: int | None = None
    pivot_col: int | None = None
    source_row: int | None = None
    target_row: int | None = None
    factor: float | None = None
    affected_rows: list[int] = field(default_factory=list)
    affected_cells: list[tuple[int, int]] = field(default_factory=list)
    certified_zero_columns: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Copy snapshots and derive changed coordinates when omitted."""

        self.matrix_before = _copy_matrix(self.matrix_before)
        self.matrix_after = _copy_matrix(self.matrix_after)
        cells = _changed_cells(self.matrix_before, self.matrix_after)
        if not self.affected_cells:
            self.affected_cells = cells
        else:
            self.affected_cells = [tuple(cell) for cell in self.affected_cells]
        if not self.affected_rows:
            self.affected_rows = _changed_rows(cells)
        else:
            self.affected_rows = list(self.affected_rows)
        if self.certified_zero_columns:
            if (
                not isinstance(self.target_row, int)
                or isinstance(self.target_row, bool)
                or not 0 <= self.target_row < len(self.matrix_after)
            ):
                raise ValueError(
                    "Certified zero columns need a valid target row in the after-snapshot."
                )
            width = len(self.matrix_after[self.target_row])
            certified: list[int] = []
            for column in self.certified_zero_columns:
                if (
                    not isinstance(column, int)
                    or isinstance(column, bool)
                    or not 0 <= column < width
                ):
                    raise ValueError(
                        f"Certified zero column {column!r} is outside the after-snapshot."
                    )
                if self.matrix_after[self.target_row][column] != 0:
                    raise ValueError(
                        f"Certified zero column {column} is nonzero in the after-snapshot."
                    )
                if column not in certified:
                    certified.append(column)
            self.certified_zero_columns = certified
        else:
            self.certified_zero_columns = []

    @property
    def operation(self) -> str:
        """Alias useful to simple renderers that call the operation its kind."""

        return self.operation_type


class StepRecorder:
    """Collect :class:`Step` objects while a matrix is transformed."""

    def __init__(self, matrix: Iterable[Iterable[float]] | None = None):
        self.steps: list[Step] = []
        self._current_matrix = _copy_matrix(matrix) if matrix is not None else None

    def record(
        self,
        operation_type: str,
        description: str,
        matrix_before: Iterable[Iterable[float]],
        matrix_after: Iterable[Iterable[float]],
        *,
        pivot_row: int | None = None,
        pivot_col: int | None = None,
        source_row: int | None = None,
        target_row: int | None = None,
        factor: float | None = None,
        affected_rows: list[int] | None = None,
        affected_cells: list[tuple[int, int]] | None = None,
        certified_zero_columns: list[int] | None = None,
    ) -> Step:
        """Record a step using independent before/after snapshots."""

        before = _copy_matrix(matrix_before)
        after = _copy_matrix(matrix_after)
        step = Step(
            operation_type=operation_type,
            description=description,
            matrix_before=before,
            matrix_after=after,
            pivot_row=pivot_row,
            pivot_col=pivot_col,
            source_row=source_row,
            target_row=target_row,
            factor=factor,
            affected_rows=[] if affected_rows is None else affected_rows,
            affected_cells=[] if affected_cells is None else affected_cells,
            certified_zero_columns=(
                [] if certified_zero_columns is None else certified_zero_columns
            ),
        )
        self.steps.append(step)
        self._current_matrix = _copy_matrix(after)
        return step

    # ``record_step`` and ``add`` keep the recorder pleasant to use from a
    # future playback page while leaving one clear implementation above.
    record_step = record
    add = record

    @property
    def current_matrix(self) -> Matrix | None:
        return _copy_matrix(self._current_matrix) if self._current_matrix is not None else None


def _record_operation(
    recorder: StepRecorder | None,
    *,
    operation_type: str,
    description: str,
    before: Matrix,
    after: Matrix,
    pivot_row: int | None,
    pivot_col: int | None,
    source_row: int | None,
    target_row: int | None,
    factor: float | None,
    certified_zero_columns: list[int] | None = None,
) -> Step:
    """Build a step for a helper, optionally appending it to a recorder."""

    cells = _changed_cells(before, after)
    if recorder is None:
        return Step(
            operation_type=operation_type,
            description=description,
            matrix_before=before,
            matrix_after=after,
            pivot_row=pivot_row,
            pivot_col=pivot_col,
            source_row=source_row,
            target_row=target_row,
            factor=factor,
            affected_rows=_changed_rows(cells),
            affected_cells=cells,
            certified_zero_columns=(
                [] if certified_zero_columns is None else certified_zero_columns
            ),
        )
    return recorder.record(
        operation_type,
        description,
        before,
        after,
        pivot_row=pivot_row,
        pivot_col=pivot_col,
        source_row=source_row,
        target_row=target_row,
        factor=factor,
        affected_rows=_changed_rows(cells),
        affected_cells=cells,
        certified_zero_columns=certified_zero_columns,
    )


def swap_rows(
    matrix: Matrix,
    source_row: int,
    target_row: int,
    *,
    recorder: StepRecorder | None = None,
    description: str | None = None,
    pivot_row: int | None = None,
    pivot_col: int | None = None,
) -> Step:
    """Swap two rows and return the recorded operation.

    The matrix is changed in place.  The returned step is also appended to
    ``recorder`` when one is supplied.
    """

    _validate_matrix(matrix)
    _validate_row(matrix, source_row)
    _validate_row(matrix, target_row)
    before = _copy_matrix(matrix)
    if source_row != target_row:
        matrix[source_row], matrix[target_row] = matrix[target_row], matrix[source_row]
    after = _copy_matrix(matrix)
    if description is None:
        description = f"Swap R{source_row + 1} and R{target_row + 1}."
    return _record_operation(
        recorder,
        operation_type="swap",
        description=description,
        before=before,
        after=after,
        pivot_row=pivot_row,
        pivot_col=pivot_col,
        source_row=source_row,
        target_row=target_row,
        factor=None,
    )


def replace_row(
    matrix: Matrix,
    target_row: int,
    source_row: int,
    factor: float,
    *,
    recorder: StepRecorder | None = None,
    description: str | None = None,
    pivot_row: int | None = None,
    pivot_col: int | None = None,
    zero_column: int | None = None,
    certified_zero_columns: Iterable[int] = (),
) -> Step:
    """Replace ``target`` with ``target + factor * source`` in place.

    ``zero_column`` is used by elimination when arithmetic leaves a tiny
    residual in the cell known to be eliminated. ``certified_zero_columns``
    may list additional cells independently proven exactly zero by a bounded
    exact-input shadow calculation. The columns are stored on the step so a
    replay can reproduce the same snapshot. Other small values remain visible.
    """

    _validate_matrix(matrix)
    _validate_row(matrix, target_row)
    _validate_row(matrix, source_row)
    try:
        factor = float(factor)
    except (TypeError, ValueError):
        raise ValueError("The row replacement factor must be numeric.") from None
    if not math.isfinite(factor):
        raise NumericalError("The row replacement factor must be finite.")
    before = _copy_matrix(matrix)
    if target_row == source_row:
        raise ValueError("A row replacement needs different source and target rows.")
    candidate = [
        value + factor * source_value
        for value, source_value in zip(matrix[target_row], matrix[source_row])
    ]
    if any(not math.isfinite(value) for value in candidate):
        raise NumericalError("The row replacement produced a non-finite value.")
    if zero_column is not None:
        if not isinstance(zero_column, int) or not 0 <= zero_column < len(candidate):
            raise IndexError(f"Column index {zero_column!r} is outside the matrix.")
        candidate[zero_column] = 0.0
    certified: list[int] = []
    for column in certified_zero_columns:
        if (
            not isinstance(column, int)
            or isinstance(column, bool)
            or not 0 <= column < len(candidate)
        ):
            raise IndexError(f"Certified zero column {column!r} is outside the matrix.")
        if column not in certified:
            certified.append(column)
            candidate[column] = 0.0
    matrix[target_row][:] = candidate
    after = _copy_matrix(matrix)
    if description is None:
        description = (
            f"Replace R{target_row + 1} with R{target_row + 1} "
            f"+ ({factor:g})R{source_row + 1}."
        )
    return _record_operation(
        recorder,
        operation_type="replace",
        description=description,
        before=before,
        after=after,
        pivot_row=pivot_row,
        pivot_col=pivot_col,
        source_row=source_row,
        target_row=target_row,
        factor=factor,
        certified_zero_columns=certified,
    )


def scale_row(
    matrix: Matrix,
    target_row: int,
    factor: float,
    *,
    recorder: StepRecorder | None = None,
    description: str | None = None,
    pivot_row: int | None = None,
    pivot_col: int | None = None,
) -> Step:
    """Multiply an entire row by a nonzero factor, including its constant."""

    _validate_matrix(matrix)
    _validate_row(matrix, target_row)
    try:
        factor = float(factor)
    except (TypeError, ValueError):
        raise ValueError("The row scaling factor must be numeric.") from None
    if factor == 0.0:
        raise ValueError("A row scaling factor cannot be zero.")
    if not math.isfinite(factor):
        raise NumericalError("The row scaling factor must be finite.")
    before = _copy_matrix(matrix)
    candidate = [value * factor for value in matrix[target_row]]
    if any(not math.isfinite(value) for value in candidate):
        raise NumericalError("The row scaling produced a non-finite value.")
    matrix[target_row][:] = candidate
    after = _copy_matrix(matrix)
    if description is None:
        description = f"Scale R{target_row + 1} by ({factor:g})."
    return _record_operation(
        recorder,
        operation_type="scale",
        description=description,
        before=before,
        after=after,
        pivot_row=pivot_row,
        pivot_col=pivot_col,
        source_row=None,
        target_row=target_row,
        factor=factor,
    )


def divide_row(
    matrix: Matrix,
    target_row: int,
    divisor: float,
    *,
    recorder: StepRecorder | None = None,
    description: str | None = None,
    pivot_row: int | None = None,
    pivot_col: int | None = None,
) -> Step:
    """Divide an entire row by a finite, nonzero divisor.

    Keeping the divisor avoids first forming ``1 / divisor``; that reciprocal
    can overflow for valid subnormal divisors even when the final row is
    representable.  Nonzero-to-zero underflow is rejected because it would
    silently change an equation.
    """

    _validate_matrix(matrix)
    _validate_row(matrix, target_row)
    try:
        divisor = float(divisor)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("The row division value must be numeric.") from None
    if divisor == 0.0:
        raise ValueError("A row division value cannot be zero.")
    if not math.isfinite(divisor):
        raise NumericalError("The row division value must be finite.")
    before = _copy_matrix(matrix)
    try:
        candidate = [value / divisor for value in matrix[target_row]]
    except (OverflowError, ZeroDivisionError):
        raise NumericalError("The row division could not be represented finitely.") from None
    if any(not math.isfinite(value) for value in candidate):
        raise NumericalError("The row division produced a non-finite value.")
    if any(before[target_row][column] != 0.0 and value == 0.0 for column, value in enumerate(candidate)):
        raise NumericalError(
            "Row normalization underflowed a nonzero value to zero; rescale the submitted equation."
        )
    matrix[target_row][:] = candidate
    after = _copy_matrix(matrix)
    if description is None:
        description = f"Divide R{target_row + 1} by ({divisor:g})."
    return _record_operation(
        recorder,
        operation_type="divide",
        description=description,
        before=before,
        after=after,
        pivot_row=pivot_row,
        pivot_col=pivot_col,
        source_row=None,
        target_row=target_row,
        factor=divisor,
    )


__all__ = [
    "Matrix",
    "NumericalError",
    "Step",
    "StepRecorder",
    "divide_row",
    "replace_row",
    "scale_row",
    "swap_rows",
]
