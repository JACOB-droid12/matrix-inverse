"""Public bounded exact checks against a committed augmented matrix."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from core.exact_numbers import check_rational_complexity
from core.exact_operations import RationalMatrix, freeze_rational_matrix
from core.exact_solution import ExactEquationVerification, ExactVectorVerification
from core.job_control import CancellationToken


@dataclass(frozen=True, slots=True)
class ExactRootVerification:
    """Direct ``A*x=b``, ``A*p=b``, and ``A*v=0`` facts for a committed root."""

    root_matrix: RationalMatrix
    proofs: tuple[ExactVectorVerification, ...]

    def __post_init__(self) -> None:
        matrix = freeze_rational_matrix(self.root_matrix)
        if len(matrix[0]) < 2:
            raise ValueError("Exact root verification needs an augmented matrix.")
        width = len(matrix[0]) - 1
        try:
            proof_iterator = iter(self.proofs)
        except TypeError:
            raise ValueError("Exact root verification needs bounded typed vector proofs.") from None
        proof_values: list[ExactVectorVerification] = []
        for _ in range(22):
            try:
                proof = next(proof_iterator)
            except StopIteration:
                break
            if len(proof_values) >= 21:
                raise ValueError("Exact root verification needs bounded typed vector proofs.")
            if not isinstance(proof, ExactVectorVerification):
                raise ValueError("Exact root verification needs bounded typed vector proofs.")
            proof_values.append(proof)
        proofs = tuple(proof_values)
        if not proofs or len(proofs) > 21 or any(
            not isinstance(proof, ExactVectorVerification) for proof in proofs
        ):
            raise ValueError("Exact root verification needs bounded typed vector proofs.")
        roles = tuple(proof.role for proof in proofs)
        if roles == ("unique",):
            pass
        elif roles and roles[0] == "particular" and all(role == "basis" for role in roles[1:]):
            columns = tuple(proof.free_column for proof in proofs[1:])
            if len(set(columns)) != len(columns) or any(
                column is None or not 0 <= column < width for column in columns
            ):
                raise ValueError("Root basis proof columns must be unique variable indexes.")
        elif all(role == "basis" for role in roles):
            columns = tuple(proof.free_column for proof in proofs)
            if len(set(columns)) != len(columns) or any(
                column is None or not 0 <= column < width for column in columns
            ):
                raise ValueError("Root basis proof columns must be unique variable indexes.")
        else:
            raise ValueError("Root proof roles must be one unique vector or an ordered family proof.")

        for proof in proofs:
            if len(proof.vector) != width or len(proof.equations) != len(matrix):
                raise ValueError("Every root vector proof must match every committed equation.")
            expected_rhs = tuple(
                row[-1] if proof.role in {"unique", "particular"} else Fraction(0)
                for row in matrix
            )
            for row_index, (equation, row) in enumerate(zip(proof.equations, matrix)):
                if (
                    equation.equation_index != row_index
                    or equation.coefficients != row[:-1]
                    or equation.vector != proof.vector
                    or equation.right_hand_side != expected_rhs[row_index]
                ):
                    raise ValueError("Root vector proof facts must match the committed matrix and role.")
        object.__setattr__(self, "root_matrix", matrix)
        object.__setattr__(self, "proofs", proofs)

    @property
    def verified(self) -> bool:
        return bool(self.proofs) and all(proof.verified for proof in self.proofs)

    @property
    def status(self) -> Literal["verified", "mismatch"]:
        return "verified" if self.verified else "mismatch"


def _bounded_fraction_vector(values: object, label: str, cancellation: CancellationToken | None) -> tuple[Fraction, ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a bounded exact vector.")
    try:
        iterator = iter(values)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a bounded exact vector.") from None
    result: list[Fraction] = []
    for value in iterator:
        if cancellation is not None:
            cancellation.check()
        if len(result) >= 20:
            raise ValueError(f"{label} exceeds the 20-variable limit.")
        if type(value) is not Fraction:
            raise TypeError(f"{label} values must be exact Fractions.")
        result.append(check_rational_complexity(value))
    return tuple(result)


def _proof_group(
    matrix: RationalMatrix,
    vector: tuple[Fraction, ...],
    *,
    role: Literal["unique", "particular", "basis"],
    free_column: int | None,
    cancellation: CancellationToken | None,
) -> ExactVectorVerification:
    equations: list[ExactEquationVerification] = []
    for row_index, row in enumerate(matrix):
        if cancellation is not None:
            cancellation.check()
        left = Fraction(0)
        for coefficient, coordinate in zip(row[:-1], vector):
            if cancellation is not None:
                cancellation.check()
            product = check_rational_complexity(coefficient * coordinate)
            left = check_rational_complexity(left + product)
        if cancellation is not None:
            cancellation.check()
        equations.append(ExactEquationVerification(
            row_index,
            row[:-1],
            vector,
            left,
            row[-1] if role in {"unique", "particular"} else Fraction(0),
            cancellation,
        ))
    return ExactVectorVerification(role, vector, tuple(equations), free_column)


def verify_exact_vectors_against_matrix(
    matrix: object,
    *,
    solution: object | None = None,
    particular: object | None = None,
    basis_vectors: object = (),
    basis_columns: object | None = None,
    cancellation: CancellationToken | None = None,
) -> ExactRootVerification:
    """Build public exact proof records by checking vectors directly against ``A,b``.

    A unique answer uses ``solution``. An affine family uses ``particular`` and
    ``basis_vectors``; optional ``basis_columns`` records the family's stable
    free-column order. A basis-only request proves only the supplied homogeneous
    identities and does not assert a complete solution family.
    """

    if cancellation is not None:
        cancellation.check()
    frozen = freeze_rational_matrix(matrix, cancellation=cancellation)
    if len(frozen[0]) < 2:
        raise ValueError("Exact root verification needs at least one variable and one constant column.")
    variable_count = len(frozen[0]) - 1
    for row in frozen:
        if cancellation is not None:
            cancellation.check()
        if len(row) != variable_count + 1:
            raise ValueError("Exact root verification matrix must be rectangular and augmented.")

    raw_basis: list[tuple[Fraction, ...]] = []
    if isinstance(basis_vectors, (str, bytes, bytearray)):
        raise TypeError("Basis vectors must be a bounded sequence of exact vectors.")
    try:
        basis_iterator = iter(basis_vectors)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError("Basis vectors must be a bounded sequence of exact vectors.") from None
    for vector in basis_iterator:
        if cancellation is not None:
            cancellation.check()
        if len(raw_basis) >= 20:
            raise ValueError("An exact solution family may contain at most 20 basis vectors.")
        raw_basis.append(_bounded_fraction_vector(vector, "Basis vector", cancellation))

    solution_vector = None if solution is None else _bounded_fraction_vector(solution, "Solution", cancellation)
    particular_vector = None if particular is None else _bounded_fraction_vector(particular, "Particular solution", cancellation)
    if solution_vector is not None and particular_vector is not None:
        raise ValueError("Provide either one unique solution or an affine particular solution.")
    if solution_vector is not None and raw_basis:
        raise ValueError("A unique solution proof cannot also contain family basis vectors.")
    if solution_vector is None and particular_vector is None and not raw_basis:
        raise ValueError("At least one solution, particular, or basis vector is required.")
    vectors = [vector for vector in (solution_vector, particular_vector, *raw_basis) if vector is not None]
    if any(len(vector) != variable_count for vector in vectors):
        raise ValueError("Every exact proof vector must match the root variable count.")

    columns: tuple[int, ...]
    if basis_columns is None:
        columns = tuple(range(len(raw_basis)))
    else:
        if isinstance(basis_columns, (str, bytes, bytearray)):
            raise TypeError("Basis columns must be a bounded integer sequence.")
        try:
            column_iterator = iter(basis_columns)  # type: ignore[arg-type]
        except TypeError:
            raise TypeError("Basis columns must be a bounded integer sequence.") from None
        column_values: list[int] = []
        seen_columns: set[int] = set()
        while True:
            if cancellation is not None:
                cancellation.check()
            try:
                column = next(column_iterator)
            except StopIteration:
                break
            if cancellation is not None:
                cancellation.check()
            if type(column) is not int or not 0 <= column < variable_count:
                raise ValueError("Basis columns must be valid integer variable indexes.")
            if len(column_values) >= len(raw_basis):
                raise ValueError("Basis columns must match the basis vector count.")
            if column in seen_columns:
                raise ValueError("Basis columns must be unique.")
            seen_columns.add(column)
            column_values.append(column)
        columns = tuple(column_values)
        if len(columns) != len(raw_basis):
            raise ValueError("Basis columns must match the basis vector count.")

    proofs: list[ExactVectorVerification] = []
    if solution_vector is not None:
        proofs.append(_proof_group(frozen, solution_vector, role="unique", free_column=None, cancellation=cancellation))
    elif particular_vector is not None:
        proofs.append(_proof_group(frozen, particular_vector, role="particular", free_column=None, cancellation=cancellation))
        for column, vector in zip(columns, raw_basis):
            if cancellation is not None:
                cancellation.check()
            proofs.append(_proof_group(frozen, vector, role="basis", free_column=column, cancellation=cancellation))
    else:
        for column, vector in zip(columns, raw_basis):
            if cancellation is not None:
                cancellation.check()
            proofs.append(_proof_group(frozen, vector, role="basis", free_column=column, cancellation=cancellation))
    if cancellation is not None:
        cancellation.check()
    return ExactRootVerification(frozen, tuple(proofs))


__all__ = ["ExactRootVerification", "verify_exact_vectors_against_matrix"]
