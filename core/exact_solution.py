"""Immutable semantic records produced by the exact solver."""

from __future__ import annotations

from dataclasses import InitVar, dataclass
from fractions import Fraction
from typing import Literal, TypeAlias

from core.exact_numbers import check_rational_complexity
from core.exact_operations import RationalMatrix
from core.job_control import CancellationToken
from core.learning_records import RecordedOperation


PivotPosition: TypeAlias = tuple[int, int]
FreeAssignment: TypeAlias = tuple[int, Fraction]
AffineCoefficient: TypeAlias = tuple[int, Fraction]
SubstitutionPurpose: TypeAlias = Literal["unique", "particular", "basis"]
VerificationMethod: TypeAlias = Literal[
    "unique_substitution", "affine_family", "contradiction_certificate"
]


def _checked_fraction(value: object, label: str) -> Fraction:
    if type(value) is not Fraction:
        raise TypeError(f"{label} must be an exact Fraction.")
    return check_rational_complexity(value)


def _freeze_vector(values: object, label: str, *, maximum: int = 20) -> tuple[Fraction, ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a bounded exact vector.")
    try:
        iterator = iter(values)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a bounded exact vector.") from None
    frozen: list[Fraction] = []
    for value in iterator:
        if len(frozen) >= maximum:
            raise ValueError(f"{label} exceeds {maximum} entries.")
        frozen.append(_checked_fraction(value, label))
    return tuple(frozen)


def _freeze_assignments(values: object, label: str) -> tuple[FreeAssignment, ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a bounded sequence of column/value pairs.")
    try:
        iterator = iter(values)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a bounded sequence of column/value pairs.") from None
    frozen: list[FreeAssignment] = []
    seen: set[int] = set()
    for pair in iterator:
        if len(frozen) >= 20:
            raise ValueError(f"{label} exceeds 20 assignments.")
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError(f"{label} entries must be column/value pairs.")
        column, value = pair
        if isinstance(column, bool) or not isinstance(column, int) or column < 0:
            raise TypeError(f"{label} columns must be nonnegative integer indices.")
        if column in seen:
            raise ValueError(f"{label} columns must be unique.")
        seen.add(column)
        frozen.append((column, _checked_fraction(value, label)))
    return tuple(frozen)


@dataclass(frozen=True, slots=True)
class ExactSubstitutionTerm:
    """One exact known-variable product in a back-substitution equation."""

    coefficient: Fraction
    variable_index: int
    value: Fraction
    product: Fraction

    def __post_init__(self) -> None:
        object.__setattr__(self, "coefficient", _checked_fraction(self.coefficient, "Term coefficient"))
        object.__setattr__(self, "value", _checked_fraction(self.value, "Known variable value"))
        object.__setattr__(self, "product", _checked_fraction(self.product, "Term product"))
        if isinstance(self.variable_index, bool) or not isinstance(self.variable_index, int):
            raise TypeError("A substitution variable index must be an integer.")
        if self.variable_index < 0:
            raise ValueError("A substitution variable index must be nonnegative.")
        expected_product = check_rational_complexity(self.coefficient * self.value)
        if expected_product != self.product:
            raise ValueError("A substitution term product must match its exact factors.")


@dataclass(frozen=True, slots=True)
class ExactSubstitutionStep:
    """Exact arithmetic for one pivot equation during reverse substitution.

    ``raw_row`` is the equation actually used by this trace. In a homogeneous
    basis derivation its last entry is zero, even when the source REF row has a
    nonzero original right-hand side.
    """

    raw_row: tuple[Fraction, ...]
    row_index: int
    variable_index: int
    pivot: Fraction
    constant: Fraction
    known_terms: tuple[ExactSubstitutionTerm, ...]
    remaining_numerator: Fraction
    answer: Fraction

    def __post_init__(self) -> None:
        row = _freeze_vector(self.raw_row, "Substitution row", maximum=21)
        terms = tuple(self.known_terms)
        if len(terms) > 20 or any(not isinstance(term, ExactSubstitutionTerm) for term in terms):
            raise ValueError("Substitution known terms must be at most 20 exact term records.")
        for name in ("row_index", "variable_index"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"Substitution {name} must be a nonnegative integer.")
        for name in ("pivot", "constant", "remaining_numerator", "answer"):
            object.__setattr__(self, name, _checked_fraction(getattr(self, name), name))
        if self.pivot == 0:
            raise ValueError("A substitution pivot must be nonzero.")
        products = Fraction(0)
        for term in terms:
            products = check_rational_complexity(products + term.product)
        expected_numerator = check_rational_complexity(self.constant - products)
        if self.remaining_numerator != expected_numerator:
            raise ValueError("Substitution numerator must equal the constant minus known products.")
        expected_answer = check_rational_complexity(self.remaining_numerator / self.pivot)
        if self.answer != expected_answer:
            raise ValueError("Substitution answer must match its exact numerator and pivot.")
        if self.variable_index >= len(row) - 1:
            raise ValueError("A substitution variable index must address a coefficient column.")
        if row[self.variable_index] != self.pivot or row[-1] != self.constant:
            raise ValueError("Substitution pivot and constant must match the equation used by the trace.")
        term_columns: set[int] = set()
        for term in terms:
            if term.variable_index <= self.variable_index or term.variable_index >= len(row) - 1:
                raise ValueError("A known substitution term must be to the right of its pivot.")
            if term.variable_index in term_columns:
                raise ValueError("A substitution trace cannot repeat a known variable.")
            if row[term.variable_index] != term.coefficient:
                raise ValueError("A known substitution coefficient must match its equation row.")
            term_columns.add(term.variable_index)
        object.__setattr__(self, "raw_row", row)
        object.__setattr__(self, "known_terms", terms)


@dataclass(frozen=True, slots=True)
class ExactSubstitutionTrace:
    """A complete unique, particular, or homogeneous basis derivation."""

    purpose: SubstitutionPurpose
    free_assignments: tuple[FreeAssignment, ...]
    steps: tuple[ExactSubstitutionStep, ...]
    basis_free_column: int | None = None

    def __post_init__(self) -> None:
        if self.purpose not in {"unique", "particular", "basis"}:
            raise ValueError("Unknown exact substitution trace purpose.")
        assignments = _freeze_assignments(self.free_assignments, "Free assignments")
        steps = tuple(self.steps)
        if len(steps) > 20 or any(not isinstance(step, ExactSubstitutionStep) for step in steps):
            raise ValueError("A substitution trace must contain at most 20 exact steps.")
        if self.purpose == "basis":
            if isinstance(self.basis_free_column, bool) or not isinstance(self.basis_free_column, int):
                raise ValueError("A basis trace needs its free-column index.")
            if self.basis_free_column < 0:
                raise ValueError("A basis trace free-column index must be nonnegative.")
            assignment_map = dict(assignments)
            if self.basis_free_column not in assignment_map:
                raise ValueError("A basis trace must include its chosen free column assignment.")
            if assignment_map[self.basis_free_column] != 1 or any(
                value != 0 for column, value in assignments if column != self.basis_free_column
            ):
                raise ValueError("A basis trace must use one unit free value and zero for the others.")
        elif self.basis_free_column is not None:
            raise ValueError("Only a basis trace may name a basis free column.")
        if tuple(column for column, _value in assignments) != tuple(
            sorted(column for column, _value in assignments)
        ):
            raise ValueError("Substitution free assignments must be in ascending column order.")
        if self.purpose == "unique" and assignments:
            raise ValueError("A unique substitution cannot assign free variables.")
        if self.purpose == "particular" and any(value != 0 for _column, value in assignments):
            raise ValueError("A particular solution trace must set every free variable to zero.")
        object.__setattr__(self, "free_assignments", assignments)
        object.__setattr__(self, "steps", steps)


@dataclass(frozen=True, slots=True)
class ExactAffineExpression:
    """One variable expressed as a constant plus named free-variable terms."""

    variable_index: int
    constant: Fraction
    free_coefficients: tuple[AffineCoefficient, ...]

    def __post_init__(self) -> None:
        if isinstance(self.variable_index, bool) or not isinstance(self.variable_index, int):
            raise TypeError("An affine expression variable index must be an integer.")
        if self.variable_index < 0:
            raise ValueError("An affine expression variable index must be nonnegative.")
        object.__setattr__(self, "constant", _checked_fraction(self.constant, "Affine constant"))
        object.__setattr__(
            self,
            "free_coefficients",
            _freeze_assignments(self.free_coefficients, "Affine free coefficients"),
        )
        if tuple(column for column, _value in self.free_coefficients) != tuple(
            sorted(column for column, _value in self.free_coefficients)
        ):
            raise ValueError("Affine free-variable coefficients must be in ascending column order.")


@dataclass(frozen=True, slots=True)
class ExactSolutionFamily:
    """An affine solution family ``x = particular + sum(t_i * basis_i)``."""

    particular: tuple[Fraction, ...]
    basis_vectors: tuple[tuple[Fraction, ...], ...]
    free_columns: tuple[int, ...]
    expressions: tuple[ExactAffineExpression, ...]
    particular_trace: ExactSubstitutionTrace
    basis_traces: tuple[ExactSubstitutionTrace, ...]

    def __post_init__(self) -> None:
        particular = _freeze_vector(self.particular, "Particular solution")
        basis = tuple(_freeze_vector(vector, "Basis vector") for vector in self.basis_vectors)
        free_columns = tuple(self.free_columns)
        expressions = tuple(self.expressions)
        basis_traces = tuple(self.basis_traces)
        if not free_columns or len(free_columns) != len(basis):
            raise ValueError("A solution family needs one basis vector per free column.")
        if any(isinstance(column, bool) or not isinstance(column, int) or column < 0 for column in free_columns):
            raise ValueError("Family free columns must be nonnegative integer indices.")
        if tuple(sorted(set(free_columns))) != free_columns:
            raise ValueError("Family free columns must be unique and ascending.")
        if any(len(vector) != len(particular) for vector in basis):
            raise ValueError("Family basis vectors must match the particular vector width.")
        if any(column >= len(particular) for column in free_columns):
            raise ValueError("A family free column must identify a variable.")
        if len(expressions) != len(particular) or any(
            not isinstance(expression, ExactAffineExpression) for expression in expressions
        ):
            raise ValueError("A family needs one immutable affine expression per variable.")
        for variable_index, expression in enumerate(expressions):
            if expression.variable_index != variable_index:
                raise ValueError("Family affine expressions must follow variable-column order.")
            if expression.constant != particular[variable_index]:
                raise ValueError("Family affine constants must match the particular solution.")
            expected_coefficients = tuple(
                (free_column, basis[basis_index][variable_index])
                for basis_index, free_column in enumerate(free_columns)
            )
            if expression.free_coefficients != expected_coefficients:
                raise ValueError("Family affine coefficients must match the ordered basis vectors.")
        if not isinstance(self.particular_trace, ExactSubstitutionTrace):
            raise TypeError("A family needs a particular substitution trace.")
        if self.particular_trace.purpose != "particular":
            raise ValueError("The family particular trace must have particular purpose.")
        expected_particular_assignments = tuple((column, Fraction(0)) for column in free_columns)
        if self.particular_trace.free_assignments != expected_particular_assignments:
            raise ValueError("The family particular trace must set every free variable to zero.")
        if len(basis_traces) != len(free_columns) or any(
            trace.purpose != "basis" for trace in basis_traces
        ):
            raise ValueError("A family needs one homogeneous trace per ascending free column.")
        if tuple(trace.basis_free_column for trace in basis_traces) != free_columns:
            raise ValueError("Family basis traces must follow the ascending free-column order.")
        for chosen_column, trace in zip(free_columns, basis_traces):
            expected_assignments = tuple(
                (column, Fraction(1) if column == chosen_column else Fraction(0))
                for column in free_columns
            )
            if trace.free_assignments != expected_assignments:
                raise ValueError("Each family basis trace must use its named unit free assignment.")
        object.__setattr__(self, "particular", particular)
        object.__setattr__(self, "basis_vectors", basis)
        object.__setattr__(self, "free_columns", free_columns)
        object.__setattr__(self, "expressions", expressions)
        object.__setattr__(self, "basis_traces", basis_traces)

    @property
    def substitution_records(self) -> tuple[ExactSubstitutionTrace, ...]:
        return (self.particular_trace, *self.basis_traces)


@dataclass(frozen=True, slots=True)
class ExactEquationVerification:
    """Exact substitution facts for one original equation."""

    equation_index: int
    coefficients: tuple[Fraction, ...]
    vector: tuple[Fraction, ...]
    left_hand_side: Fraction
    right_hand_side: Fraction
    cancellation: InitVar[CancellationToken | None] = None

    def __post_init__(self, cancellation: CancellationToken | None) -> None:
        if isinstance(self.equation_index, bool) or not isinstance(self.equation_index, int):
            raise TypeError("An equation verification index must be an integer.")
        if self.equation_index < 0:
            raise ValueError("An equation verification index must be nonnegative.")
        coefficients = _freeze_vector(self.coefficients, "Verification coefficients")
        vector = _freeze_vector(self.vector, "Verification vector")
        if len(coefficients) != len(vector):
            raise ValueError("Verification coefficients and vector widths must match.")
        for name in ("left_hand_side", "right_hand_side"):
            object.__setattr__(self, name, _checked_fraction(getattr(self, name), name))
        exact_left_hand_side = Fraction(0)
        for coefficient, coordinate in zip(coefficients, vector):
            if cancellation is not None:
                cancellation.check()
            product = check_rational_complexity(coefficient * coordinate)
            exact_left_hand_side = check_rational_complexity(exact_left_hand_side + product)
        if self.left_hand_side != exact_left_hand_side:
            raise ValueError("The verified left-hand side must equal its exact coefficient dot product.")
        object.__setattr__(self, "coefficients", coefficients)
        object.__setattr__(self, "vector", vector)

    @property
    def equal(self) -> bool:
        return self.left_hand_side == self.right_hand_side


@dataclass(frozen=True, slots=True)
class ExactVectorVerification:
    """One exact ``A*x = rhs`` proof group, including family basis identities."""

    role: Literal["unique", "particular", "basis"]
    vector: tuple[Fraction, ...]
    equations: tuple[ExactEquationVerification, ...]
    free_column: int | None = None

    def __post_init__(self) -> None:
        if self.role not in {"unique", "particular", "basis"}:
            raise ValueError("Unknown exact vector-verification role.")
        vector = _freeze_vector(self.vector, "Verified vector")
        equations = tuple(self.equations)
        if len(equations) > 20 or any(
            not isinstance(equation, ExactEquationVerification) for equation in equations
        ):
            raise ValueError("A vector verification must contain at most 20 exact equations.")
        if self.role == "basis":
            if isinstance(self.free_column, bool) or not isinstance(self.free_column, int):
                raise ValueError("A basis verification needs its free-column index.")
        elif self.free_column is not None:
            raise ValueError("Only a basis verification may name a free column.")
        if any(equation.vector != vector for equation in equations):
            raise ValueError("Every equation proof must use the exact verified vector.")
        object.__setattr__(self, "vector", vector)
        object.__setattr__(self, "equations", equations)

    @property
    def verified(self) -> bool:
        return bool(self.equations) and all(equation.equal for equation in self.equations)


@dataclass(frozen=True, slots=True)
class ExactContradictionEvidence:
    """An actual REF row ``0 ... 0 = c`` with nonzero exact ``c``."""

    echelon_row_index: int
    echelon_row: tuple[Fraction, ...]
    coefficient_values: tuple[Fraction, ...]
    right_hand_side: Fraction
    augmented_pivot: PivotPosition

    def __post_init__(self) -> None:
        if isinstance(self.echelon_row_index, bool) or not isinstance(self.echelon_row_index, int):
            raise TypeError("A contradiction row index must be an integer.")
        if self.echelon_row_index < 0:
            raise ValueError("A contradiction row index must be nonnegative.")
        row = _freeze_vector(self.echelon_row, "Contradiction row", maximum=21)
        coefficients = _freeze_vector(self.coefficient_values, "Contradiction coefficients")
        rhs = _checked_fraction(self.right_hand_side, "Contradiction right-hand side")
        pivot = tuple(self.augmented_pivot)
        if len(row) < 2 or len(coefficients) != len(row) - 1:
            raise ValueError("A contradiction certificate needs a full augmented row.")
        if row[:-1] != coefficients or row[-1] != rhs:
            raise ValueError("Contradiction evidence must match its actual REF row.")
        if any(value != 0 for value in coefficients) or rhs == 0:
            raise ValueError("Contradiction evidence must be 0 = c for a nonzero exact c.")
        if len(pivot) != 2 or pivot != (self.echelon_row_index, len(coefficients)):
            raise ValueError("Contradiction augmented pivot must identify its REF row and RHS column.")
        object.__setattr__(self, "echelon_row", row)
        object.__setattr__(self, "coefficient_values", coefficients)
        object.__setattr__(self, "right_hand_side", rhs)
        object.__setattr__(self, "augmented_pivot", pivot)


@dataclass(frozen=True, slots=True)
class ExactVerificationEvidence:
    """Exact identity proofs or an actual contradiction certificate."""

    method: VerificationMethod
    proofs: tuple[ExactVectorVerification, ...] = ()
    contradiction: ExactContradictionEvidence | None = None

    def __post_init__(self) -> None:
        if self.method not in {
            "unique_substitution",
            "affine_family",
            "contradiction_certificate",
        }:
            raise ValueError("Unknown exact verification method.")
        proofs = tuple(self.proofs)
        if len(proofs) > 21 or any(not isinstance(proof, ExactVectorVerification) for proof in proofs):
            raise ValueError("Verification evidence has too many exact vector proofs.")
        if self.method == "contradiction_certificate":
            if proofs or not isinstance(self.contradiction, ExactContradictionEvidence):
                raise ValueError("An inconsistent result needs only its contradiction certificate.")
        elif self.contradiction is not None or not proofs:
            raise ValueError("A consistent exact result needs equality proofs and no contradiction.")
        if self.method == "unique_substitution" and (
            len(proofs) != 1 or proofs[0].role != "unique"
        ):
            raise ValueError("Unique verification needs exactly one unique-vector proof.")
        if self.method == "affine_family" and (
            proofs[0].role != "particular"
            or any(proof.role != "basis" for proof in proofs[1:])
        ):
            raise ValueError("Family verification needs a particular proof followed by basis proofs.")
        object.__setattr__(self, "proofs", proofs)

    @property
    def verified(self) -> bool:
        if self.method == "contradiction_certificate":
            return self.contradiction is not None
        return all(proof.verified for proof in self.proofs)


@dataclass(frozen=True, slots=True)
class ExactSolutionResult:
    """Immutable exact solution, classroom REF history, and proof evidence."""

    kind: Literal["unique", "infinite", "no_solution"]
    original_matrix: RationalMatrix
    echelon_matrix: RationalMatrix
    steps: tuple[RecordedOperation, ...]
    pivot_positions: tuple[PivotPosition, ...]
    coefficient_pivots: tuple[PivotPosition, ...]
    free_columns: tuple[int, ...]
    coefficient_rank: int
    augmented_rank: int
    solution: tuple[Fraction, ...] | None
    substitution_records: tuple[ExactSubstitutionTrace, ...]
    family: ExactSolutionFamily | None
    verification: ExactVerificationEvidence

    def __post_init__(self) -> None:
        if self.kind not in {"unique", "infinite", "no_solution"}:
            raise ValueError("An exact result kind must be unique, infinite, or no_solution.")
        original = tuple(_freeze_vector(row, "Original matrix row", maximum=21) for row in self.original_matrix)
        echelon = tuple(_freeze_vector(row, "Echelon matrix row", maximum=21) for row in self.echelon_matrix)
        if not original or len(original) > 20 or len(echelon) != len(original):
            raise ValueError("Exact result matrices must have matching 1–20 row shapes.")
        width = len(original[0])
        if width < 2 or width > 21 or any(len(row) != width for row in original + echelon):
            raise ValueError("Exact result matrices must be matching augmented matrices.")
        steps = tuple(self.steps)
        if len(steps) > 2000 or any(not isinstance(step, RecordedOperation) for step in steps):
            raise ValueError("Exact result steps must be a bounded tuple of operation records.")
        if steps:
            if steps[0].matrix_before != original or steps[-1].matrix_after != echelon:
                raise ValueError("Recorded operation history must span the original and final matrices.")
            if any(left.matrix_after != right.matrix_before for left, right in zip(steps, steps[1:])):
                raise ValueError("Recorded exact operation snapshots must form one continuous path.")
        elif original != echelon:
            raise ValueError("A changed exact matrix needs a recorded operation history.")
        pivots = tuple(tuple(position) for position in self.pivot_positions)
        coefficient_pivots = tuple(tuple(position) for position in self.coefficient_pivots)
        free_columns = tuple(self.free_columns)
        all_pivots = set(pivots)
        if len(pivots) > 21 or any(
            len(position) != 2
            or any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in position)
            for position in pivots
        ):
            raise ValueError("Exact pivot positions must be bounded nonnegative row/column pairs.")
        if len(all_pivots) != len(pivots) or any(position not in all_pivots for position in coefficient_pivots):
            raise ValueError("Exact coefficient pivots must be unique members of the full pivot set.")
        variable_count = width - 1
        pivot_columns = tuple(column for _row, column in coefficient_pivots)
        if any(column >= variable_count for column in pivot_columns):
            raise ValueError("Coefficient pivots cannot use the augmented column.")
        if len(set(pivot_columns)) != len(pivot_columns):
            raise ValueError("Exact coefficient pivot columns must be unique.")
        if tuple(sorted(set(free_columns))) != free_columns or any(
            column >= variable_count for column in free_columns
        ):
            raise ValueError("Exact free columns must be unique ascending variable columns.")
        if set(pivot_columns).intersection(free_columns) or set(pivot_columns).union(free_columns) != set(range(variable_count)):
            raise ValueError("Exact free columns must complement coefficient pivot columns.")
        if self.coefficient_rank != len(coefficient_pivots) or self.augmented_rank != len(pivots):
            raise ValueError("Exact ranks must match their pivot records.")
        solution = None if self.solution is None else _freeze_vector(self.solution, "Unique solution")
        records = tuple(self.substitution_records)
        if len(records) > 21 or any(not isinstance(record, ExactSubstitutionTrace) for record in records):
            raise ValueError("Exact substitution records must be a bounded tuple of traces.")
        if not isinstance(self.verification, ExactVerificationEvidence) or not self.verification.verified:
            raise ValueError("An exact completed result must have verified exact evidence.")
        if self.kind == "unique":
            if solution is None or len(solution) != variable_count or self.family is not None:
                raise ValueError("A unique result needs one solution vector and no family.")
            if self.verification.method != "unique_substitution" or len(records) != 1:
                raise ValueError("A unique result needs one substitution trace and unique proof.")
            proof = self.verification.proofs[0]
            if proof.vector != solution or len(proof.equations) != len(original):
                raise ValueError("Unique proof facts must cover the returned solution and every equation.")
            if any(
                check.equation_index != row_index
                or check.coefficients != original[row_index][:-1]
                or check.right_hand_side != original[row_index][-1]
                for row_index, check in enumerate(proof.equations)
            ):
                raise ValueError("Unique proof facts must preserve every original equation identity.")
        elif self.kind == "infinite":
            if solution is not None or not isinstance(self.family, ExactSolutionFamily):
                raise ValueError("An infinite result needs a family and no unique solution.")
            if self.verification.method != "affine_family" or records != self.family.substitution_records:
                raise ValueError("A family result needs its complete particular/basis traces and proofs.")
            if self.family.free_columns != free_columns or len(self.family.particular) != variable_count:
                raise ValueError("Family dimensions must match exact structural free columns.")
            if len(self.verification.proofs) != len(free_columns) + 1:
                raise ValueError("Family verification must prove the particular and every basis vector.")
            expected_vectors = (self.family.particular, *self.family.basis_vectors)
            for proof_index, (proof, vector) in enumerate(
                zip(self.verification.proofs, expected_vectors)
            ):
                expected_role = "particular" if proof_index == 0 else "basis"
                expected_free_column = None if proof_index == 0 else free_columns[proof_index - 1]
                if (
                    proof.role != expected_role
                    or proof.free_column != expected_free_column
                    or proof.vector != vector
                    or len(proof.equations) != len(original)
                ):
                    raise ValueError("Family proof groups must match the ordered particular and basis vectors.")
                for row_index, check in enumerate(proof.equations):
                    expected_rhs = original[row_index][-1] if expected_role == "particular" else Fraction(0)
                    if (
                        check.equation_index != row_index
                        or check.coefficients != original[row_index][:-1]
                        or check.right_hand_side != expected_rhs
                    ):
                        raise ValueError("Family proof facts must prove A*p=b and each A*v=0.")
        else:
            if solution is not None or self.family is not None or records:
                raise ValueError("An inconsistent result cannot contain a solution family or substitution.")
            if self.verification.method != "contradiction_certificate":
                raise ValueError("An inconsistent result needs an actual contradiction certificate.")
            contradiction = self.verification.contradiction
            if contradiction is None or contradiction.echelon_row != echelon[contradiction.echelon_row_index]:
                raise ValueError("The contradiction certificate must identify its actual echelon row.")
        object.__setattr__(self, "original_matrix", original)
        object.__setattr__(self, "echelon_matrix", echelon)
        object.__setattr__(self, "steps", steps)
        object.__setattr__(self, "pivot_positions", pivots)
        object.__setattr__(self, "coefficient_pivots", coefficient_pivots)
        object.__setattr__(self, "free_columns", free_columns)
        object.__setattr__(self, "solution", solution)
        object.__setattr__(self, "substitution_records", records)

    @property
    def equation_count(self) -> int:
        return len(self.original_matrix)

    @property
    def variable_count(self) -> int:
        return len(self.original_matrix[0]) - 1

    @property
    def pivot_columns(self) -> tuple[int, ...]:
        return tuple(column for _row, column in self.coefficient_pivots)

    @property
    def coefficient_pivot_columns(self) -> tuple[int, ...]:
        return self.pivot_columns

    @property
    def particular(self) -> tuple[Fraction, ...] | None:
        return self.family.particular if self.family is not None else None

    @property
    def basis_vectors(self) -> tuple[tuple[Fraction, ...], ...]:
        return self.family.basis_vectors if self.family is not None else ()

    @property
    def contradiction(self) -> ExactContradictionEvidence | None:
        return self.verification.contradiction

    @property
    def contradiction_row(self) -> tuple[Fraction, ...] | None:
        evidence = self.contradiction
        return evidence.echelon_row if evidence is not None else None

    @property
    def inconsistent_rows(self) -> tuple[int, ...]:
        evidence = self.contradiction
        return (evidence.echelon_row_index,) if evidence is not None else ()


__all__ = [
    "AffineCoefficient",
    "ExactAffineExpression",
    "ExactContradictionEvidence",
    "ExactEquationVerification",
    "ExactSolutionFamily",
    "ExactSolutionResult",
    "ExactSubstitutionStep",
    "ExactSubstitutionTerm",
    "ExactSubstitutionTrace",
    "ExactVectorVerification",
    "ExactVerificationEvidence",
    "FreeAssignment",
    "PivotPosition",
    "SubstitutionPurpose",
    "VerificationMethod",
]
