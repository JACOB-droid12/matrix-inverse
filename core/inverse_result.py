"""Immutable exact results for the matrix-inverse learning method."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Literal, TypeAlias

from core.exact_operations import (
    INVERSE_MATRIX_POLICY,
    RationalMatrix,
    freeze_rational_matrix,
)
from core.exact_numbers import check_rational_complexity
from core.learning_records import RecordedOperation


InverseStatus: TypeAlias = Literal["invertible", "singular"]
InversePhase: TypeAlias = Literal["ref", "rref", "verified", "singular"]
RationalVector: TypeAlias = tuple[Fraction, ...]


@dataclass(frozen=True, slots=True)
class InversePhaseBoundary:
    """A named point in the exact operation history."""

    phase: InversePhase
    operation_index: int

    def __post_init__(self) -> None:
        if type(self.phase) is not str or self.phase not in {
            "ref", "rref", "verified", "singular"
        }:
            raise ValueError("An inverse phase must be REF, RREF, verified, or singular.")
        if isinstance(self.operation_index, bool) or not isinstance(self.operation_index, int):
            raise TypeError("A phase operation index must be an integer.")
        if self.operation_index < 0:
            raise ValueError("A phase operation index must be nonnegative.")


@dataclass(frozen=True, slots=True)
class InverseSystemResult:
    """Verified exact matrix-inverse result and its replayable [A | I] trace."""

    original_matrix: RationalMatrix
    right_hand_side: RationalVector | None
    initial_augmented_matrix: RationalMatrix
    operations: tuple[RecordedOperation, ...]
    phase_boundaries: tuple[InversePhaseBoundary, ...]
    final_transformed_matrix: RationalMatrix
    status: InverseStatus
    inverse: RationalMatrix | None = None
    coefficient_identity_product: RationalMatrix | None = None
    reverse_identity_product: RationalMatrix | None = None
    solution: RationalVector | None = None
    original_product: RationalVector | None = None
    failed_pivot_column: int | None = None
    failure_reason: str | None = None

    def __post_init__(self) -> None:
        if self.status not in ("invertible", "singular"):
            raise ValueError("Inverse result status must be invertible or singular.")
        original = freeze_rational_matrix(self.original_matrix)
        object.__setattr__(self, "original_matrix", original)
        n = len(original)
        if len(original[0]) != n or not 1 <= n <= 20:
            raise ValueError("The original coefficient matrix must be square and 1 by 1 through 20 by 20.")
        rhs = None if self.right_hand_side is None else tuple(self.right_hand_side)
        if rhs is not None and len(rhs) != n:
            raise ValueError("The original right-hand side must contain one exact value per row.")
        for value in rhs or ():
            check_rational_complexity(value)
        object.__setattr__(self, "right_hand_side", rhs)
        initial = freeze_rational_matrix(
            self.initial_augmented_matrix, policy=INVERSE_MATRIX_POLICY
        )
        final = freeze_rational_matrix(
            self.final_transformed_matrix, policy=INVERSE_MATRIX_POLICY
        )
        object.__setattr__(self, "initial_augmented_matrix", initial)
        object.__setattr__(self, "final_transformed_matrix", final)
        identity_augmented = tuple(
            tuple(original[row]) + tuple(Fraction(int(row == col)) for col in range(n))
            for row in range(n)
        )
        if initial != identity_augmented:
            raise ValueError("The inverse trace must begin at [A | I].")
        operations = tuple(self.operations)
        if any(
            type(record) is not RecordedOperation for record in operations
        ):
            raise TypeError("Inverse operations must be an immutable tuple of RecordedOperation values.")
        object.__setattr__(self, "operations", operations)
        phase_boundaries = tuple(self.phase_boundaries)
        if any(
            type(boundary) is not InversePhaseBoundary for boundary in phase_boundaries
        ):
            raise TypeError("Inverse phase boundaries must be immutable InversePhaseBoundary values.")
        object.__setattr__(self, "phase_boundaries", phase_boundaries)
        current = initial
        for record in self.operations:
            if record.matrix_policy != INVERSE_MATRIX_POLICY:
                raise ValueError("Every inverse operation must use the inverse matrix policy.")
            if record.matrix_before != current:
                raise ValueError("Inverse operation history is not a continuous trace from [A | I].")
            current = record.matrix_after
        if current != final:
            raise ValueError("The final inverse matrix must equal the replayed operation trace.")
        previous = -1
        for boundary in phase_boundaries:
            if boundary.operation_index < previous or boundary.operation_index > len(self.operations):
                raise ValueError("Inverse phase boundaries must follow the operation trace.")
            previous = boundary.operation_index

        if self.status == "singular":
            if any(value is not None for value in (
                self.inverse,
                self.coefficient_identity_product,
                self.reverse_identity_product,
                self.solution,
                self.original_product,
            )):
                raise ValueError("A singular inverse result cannot contain an inverse or solution.")
            if self.failed_pivot_column is None or not 0 <= self.failed_pivot_column < n:
                raise ValueError("A singular result must identify its failed coefficient pivot.")
            if type(self.failure_reason) is not str or not self.failure_reason:
                raise ValueError("A singular result must explain why its pivot failed.")
            if tuple(item.phase for item in phase_boundaries) != ("singular",):
                raise ValueError("A singular trace needs one singular stopping boundary.")
            return

        if self.failed_pivot_column is not None or self.failure_reason is not None:
            raise ValueError("An invertible result cannot contain a failed-pivot reason.")
        if tuple(item.phase for item in phase_boundaries) != ("ref", "rref", "verified"):
            raise ValueError("An invertible result needs REF, RREF, and verification boundaries.")
        left = tuple(tuple(row[:n]) for row in final)
        identity = _identity(n)
        if left != identity:
            raise ValueError("The final coefficient block must be the identity matrix.")
        expected_inverse = tuple(tuple(row[n:]) for row in final)
        if self.inverse is None:
            raise ValueError("An invertible result must contain the extracted inverse.")
        frozen_inverse = freeze_rational_matrix(self.inverse)
        object.__setattr__(self, "inverse", frozen_inverse)
        if frozen_inverse != expected_inverse:
            raise ValueError("The inverse must be the extracted right block of the final trace.")
        if self.coefficient_identity_product is None or self.reverse_identity_product is None:
            raise ValueError("An invertible result must contain both identity products.")
        coefficient_product = freeze_rational_matrix(self.coefficient_identity_product)
        reverse_product = freeze_rational_matrix(self.reverse_identity_product)
        object.__setattr__(self, "coefficient_identity_product", coefficient_product)
        object.__setattr__(self, "reverse_identity_product", reverse_product)
        if coefficient_product != identity or reverse_product != identity:
            raise ValueError("Both independently checked inverse products must equal identity.")
        if rhs is None:
            if self.solution is not None or self.original_product is not None:
                raise ValueError("Inverse-only results cannot contain a system solution.")
            return
        if self.solution is None or self.original_product is None:
            raise ValueError("An invertible result must contain its inverse-times-B solution and AX check.")
        solution = tuple(self.solution)
        original_product = tuple(self.original_product)
        object.__setattr__(self, "solution", solution)
        object.__setattr__(self, "original_product", original_product)
        if len(solution) != n or len(original_product) != n:
            raise ValueError("Solution and AX verification vectors must match the matrix order.")
        for value in solution + original_product:
            check_rational_complexity(value)
        if original_product != rhs:
            raise ValueError("The stored AX product does not equal the original right-hand side.")

    @property
    def variable_count(self) -> int:
        return len(self.original_matrix)

    @property
    def ref_operation_count(self) -> int:
        return next(
            boundary.operation_index
            for boundary in self.phase_boundaries
            if boundary.phase == "ref"
        )

    @property
    def rref_operation_count(self) -> int:
        return next(
            boundary.operation_index
            for boundary in self.phase_boundaries
            if boundary.phase == "rref"
        )


def _identity(size: int) -> RationalMatrix:
    return tuple(
        tuple(Fraction(int(row == column)) for column in range(size))
        for row in range(size)
    )


__all__ = [
    "InversePhaseBoundary",
    "InverseSystemResult",
    "InversePhase",
    "InverseStatus",
    "RationalVector",
]
