"""Manual back substitution for a uniquely solvable row-echelon system.

The module deliberately contains no Qt or array-library code.  It consumes the
immutable-by-convention result produced by :mod:`core.gaussian_solver` and
returns enough arithmetic detail for a learner-facing walkthrough to explain
each solved variable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math

from core.gaussian_solver import EliminationResult
from core.job_control import CancellationToken
from core.step_recorder import NumericalError
from core.solution_classifier import classify_solution


class NonUniqueSystemError(ValueError):
    """Back substitution is defined only for one fixed solution."""


@dataclass
class KnownTerm:
    """One already-known term removed from a row during substitution."""

    coefficient: float
    variable_index: int
    value: float
    product: float

    def __post_init__(self) -> None:
        self.coefficient = float(self.coefficient)
        self.variable_index = int(self.variable_index)
        self.value = float(self.value)
        self.product = float(self.product)

    @property
    def variable(self) -> int:
        """Alias for renderers that call the index a variable."""

        return self.variable_index

    @property
    def contribution(self) -> float:
        """Alias for the signed product contributed by this term."""

        return self.product


@dataclass
class BackSubstitutionStep:
    """A single bottom-up substitution calculation."""

    raw_row: list[float]
    row_index: int
    variable_index: int
    pivot: float
    constant: float
    known_terms: list[KnownTerm] = field(default_factory=list)
    remaining_numerator: float = 0.0
    answer: float = 0.0

    def __post_init__(self) -> None:
        # Every step owns its row and term snapshots.  The UI can safely retain
        # a step even when a caller later edits a list it used to build it.
        self.raw_row = [float(value) for value in self.raw_row]
        self.row_index = int(self.row_index)
        self.variable_index = int(self.variable_index)
        self.pivot = float(self.pivot)
        self.constant = float(self.constant)
        self.known_terms = [
            KnownTerm(
                term.coefficient,
                term.variable_index,
                term.value,
                term.product,
            )
            if isinstance(term, KnownTerm)
            else KnownTerm(*term)
            for term in self.known_terms
        ]
        self.remaining_numerator = float(self.remaining_numerator)
        self.answer = float(self.answer)

    @property
    def row(self) -> list[float]:
        """Short alias retained for simple table renderers."""

        return list(self.raw_row)

    @property
    def variable(self) -> int:
        return self.variable_index

    @property
    def numerator(self) -> float:
        return self.remaining_numerator

    @property
    def solved_value(self) -> float:
        return self.answer


@dataclass
class BackSubstitutionResult:
    """The solved vector and its bottom-up arithmetic snapshots."""

    solution: list[float]
    steps: list[BackSubstitutionStep]

    def __post_init__(self) -> None:
        self.solution = [float(value) for value in self.solution]
        # Rebuild each step so the result never shares mutable lists with a
        # caller or with another result object.
        self.steps = [
            BackSubstitutionStep(
                raw_row=step.raw_row,
                row_index=step.row_index,
                variable_index=step.variable_index,
                pivot=step.pivot,
                constant=step.constant,
                known_terms=step.known_terms,
                remaining_numerator=step.remaining_numerator,
                answer=step.answer,
            )
            if isinstance(step, BackSubstitutionStep)
            else BackSubstitutionStep(**step)
            for step in self.steps
        ]

    @property
    def values(self) -> list[float]:
        """Alias used by compact solution displays."""

        return list(self.solution)


# Names used by early phase notes are kept as harmless aliases so downstream
# pages can describe the same records without depending on one spelling.
BackSubstitutionKnownTerm = KnownTerm
BackSubstitutionRecord = BackSubstitutionStep


def _finite(value: object, label: str) -> float:
    """Convert a numeric value and reject every non-finite representation."""

    try:
        converted = float(value)
    except (TypeError, ValueError, OverflowError):
        raise NumericalError(f"{label} is not a finite number.") from None
    if not math.isfinite(converted):
        raise NumericalError(f"{label} became non-finite.")
    return converted


def _product(coefficient: float, value: float) -> float:
    try:
        product = coefficient * value
    except (OverflowError, ZeroDivisionError):
        raise NumericalError("A known-term product could not be represented finitely.") from None
    if not math.isfinite(product):
        raise NumericalError("A known-term product became non-finite.")
    return product


def _difference(left: float, right: float) -> float:
    try:
        value = left - right
    except OverflowError:
        raise NumericalError("The remaining numerator could not be represented finitely.") from None
    if not math.isfinite(value):
        raise NumericalError("The remaining numerator became non-finite.")
    return value


def _quotient(numerator: float, pivot: float) -> float:
    # Accepted pivot positions are authoritative.  Reapplying an absolute
    # threshold here could reject a valid pivot after equation normalization.
    if pivot == 0.0:
        raise NumericalError("An accepted pivot became zero before back substitution.")
    try:
        value = numerator / pivot
    except (OverflowError, ZeroDivisionError):
        raise NumericalError("A substitution quotient could not be represented finitely.") from None
    if not math.isfinite(value):
        raise NumericalError("A substitution quotient became non-finite.")
    return value


def back_substitute(
    result: EliminationResult,
    *,
    cancellation: CancellationToken | None = None,
) -> BackSubstitutionResult:
    """Solve a unique row-echelon result from its final pivot upward.

    ``coefficient_pivots`` is used instead of assuming one pivot per equation,
    allowing a rectangular system with redundant equations to solve cleanly.
    Every coefficient to the right of a current pivot is inspected; small
    values are retained because they can still make a meaningful product when
    a known variable is large.
    """

    if cancellation is not None:
        cancellation.check()
    if not isinstance(result, EliminationResult):
        raise TypeError("back_substitute expects an EliminationResult.")

    classification = classify_solution(result, cancellation=cancellation)
    if classification.kind != "unique":
        raise NonUniqueSystemError(
            "Back substitution requires a system with exactly one solution."
        )

    variable_count = result.variable_count
    matrix = result.ref_matrix
    pivots = list(result.coefficient_pivots)
    if len(pivots) != variable_count:
        # This is defensive for a hand-constructed result whose metadata does
        # not agree with its classification inputs.
        raise NonUniqueSystemError(
            "Back substitution requires one coefficient pivot per variable."
        )

    solution = [0.0 for _ in range(variable_count)]
    solved: dict[int, float] = {}
    steps: list[BackSubstitutionStep] = []

    for row_index, variable_index in reversed(pivots):
        if cancellation is not None:
            cancellation.check()
        if not isinstance(row_index, int) or not 0 <= row_index < len(matrix):
            raise NumericalError("A pivot row is outside the echelon matrix.")
        if not isinstance(variable_index, int) or not 0 <= variable_index < variable_count:
            raise NumericalError("A pivot variable is outside the coefficient matrix.")

        raw_row = [_finite(value, f"row {row_index + 1} entry") for value in matrix[row_index]]
        if len(raw_row) != variable_count + 1:
            raise NumericalError("The echelon matrix has an invalid augmented shape.")
        pivot = _finite(raw_row[variable_index], f"pivot at row {row_index + 1}")
        if pivot == 0.0:
            raise NumericalError("An accepted pivot became zero before back substitution.")
        constant = _finite(raw_row[variable_count], f"constant at row {row_index + 1}")

        known_terms: list[KnownTerm] = []
        remaining_numerator = constant
        # Use the solved-variable map rather than a tolerance comparison.  A
        # tiny coefficient can be significant when its known value is large.
        for known_variable, known_value in solved.items():
            if cancellation is not None:
                cancellation.check()
            coefficient = raw_row[known_variable]
            if coefficient == 0.0:
                continue
            product = _product(coefficient, known_value)
            known_terms.append(
                KnownTerm(
                    coefficient=coefficient,
                    variable_index=known_variable,
                    value=known_value,
                    product=product,
                )
            )
            # Subtract each product from the current numerator.  This keeps
            # the pedagogical arithmetic in the same order as the written
            # equation and avoids an unnecessary sum that could overflow even
            # when the sequential subtraction has a finite result.
            remaining_numerator = _difference(remaining_numerator, product)

        answer = _quotient(remaining_numerator, pivot)
        solution[variable_index] = answer
        solved[variable_index] = answer
        steps.append(
            BackSubstitutionStep(
                raw_row=raw_row,
                row_index=row_index,
                variable_index=variable_index,
                pivot=pivot,
                constant=constant,
                known_terms=known_terms,
                remaining_numerator=remaining_numerator,
                answer=answer,
            )
        )

    return BackSubstitutionResult(solution=solution, steps=steps)


# Verbose aliases keep the operation discoverable for callers that use the
# phase name as a function instead of the shorter verb.
back_substitution = back_substitute
solve_back_substitution = back_substitute


__all__ = [
    "BackSubstitutionKnownTerm",
    "BackSubstitutionRecord",
    "BackSubstitutionResult",
    "BackSubstitutionStep",
    "KnownTerm",
    "NonUniqueSystemError",
    "NumericalError",
    "back_substitute",
    "back_substitution",
    "solve_back_substitution",
]
