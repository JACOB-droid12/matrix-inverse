"""Immutable, bounded rational row operations for exact learning records."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal, TypeAlias

from core.exact_numbers import check_rational_complexity
from core.job_control import CancellationToken


OperationKind: TypeAlias = Literal["swap", "scale", "replace"]
RationalMatrix: TypeAlias = tuple[tuple[Fraction, ...], ...]
MAX_EXACT_MATRIX_ROWS = 20
MAX_EXACT_MATRIX_COLUMNS = 21
MAX_INVERSE_MATRIX_COLUMNS = 40


@dataclass(frozen=True, slots=True)
class MatrixValidationPolicy:
    """Explicit bounds for exact matrices and an optional augmented shape."""

    name: str
    max_rows: int
    max_columns: int
    square_augmented: bool = False

    def __post_init__(self) -> None:
        if type(self.name) is not str or not self.name.strip():
            raise ValueError("A matrix policy needs a nonblank name.")
        for label, value in (("max_rows", self.max_rows), ("max_columns", self.max_columns)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{label} must be a positive integer.")
        if self.max_rows > MAX_EXACT_MATRIX_ROWS:
            raise ValueError(f"Exact matrix policies cannot exceed {MAX_EXACT_MATRIX_ROWS} rows.")
        if self.max_columns > MAX_INVERSE_MATRIX_COLUMNS:
            raise ValueError(f"Exact matrix policies cannot exceed {MAX_INVERSE_MATRIX_COLUMNS} columns.")
        if type(self.square_augmented) is not bool:
            raise TypeError("square_augmented must be a boolean.")

    def validate_shape(self, rows: int, columns: int) -> None:
        if self.square_augmented and columns != 2 * rows:
            raise ValueError(
                "An inverse-operation matrix must contain n rows and exactly 2n columns."
            )


DEFAULT_MATRIX_POLICY = MatrixValidationPolicy(
    "gaussian", MAX_EXACT_MATRIX_ROWS, MAX_EXACT_MATRIX_COLUMNS
)
INVERSE_MATRIX_POLICY = MatrixValidationPolicy(
    "matrix_inverse", MAX_EXACT_MATRIX_ROWS, MAX_INVERSE_MATRIX_COLUMNS, True
)


def _check_cancel(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _validate_row_index(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer row index.")
    if value < 0:
        raise ValueError(f"{name} must be a nonnegative row index.")
    return value


def _iter_bounded(value: object, label: str) -> Iterator[object]:
    if isinstance(value, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be an iterable of rational values.")
    try:
        return iter(value)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be an iterable of rational values.") from None


@dataclass(frozen=True, slots=True)
class RowOperation:
    """One exact elementary row operation using zero-based row indices.

    ``scale`` and ``replace`` factors are multipliers. Row division is not an
    exact operation kind; callers express division by its exact reciprocal.
    """

    kind: OperationKind
    target: int
    source: int | None = None
    factor: Fraction | None = None

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in {"swap", "scale", "replace"}:
            raise ValueError("An exact row operation must be swap, scale, or replace.")
        _validate_row_index("target", self.target)

        if self.kind == "swap":
            source = _validate_row_index("source", self.source)
            if self.target == source:
                raise ValueError("A row swap needs two distinct rows.")
            if self.factor is not None:
                raise ValueError("A row swap does not take a factor.")
        elif self.kind == "scale":
            if self.source is not None:
                raise ValueError("A row scale does not take a source row.")
            factor = self._validated_factor()
            if factor == 0:
                raise ValueError("A row scaling factor cannot be zero.")
        else:
            source = _validate_row_index("source", self.source)
            if self.target == source:
                raise ValueError("A row replacement needs different source and target rows.")
            self._validated_factor()

    def _validated_factor(self) -> Fraction:
        if type(self.factor) is not Fraction:
            raise TypeError("An exact row-operation factor must be a Fraction.")
        return check_rational_complexity(self.factor)


def freeze_rational_matrix(
    matrix: Iterable[Iterable[Fraction]],
    *,
    cancellation: CancellationToken | None = None,
    policy: MatrixValidationPolicy = DEFAULT_MATRIX_POLICY,
) -> RationalMatrix:
    """Copy a bounded rectangular Fraction matrix into immutable tuples.

    The default remains the original Gaussian 20 by 21 bound. The inverse
    engine opts into the separate n by 2n policy explicitly.
    """

    _check_cancel(cancellation)
    if type(policy) is not MatrixValidationPolicy:
        raise TypeError("policy must be a MatrixValidationPolicy.")
    rows_iterator = _iter_bounded(matrix, "Matrix")
    rows: list[tuple[Fraction, ...]] = []
    width: int | None = None

    for row_index in range(policy.max_rows + 1):
        _check_cancel(cancellation)
        try:
            raw_row = next(rows_iterator)
        except StopIteration:
            break
        if row_index >= policy.max_rows:
            raise ValueError(
                f"An exact matrix may contain at most {policy.max_rows} rows."
            )

        cells_iterator = _iter_bounded(raw_row, f"Matrix row {row_index + 1}")
        row: list[Fraction] = []
        for column_index in range(policy.max_columns + 1):
            _check_cancel(cancellation)
            try:
                value = next(cells_iterator)
            except StopIteration:
                break
            if column_index >= policy.max_columns:
                raise ValueError(
                    "An exact matrix may contain at most "
                    f"{policy.max_columns} columns."
                )
            if type(value) is not Fraction:
                raise TypeError("Every exact matrix cell must be a Fraction.")
            row.append(check_rational_complexity(value))

        if not row:
            raise ValueError("An exact matrix must contain at least one column.")
        if width is None:
            width = len(row)
        elif len(row) != width:
            raise ValueError("An exact matrix must be rectangular.")
        rows.append(tuple(row))

    if not rows:
        raise ValueError("An exact matrix must contain at least one row.")
    assert width is not None
    policy.validate_shape(len(rows), width)
    _check_cancel(cancellation)
    return tuple(rows)


def _validate_operation_rows(matrix: RationalMatrix, operation: RowOperation) -> None:
    if not isinstance(operation, RowOperation):
        raise TypeError("operation must be a RowOperation.")
    if operation.target >= len(matrix):
        raise IndexError(f"Target row {operation.target!r} is outside the matrix.")
    if operation.source is not None and operation.source >= len(matrix):
        raise IndexError(f"Source row {operation.source!r} is outside the matrix.")
    if operation.factor is not None:
        check_rational_complexity(operation.factor)


def apply_operation(
    matrix: Iterable[Iterable[Fraction]],
    operation: RowOperation,
    *,
    cancellation: CancellationToken | None = None,
    policy: MatrixValidationPolicy = DEFAULT_MATRIX_POLICY,
) -> RationalMatrix:
    """Apply an operation without changing its source and return fresh tuples."""

    _check_cancel(cancellation)
    before = freeze_rational_matrix(matrix, cancellation=cancellation, policy=policy)
    _validate_operation_rows(before, operation)

    candidate: list[list[Fraction]] = []
    for row in before:
        _check_cancel(cancellation)
        candidate_row: list[Fraction] = []
        for value in row:
            _check_cancel(cancellation)
            candidate_row.append(value)
        candidate.append(candidate_row)

    target = operation.target
    if operation.kind == "swap":
        assert operation.source is not None
        _check_cancel(cancellation)
        candidate[target], candidate[operation.source] = (
            candidate[operation.source],
            candidate[target],
        )
    elif operation.kind == "scale":
        assert operation.factor is not None
        factor = check_rational_complexity(operation.factor)
        _check_cancel(cancellation)
        for column, value in enumerate(candidate[target]):
            _check_cancel(cancellation)
            product = check_rational_complexity(value * factor)
            candidate[target][column] = product
    else:
        assert operation.source is not None and operation.factor is not None
        factor = check_rational_complexity(operation.factor)
        source = candidate[operation.source]
        target_values = candidate[target]
        _check_cancel(cancellation)
        for column, source_value in enumerate(source):
            _check_cancel(cancellation)
            product = check_rational_complexity(source_value * factor)
            result = check_rational_complexity(target_values[column] + product)
            target_values[column] = result

    return freeze_rational_matrix(candidate, cancellation=cancellation, policy=policy)


__all__ = [
    "DEFAULT_MATRIX_POLICY",
    "INVERSE_MATRIX_POLICY",
    "MAX_EXACT_MATRIX_COLUMNS",
    "MAX_EXACT_MATRIX_ROWS",
    "MAX_INVERSE_MATRIX_COLUMNS",
    "MatrixValidationPolicy",
    "OperationKind",
    "RationalMatrix",
    "RowOperation",
    "apply_operation",
    "freeze_rational_matrix",
]
