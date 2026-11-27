"""Build an affine solution family from an infinite elimination result."""

from __future__ import annotations

from dataclasses import dataclass, field
import math

from core.gaussian_solver import EliminationResult
from core.job_control import CancellationToken
from core.solution_classifier import classify_solution
from core.step_recorder import NumericalError


class NonParametricSystemError(ValueError):
    """An affine family is available only for a consistent infinite system."""


@dataclass
class AffineExpression:
    """One variable in the form ``constant + Σ coefficients[j] * t{j+1}``."""

    constant: float
    coefficients: list[float] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.constant = float(self.constant)
        self.coefficients = [float(value) for value in self.coefficients]


@dataclass
class ParametricDerivationStep:
    """Arithmetic evidence for expressing one pivot variable."""

    row_index: int
    variable_index: int
    raw_row: list[float]
    pivot: float
    numerator_constant: float
    numerator_coefficients: list[float]
    expression: AffineExpression

    def __post_init__(self) -> None:
        self.row_index = int(self.row_index)
        self.variable_index = int(self.variable_index)
        self.raw_row = [float(value) for value in self.raw_row]
        self.pivot = float(self.pivot)
        self.numerator_constant = float(self.numerator_constant)
        self.numerator_coefficients = [float(value) for value in self.numerator_coefficients]
        if not isinstance(self.expression, AffineExpression):
            self.expression = AffineExpression(**self.expression)
        else:
            self.expression = AffineExpression(
                self.expression.constant, self.expression.coefficients
            )

    @property
    def description(self) -> str:
        return f"Use row {self.row_index + 1} to express x{self.variable_index + 1}."


@dataclass
class ParametricSolutionResult:
    """The particular vector, ordered null-space basis, and derivation."""

    particular: list[float]
    basis_vectors: list[list[float]]
    free_columns: list[int]
    expressions: list[AffineExpression]
    steps: list[ParametricDerivationStep]

    def __post_init__(self) -> None:
        self.particular = [float(value) for value in self.particular]
        self.basis_vectors = [[float(value) for value in vector] for vector in self.basis_vectors]
        self.free_columns = [int(column) for column in self.free_columns]
        self.expressions = [
            AffineExpression(item.constant, item.coefficients)
            if isinstance(item, AffineExpression)
            else AffineExpression(**item)
            for item in self.expressions
        ]
        self.steps = [
            ParametricDerivationStep(
                item.row_index,
                item.variable_index,
                item.raw_row,
                item.pivot,
                item.numerator_constant,
                item.numerator_coefficients,
                item.expression,
            )
            if isinstance(item, ParametricDerivationStep)
            else ParametricDerivationStep(**item)
            for item in self.steps
        ]

    @property
    def parameter_names(self) -> list[str]:
        return [f"t{index + 1}" for index in range(len(self.free_columns))]

    @property
    def derivation_steps(self) -> list[ParametricDerivationStep]:
        return list(self.steps)


def _finite(value: float, label: str) -> float:
    if not math.isfinite(value):
        raise NumericalError(f"{label} could not be represented finitely.")
    return value


def _product(left: float, right: float, label: str) -> float:
    try:
        return _finite(left * right, label)
    except OverflowError:
        raise NumericalError(f"{label} overflowed.") from None


def _difference(left: float, right: float, label: str) -> float:
    try:
        return _finite(left - right, label)
    except OverflowError:
        raise NumericalError(f"{label} overflowed.") from None


def _quotient(numerator: float, pivot: float, label: str) -> float:
    if pivot == 0.0:
        raise NumericalError("An accepted pivot became zero while deriving the family.")
    try:
        return _finite(numerator / pivot, label)
    except (OverflowError, ZeroDivisionError):
        raise NumericalError(f"{label} could not be represented finitely.") from None


def solve_parametric(
    result: EliminationResult,
    *,
    cancellation: CancellationToken | None = None,
) -> ParametricSolutionResult:
    """Derive ``x = particular + Σ(t_j * basis_vectors[j])``.

    Free variables receive parameters in ascending column order.  Pivot
    variables are expressed bottom-up from the recorded coefficient pivots.
    All arithmetic remains ordinary finite floating-point arithmetic.
    """

    if cancellation is not None:
        cancellation.check()
    if not isinstance(result, EliminationResult):
        raise TypeError("solve_parametric expects an EliminationResult.")
    classification = classify_solution(result, cancellation=cancellation)
    if classification.kind != "infinite":
        raise NonParametricSystemError(
            "A solution family requires a consistent system with at least one free variable."
        )

    variable_count = result.variable_count
    parameter_count = len(classification.free_columns)
    expressions: list[AffineExpression | None] = [None] * variable_count
    for parameter_index, variable_index in enumerate(classification.free_columns):
        if cancellation is not None:
            cancellation.check()
        coefficients = [0.0] * parameter_count
        coefficients[parameter_index] = 1.0
        expressions[variable_index] = AffineExpression(0.0, coefficients)

    steps: list[ParametricDerivationStep] = []
    for row_index, variable_index in reversed(result.coefficient_pivots):
        if cancellation is not None:
            cancellation.check()
        if not 0 <= row_index < len(result.ref_matrix) or not 0 <= variable_index < variable_count:
            raise NumericalError("A pivot coordinate is outside the echelon matrix.")
        row = [_finite(float(value), f"row {row_index + 1} entry") for value in result.ref_matrix[row_index]]
        if len(row) != variable_count + 1:
            raise NumericalError("The echelon matrix has an invalid augmented shape.")
        pivot = row[variable_index]
        if pivot == 0.0:
            raise NumericalError("An accepted pivot became zero while deriving the family.")

        numerator_constant = row[variable_count]
        numerator_coefficients = [0.0] * parameter_count
        for known_variable in range(variable_index + 1, variable_count):
            if cancellation is not None:
                cancellation.check()
            coefficient = row[known_variable]
            known_expression = expressions[known_variable]
            if known_expression is None:
                raise NumericalError(
                    f"Variable x{known_variable + 1} was not available during family derivation."
                )
            if coefficient == 0.0:
                continue
            numerator_constant = _difference(
                numerator_constant,
                _product(coefficient, known_expression.constant, "Family constant term"),
                "Family numerator",
            )
            for parameter_index, parameter_coefficient in enumerate(known_expression.coefficients):
                if cancellation is not None:
                    cancellation.check()
                contribution = _product(
                    coefficient, parameter_coefficient, "Family parameter term"
                )
                numerator_coefficients[parameter_index] = _difference(
                    numerator_coefficients[parameter_index],
                    contribution,
                    "Family parameter numerator",
                )

        expression = AffineExpression(
            _quotient(numerator_constant, pivot, "Family constant"),
            [],
        )
        for value in numerator_coefficients:
            if cancellation is not None:
                cancellation.check()
            expression.coefficients.append(
                _quotient(value, pivot, "Family parameter coefficient")
            )
        expressions[variable_index] = expression
        steps.append(
            ParametricDerivationStep(
                row_index=row_index,
                variable_index=variable_index,
                raw_row=row,
                pivot=pivot,
                numerator_constant=numerator_constant,
                numerator_coefficients=numerator_coefficients,
                expression=expression,
            )
        )

    completed: list[AffineExpression] = []
    for expression in expressions:
        if cancellation is not None:
            cancellation.check()
        if expression is None:
            raise NumericalError("The family derivation did not produce every variable expression.")
        completed.append(expression)
    particular: list[float] = []
    for expression in completed:
        if cancellation is not None:
            cancellation.check()
        particular.append(expression.constant)
    basis_vectors: list[list[float]] = []
    for parameter_index in range(parameter_count):
        if cancellation is not None:
            cancellation.check()
        vector: list[float] = []
        for expression in completed:
            if cancellation is not None:
                cancellation.check()
            vector.append(expression.coefficients[parameter_index])
        basis_vectors.append(vector)
    return ParametricSolutionResult(
        particular=particular,
        basis_vectors=basis_vectors,
        free_columns=classification.free_columns,
        expressions=completed,
        steps=steps,
    )


parametric_solution = solve_parametric
solve_solution_family = solve_parametric


__all__ = [
    "AffineExpression",
    "NonParametricSystemError",
    "ParametricDerivationStep",
    "ParametricSolutionResult",
    "parametric_solution",
    "solve_parametric",
    "solve_solution_family",
]
