"""Check solutions against the original equations with scaled accumulation."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Iterable

from core.job_control import CancellationToken
from core.numerical_policy import (
    DEFAULT_NUMERICAL_POLICY,
    NumericalPolicy,
    NumericalWarning,
)
from core.parametric_solution import ParametricSolutionResult


@dataclass
class EquationVerification:
    """Residual evidence for one original equation (or homogeneous basis row)."""

    equation_index: int
    left_hand_side: float | None
    right_hand_side: float
    residual: float | None
    normalized_residual: float
    kind: str = "answer"
    basis_index: int | None = None

    def __post_init__(self) -> None:
        self.equation_index = int(self.equation_index)
        self.left_hand_side = _optional_finite(self.left_hand_side)
        self.right_hand_side = float(self.right_hand_side)
        self.residual = _optional_finite(self.residual)
        self.normalized_residual = float(self.normalized_residual)
        self.kind = str(self.kind)
        if self.basis_index is not None:
            self.basis_index = int(self.basis_index)

    @property
    def equation_number(self) -> int:
        return self.equation_index + 1


@dataclass
class SolutionCheck:
    """One vector check, either the particular solution or a basis vector."""

    kind: str
    maximum_normalized_residual: float
    equations: list[EquationVerification] = field(default_factory=list)
    message: str = ""

    def __post_init__(self) -> None:
        self.kind = str(self.kind)
        self.maximum_normalized_residual = float(self.maximum_normalized_residual)
        self.equations = [
            EquationVerification(
                item.equation_index,
                item.left_hand_side,
                item.right_hand_side,
                item.residual,
                item.normalized_residual,
                item.kind,
                item.basis_index,
            )
            if isinstance(item, EquationVerification)
            else EquationVerification(**item)
            for item in self.equations
        ]


@dataclass
class VerificationResult:
    """Unique-answer or affine-family verification status and evidence."""

    status: str
    maximum_normalized_residual: float | None
    equations: list[EquationVerification] = field(default_factory=list)
    message: str = ""
    family_check: SolutionCheck | None = None
    basis_checks: list[SolutionCheck] = field(default_factory=list)
    numerical_warnings: list[NumericalWarning] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.status not in {"passed", "warning", "unavailable"}:
            raise ValueError("Verification status must be passed, warning, or unavailable.")
        if self.maximum_normalized_residual is not None:
            self.maximum_normalized_residual = float(self.maximum_normalized_residual)
        self.equations = [
            EquationVerification(
                item.equation_index,
                item.left_hand_side,
                item.right_hand_side,
                item.residual,
                item.normalized_residual,
                item.kind,
                item.basis_index,
            )
            if isinstance(item, EquationVerification)
            else EquationVerification(**item)
            for item in self.equations
        ]
        if self.family_check is not None and not isinstance(self.family_check, SolutionCheck):
            self.family_check = SolutionCheck(**self.family_check)
        elif self.family_check is not None:
            self.family_check = SolutionCheck(
                self.family_check.kind,
                self.family_check.maximum_normalized_residual,
                self.family_check.equations,
                self.family_check.message,
            )
        self.basis_checks = [
            SolutionCheck(
                item.kind,
                item.maximum_normalized_residual,
                item.equations,
                item.message,
            )
            if isinstance(item, SolutionCheck)
            else SolutionCheck(**item)
            for item in self.basis_checks
        ]
        self.numerical_warnings = list(self.numerical_warnings)

    @property
    def uncertain(self) -> bool:
        """True when a tolerance-dependent warning accompanied verification."""

        return bool(self.numerical_warnings)


def _optional_finite(value: float | None) -> float | None:
    if value is None:
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _product_parts(left: float, right: float) -> tuple[float, int] | None:
    """Return a signed mantissa and exponent without forming an overflowing product."""

    if left == 0.0 or right == 0.0:
        return None
    left_mantissa, left_exponent = math.frexp(abs(left))
    right_mantissa, right_exponent = math.frexp(abs(right))
    mantissa = left_mantissa * right_mantissa
    if (left < 0.0) != (right < 0.0):
        mantissa = -mantissa
    return mantissa, left_exponent + right_exponent


def _scaled_row(
    coefficients: list[float], vector: list[float], rhs: float
) -> tuple[float, float | None, float | None]:
    """Return normalized residual plus representable LHS and raw residual."""

    product_parts = [
        part
        for coefficient, value in zip(coefficients, vector)
        if (part := _product_parts(coefficient, value)) is not None
    ]
    rhs_part: tuple[float, int] | None = None
    if rhs != 0.0:
        rhs_mantissa, rhs_exponent = math.frexp(abs(rhs))
        rhs_part = (math.copysign(rhs_mantissa, rhs), rhs_exponent)
    all_parts = product_parts + ([rhs_part] if rhs_part is not None else [])
    if not all_parts:
        return 0.0, 0.0, 0.0

    common_exponent = max(exponent for _mantissa, exponent in all_parts)
    scaled_products = [
        math.ldexp(mantissa, exponent - common_exponent)
        for mantissa, exponent in product_parts
    ]
    scaled_rhs = (
        math.ldexp(rhs_part[0], rhs_part[1] - common_exponent)
        if rhs_part is not None
        else 0.0
    )
    try:
        scaled_lhs = math.fsum(scaled_products)
        denominator = math.fsum([*(abs(value) for value in scaled_products), abs(scaled_rhs)])
    except (OverflowError, ValueError):
        raise ArithmeticError("Scaled residual accumulation failed.") from None
    scaled_difference = scaled_lhs - scaled_rhs
    if denominator == 0.0:
        normalized = 0.0 if scaled_difference == 0.0 else 1.0
    else:
        normalized = abs(scaled_difference) / denominator

    try:
        left_hand_side = math.ldexp(scaled_lhs, common_exponent)
    except OverflowError:
        left_hand_side = None
    if left_hand_side is not None and not math.isfinite(left_hand_side):
        left_hand_side = None
    try:
        residual = math.ldexp(scaled_difference, common_exponent)
    except OverflowError:
        residual = None
    if residual is not None and not math.isfinite(residual):
        residual = None
    return normalized, left_hand_side, residual


def _unavailable(message: str, warnings: Iterable[NumericalWarning]) -> VerificationResult:
    return VerificationResult(
        status="unavailable",
        maximum_normalized_residual=None,
        message=message,
        numerical_warnings=list(warnings),
    )


def _validate_inputs(
    original_matrix: Iterable[Iterable[object]],
    vector: Iterable[object],
    *,
    cancellation: CancellationToken | None = None,
) -> tuple[list[list[float]], list[float]]:
    rows = [list(row) for row in original_matrix]
    if not rows:
        raise ValueError("The original matrix is empty.")
    width = len(rows[0])
    if width < 2 or any(len(row) != width for row in rows):
        raise ValueError("The original matrix must be rectangular and augmented.")
    matrix: list[list[float]] = []
    for row in rows:
        if cancellation is not None:
            cancellation.check()
        values = [float(value) for value in row]
        if any(not math.isfinite(value) for value in values):
            raise ValueError("The original matrix contains a non-finite value.")
        matrix.append(values)
    solution = [float(value) for value in vector]
    if len(solution) != width - 1:
        raise ValueError(f"The answer has {len(solution)} values; expected {width - 1}.")
    if any(not math.isfinite(value) for value in solution):
        raise ValueError("The answer contains a non-finite value.")
    return matrix, solution


def _check_vector(
    matrix: list[list[float]],
    vector: list[float],
    *,
    kind: str,
    basis_index: int | None = None,
    zero_rhs: bool = False,
    cancellation: CancellationToken | None = None,
) -> SolutionCheck:
    evidence: list[EquationVerification] = []
    for equation_index, row in enumerate(matrix):
        if cancellation is not None:
            cancellation.check()
        rhs = 0.0 if zero_rhs else row[-1]
        try:
            normalized, left_hand_side, residual = _scaled_row(row[:-1], vector, rhs)
        except (ArithmeticError, OverflowError, ValueError) as error:
            raise ArithmeticError(str(error)) from None
        evidence.append(
            EquationVerification(
                equation_index=equation_index,
                left_hand_side=left_hand_side,
                right_hand_side=rhs,
                residual=residual,
                normalized_residual=normalized,
                kind=kind,
                basis_index=basis_index,
            )
        )
    maximum = max((item.normalized_residual for item in evidence), default=0.0)
    return SolutionCheck(kind, maximum, evidence)


def _status_message(
    status: str,
    maximum: float,
    policy: NumericalPolicy,
    warnings: list[NumericalWarning],
) -> str:
    if status == "passed":
        message = (
            "Checked against the original equations. A small residual measures agreement "
            "with those equations; it does not prove an exact answer or good conditioning."
        )
    else:
        message = (
            f"Numerical warning: the maximum normalized residual {maximum:.3g} exceeds "
            f"the {policy.residual_warning_threshold:.3g} threshold. Review the equation evidence."
        )
    if warnings:
        message += " The result also carries a tolerance-dependent rank warning."
    return message


def verify_solution(
    original_matrix: Iterable[Iterable[object]],
    solution: Iterable[object],
    *,
    policy: NumericalPolicy = DEFAULT_NUMERICAL_POLICY,
    numerical_warnings: Iterable[NumericalWarning] = (),
    cancellation: CancellationToken | None = None,
) -> VerificationResult:
    """Check a unique solution using componentwise normalized residuals."""

    if cancellation is not None:
        cancellation.check()
    warnings = list(numerical_warnings)
    if not isinstance(policy, NumericalPolicy):
        return _unavailable("Verification is unavailable: the numerical policy is invalid.", warnings)
    try:
        matrix, vector = _validate_inputs(
            original_matrix, solution, cancellation=cancellation
        )
        check = _check_vector(
            matrix, vector, kind="unique", cancellation=cancellation
        )
    except (TypeError, ValueError, OverflowError, ArithmeticError) as error:
        return _unavailable(f"Verification is unavailable: {error}", warnings)
    status = "passed" if check.maximum_normalized_residual <= policy.residual_warning_threshold else "warning"
    return VerificationResult(
        status=status,
        maximum_normalized_residual=check.maximum_normalized_residual,
        equations=check.equations,
        message=_status_message(status, check.maximum_normalized_residual, policy, warnings),
        numerical_warnings=warnings,
    )


def verify_parametric_solution(
    original_matrix: Iterable[Iterable[object]],
    family: ParametricSolutionResult,
    *,
    policy: NumericalPolicy = DEFAULT_NUMERICAL_POLICY,
    numerical_warnings: Iterable[NumericalWarning] = (),
    cancellation: CancellationToken | None = None,
) -> VerificationResult:
    """Check ``A*p=b`` and ``A*v_j=0`` for every family basis vector."""

    if cancellation is not None:
        cancellation.check()
    warnings = list(numerical_warnings)
    if not isinstance(policy, NumericalPolicy):
        return _unavailable("Family verification is unavailable: the numerical policy is invalid.", warnings)
    if not isinstance(family, ParametricSolutionResult):
        return _unavailable("Verification is unavailable: a parametric result is required.", warnings)
    try:
        matrix, particular = _validate_inputs(
            original_matrix, family.particular, cancellation=cancellation
        )
        if len(family.basis_vectors) != len(family.free_columns):
            raise ValueError("The family basis count does not match its free variables.")
        family_check = _check_vector(
            matrix, particular, kind="particular", cancellation=cancellation
        )
        basis_checks = []
        for index, basis in enumerate(family.basis_vectors):
            if cancellation is not None:
                cancellation.check()
            # Validate against the already materialized matrix so generator
            # inputs are consumed only once.
            checked_basis = [float(value) for value in basis]
            if len(checked_basis) != len(particular):
                raise ValueError(
                    f"Basis vector {index + 1} has {len(checked_basis)} values; "
                    f"expected {len(particular)}."
                )
            if any(not math.isfinite(value) for value in checked_basis):
                raise ValueError(f"Basis vector {index + 1} contains a non-finite value.")
            basis_checks.append(
                _check_vector(
                    matrix,
                    checked_basis,
                    kind="basis",
                    basis_index=index,
                    zero_rhs=True,
                    cancellation=cancellation,
                )
            )
    except (TypeError, ValueError, OverflowError, ArithmeticError) as error:
        return _unavailable(f"Family verification is unavailable: {error}", warnings)
    maximum = max(
        [family_check.maximum_normalized_residual]
        + [item.maximum_normalized_residual for item in basis_checks]
    )
    status = "passed" if maximum <= policy.residual_warning_threshold else "warning"
    return VerificationResult(
        status=status,
        maximum_normalized_residual=maximum,
        equations=family_check.equations,
        message=_status_message(status, maximum, policy, warnings),
        family_check=family_check,
        basis_checks=basis_checks,
        numerical_warnings=warnings,
    )


verify_parametric = verify_parametric_solution


__all__ = [
    "EquationVerification",
    "SolutionCheck",
    "VerificationResult",
    "verify_parametric",
    "verify_parametric_solution",
    "verify_solution",
]
