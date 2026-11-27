"""Manual, scale-aware Gaussian elimination for augmented matrices."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Iterable

from core.job_control import CancellationToken
from core.matrix_model import has_exact_decimal_inputs, parse_matrix
from core.numerical_policy import (
    DEFAULT_NUMERICAL_POLICY,
    NumericalPolicy,
    NumericalWarning,
)
from core.step_recorder import (
    Matrix,
    NumericalError,
    Step,
    StepRecorder,
    divide_row,
    replace_row,
    scale_row,
    swap_rows,
)


# Compatibility alias for older callers.  New decisions use the policy stored
# on each elimination result and the row-specific reference scales.
EPSILON = DEFAULT_NUMERICAL_POLICY.relative_rank_tolerance


def _copy_and_validate_matrix(values: Iterable[Iterable[object]]) -> Matrix:
    """Parse the editable input into an independent finite matrix."""

    return parse_matrix(values)


def find_pivot(
    matrix: Matrix,
    start_row: int,
    column: int,
    *,
    epsilon: float = EPSILON,
    cancellation: CancellationToken | None = None,
) -> int | None:
    """Compatibility helper using an absolute threshold.

    The solver itself uses row-specific relative tolerances.  This public
    helper keeps its historical standalone behavior for callers that ask a
    direct absolute-threshold pivot question.
    """

    if cancellation is not None:
        cancellation.check()
    if not matrix:
        return None
    if not isinstance(start_row, int) or not 0 <= start_row <= len(matrix):
        raise IndexError(f"Row index {start_row!r} is outside the matrix.")
    if not isinstance(column, int) or not 0 <= column < len(matrix[0]):
        raise IndexError(f"Column index {column!r} is outside the matrix.")
    try:
        epsilon = float(epsilon)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Pivot tolerance must be numeric.") from None
    if not math.isfinite(epsilon) or epsilon < 0.0:
        raise ValueError("Pivot tolerance must be a finite nonnegative number.")

    best_row: int | None = None
    best_magnitude = epsilon
    for row_index in range(start_row, len(matrix)):
        if cancellation is not None:
            cancellation.check()
        try:
            value = float(matrix[row_index][column])
        except (TypeError, ValueError, OverflowError):
            raise NumericalError("Pivot search requires numeric values.") from None
        if not math.isfinite(value):
            raise NumericalError("Pivot search requires finite values.")
        magnitude = abs(value)
        if magnitude > best_magnitude:
            best_magnitude = magnitude
            best_row = row_index
    return best_row


@dataclass
class EliminationResult:
    """Submitted input, echelon form, row operations, and numerical metadata."""

    original_matrix: Matrix
    ref_matrix: Matrix
    steps: list[Step]
    pivot_positions: list[tuple[int, int]]
    equation_count: int
    variable_count: int
    policy: NumericalPolicy = DEFAULT_NUMERICAL_POLICY
    coefficient_reference_scales: list[float] = field(default_factory=list)
    rhs_reference_scales: list[float] = field(default_factory=list)
    rank_uncertain: bool = False
    numerical_warnings: list[NumericalWarning] = field(default_factory=list)
    input_precision: str = "approximate floating-point input"
    submitted_matrix: list[list[object]] | None = None

    def __post_init__(self) -> None:
        self.original_matrix = [list(row) for row in self.original_matrix]
        self.ref_matrix = [list(row) for row in self.ref_matrix]
        self.steps = list(self.steps)
        self.pivot_positions = [tuple(item) for item in self.pivot_positions]
        self.coefficient_reference_scales = list(self.coefficient_reference_scales)
        self.rhs_reference_scales = list(self.rhs_reference_scales)
        self.numerical_warnings = list(self.numerical_warnings)
        if self.submitted_matrix is not None:
            self.submitted_matrix = [list(row) for row in self.submitted_matrix]
        if not isinstance(self.policy, NumericalPolicy):
            raise TypeError("policy must be a NumericalPolicy.")

    @property
    def coefficient_pivots(self) -> list[tuple[int, int]]:
        """Pivot coordinates in coefficient columns only."""

        return [
            (row, column)
            for row, column in self.pivot_positions
            if column < self.variable_count
        ]

    @property
    def pivot_columns(self) -> list[int]:
        """Coefficient pivot columns in encounter order."""

        return [column for _, column in self.coefficient_pivots]

    @property
    def uncertain(self) -> bool:
        """Alias for the independent tolerance-uncertainty flag."""

        return self.rank_uncertain


def _finite_scale(value: float, label: str) -> float:
    if not math.isfinite(value) or value < 0.0:
        raise NumericalError(f"{label} became non-finite during elimination.")
    return value


def _divide_scale(value: float, divisor: float, label: str) -> float:
    """Adjust a row's comparison scale without losing its representation."""

    try:
        divided = value / abs(divisor)
    except (OverflowError, ZeroDivisionError):
        raise NumericalError(f"{label} could not be represented during normalization.") from None
    if value != 0.0 and divided == 0.0:
        raise NumericalError(f"{label} underflowed during normalization.")
    return _finite_scale(divided, label)


def _exact_shadow_matrix(
    submitted: list[list[object]],
    variable_count: int,
    *,
    cancellation: CancellationToken | None = None,
) -> list[list[Fraction]] | None:
    """Build a bounded exact-input shadow used only to certify zero cells."""

    if not has_exact_decimal_inputs(submitted):
        return None
    if (
        len(submitted) > 20
        or variable_count > 20
        or any(len(str(value)) > 256 for row in submitted for value in row)
    ):
        return None
    try:
        shadow: list[list[Fraction]] = []
        for row in submitted:
            if cancellation is not None:
                cancellation.check()
            exact_row: list[Fraction] = []
            for value in row:
                if cancellation is not None:
                    cancellation.check()
                exact_row.append(Fraction(Decimal(str(value).strip())))
            shadow.append(exact_row)
        return shadow
    except (ArithmeticError, ValueError):
        return None


def _propagated_scale(target: float, factor: float, source: float, label: str) -> float:
    """Propagate a magnitude reference scale without hiding overflow."""

    try:
        contribution = abs(factor) * source
        value = math.fsum((target, contribution))
    except (OverflowError, ValueError):
        raise NumericalError(f"{label} overflowed during elimination.") from None
    return _finite_scale(value, label)


def _append_warning(
    warnings: list[NumericalWarning],
    *,
    code: str,
    message: str,
    row: int,
    column: int | None,
) -> None:
    if not any(item.code == code and item.row == row and item.column == column for item in warnings):
        warnings.append(NumericalWarning(code, message, row=row, column=column))


def _warn_ignored_value(
    warnings: list[NumericalWarning], row: int, column: int | None, *, rhs: bool = False
) -> None:
    if rhs:
        _append_warning(
            warnings,
            code="tolerance_rhs_ignored",
            message=(
                "A nonzero right-hand-side value was treated as zero relative to its "
                "propagated scale; the classification depends on numerical tolerance."
            ),
            row=row,
            column=column,
        )
    else:
        _append_warning(
            warnings,
            code="tolerance_coefficient_ignored",
            message=(
                "A nonzero coefficient was treated as zero relative to its row scale; "
                "the rank and classification depend on numerical tolerance."
            ),
            row=row,
            column=column,
        )


def gaussian_elimination(
    matrix: Iterable[Iterable[object]],
    *,
    policy: NumericalPolicy = DEFAULT_NUMERICAL_POLICY,
    cancellation: CancellationToken | None = None,
) -> EliminationResult:
    """Use classroom row operations to build a tolerance-aware echelon form.

    Coefficient pivots are selected from the first usable row in input order,
    normalized to one, then cleared below.  Original rows are preserved until
    a recorded pivot operation changes them.  Exact coefficient-zero rows are
    completed in the augmented constant column after coefficient elimination.
    """

    if cancellation is not None:
        cancellation.check()
    if not isinstance(policy, NumericalPolicy):
        raise TypeError("policy must be a NumericalPolicy.")
    submitted = [list(row) for row in matrix]
    original = _copy_and_validate_matrix(submitted)
    input_precision = (
        "exact decimal or integer input"
        if has_exact_decimal_inputs(submitted)
        else "approximate floating-point input"
    )
    working = [row[:] for row in original]
    equation_count = len(working)
    variable_count = len(working[0]) - 1
    recorder = StepRecorder(original)
    warnings: list[NumericalWarning] = []
    exact_shadow = _exact_shadow_matrix(
        submitted, variable_count, cancellation=cancellation
    )

    coefficient_scales = [
        max((abs(value) for value in row[:variable_count]), default=0.0)
        for row in working
    ]
    rhs_scales = [abs(row[variable_count]) for row in working]

    def swap_rows_with_scales(
        source_row: int,
        target_row: int,
        *,
        description: str,
        pivot_row: int | None = None,
        pivot_col: int | None = None,
    ) -> None:
        """Swap matrix rows and keep their comparison scales attached."""

        swap_rows(
            working,
            source_row,
            target_row,
            recorder=recorder,
            description=description,
            pivot_row=pivot_row,
            pivot_col=pivot_col,
        )
        coefficient_scales[source_row], coefficient_scales[target_row] = (
            coefficient_scales[target_row],
            coefficient_scales[source_row],
        )
        rhs_scales[source_row], rhs_scales[target_row] = (
            rhs_scales[target_row],
            rhs_scales[source_row],
        )
        if exact_shadow is not None:
            exact_shadow[source_row], exact_shadow[target_row] = (
                exact_shadow[target_row],
                exact_shadow[source_row],
            )

    pivot_positions: list[tuple[int, int]] = []
    pivot_row = 0
    for pivot_col in range(variable_count):
        if cancellation is not None:
            cancellation.check()
        if pivot_row >= equation_count:
            break
        candidate_row: int | None = None
        for row_index in range(pivot_row, equation_count):
            if cancellation is not None:
                cancellation.check()
            value = working[row_index][pivot_col]
            scale = coefficient_scales[row_index]
            if policy.is_coefficient_zero(value, scale):
                if value != 0.0:
                    _warn_ignored_value(warnings, row_index, pivot_col)
                continue
            candidate_row = row_index
            break
        if candidate_row is None:
            continue

        if candidate_row != pivot_row:
            swap_rows_with_scales(
                pivot_row,
                candidate_row,
                description=(
                    f"Swap R{pivot_row + 1} and R{candidate_row + 1} to place the "
                    f"first usable row in coefficient column {pivot_col + 1}."
                ),
                pivot_row=pivot_row,
                pivot_col=pivot_col,
            )

        pivot_value = working[pivot_row][pivot_col]
        if not math.isfinite(pivot_value) or pivot_value == 0.0:
            raise NumericalError("An accepted pivot became zero or non-finite.")

        if pivot_value != 1.0:
            target_entry = (
                "leading entry"
                if all(value == 0.0 for value in working[pivot_row][:pivot_col])
                else "selected pivot entry"
            )
            divide_row(
                working,
                pivot_row,
                pivot_value,
                recorder=recorder,
                description=(
                    f"Divide the whole row R{pivot_row + 1}, including its constant, "
                    f"by its signed pivot ({pivot_value:g}) so the {target_entry} becomes 1. "
                    "This nonzero row scaling preserves the equation's solutions."
                ),
                pivot_row=pivot_row,
                pivot_col=pivot_col,
            )
            coefficient_scales[pivot_row] = _divide_scale(
                coefficient_scales[pivot_row], pivot_value, "Coefficient reference scale"
            )
            rhs_scales[pivot_row] = _divide_scale(
                rhs_scales[pivot_row], pivot_value, "RHS reference scale"
            )
            if exact_shadow is not None:
                exact_pivot = exact_shadow[pivot_row][pivot_col]
                if exact_pivot == 0:
                    exact_shadow = None
                else:
                    normalized_exact_row: list[Fraction] = []
                    for value in exact_shadow[pivot_row]:
                        if cancellation is not None:
                            cancellation.check()
                        normalized_exact_row.append(value / exact_pivot)
                    exact_shadow[pivot_row] = normalized_exact_row

        pivot_positions.append((pivot_row, pivot_col))

        for target_row in range(pivot_row + 1, equation_count):
            if cancellation is not None:
                cancellation.check()
            target_value = working[target_row][pivot_col]
            if target_value == 0.0:
                continue

            # Every stored nonzero entry below an accepted pivot is cleared by
            # an actual row replacement, even when it is below the rank tolerance.
            factor = -target_value
            if not math.isfinite(factor):
                raise NumericalError("Elimination factor became non-finite.")

            new_coefficient_scale = _propagated_scale(
                coefficient_scales[target_row],
                factor,
                coefficient_scales[pivot_row],
                "Coefficient reference scale",
            )
            new_rhs_scale = _propagated_scale(
                rhs_scales[target_row], factor, rhs_scales[pivot_row], "RHS reference scale"
            )
            certified_zero_columns: list[int] = []
            exact_row_after: list[Fraction] | None = None
            if exact_shadow is not None:
                exact_pivot = exact_shadow[pivot_row][pivot_col]
                if exact_pivot == 0:
                    exact_shadow = None
                else:
                    exact_factor = (
                        -exact_shadow[target_row][pivot_col] / exact_pivot
                    )
                    exact_row_after = []
                    for left, right in zip(
                        exact_shadow[target_row], exact_shadow[pivot_row]
                    ):
                        if cancellation is not None:
                            cancellation.check()
                        exact_row_after.append(left + exact_factor * right)
                    exact_row_after[pivot_col] = Fraction(0)
                    for column, value in enumerate(exact_row_after):
                        if cancellation is not None:
                            cancellation.check()
                        if column != pivot_col and value == 0:
                            certified_zero_columns.append(column)
            replace_row(
                working,
                target_row,
                pivot_row,
                factor,
                recorder=recorder,
                description=(
                    f"Replace R{target_row + 1} with R{target_row + 1} "
                    f"+ ({factor:g})R{pivot_row + 1} to clear coefficient column "
                    f"{pivot_col + 1}."
                ),
                pivot_row=pivot_row,
                pivot_col=pivot_col,
                zero_column=pivot_col,
                certified_zero_columns=certified_zero_columns,
            )
            if exact_shadow is not None and exact_row_after is not None:
                exact_shadow[target_row] = exact_row_after
            coefficient_scales[target_row] = new_coefficient_scale
            rhs_scales[target_row] = new_rhs_scale
        pivot_row += 1

    def move_matching_rows_forward(
        start_row: int,
        predicate,
        *,
        description: str,
    ) -> int:
        """Stably move selected trailing rows forward using recorded swaps."""

        target_row = start_row
        for scan_row in range(start_row, equation_count):
            if cancellation is not None:
                cancellation.check()
            if not predicate(scan_row, working[scan_row]):
                continue
            for current_row in range(scan_row, target_row, -1):
                if cancellation is not None:
                    cancellation.check()
                swap_rows_with_scales(
                    current_row - 1,
                    current_row,
                    description=(
                        description.format(
                            first=current_row,
                            second=current_row + 1,
                            column=variable_count + 1,
                        )
                    ),
                    pivot_row=target_row,
                    pivot_col=variable_count,
                )
            target_row += 1
        return target_row

    # Rows with exact nonzero coefficients stay above any row whose only
    # possible leading entry is in the constant column.  This preserves the
    # matrix's honest order when tolerance leaves a nearzero coefficient.
    trailing_start = move_matching_rows_forward(
        pivot_row,
        lambda _row_index, row: any(
            value != 0.0 for value in row[:variable_count]
        ),
        description=(
            "Swap R{first} and R{second} to keep remaining coefficient entries "
            "above a row led by the constant column."
        ),
    )

    contradiction_start = move_matching_rows_forward(
        trailing_start,
        lambda row_index, row: (
            all(value == 0.0 for value in row[:variable_count])
            and row[variable_count] != 0.0
            and not policy.is_rhs_zero(
                row[variable_count], rhs_scales[row_index]
            )
        ),
        description=(
            "Swap R{first} and R{second} to place an exact coefficient-zero "
            "contradiction above zero rows."
        ),
    )

    # Keep tolerated nonzero constants above all-zero rows, but leave them
    # unnormalized and uncertain unless an accepted RHS pivot clears them.
    move_matching_rows_forward(
        contradiction_start,
        lambda _row_index, row: all(
            value == 0.0 for value in row[:variable_count]
        )
        and row[variable_count] != 0.0,
        description=(
            "Swap R{first} and R{second} to keep a nonzero constant above zero rows."
        ),
    )

    if contradiction_start > trailing_start:
        if cancellation is not None:
            cancellation.check()
        rhs_pivot_row = trailing_start
        rhs_pivot = working[rhs_pivot_row][variable_count]
        if rhs_pivot != 1.0:
            divide_row(
                working,
                rhs_pivot_row,
                rhs_pivot,
                recorder=recorder,
                description=(
                    f"Divide the whole row R{rhs_pivot_row + 1}, including its "
                    f"constant, by its signed right-hand-side pivot ({rhs_pivot:g}) so "
                    "the augmented leading entry becomes 1. This preserves the equation."
                ),
                pivot_row=rhs_pivot_row,
                pivot_col=variable_count,
            )
            coefficient_scales[rhs_pivot_row] = _divide_scale(
                coefficient_scales[rhs_pivot_row], rhs_pivot,
                "Coefficient reference scale",
            )
            rhs_scales[rhs_pivot_row] = _divide_scale(
                rhs_scales[rhs_pivot_row], rhs_pivot, "RHS reference scale"
            )
            if exact_shadow is not None:
                exact_pivot = exact_shadow[rhs_pivot_row][variable_count]
                if exact_pivot == 0:
                    exact_shadow = None
                else:
                    normalized_exact_row: list[Fraction] = []
                    for value in exact_shadow[rhs_pivot_row]:
                        if cancellation is not None:
                            cancellation.check()
                        normalized_exact_row.append(value / exact_pivot)
                    exact_shadow[rhs_pivot_row] = normalized_exact_row

        pivot_positions.append((rhs_pivot_row, variable_count))
        for target_row in range(rhs_pivot_row + 1, equation_count):
            if cancellation is not None:
                cancellation.check()
            target_value = working[target_row][variable_count]
            if target_value == 0.0:
                continue
            if policy.is_rhs_zero(target_value, rhs_scales[target_row]):
                _warn_ignored_value(warnings, target_row, variable_count, rhs=True)
            factor = -target_value
            if not math.isfinite(factor):
                raise NumericalError("Elimination factor became non-finite.")
            new_rhs_scale = _propagated_scale(
                rhs_scales[target_row], factor, rhs_scales[rhs_pivot_row], "RHS reference scale"
            )
            certified_zero_columns: list[int] = []
            exact_row_after: list[Fraction] | None = None
            if exact_shadow is not None:
                exact_pivot = exact_shadow[rhs_pivot_row][variable_count]
                if exact_pivot == 0:
                    exact_shadow = None
                else:
                    exact_factor = (
                        -exact_shadow[target_row][variable_count] / exact_pivot
                    )
                    exact_row_after = []
                    for left, right in zip(
                        exact_shadow[target_row], exact_shadow[rhs_pivot_row]
                    ):
                        if cancellation is not None:
                            cancellation.check()
                        exact_row_after.append(left + exact_factor * right)
                    exact_row_after[variable_count] = Fraction(0)
                    for column, value in enumerate(exact_row_after):
                        if cancellation is not None:
                            cancellation.check()
                        if column != variable_count and value == 0:
                            certified_zero_columns.append(column)
            replace_row(
                working,
                target_row,
                rhs_pivot_row,
                factor,
                recorder=recorder,
                description=(
                    f"Replace R{target_row + 1} with R{target_row + 1} "
                    f"+ ({factor:g})R{rhs_pivot_row + 1} to clear the constant "
                    "column below its leading 1."
                ),
                pivot_row=rhs_pivot_row,
                pivot_col=variable_count,
                zero_column=variable_count,
                certified_zero_columns=certified_zero_columns,
            )
            if exact_shadow is not None and exact_row_after is not None:
                exact_shadow[target_row] = exact_row_after
            coefficient_scales[target_row] = _propagated_scale(
                coefficient_scales[target_row], factor,
                coefficient_scales[rhs_pivot_row], "Coefficient reference scale",
            )
            rhs_scales[target_row] = new_rhs_scale

    # Preserve uncertainty separately from the reported mathematical kind.
    # This final pass catches small values left by subtraction as well as
    # nonzero coefficients skipped during pivot selection.
    for row_index, row in enumerate(working):
        if cancellation is not None:
            cancellation.check()
        for column in range(variable_count):
            if cancellation is not None:
                cancellation.check()
            value = row[column]
            if value != 0.0 and policy.is_coefficient_zero(
                value, coefficient_scales[row_index]
            ):
                _warn_ignored_value(warnings, row_index, column)
        rhs_value = row[variable_count]
        if cancellation is not None:
            cancellation.check()
        if rhs_value != 0.0 and policy.is_rhs_zero(rhs_value, rhs_scales[row_index]):
            _warn_ignored_value(warnings, row_index, variable_count, rhs=True)

    return EliminationResult(
        original_matrix=[row[:] for row in original],
        ref_matrix=[row[:] for row in working],
        steps=list(recorder.steps),
        pivot_positions=list(pivot_positions),
        equation_count=equation_count,
        variable_count=variable_count,
        policy=policy,
        coefficient_reference_scales=list(coefficient_scales),
        rhs_reference_scales=list(rhs_scales),
        rank_uncertain=bool(warnings),
        numerical_warnings=warnings,
        input_precision=input_precision,
        submitted_matrix=[row[:] for row in submitted],
    )


__all__ = [
    "EPSILON",
    "EliminationResult",
    "NumericalError",
    "NumericalPolicy",
    "NumericalWarning",
    "Step",
    "StepRecorder",
    "find_pivot",
    "gaussian_elimination",
    "replace_row",
    "scale_row",
    "divide_row",
    "swap_rows",
]
