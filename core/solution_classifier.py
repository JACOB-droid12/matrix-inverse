"""Classify the solutions represented by a completed elimination result."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
import math
from typing import Iterable

from core.gaussian_solver import EPSILON, EliminationResult
from core.job_control import CancellationToken
from core.matrix_model import has_exact_decimal_inputs
from core.numerical_policy import NumericalWarning
from core.step_recorder import NumericalError


@dataclass
class ClassificationResult:
    """Solution kind, pivot/free variables, and tolerance uncertainty."""

    kind: str
    pivot_columns: list[int] = field(default_factory=list)
    free_columns: list[int] = field(default_factory=list)
    inconsistent_rows: list[int] = field(default_factory=list)
    uncertain: bool = False
    numerical_warnings: list[NumericalWarning] = field(default_factory=list)
    input_precision: str = "approximate floating-point input"
    exact_classification: str | None = None

    def __post_init__(self) -> None:
        self.pivot_columns = list(self.pivot_columns)
        self.free_columns = list(self.free_columns)
        self.inconsistent_rows = list(self.inconsistent_rows)
        self.numerical_warnings = list(self.numerical_warnings)

    @property
    def pivot_variable_indices(self) -> list[int]:
        return list(self.pivot_columns)

    @property
    def free_variable_indices(self) -> list[int]:
        return list(self.free_columns)

    @property
    def rank_uncertain(self) -> bool:
        return self.uncertain


@dataclass(frozen=True)
class ExactClassification:
    """Exact rank result for one submitted integer/decimal augmented matrix."""

    kind: str
    coefficient_pivots: tuple[int, ...]
    coefficient_rank: int
    augmented_rank: int


def _fraction_pivot_columns(
    matrix: list[list[Fraction]],
    column_count: int,
    *,
    cancellation: CancellationToken | None = None,
) -> tuple[int, ...]:
    """Return exact pivot columns using forward elimination over rationals."""

    rows = [row[:] for row in matrix]
    pivot_row = 0
    pivot_columns: list[int] = []
    for column in range(column_count):
        if cancellation is not None:
            cancellation.check()
        candidate = None
        for row in range(pivot_row, len(rows)):
            if cancellation is not None:
                cancellation.check()
            if rows[row][column]:
                candidate = row
                break
        if candidate is None:
            continue
        rows[pivot_row], rows[candidate] = rows[candidate], rows[pivot_row]
        pivot = rows[pivot_row][column]
        for row_index in range(pivot_row + 1, len(rows)):
            if cancellation is not None:
                cancellation.check()
            value = rows[row_index][column]
            if not value:
                continue
            factor = value / pivot
            for entry in range(column + 1, column_count):
                if cancellation is not None:
                    cancellation.check()
                rows[row_index][entry] -= factor * rows[pivot_row][entry]
            rows[row_index][column] = Fraction(0)
        pivot_columns.append(column)
        pivot_row += 1
        if pivot_row == len(rows):
            break
    return tuple(pivot_columns)


def classify_exact_decimal_input(
    matrix: Iterable[Iterable[object]],
    *,
    cancellation: CancellationToken | None = None,
) -> ExactClassification | None:
    """Classify exact text/integer input independently with rational ranks.

    A matrix containing a programmatic float returns None because a float is
    an approximate numerical value, not a retained decimal token. The
    application input surface is bounded to 20 equations, 20 variables, and
    256 characters per cell; exact preflight enforces those same bounds.
    """

    if cancellation is not None:
        cancellation.check()
    rows = [list(row) for row in matrix]
    if not rows or not has_exact_decimal_inputs(rows):
        return None
    if len(rows) > 20 or len(rows[0]) - 1 > 20:
        raise NumericalError(
            "Exact decimal rank checking supports at most 20 equations and 20 variables."
        )
    if any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("Exact rank checking requires a rectangular matrix.")
    if any(len(str(value)) > 256 for row in rows for value in row):
        raise NumericalError(
            "Exact decimal rank checking supports input cells up to 256 characters."
        )
    if len(rows[0]) < 2:
        raise ValueError("Exact rank checking requires an augmented matrix.")

    try:
        rational_rows = [
            [Fraction(Decimal(str(value).strip())) for value in row]
            for row in rows
        ]
    except (ArithmeticError, ValueError):
        raise NumericalError(
            "The submitted decimal values could not be checked with exact rational ranks."
        ) from None
    variable_count = len(rows[0]) - 1
    coefficient_pivots = _fraction_pivot_columns(
        rational_rows, variable_count, cancellation=cancellation
    )
    augmented_pivots = _fraction_pivot_columns(
        rational_rows, variable_count + 1, cancellation=cancellation
    )
    coefficient_rank = len(coefficient_pivots)
    augmented_rank = len(augmented_pivots)
    if coefficient_rank < augmented_rank:
        kind = "no_solution"
    elif coefficient_rank < variable_count:
        kind = "infinite"
    else:
        kind = "unique"
    return ExactClassification(
        kind=kind,
        coefficient_pivots=coefficient_pivots,
        coefficient_rank=coefficient_rank,
        augmented_rank=augmented_rank,
    )


def _row_scales(result: EliminationResult, row_index: int) -> tuple[float, float]:
    """Read propagated scales, with a safe fallback for old hand-built results."""

    coefficient_scale = (
        result.coefficient_reference_scales[row_index]
        if len(result.coefficient_reference_scales) == len(result.ref_matrix)
        else max((abs(value) for value in result.ref_matrix[row_index][: result.variable_count]), default=0.0)
    )
    rhs_scale = (
        result.rhs_reference_scales[row_index]
        if len(result.rhs_reference_scales) == len(result.ref_matrix)
        else abs(result.ref_matrix[row_index][result.variable_count])
    )
    return float(coefficient_scale), float(rhs_scale)


def _inconsistent_rows(
    result: EliminationResult,
    *,
    cancellation: CancellationToken | None = None,
) -> list[int]:
    """Return rows numerically representing ``0 = nonzero``."""

    variable_count = result.variable_count
    rows: list[int] = []
    for row_index, row in enumerate(result.ref_matrix):
        if cancellation is not None:
            cancellation.check()
        if len(row) != variable_count + 1 or any(not math.isfinite(float(value)) for value in row):
            raise ValueError("Classification requires a finite augmented matrix.")
        coefficient_scale, rhs_scale = _row_scales(result, row_index)
        coefficients_are_zero = all(
            result.policy.is_coefficient_zero(value, coefficient_scale)
            for value in row[:variable_count]
        )
        constant_is_nonzero = not result.policy.is_rhs_zero(row[variable_count], rhs_scale)
        if coefficients_are_zero and constant_is_nonzero:
            rows.append(row_index)
    return rows


def classify_solution(
    result: EliminationResult,
    *,
    cancellation: CancellationToken | None = None,
) -> ClassificationResult:
    """Classify as ``unique``, ``no_solution``, or ``infinite``.

    Accepted coefficient pivots are authoritative.  Contradictions are
    detected separately from coefficient-zero rows; the augmented constant
    column never becomes a variable pivot.
    """

    if cancellation is not None:
        cancellation.check()
    if not isinstance(result, EliminationResult):
        raise TypeError("classify_solution expects an EliminationResult.")

    variable_count = result.variable_count
    pivot_columns: list[int] = []
    for _row_index, column in result.coefficient_pivots:
        if cancellation is not None:
            cancellation.check()
        if 0 <= column < variable_count and column not in pivot_columns:
            pivot_columns.append(column)
    free_columns: list[int] = []
    for column in range(variable_count):
        if cancellation is not None:
            cancellation.check()
        if column not in pivot_columns:
            free_columns.append(column)
    inconsistent_rows = _inconsistent_rows(result, cancellation=cancellation)
    if inconsistent_rows:
        kind = "no_solution"
    elif len(pivot_columns) == variable_count:
        kind = "unique"
    else:
        kind = "infinite"
    classification = ClassificationResult(
        kind=kind,
        pivot_columns=pivot_columns,
        free_columns=free_columns,
        inconsistent_rows=inconsistent_rows,
        uncertain=result.rank_uncertain,
        numerical_warnings=result.numerical_warnings,
        input_precision=result.input_precision,
    )
    exact = classify_exact_decimal_input(
        result.submitted_matrix or [], cancellation=cancellation
    )
    if exact is None:
        return classification

    numerical_coefficient_rank = len(classification.pivot_columns)
    numerical_augmented_rank = numerical_coefficient_rank + (
        1 if classification.kind == "no_solution" else 0
    )
    if (
        exact.kind != classification.kind
        or exact.coefficient_rank != numerical_coefficient_rank
        or exact.augmented_rank != numerical_augmented_rank
        or list(exact.coefficient_pivots) != classification.pivot_columns
    ):
        raise NumericalError(
            "Cannot safely classify this system. "
            f"Exact classification: {exact.kind} "
            f"(coefficient rank {exact.coefficient_rank}, "
            f"augmented rank {exact.augmented_rank}); "
            f"numerical classification: {classification.kind} "
            f"(coefficient rank {numerical_coefficient_rank}, "
            f"augmented rank {numerical_augmented_rank}). "
            "Floating-point elimination may have changed the rank, "
            "so no solution result is available."
        )

    classification.exact_classification = exact.kind
    classification.input_precision = (
        "Exact decimal input; rational rank checking agrees. "
        "Row operations and solution values use floating-point arithmetic."
    )
    return classification


__all__ = [
    "ClassificationResult",
    "EPSILON",
    "ExactClassification",
    "classify_exact_decimal_input",
    "classify_solution",
]
