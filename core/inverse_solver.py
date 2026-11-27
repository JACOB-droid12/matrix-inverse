"""Exact matrix inversion by recorded elementary row operations."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from fractions import Fraction
from typing import TypeAlias

from core.exact_numbers import check_rational_complexity, parse_exact
from core.exact_operations import (
    INVERSE_MATRIX_POLICY,
    RationalMatrix,
    RowOperation,
    freeze_rational_matrix,
)
from core.job_control import CancellationToken
from core.inverse_result import InversePhaseBoundary, InverseSystemResult, RationalVector
from core.learning_records import OperationRecorder, RecordedOperation


InverseInputValue: TypeAlias = str | int | Fraction
InverseMatrixInput: TypeAlias = Iterable[Iterable[InverseInputValue]]
InverseVectorInput: TypeAlias = Iterable[InverseInputValue]
MAX_INVERSE_VARIABLES = 20
MAX_INVERSE_OPERATIONS = 2000
MAX_INVERSE_TRACE_CELLS = 400_000


def _check(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _enter_phase(
    phase: str,
    *,
    cancellation: CancellationToken | None,
    phase_callback: Callable[[str], None] | None,
) -> None:
    _check(cancellation)
    if phase_callback is not None:
        phase_callback(phase)
    _check(cancellation)


def _iter(value: object, label: str) -> Iterator[object]:
    if isinstance(value, (str, bytes, bytearray, Mapping)):
        raise TypeError(f"{label} must be a bounded iterable of exact values.")
    try:
        return iter(value)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a bounded iterable of exact values.") from None


def _parse(value: object) -> Fraction:
    if type(value) is str:
        return parse_exact(value)
    if isinstance(value, bool):
        raise TypeError("Inverse method values cannot be booleans.")
    if type(value) is int:
        return check_rational_complexity(Fraction(value))
    if type(value) is Fraction:
        return check_rational_complexity(value)
    raise TypeError("Inverse method values must be text, integers, or Fraction values.")


def _freeze_square_matrix(
    values: InverseMatrixInput,
    *,
    cancellation: CancellationToken | None,
) -> RationalMatrix:
    rows: list[tuple[Fraction, ...]] = []
    row_iterator = _iter(values, "Coefficient matrix")
    for row_index in range(MAX_INVERSE_VARIABLES + 1):
        _check(cancellation)
        try:
            raw_row = next(row_iterator)
        except StopIteration:
            break
        if row_index >= MAX_INVERSE_VARIABLES:
            raise ValueError("The inverse method supports at most 20 variables.")
        cells: list[Fraction] = []
        cell_iterator = _iter(raw_row, f"Coefficient row {row_index + 1}")
        for column_index in range(MAX_INVERSE_VARIABLES + 1):
            _check(cancellation)
            try:
                raw_value = next(cell_iterator)
            except StopIteration:
                break
            if column_index >= MAX_INVERSE_VARIABLES:
                raise ValueError("The inverse method supports at most 20 coefficient columns.")
            cells.append(_parse(raw_value))
        if not cells:
            raise ValueError("The coefficient matrix must not contain empty rows.")
        if rows and len(cells) != len(rows[0]):
            raise ValueError("Coefficient matrix rows must have the same number of columns.")
        rows.append(tuple(cells))
    if not rows:
        raise ValueError("The coefficient matrix must contain at least one row.")
    if len(rows) != len(rows[0]):
        raise ValueError(
            "The inverse method requires a square coefficient matrix: "
            "the number of equations must equal the number of variables."
        )
    return freeze_rational_matrix(rows, cancellation=cancellation)


def _freeze_vector(
    values: InverseVectorInput,
    *,
    expected_length: int,
    cancellation: CancellationToken | None,
) -> RationalVector:
    vector: list[Fraction] = []
    iterator = _iter(values, "Right-hand side")
    for index in range(expected_length + 1):
        _check(cancellation)
        try:
            raw_value = next(iterator)
        except StopIteration:
            break
        if index >= expected_length:
            raise ValueError("The right-hand side must contain one value per equation.")
        vector.append(_parse(raw_value))
    if len(vector) != expected_length:
        raise ValueError("The right-hand side must contain one value per equation.")
    return tuple(vector)


def _identity(size: int) -> RationalMatrix:
    return tuple(
        tuple(Fraction(int(row == column)) for column in range(size))
        for row in range(size)
    )


def _multiply_matrices(
    left: RationalMatrix,
    right: RationalMatrix,
    *,
    cancellation: CancellationToken | None,
) -> RationalMatrix:
    if not left or not right or len(left[0]) != len(right):
        raise ValueError("Matrix product dimensions do not match.")
    result: list[tuple[Fraction, ...]] = []
    for row_index in range(len(left)):
        _check(cancellation)
        row: list[Fraction] = []
        for column_index in range(len(right[0])):
            _check(cancellation)
            total = Fraction(0)
            for shared_index in range(len(right)):
                _check(cancellation)
                product = check_rational_complexity(
                    left[row_index][shared_index] * right[shared_index][column_index]
                )
                total = check_rational_complexity(total + product)
            row.append(total)
        result.append(tuple(row))
    return tuple(result)


def _multiply_vector(
    matrix: RationalMatrix,
    vector: RationalVector,
    *,
    cancellation: CancellationToken | None,
) -> RationalVector:
    if not matrix or len(matrix[0]) != len(vector):
        raise ValueError("Matrix-vector product dimensions do not match.")
    result: list[Fraction] = []
    for row_index, row in enumerate(matrix):
        _check(cancellation)
        total = Fraction(0)
        for column_index, coefficient in enumerate(row):
            _check(cancellation)
            product = check_rational_complexity(coefficient * vector[column_index])
            total = check_rational_complexity(total + product)
        result.append(total)
    return tuple(result)


def _commit(
    recorder: OperationRecorder,
    operation: RowOperation,
    *,
    pivot: int,
    cancellation: CancellationToken | None,
) -> RecordedOperation:
    _check(cancellation)
    next_count = len(recorder.operations) + 1
    if next_count > MAX_INVERSE_OPERATIONS:
        raise ValueError("The inverse trace exceeded its bounded operation limit.")
    cells = len(recorder.current_matrix) * len(recorder.current_matrix[0])
    if next_count * cells > MAX_INVERSE_TRACE_CELLS:
        raise ValueError("The inverse trace exceeded its bounded snapshot-memory limit.")
    return recorder.commit(
        operation,
        operation_id=f"inverse-operation-{next_count:04d}",
        pivot_row=pivot,
        pivot_col=pivot,
        cancellation=cancellation,
    )


def _solve_inverse(
    coefficient_matrix: InverseMatrixInput,
    right_hand_side: InverseVectorInput,
    *,
    cancellation: CancellationToken | None = None,
    phase_callback: Callable[[str], None] | None = None,
) -> InverseSystemResult:
    """Compute ``A^-1`` using exact row operations on ``[A | I]``.

    Input accepts exact fractions, integers, and strings accepted by
    :func:`core.exact_numbers.parse_exact`. Binary floating-point values are
    rejected. A singular coefficient matrix returns its valid partial trace;
    cancellation and resource errors raise without publishing a result.
    """

    if phase_callback is not None and not callable(phase_callback):
        raise TypeError("phase_callback must be callable or None.")
    _check(cancellation)
    original = _freeze_square_matrix(coefficient_matrix, cancellation=cancellation)
    n = len(original)
    rhs = None if right_hand_side is None else _freeze_vector(right_hand_side, expected_length=n, cancellation=cancellation)
    identity = _identity(n)
    initial = tuple(tuple(original[row]) + tuple(identity[row]) for row in range(n))
    recorder = OperationRecorder(
        initial,
        cancellation=cancellation,
        matrix_policy=INVERSE_MATRIX_POLICY,
    )

    _enter_phase(
        "forward_elimination",
        cancellation=cancellation,
        phase_callback=phase_callback,
    )
    for pivot in range(n):
        _check(cancellation)
        candidate = None
        for row in range(pivot, n):
            _check(cancellation)
            if recorder.current_matrix[row][pivot] != 0:
                candidate = row
                break
        if candidate is None:
            failure = (
                "A nonzero coefficient pivot could not be found in "
                f"column {pivot + 1}; the coefficient matrix is singular."
            )
            boundary = InversePhaseBoundary("singular", len(recorder.operations))
            result = InverseSystemResult(
                original_matrix=original,
                right_hand_side=rhs,
                initial_augmented_matrix=initial,
                operations=recorder.operations,
                phase_boundaries=(boundary,),
                final_transformed_matrix=recorder.current_matrix,
                status="singular",
                failed_pivot_column=pivot,
                failure_reason=failure,
            )
            _check(cancellation)
            return result

        if candidate != pivot:
            _commit(
                recorder,
                RowOperation("swap", target=pivot, source=candidate),
                pivot=pivot,
                cancellation=cancellation,
            )
        pivot_value = recorder.current_matrix[pivot][pivot]
        if pivot_value != 1:
            reciprocal = check_rational_complexity(Fraction(1) / pivot_value)
            _commit(
                recorder,
                RowOperation("scale", target=pivot, factor=reciprocal),
                pivot=pivot,
                cancellation=cancellation,
            )
        if recorder.current_matrix[pivot][pivot] != 1:
            raise ArithmeticError("Inverse pivot normalization did not produce +1.")

        for target in range(pivot + 1, n):
            _check(cancellation)
            entry = recorder.current_matrix[target][pivot]
            if entry == 0:
                continue
            _commit(
                recorder,
                RowOperation("replace", target=target, source=pivot, factor=-entry),
                pivot=pivot,
                cancellation=cancellation,
            )
            if recorder.current_matrix[target][pivot] != 0:
                raise ArithmeticError("Inverse forward elimination failed to clear below a pivot.")

    ref_boundary = InversePhaseBoundary("ref", len(recorder.operations))
    _enter_phase(
        "backward_elimination",
        cancellation=cancellation,
        phase_callback=phase_callback,
    )
    for pivot in range(n - 1, -1, -1):
        _check(cancellation)
        for target in range(pivot - 1, -1, -1):
            _check(cancellation)
            entry = recorder.current_matrix[target][pivot]
            if entry == 0:
                continue
            _commit(
                recorder,
                RowOperation("replace", target=target, source=pivot, factor=-entry),
                pivot=pivot,
                cancellation=cancellation,
            )
            if recorder.current_matrix[target][pivot] != 0:
                raise ArithmeticError("Inverse backward elimination failed to clear above a pivot.")

    rref_boundary = InversePhaseBoundary("rref", len(recorder.operations))
    final_matrix = recorder.current_matrix
    coefficient_block = tuple(tuple(row[:n]) for row in final_matrix)
    if coefficient_block != identity:
        raise ArithmeticError("The inverse row reduction did not produce the identity coefficient block.")
    inverse = tuple(tuple(row[n:]) for row in final_matrix)

    # These are three separate exact products. Cancellation is checked at each
    # cell and each multiply-add, so large verification work remains interruptible.
    _enter_phase(
        "verification_a_inverse",
        cancellation=cancellation,
        phase_callback=phase_callback,
    )
    coefficient_product = _multiply_matrices(
        original, inverse, cancellation=cancellation
    )
    _enter_phase(
        "verification_inverse_a",
        cancellation=cancellation,
        phase_callback=phase_callback,
    )
    reverse_product = _multiply_matrices(
        inverse, original, cancellation=cancellation
    )
    if coefficient_product != identity or reverse_product != identity:
        raise ArithmeticError("Independent inverse products did not both equal identity.")
    solution = original_product = None
    if rhs is not None:
        _enter_phase(
            "verification_inverse_times_b",
            cancellation=cancellation,
            phase_callback=phase_callback,
        )
        solution = _multiply_vector(inverse, rhs, cancellation=cancellation)
        _enter_phase(
            "verification_ax_equals_b",
            cancellation=cancellation,
            phase_callback=phase_callback,
        )
        original_product = _multiply_vector(original, solution, cancellation=cancellation)
        if original_product != rhs:
            raise ArithmeticError("The inverse-times-right-hand-side result failed AX = B verification.")
    _check(cancellation)

    verified_boundary = InversePhaseBoundary("verified", len(recorder.operations))
    result = InverseSystemResult(
        original_matrix=original,
        right_hand_side=rhs,
        initial_augmented_matrix=initial,
        operations=recorder.operations,
        phase_boundaries=(ref_boundary, rref_boundary, verified_boundary),
        final_transformed_matrix=final_matrix,
        status="invertible",
        inverse=inverse,
        coefficient_identity_product=coefficient_product,
        reverse_identity_product=reverse_product,
        solution=solution,
        original_product=original_product,
    )
    _check(cancellation)
    return result


def invert_matrix(coefficient_matrix, *, cancellation=None, phase_callback=None):
    """Invert A and verify both identity products, without a right-hand side."""
    return _solve_inverse(coefficient_matrix, None, cancellation=cancellation, phase_callback=phase_callback)


def solve_inverse_system(coefficient_matrix, right_hand_side, *, cancellation=None, phase_callback=None):
    """Compatible system-solving entry point; a real right-hand side is required."""
    if right_hand_side is None:
        raise TypeError("The system right-hand side is required.")
    return _solve_inverse(coefficient_matrix, right_hand_side, cancellation=cancellation, phase_callback=phase_callback)


__all__ = [
    "invert_matrix",
    "MAX_INVERSE_OPERATIONS",
    "MAX_INVERSE_TRACE_CELLS",
    "MAX_INVERSE_VARIABLES",
    "solve_inverse_system",
]
