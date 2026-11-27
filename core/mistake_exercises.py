"""Bounded pure records and exact verification for find-the-mistake exercises.

Faulty exercise rows are inert content. Parsing and learner prompt projection do
not invoke the solver; only explicit verification, repair checking, selection
checking, and reveal verify the exercise's exact answer.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from fractions import Fraction
from typing import Final, Literal, TypeAlias

from core.exact_numbers import (
    ExactNumberLimitError,
    check_rational_complexity,
    parse_exact,
)
from core.exact_operations import (
    MAX_EXACT_MATRIX_COLUMNS,
    MAX_EXACT_MATRIX_ROWS,
    RationalMatrix,
    RowOperation,
    apply_operation,
    freeze_rational_matrix,
)
from core.job_control import CancellationToken
from core.learning_goals import AcceptedExactSnapshot
from core.practice_checker import PracticeCellFeedback, PracticeCheckResult, check_attempt
from core.session_document import SessionAttemptSubmission, SessionEnteredRow


MAX_MISTAKE_CATALOG_BYTES: Final = 256 * 1024
MAX_MISTAKE_CATALOG_DEPTH: Final = 16
MAX_MISTAKE_CATALOG_NODES: Final = 100_000
MAX_MISTAKE_EXERCISES: Final = 20
MAX_MISTAKE_STEPS: Final = 20
MAX_MISTAKE_ID_CHARS: Final = 128
MAX_MISTAKE_TITLE_CHARS: Final = 160
MAX_MISTAKE_PROMPT_CHARS: Final = 512
MAX_MISTAKE_CAPTION_CHARS: Final = 256
MAX_MISTAKE_ISSUES: Final = 8

MistakeKind: TypeAlias = Literal[
    "omitted_rhs_scaling",
    "subtraction_sign",
    "wrong_row_updated",
    "zero_scaling",
    "contradiction_labeled_infinite",
    "free_variable_labeled_unique",
]
SolutionKind: TypeAlias = Literal["unique", "infinite", "no_solution"]
_MISTAKE_KINDS: Final = frozenset({
    "omitted_rhs_scaling",
    "subtraction_sign",
    "wrong_row_updated",
    "zero_scaling",
    "contradiction_labeled_infinite",
    "free_variable_labeled_unique",
})
_SOLUTION_KINDS: Final = frozenset({"unique", "infinite", "no_solution"})
_ID_RE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)
_INTEGRITY_ISSUES: Final = frozenset({
    "prefix_step_invalid",
    "marked_step_valid",
    "marked_reason_mismatch",
    "repair_invalid",
    "repair_rows_mismatch",
    "repair_classification_mismatch",
    "corrected_rref_mismatch",
    "corrected_outcome_mismatch",
})
_REPAIR_ISSUES: Final = frozenset({
    "valid_prefix",
    "later_step",
    "wrong_classification",
    "repair-objective-not-met",
    "invalid-operation",
    "arithmetic-error",
})
_JSON_NUMBER_TOKEN_CHARS: Final = frozenset("0123456789+-.eE")


class MistakeCatalogError(ValueError):
    """A bounded mistake catalogue has invalid JSON or record shape."""


class MistakeIntegrityError(ValueError):
    """An explicit learner action targeted content without verified integrity."""

    def __init__(self, issue_codes: tuple[str, ...]) -> None:
        if type(issue_codes) is not tuple or not issue_codes or len(issue_codes) > MAX_MISTAKE_ISSUES:
            raise ValueError("Mistake integrity errors need bounded issue codes.")
        if any(type(code) is not str or code not in _INTEGRITY_ISSUES for code in issue_codes):
            raise ValueError("Mistake integrity errors need supported issue codes.")
        self.issue_codes = issue_codes
        super().__init__("Mistake exercise content failed exact integrity verification.")


def _check_cancellation(cancellation: object) -> CancellationToken | None:
    if cancellation is None:
        return None
    if not isinstance(cancellation, CancellationToken):
        raise TypeError("cancellation must be a CancellationToken or None.")
    return cancellation


def _check_cancel(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _text(value: object, maximum: int, label: str, *, nonempty: bool = True) -> str:
    if type(value) is not str or len(value) > maximum or (nonempty and not value):
        raise ValueError(f"{label} must be bounded text.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{label} must contain valid Unicode text.") from None
    return value


def _stable_id(value: object, label: str) -> str:
    if type(value) is not str or _ID_RE.fullmatch(value) is None:
        raise ValueError(f"{label} must be a canonical bounded identifier.")
    return value


def _native_index(value: object, label: str, maximum: int = MAX_EXACT_MATRIX_ROWS - 1) -> int:
    if type(value) is not int:
        raise TypeError(f"{label} must be an integer, not a boolean.")
    if not 0 <= value <= maximum:
        raise ValueError(f"{label} is outside the supported row or column range.")
    return value


def _raw_number(value: object, label: str) -> str:
    if type(value) is not str:
        raise ValueError(f"{label} must be exact numeric text of at most 256 characters.")
    try:
        parse_exact(value)
    except ExactNumberLimitError:
        raise
    except (TypeError, ValueError, ArithmeticError):
        raise ValueError(f"{label} is not valid bounded exact numeric text.") from None
    return value


def _raw_rows(value: object, label: str) -> tuple[tuple[str, ...], ...]:
    if type(value) is not tuple or not 1 <= len(value) <= MAX_EXACT_MATRIX_ROWS:
        raise ValueError(f"{label} must be an immutable 1–20 row matrix.")
    rows: list[tuple[str, ...]] = []
    width: int | None = None
    for row in value:
        if type(row) is not tuple or not 2 <= len(row) <= MAX_EXACT_MATRIX_COLUMNS:
            raise ValueError(f"{label} rows must be immutable augmented rows of width 2–21.")
        if width is None:
            width = len(row)
        elif len(row) != width:
            raise ValueError(f"{label} must be rectangular.")
        rows.append(tuple(_raw_number(cell, label) for cell in row))
    return tuple(rows)


def _raw_vector(value: object, label: str, *, minimum: int, maximum: int) -> tuple[str, ...]:
    if type(value) is not tuple or not minimum <= len(value) <= maximum:
        raise ValueError(f"{label} must be a bounded immutable vector.")
    return tuple(_raw_number(item, label) for item in value)


def _column_indices(value: object, label: str, *, width: int) -> tuple[int, ...]:
    if type(value) is not tuple or len(value) > width:
        raise ValueError(f"{label} must be a bounded immutable column tuple.")
    if any(type(item) is not int for item in value):
        raise TypeError(f"{label} entries must be integers, not booleans.")
    if tuple(sorted(set(value))) != value or any(item < 0 or item >= width for item in value):
        raise ValueError(f"{label} must contain ascending unique in-range columns.")
    return value


def _fraction_rows(
    rows: tuple[tuple[str, ...], ...],
    cancellation: CancellationToken | None = None,
) -> RationalMatrix:
    parsed: list[tuple[Fraction, ...]] = []
    for row in rows:
        _check_cancel(cancellation)
        parsed_row: list[Fraction] = []
        for cell in row:
            _check_cancel(cancellation)
            parsed_row.append(check_rational_complexity(parse_exact(cell)))
        parsed.append(tuple(parsed_row))
    return freeze_rational_matrix(tuple(parsed), cancellation=cancellation)


def _fraction_text(value: Fraction) -> str:
    check_rational_complexity(value)
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


def _same_claim(left: "MistakeOperationClaim", right: "MistakeOperationClaim") -> bool:
    if (left.kind, left.target, left.source) != (right.kind, right.target, right.source):
        return False
    if left.factor is None or right.factor is None:
        return left.factor is right.factor
    return parse_exact(left.factor) == parse_exact(right.factor)


@dataclass(frozen=True, slots=True)
class MistakeOperationClaim:
    """Raw operation claim; zero scaling stays inert and is never a RowOperation."""

    kind: str
    target: int
    source: int | None = None
    factor: str | None = None

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in {"swap", "scale", "replace"}:
            raise ValueError("A mistake operation claim must be swap, scale, or replace.")
        _native_index(self.target, "target")
        if self.kind == "swap":
            _native_index(self.source, "source")
            if self.target == self.source or self.factor is not None:
                raise ValueError("A swap claim needs distinct rows and no factor.")
        elif self.kind == "scale":
            if self.source is not None or self.factor is None:
                raise ValueError("A scale claim needs factor text and no source row.")
            _raw_number(self.factor, "operation factor")
        else:
            _native_index(self.source, "source")
            if self.target == self.source or self.factor is None:
                raise ValueError("A replacement claim needs distinct rows and factor text.")
            _raw_number(self.factor, "operation factor")


@dataclass(frozen=True, slots=True)
class MistakeClassificationClaim:
    classification: str

    def __post_init__(self) -> None:
        if type(self.classification) is not str or self.classification not in _SOLUTION_KINDS:
            raise ValueError("A classification claim must use a supported exact outcome kind.")


MistakeClaim: TypeAlias = MistakeOperationClaim | MistakeClassificationClaim


def _copy_claim(value: object) -> MistakeClaim:
    if type(value) is MistakeOperationClaim:
        return MistakeOperationClaim(value.kind, value.target, value.source, value.factor)
    if type(value) is MistakeClassificationClaim:
        return MistakeClassificationClaim(value.classification)
    raise TypeError("A mistake claim must use a supported immutable tagged union.")


@dataclass(frozen=True, slots=True)
class MistakeStep:
    id: str
    kind: str
    caption: str
    claim: MistakeClaim
    shown_rows: tuple[tuple[str, ...], ...] | None = None

    def __post_init__(self) -> None:
        _stable_id(self.id, "step ID")
        _text(self.caption, MAX_MISTAKE_CAPTION_CHARS, "step caption")
        claim = _copy_claim(self.claim)
        object.__setattr__(self, "claim", claim)
        if type(self.kind) is not str:
            raise TypeError("A mistake step kind must be a string.")
        if self.kind == "row_operation":
            if type(claim) is not MistakeOperationClaim or self.shown_rows is None:
                raise TypeError("A row-operation step needs an operation claim and displayed rows.")
            rows = _raw_rows(self.shown_rows, "displayed rows")
            object.__setattr__(self, "shown_rows", rows)
        elif self.kind == "classification":
            if type(claim) is not MistakeClassificationClaim or self.shown_rows is not None:
                raise TypeError("A classification step needs a classification claim and no row display.")
        else:
            raise ValueError("A mistake step kind must be row_operation or classification.")


@dataclass(frozen=True, slots=True)
class MistakeOutcome:
    """Bounded raw exact evidence for one of the three solution kinds."""

    kind: str
    coefficient_rank: int
    augmented_rank: int
    solution: tuple[str, ...] | None = None
    pivot_columns: tuple[int, ...] | None = None
    free_columns: tuple[int, ...] | None = None
    particular: tuple[str, ...] | None = None
    basis_vectors: tuple[tuple[str, ...], ...] | None = None
    contradiction_row: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in _SOLUTION_KINDS:
            raise ValueError("An outcome kind must be unique, infinite, or no_solution.")
        for name in ("coefficient_rank", "augmented_rank"):
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value <= MAX_EXACT_MATRIX_ROWS:
                raise ValueError(f"{name} must be a bounded exact integer.")
        if self.kind == "unique":
            if self.solution is None or any(
                value is not None
                for value in (
                    self.pivot_columns,
                    self.free_columns,
                    self.particular,
                    self.basis_vectors,
                    self.contradiction_row,
                )
            ):
                raise ValueError("A unique outcome contains only a solution vector and ranks.")
            solution = _raw_vector(
                self.solution, "unique solution", minimum=1, maximum=MAX_EXACT_MATRIX_COLUMNS - 1
            )
            if self.coefficient_rank != len(solution) or self.augmented_rank != self.coefficient_rank:
                raise ValueError("Unique ranks must equal the number of coefficient variables.")
            object.__setattr__(self, "solution", solution)
        elif self.kind == "infinite":
            if self.solution is not None or self.particular is None or self.free_columns is None or self.basis_vectors is None or self.contradiction_row is not None or self.pivot_columns is None:
                raise ValueError("An infinite outcome needs pivots, free columns, a particular, and a basis.")
            particular = _raw_vector(
                self.particular, "particular solution", minimum=1, maximum=MAX_EXACT_MATRIX_COLUMNS - 1
            )
            width = len(particular)
            pivots = _column_indices(self.pivot_columns, "pivot columns", width=width)
            free = _column_indices(self.free_columns, "free columns", width=width)
            if not free or set(pivots).intersection(free) or set(pivots).union(free) != set(range(width)):
                raise ValueError("Infinite pivot and free columns must partition coefficient columns.")
            if len(pivots) != self.coefficient_rank or self.augmented_rank != self.coefficient_rank:
                raise ValueError("Infinite outcome ranks must match its coefficient pivots.")
            if type(self.basis_vectors) is not tuple or len(self.basis_vectors) != len(free):
                raise ValueError("An infinite outcome needs one basis vector per free column.")
            basis: list[tuple[str, ...]] = []
            for free_column, vector in zip(free, self.basis_vectors):
                raw_vector = _raw_vector(vector, "basis vector", minimum=width, maximum=width)
                exact = tuple(parse_exact(item) for item in raw_vector)
                if exact[free_column] != 1 or any(
                    exact[column] != 0 for column in free if column != free_column
                ):
                    raise ValueError("Each basis vector needs its canonical unit free coordinate.")
                basis.append(raw_vector)
            object.__setattr__(self, "particular", particular)
            object.__setattr__(self, "pivot_columns", pivots)
            object.__setattr__(self, "free_columns", free)
            object.__setattr__(self, "basis_vectors", tuple(basis))
        else:
            if self.solution is not None or self.pivot_columns is not None or self.free_columns is not None or self.particular is not None or self.basis_vectors is not None or self.contradiction_row is None:
                raise ValueError("A no-solution outcome contains only ranks and contradiction evidence.")
            row = _raw_vector(
                self.contradiction_row,
                "contradiction row",
                minimum=2,
                maximum=MAX_EXACT_MATRIX_COLUMNS,
            )
            exact_row = tuple(parse_exact(item) for item in row)
            if any(item != 0 for item in exact_row[:-1]) or exact_row[-1] != 1:
                raise ValueError("Contradiction evidence must be normalized to the row 0 = 1.")
            if self.augmented_rank != self.coefficient_rank + 1:
                raise ValueError("A no-solution outcome must add one augmented pivot.")
            object.__setattr__(self, "contradiction_row", row)


def _copy_outcome(value: object) -> MistakeOutcome:
    if type(value) is not MistakeOutcome:
        raise TypeError("Outcome evidence must use the exact immutable MistakeOutcome type.")
    return MistakeOutcome(
        value.kind,
        value.coefficient_rank,
        value.augmented_rank,
        solution=value.solution,
        pivot_columns=value.pivot_columns,
        free_columns=value.free_columns,
        particular=value.particular,
        basis_vectors=value.basis_vectors,
        contradiction_row=value.contradiction_row,
    )


@dataclass(frozen=True, slots=True)
class MistakeRepair:
    kind: str
    operation: MistakeOperationClaim | None = None
    rows: tuple[tuple[str, ...], ...] | None = None
    classification: str | None = None
    evidence: MistakeOutcome | None = None

    def __post_init__(self) -> None:
        if type(self.kind) is not str:
            raise TypeError("A repair kind must be a string.")
        if self.kind == "row_operation":
            if type(self.operation) is not MistakeOperationClaim or self.rows is None or self.classification is not None or self.evidence is not None:
                raise ValueError("A row repair needs one legal operation and its resulting rows only.")
            operation = _copy_claim(self.operation)
            if operation.kind == "scale" and parse_exact(operation.factor or "") == 0:
                raise ValueError("A corrected row repair cannot scale by zero.")
            object.__setattr__(self, "operation", operation)
            object.__setattr__(self, "rows", _raw_rows(self.rows, "repair rows"))
        elif self.kind == "classification":
            if self.operation is not None or self.rows is not None or type(self.classification) is not str or self.classification not in _SOLUTION_KINDS or type(self.evidence) is not MistakeOutcome:
                raise ValueError("A classification repair needs its corrected kind and exact evidence only.")
            object.__setattr__(self, "evidence", _copy_outcome(self.evidence))
        else:
            raise ValueError("A repair kind must be row_operation or classification.")


@dataclass(frozen=True, slots=True)
class MistakeCorrectedResult:
    rref_rows: tuple[tuple[str, ...], ...]
    outcome: MistakeOutcome

    def __post_init__(self) -> None:
        object.__setattr__(self, "rref_rows", _raw_rows(self.rref_rows, "canonical RREF rows"))
        object.__setattr__(self, "outcome", _copy_outcome(self.outcome))


@dataclass(frozen=True, slots=True)
class MistakeOracle:
    first_invalid_step_index: int
    repair: MistakeRepair
    corrected_result: MistakeCorrectedResult

    def __post_init__(self) -> None:
        if type(self.first_invalid_step_index) is not int:
            raise TypeError("first_invalid_step_index must be an integer, not a boolean.")
        if not 0 <= self.first_invalid_step_index < MAX_MISTAKE_STEPS:
            raise ValueError("first_invalid_step_index is outside the supported step range.")
        if type(self.repair) is not MistakeRepair or type(self.corrected_result) is not MistakeCorrectedResult:
            raise TypeError("A mistake oracle needs validated repair and corrected-result records.")
        repair = self.repair
        if repair.kind == "row_operation":
            assert repair.operation is not None and repair.rows is not None
            repair = MistakeRepair("row_operation", repair.operation, repair.rows)
        else:
            repair = MistakeRepair(
                "classification",
                classification=repair.classification,
                evidence=repair.evidence,
            )
        corrected = MistakeCorrectedResult(self.corrected_result.rref_rows, self.corrected_result.outcome)
        object.__setattr__(self, "repair", repair)
        object.__setattr__(self, "corrected_result", corrected)


@dataclass(frozen=True, slots=True)
class MistakeExercise:
    id: str
    kind: str
    trust_status: str
    title: str
    prompt: str
    initial_rows: tuple[tuple[str, ...], ...]
    steps: tuple[MistakeStep, ...]
    oracle: MistakeOracle

    def __post_init__(self) -> None:
        _stable_id(self.id, "exercise ID")
        if type(self.kind) is not str or self.kind not in _MISTAKE_KINDS:
            raise ValueError("Exercise kind is not in the closed Task27 set.")
        if self.trust_status != "intentionally_untrusted" or type(self.trust_status) is not str:
            raise ValueError("Task27 exercise content must remain intentionally untrusted.")
        _text(self.title, MAX_MISTAKE_TITLE_CHARS, "exercise title")
        _text(self.prompt, MAX_MISTAKE_PROMPT_CHARS, "exercise prompt")
        initial = _raw_rows(self.initial_rows, "initial rows")
        if type(self.steps) is not tuple or not 1 <= len(self.steps) <= MAX_MISTAKE_STEPS:
            raise ValueError("An exercise needs an immutable sequence of 1–20 steps.")
        if any(type(step) is not MistakeStep for step in self.steps):
            raise TypeError("Exercise steps must be validated MistakeStep records.")
        steps = tuple(MistakeStep(step.id, step.kind, step.caption, step.claim, step.shown_rows) for step in self.steps)
        object.__setattr__(self, "steps", steps)
        if len({step.id for step in steps}) != len(steps):
            raise ValueError("Step IDs must be unique within an exercise.")
        height, width = len(initial), len(initial[0])
        for step in steps:
            if step.shown_rows is not None and (
                len(step.shown_rows) != height or len(step.shown_rows[0]) != width
            ):
                raise ValueError("Displayed step matrices must match the initial augmented dimensions.")
            claim = step.claim
            if type(claim) is MistakeOperationClaim and (
                claim.target >= height or (claim.source is not None and claim.source >= height)
            ):
                raise ValueError("A step operation row is outside the exercise matrix.")
        if type(self.oracle) is not MistakeOracle:
            raise TypeError("Exercise oracle must use a validated MistakeOracle.")
        oracle = MistakeOracle(
            self.oracle.first_invalid_step_index,
            self.oracle.repair,
            self.oracle.corrected_result,
        )
        object.__setattr__(self, "oracle", oracle)
        if self.oracle.first_invalid_step_index >= len(self.steps):
            raise ValueError("The first-invalid index must address an exercise step.")
        if self.oracle.repair.kind == "row_operation":
            assert self.oracle.repair.rows is not None
            if len(self.oracle.repair.rows) != height or len(self.oracle.repair.rows[0]) != width:
                raise ValueError("Repair rows must match the initial augmented dimensions.")
        if (
            len(self.oracle.corrected_result.rref_rows) != height
            or len(self.oracle.corrected_result.rref_rows[0]) != width
        ):
            raise ValueError("Corrected RREF rows must match the exercise matrix dimensions.")
        if self.oracle.corrected_result.outcome.kind == "unique":
            assert self.oracle.corrected_result.outcome.solution is not None
            if len(self.oracle.corrected_result.outcome.solution) != width - 1:
                raise ValueError("Unique outcome solution width must match the exercise variables.")
        elif self.oracle.corrected_result.outcome.kind == "infinite":
            assert self.oracle.corrected_result.outcome.particular is not None
            if len(self.oracle.corrected_result.outcome.particular) != width - 1:
                raise ValueError("Family outcome width must match the exercise variables.")
        elif len(self.oracle.corrected_result.outcome.contradiction_row or ()) != width:
            raise ValueError("Contradiction outcome width must match the augmented matrix.")
        object.__setattr__(self, "initial_rows", initial)


def _catalog_object_fields(value: object) -> tuple[tuple[str, object], ...] | None:
    """Return the compact JSON fields for one public catalogue record."""

    if type(value) is MistakeCatalog:
        return (("schema_version", value.schema_version), ("exercises", value.exercises))
    if type(value) is MistakeExercise:
        return (
            ("id", value.id),
            ("kind", value.kind),
            ("trust_status", value.trust_status),
            ("title", value.title),
            ("prompt", value.prompt),
            ("initial_rows", value.initial_rows),
            ("steps", value.steps),
            ("oracle", value.oracle),
        )
    if type(value) is MistakeStep:
        pairs = [("id", value.id), ("kind", value.kind), ("caption", value.caption)]
        claim = value.claim
        if type(claim) is MistakeOperationClaim:
            pairs.append(("claim", claim))
            assert value.shown_rows is not None
            pairs.append(("shown_rows", value.shown_rows))
        else:
            assert type(claim) is MistakeClassificationClaim
            pairs.append(("claim", claim.classification))
        return tuple(pairs)
    if type(value) is MistakeOperationClaim:
        pairs = [("kind", value.kind), ("target", value.target)]
        if value.source is not None:
            pairs.append(("source", value.source))
        if value.factor is not None:
            pairs.append(("factor", value.factor))
        return tuple(pairs)
    if type(value) is MistakeOracle:
        return (
            ("first_invalid_step_index", value.first_invalid_step_index),
            ("repair_at_first_invalid", value.repair),
            ("corrected_result", value.corrected_result),
        )
    if type(value) is MistakeRepair:
        if value.kind == "row_operation":
            assert value.operation is not None and value.rows is not None
            return (("kind", value.kind), ("operation", value.operation), ("rows", value.rows))
        assert value.evidence is not None and value.classification is not None
        return (
            ("kind", value.kind),
            ("classification", value.classification),
            ("evidence", value.evidence),
        )
    if type(value) is MistakeCorrectedResult:
        return (("rref_rows", value.rref_rows), ("outcome", value.outcome))
    if type(value) is MistakeOutcome:
        fields: list[tuple[str, object]] = [
            ("kind", value.kind),
            ("coefficient_rank", value.coefficient_rank),
            ("augmented_rank", value.augmented_rank),
        ]
        if value.kind == "unique":
            assert value.solution is not None
            fields.append(("solution", value.solution))
        elif value.kind == "infinite":
            assert value.pivot_columns is not None and value.free_columns is not None
            assert value.particular is not None and value.basis_vectors is not None
            fields.extend((
                ("pivot_columns", value.pivot_columns),
                ("free_columns", value.free_columns),
                ("particular", value.particular),
                ("basis_vectors", value.basis_vectors),
            ))
        else:
            assert value.contradiction_row is not None
            fields.append(("contradiction_row", value.contradiction_row))
        return tuple(fields)
    return None


def _check_catalog_budget(catalog: object) -> None:
    """Apply JSON depth/node/compact-byte limits to direct record construction too."""

    stack: list[tuple[object, int]] = [(catalog, 0)]
    node_count = 0
    compact_bytes = 0
    while stack:
        value, parent_depth = stack.pop()
        node_count += 1
        if node_count > MAX_MISTAKE_CATALOG_NODES:
            raise ValueError("Mistake catalogue exceeds the JSON node limit.")
        fields = _catalog_object_fields(value)
        if fields is not None:
            depth = parent_depth + 1
            if depth > MAX_MISTAKE_CATALOG_DEPTH:
                raise ValueError("Mistake catalogue exceeds the JSON depth limit.")
            compact_bytes += 2 + max(0, len(fields) - 1)
            node_count += len(fields)
            if node_count > MAX_MISTAKE_CATALOG_NODES:
                raise ValueError("Mistake catalogue exceeds the JSON node limit.")
            for key, child in fields:
                compact_bytes += len(json.dumps(key, ensure_ascii=False).encode("utf-8")) + 1
                stack.append((child, depth))
        elif type(value) is tuple:
            depth = parent_depth + 1
            if depth > MAX_MISTAKE_CATALOG_DEPTH:
                raise ValueError("Mistake catalogue exceeds the JSON depth limit.")
            compact_bytes += 2 + max(0, len(value) - 1)
            for child in value:
                stack.append((child, depth))
        elif type(value) is str:
            compact_bytes += len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
        elif type(value) is int:
            compact_bytes += len(str(value))
        elif value is None:
            compact_bytes += 4
        elif type(value) is bool:
            compact_bytes += 4 if value else 5
        else:
            raise TypeError("Mistake catalogue contains a value outside its JSON types.")
        if compact_bytes > MAX_MISTAKE_CATALOG_BYTES:
            raise ValueError("Mistake catalogue exceeds the UTF-8 byte limit.")


@dataclass(frozen=True, slots=True)
class MistakeCatalog:
    schema_version: int
    exercises: tuple[MistakeExercise, ...]

    def __post_init__(self) -> None:
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError("Mistake catalogue schema_version must be exact integer 1.")
        if type(self.exercises) is not tuple or not 1 <= len(self.exercises) <= MAX_MISTAKE_EXERCISES:
            raise ValueError("A catalogue needs an immutable sequence of 1–20 exercises.")
        if any(type(item) is not MistakeExercise for item in self.exercises):
            raise TypeError("Catalogue entries must be validated MistakeExercise records.")
        exercises = tuple(
            MistakeExercise(
                item.id,
                item.kind,
                item.trust_status,
                item.title,
                item.prompt,
                item.initial_rows,
                item.steps,
                item.oracle,
            )
            for item in self.exercises
        )
        object.__setattr__(self, "exercises", exercises)
        if len({item.id for item in exercises}) != len(exercises):
            raise ValueError("Exercise IDs must be unique within a catalogue.")
        _check_catalog_budget(self)


@dataclass(frozen=True, slots=True)
class MistakePromptStep:
    id: str
    kind: str
    caption: str
    claim: MistakeClaim
    shown_rows: tuple[tuple[str, ...], ...] | None

    def __post_init__(self) -> None:
        # Reuse the content-step invariant, but keep this answer-free projection
        # type distinct so an oracle cannot be reached through a prompt object.
        checked = MistakeStep(self.id, self.kind, self.caption, self.claim, self.shown_rows)
        object.__setattr__(self, "claim", checked.claim)
        object.__setattr__(self, "shown_rows", checked.shown_rows)


@dataclass(frozen=True, slots=True)
class MistakeExercisePrompt:
    exercise_id: str
    title: str
    prompt: str
    initial_rows: tuple[tuple[str, ...], ...]
    steps: tuple[MistakePromptStep, ...]
    trust_label: str

    def __post_init__(self) -> None:
        _stable_id(self.exercise_id, "exercise ID")
        _text(self.title, MAX_MISTAKE_TITLE_CHARS, "exercise title")
        _text(self.prompt, MAX_MISTAKE_PROMPT_CHARS, "exercise prompt")
        object.__setattr__(self, "initial_rows", _raw_rows(self.initial_rows, "initial rows"))
        if type(self.steps) is not tuple or not 1 <= len(self.steps) <= MAX_MISTAKE_STEPS or any(type(step) is not MistakePromptStep for step in self.steps):
            raise ValueError("A learner prompt needs bounded immutable steps.")
        steps = tuple(MistakePromptStep(step.id, step.kind, step.caption, step.claim, step.shown_rows) for step in self.steps)
        if len({step.id for step in steps}) != len(steps):
            raise ValueError("Prompt step IDs must be unique.")
        height, width = len(self.initial_rows), len(self.initial_rows[0])
        for step in steps:
            if step.shown_rows is not None and (
                len(step.shown_rows) != height or len(step.shown_rows[0]) != width
            ):
                raise ValueError("Prompt step rows must match the initial augmented dimensions.")
            if type(step.claim) is MistakeOperationClaim and (
                step.claim.target >= height or (step.claim.source is not None and step.claim.source >= height)
            ):
                raise ValueError("Prompt operation rows must address the displayed matrix.")
        object.__setattr__(self, "steps", steps)
        if type(self.trust_label) is not str:
            raise TypeError("The answer-free prompt trust label must be a string.")
        if self.trust_label != "intentionally incorrect work":
            raise ValueError("The answer-free prompt must visibly label intentionally incorrect work.")


@dataclass(frozen=True, slots=True)
class MistakeSelectionFeedback:
    exercise_id: str
    status: str

    def __post_init__(self) -> None:
        _stable_id(self.exercise_id, "exercise ID")
        if type(self.status) is not str or self.status not in {"valid_prefix", "first_mistake_selected", "later_step"}:
            raise ValueError("Selection feedback must use a bounded non-answer status.")


@dataclass(frozen=True, slots=True)
class MistakeIntegrityCheck:
    exercise_id: str
    prefix_valid: bool
    marked_step_invalid: bool
    corrected_result_valid: bool
    issues: tuple[str, ...]

    def __post_init__(self) -> None:
        _stable_id(self.exercise_id, "exercise ID")
        for name in ("prefix_valid", "marked_step_invalid", "corrected_result_valid"):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"{name} must be a boolean.")
        if type(self.issues) is not tuple or len(self.issues) > MAX_MISTAKE_ISSUES or any(
            type(code) is not str or code not in _INTEGRITY_ISSUES for code in self.issues
        ):
            raise ValueError("Integrity issues must be a bounded tuple of fixed codes.")
        if not self.issues and not (self.prefix_valid and self.marked_step_invalid and self.corrected_result_valid):
            raise ValueError("A passing integrity record must verify every required property.")
        if self.marked_step_invalid and not self.prefix_valid:
            raise ValueError("A marked step cannot be verified before its prefix is valid.")
        if self.corrected_result_valid and not (self.prefix_valid and self.marked_step_invalid):
            raise ValueError("A corrected result cannot be verified before the first-fault proof.")


@dataclass(frozen=True, slots=True)
class MistakeCatalogIntegrity:
    checks: tuple[MistakeIntegrityCheck, ...]

    def __post_init__(self) -> None:
        if type(self.checks) is not tuple or not 1 <= len(self.checks) <= MAX_MISTAKE_EXERCISES:
            raise ValueError("Catalogue integrity needs bounded immutable checks.")
        if any(type(item) is not MistakeIntegrityCheck for item in self.checks):
            raise TypeError("Catalogue integrity contains an unvalidated check.")
        object.__setattr__(self, "checks", tuple(
            MistakeIntegrityCheck(
                item.exercise_id,
                item.prefix_valid,
                item.marked_step_invalid,
                item.corrected_result_valid,
                item.issues,
            )
            for item in self.checks
        ))

    @property
    def verified(self) -> bool:
        return all(
            check.prefix_valid and check.marked_step_invalid and check.corrected_result_valid and not check.issues
            for check in self.checks
        )


@dataclass(frozen=True, slots=True)
class MistakeRepairFeedback:
    exercise_id: str
    status: str
    completed: bool
    issue_codes: tuple[str, ...]
    practice_check: PracticeCheckResult | None = None

    def __post_init__(self) -> None:
        _stable_id(self.exercise_id, "exercise ID")
        if type(self.status) is not str or self.status not in {"wrong_step", "correct", "incorrect"}:
            raise ValueError("Repair feedback has an unsupported status.")
        if type(self.completed) is not bool:
            raise TypeError("Repair completion status must be boolean.")
        if type(self.issue_codes) is not tuple or len(self.issue_codes) > MAX_MISTAKE_ISSUES or any(
            type(code) is not str or code not in _REPAIR_ISSUES for code in self.issue_codes
        ):
            raise ValueError("Repair feedback issues must be bounded fixed codes.")
        if self.status == "correct" and (not self.completed or self.issue_codes):
            raise ValueError("Correct repair feedback must be complete and issue-free.")
        if self.status != "correct" and self.completed:
            raise ValueError("Only correct repair feedback may be complete.")
        if self.practice_check is not None and type(self.practice_check) is not PracticeCheckResult:
            raise TypeError("practice_check must be a validated Task21 result or None.")
        if self.practice_check is not None:
            check = self.practice_check
            feedback: list[PracticeCellFeedback] = []
            for cell in check.cell_feedback:
                if type(cell) is not PracticeCellFeedback:
                    raise TypeError("practice_check contains unvalidated cell feedback.")
                feedback.append(PracticeCellFeedback(
                    cell.row_index,
                    cell.row_id,
                    cell.column_index,
                    cell.column_id,
                    cell.raw_text,
                    cell.parsed_value,
                    cell.expected_value,
                    cell.matches,
                    cell.issue,
                ))
            copied = PracticeCheckResult(
                check.status,
                None if check.operation is None else RowOperation(
                    check.operation.kind,
                    check.operation.target,
                    check.operation.source,
                    check.operation.factor,
                ),
                check.goal_kind,
                check.proposed_progress,
                tuple(feedback),
                check.issues,
                check.explanation,
            )
            object.__setattr__(self, "practice_check", copied)


@dataclass(frozen=True, slots=True)
class MistakeReveal:
    exercise_id: str
    marked_step_index: int
    repair_rows: tuple[tuple[str, ...], ...]
    repair: MistakeRepair
    corrected_result: MistakeCorrectedResult

    def __post_init__(self) -> None:
        _stable_id(self.exercise_id, "exercise ID")
        if type(self.marked_step_index) is not int or not 0 <= self.marked_step_index < MAX_MISTAKE_STEPS:
            raise ValueError("Reveal step must be a bounded exact integer.")
        object.__setattr__(self, "repair_rows", _raw_rows(self.repair_rows, "revealed repair rows"))
        if type(self.repair) is not MistakeRepair or type(self.corrected_result) is not MistakeCorrectedResult:
            raise TypeError("A reveal needs verified repair and corrected-result records.")
        if len(self.repair_rows) != len(self.corrected_result.rref_rows) or len(self.repair_rows[0]) != len(self.corrected_result.rref_rows[0]):
            raise ValueError("Reveal repair rows must match the corrected matrix dimensions.")
        repair = self.repair
        if repair.kind == "row_operation":
            assert repair.operation is not None and repair.rows is not None
            repair = MistakeRepair("row_operation", repair.operation, repair.rows)
        else:
            repair = MistakeRepair("classification", classification=repair.classification, evidence=repair.evidence)
        corrected = MistakeCorrectedResult(self.corrected_result.rref_rows, self.corrected_result.outcome)
        object.__setattr__(self, "repair", repair)
        object.__setattr__(self, "corrected_result", corrected)
        if self.repair.kind == "row_operation" and self.repair.rows != self.repair_rows:
            raise ValueError("Row repair reveal must carry its exact immediate repair rows.")


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise MistakeCatalogError("Duplicate JSON object keys are not allowed.")
        result[key] = value
    return result


def _reject_constant(_value: str) -> object:
    raise MistakeCatalogError("JSON floating-point scalars are not supported.")


def _preflight_json(text: str) -> None:
    """Enforce depth and node caps before json.loads allocates the object tree."""

    depth = 0
    nodes = 0
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t\r\n,:":
            index += 1
            continue
        if char == '"':
            nodes += 1
            index += 1
            while index < length:
                char = text[index]
                if char == "\\":
                    index += 2
                    continue
                if char == '"':
                    index += 1
                    break
                index += 1
        elif char in "[{":
            nodes += 1
            depth += 1
            if depth > MAX_MISTAKE_CATALOG_DEPTH:
                raise MistakeCatalogError("Mistake catalogue exceeds the JSON depth limit.")
            index += 1
        elif char in "]}":
            depth -= 1
            index += 1
        elif char == "-" or char in "0123456789":
            nodes += 1
            index += 1
            while index < length and text[index] in _JSON_NUMBER_TOKEN_CHARS:
                index += 1
        elif char in "tfn":
            nodes += 1
            while index < length and text[index].isalpha():
                index += 1
        else:
            index += 1
        if nodes > MAX_MISTAKE_CATALOG_NODES:
            raise MistakeCatalogError("Mistake catalogue exceeds the JSON node limit.")


def _check_json_tree(root: object) -> None:
    stack: list[tuple[object, int]] = [(root, 0)]
    node_count = 0
    while stack:
        node, depth = stack.pop()
        node_count += 1
        if node_count > MAX_MISTAKE_CATALOG_NODES:
            raise MistakeCatalogError("Mistake catalogue exceeds the JSON node limit.")
        if depth > MAX_MISTAKE_CATALOG_DEPTH:
            raise MistakeCatalogError("Mistake catalogue exceeds the JSON depth limit.")
        if type(node) is dict:
            node_count += len(node)  # Object member names are nodes too.
            if node_count > MAX_MISTAKE_CATALOG_NODES:
                raise MistakeCatalogError("Mistake catalogue exceeds the JSON node limit.")
            for key, value in node.items():
                if type(key) is not str:
                    raise MistakeCatalogError("Mistake catalogue object keys must be text.")
                stack.append((value, depth + 1))
        elif type(node) is list:
            for value in node:
                stack.append((value, depth + 1))


def _fields(value: object, expected: set[str], label: str) -> dict[str, object]:
    if type(value) is not dict:
        raise MistakeCatalogError(f"{label} must be a JSON object.")
    if set(value) != expected:
        raise MistakeCatalogError(f"{label} has missing or unknown fields.")
    return value


def _json_array(value: object, label: str) -> list[object]:
    if type(value) is not list:
        raise MistakeCatalogError(f"{label} must be a JSON array.")
    return value


def _parse_rows(value: object, label: str) -> tuple[tuple[str, ...], ...]:
    rows = _json_array(value, label)
    if not 1 <= len(rows) <= MAX_EXACT_MATRIX_ROWS:
        raise MistakeCatalogError(f"{label} exceeds the exact matrix row limit.")
    parsed: list[tuple[str, ...]] = []
    for row in rows:
        cells = _json_array(row, label)
        if not 2 <= len(cells) <= MAX_EXACT_MATRIX_COLUMNS:
            raise MistakeCatalogError(f"{label} exceeds the exact matrix column limit.")
        parsed.append(tuple(cells))  # Constructor performs strict cell validation.
    return tuple(parsed)


def _parse_vector(value: object, label: str) -> tuple[str, ...]:
    return tuple(_json_array(value, label))


def _parse_claim(value: object) -> MistakeOperationClaim:
    if type(value) is not dict:
        raise MistakeCatalogError("An operation claim must be an object.")
    kind = value.get("kind")
    if kind == "swap":
        obj = _fields(value, {"kind", "target", "source"}, "swap claim")
        return MistakeOperationClaim(obj["kind"], obj["target"], obj["source"])
    if kind == "scale":
        obj = _fields(value, {"kind", "target", "factor"}, "scale claim")
        return MistakeOperationClaim(obj["kind"], obj["target"], None, obj["factor"])
    if kind == "replace":
        obj = _fields(value, {"kind", "target", "source", "factor"}, "replacement claim")
        return MistakeOperationClaim(obj["kind"], obj["target"], obj["source"], obj["factor"])
    raise MistakeCatalogError("An operation claim uses an unsupported kind.")


def _parse_outcome(value: object) -> MistakeOutcome:
    if type(value) is not dict:
        raise MistakeCatalogError("Outcome evidence must be an object.")
    kind = value.get("kind")
    base = {"kind", "coefficient_rank", "augmented_rank"}
    if kind == "unique":
        obj = _fields(value, base | {"solution"}, "unique outcome")
        return MistakeOutcome(kind, obj["coefficient_rank"], obj["augmented_rank"], solution=_parse_vector(obj["solution"], "solution"))
    if kind == "infinite":
        obj = _fields(value, base | {"pivot_columns", "free_columns", "particular", "basis_vectors"}, "infinite outcome")
        basis = tuple(_parse_vector(vector, "basis vector") for vector in _json_array(obj["basis_vectors"], "basis vectors"))
        return MistakeOutcome(
            kind,
            obj["coefficient_rank"],
            obj["augmented_rank"],
            pivot_columns=tuple(_json_array(obj["pivot_columns"], "pivot columns")),
            free_columns=tuple(_json_array(obj["free_columns"], "free columns")),
            particular=_parse_vector(obj["particular"], "particular solution"),
            basis_vectors=basis,
        )
    if kind == "no_solution":
        obj = _fields(value, base | {"contradiction_row"}, "no-solution outcome")
        return MistakeOutcome(
            kind,
            obj["coefficient_rank"],
            obj["augmented_rank"],
            contradiction_row=_parse_vector(obj["contradiction_row"], "contradiction row"),
        )
    raise MistakeCatalogError("Outcome kind is unsupported.")


def _parse_repair(value: object) -> MistakeRepair:
    if type(value) is not dict:
        raise MistakeCatalogError("Repair evidence must be an object.")
    kind = value.get("kind")
    if kind == "row_operation":
        obj = _fields(value, {"kind", "operation", "rows"}, "row repair")
        return MistakeRepair("row_operation", _parse_claim(obj["operation"]), _parse_rows(obj["rows"], "repair rows"))
    if kind == "classification":
        obj = _fields(value, {"kind", "classification", "evidence"}, "classification repair")
        classification = obj["classification"]
        if classification == "no_solution":
            evidence_fields = {"coefficient_rank", "augmented_rank", "contradiction_row"}
        elif classification == "infinite":
            evidence_fields = {
                "coefficient_rank", "augmented_rank", "pivot_columns", "free_columns",
                "particular", "basis_vectors",
            }
        elif classification == "unique":
            evidence_fields = {"coefficient_rank", "augmented_rank", "solution"}
        else:
            raise MistakeCatalogError("Classification repair kind is unsupported.")
        evidence = _fields(obj["evidence"], evidence_fields, "classification repair evidence")
        # The repair tag is authoritative for this exact tagged union. The
        # prepared JSON keeps outcome evidence compact and omits a duplicate tag.
        tagged_evidence = dict(evidence)
        tagged_evidence["kind"] = classification
        return MistakeRepair(
            "classification",
            classification=classification,
            evidence=_parse_outcome(tagged_evidence),
        )
    raise MistakeCatalogError("Repair kind is unsupported.")


def _parse_exercise(value: object) -> MistakeExercise:
    obj = _fields(
        value,
        {"id", "kind", "trust_status", "title", "prompt", "initial_rows", "steps", "oracle"},
        "exercise",
    )
    raw_steps = _json_array(obj["steps"], "exercise steps")
    if not 1 <= len(raw_steps) <= MAX_MISTAKE_STEPS:
        raise MistakeCatalogError("An exercise has too many steps.")
    steps: list[MistakeStep] = []
    for value_step in raw_steps:
        if type(value_step) is not dict:
            raise MistakeCatalogError("A mistake step must be an object.")
        step_kind = value_step.get("kind")
        if step_kind == "row_operation":
            item = _fields(value_step, {"id", "kind", "caption", "claim", "shown_rows"}, "row-operation step")
            steps.append(MistakeStep(
                item["id"],
                "row_operation",
                item["caption"],
                _parse_claim(item["claim"]),
                _parse_rows(item["shown_rows"], "displayed rows"),
            ))
        elif step_kind == "classification":
            item = _fields(value_step, {"id", "kind", "caption", "claim"}, "classification step")
            steps.append(MistakeStep(
                item["id"],
                "classification",
                item["caption"],
                MistakeClassificationClaim(item["claim"]),
            ))
        else:
            raise MistakeCatalogError("Mistake step kind is unsupported.")

    oracle_data = _fields(obj["oracle"], {"first_invalid_step_index", "repair_at_first_invalid", "corrected_result"}, "mistake oracle")
    corrected_data = _fields(oracle_data["corrected_result"], {"rref_rows", "outcome"}, "corrected result")
    oracle = MistakeOracle(
        oracle_data["first_invalid_step_index"],
        _parse_repair(oracle_data["repair_at_first_invalid"]),
        MistakeCorrectedResult(
            _parse_rows(corrected_data["rref_rows"], "corrected RREF rows"),
            _parse_outcome(corrected_data["outcome"]),
        ),
    )
    return MistakeExercise(
        obj["id"],
        obj["kind"],
        obj["trust_status"],
        obj["title"],
        obj["prompt"],
        _parse_rows(obj["initial_rows"], "initial rows"),
        tuple(steps),
        oracle,
    )


def parse_mistake_catalog(data: str | bytes) -> MistakeCatalog:
    """Parse bounded JSON into inert immutable records; never runs exact solving."""

    if type(data) is bytes:
        if len(data) > MAX_MISTAKE_CATALOG_BYTES:
            raise MistakeCatalogError("Mistake catalogue exceeds the UTF-8 byte limit.")
        try:
            source = data.decode("utf-8")
        except UnicodeDecodeError:
            raise MistakeCatalogError("Mistake catalogue must be valid UTF-8 JSON.") from None
    elif type(data) is str:
        try:
            encoded = data.encode("utf-8")
        except UnicodeEncodeError:
            raise MistakeCatalogError("Mistake catalogue must contain valid Unicode JSON.") from None
        if len(encoded) > MAX_MISTAKE_CATALOG_BYTES:
            raise MistakeCatalogError("Mistake catalogue exceeds the UTF-8 byte limit.")
        source = data
    else:
        raise TypeError("Mistake catalogue input must be UTF-8 text or bytes.")
    _preflight_json(source)
    try:
        root = json.loads(
            source,
            object_pairs_hook=_object,
            parse_float=_reject_constant,
            parse_constant=_reject_constant,
        )
    except MistakeCatalogError:
        raise
    except (json.JSONDecodeError, RecursionError, UnicodeError, ValueError):
        raise MistakeCatalogError("Mistake catalogue is not bounded valid JSON.") from None
    _check_json_tree(root)
    obj = _fields(root, {"schema_version", "exercises"}, "mistake catalogue")
    raw_exercises = _json_array(obj["exercises"], "exercises")
    if not 1 <= len(raw_exercises) <= MAX_MISTAKE_EXERCISES:
        raise MistakeCatalogError("Mistake catalogue must contain 1–20 exercises.")
    try:
        return MistakeCatalog(obj["schema_version"], tuple(_parse_exercise(item) for item in raw_exercises))
    except ExactNumberLimitError:
        raise
    except MistakeCatalogError:
        raise
    except (TypeError, ValueError, ArithmeticError):
        raise MistakeCatalogError("Mistake catalogue fields or exact values are invalid.") from None


def _revalidate_catalog(
    value: object,
    cancellation: CancellationToken | None = None,
) -> MistakeCatalog:
    if type(value) is not MistakeCatalog:
        raise TypeError("catalog must be a MistakeCatalog.")
    _check_cancel(cancellation)
    if type(value.exercises) is not tuple or not 1 <= len(value.exercises) <= MAX_MISTAKE_EXERCISES:
        raise TypeError("catalog has no bounded immutable exercise tuple.")
    exercises: list[MistakeExercise] = []
    for exercise in value.exercises:
        _check_cancel(cancellation)
        if type(exercise) is not MistakeExercise:
            raise TypeError("catalog entry is not an exact MistakeExercise.")
        if type(exercise.steps) is not tuple or not 1 <= len(exercise.steps) <= MAX_MISTAKE_STEPS:
            raise TypeError("catalog exercise has no bounded immutable step tuple.")
        steps: list[MistakeStep] = []
        for step in exercise.steps:
            _check_cancel(cancellation)
            if type(step) is not MistakeStep:
                raise TypeError("catalog step is not an exact MistakeStep.")
            steps.append(MistakeStep(step.id, step.kind, step.caption, step.claim, step.shown_rows))
        if type(exercise.oracle) is not MistakeOracle:
            raise TypeError("catalog exercise oracle is not an exact MistakeOracle.")
        exercises.append(MistakeExercise(
            exercise.id,
            exercise.kind,
            exercise.trust_status,
            exercise.title,
            exercise.prompt,
            exercise.initial_rows,
            tuple(steps),
            exercise.oracle,
        ))
    _check_cancel(cancellation)
    return MistakeCatalog(value.schema_version, tuple(exercises))


def find_mistake(catalog: MistakeCatalog, exercise_id: str) -> MistakeExercise:
    """Return a full inert record for controller/integrity code, never a prompt projection."""

    return _find_revalidated(catalog, exercise_id, None)


def _find_revalidated(
    catalog: MistakeCatalog,
    exercise_id: str,
    cancellation: CancellationToken | None,
) -> MistakeExercise:
    checked = _revalidate_catalog(catalog, cancellation)
    stable_id = _stable_id(exercise_id, "exercise ID")
    for exercise in checked.exercises:
        if exercise.id == stable_id:
            return exercise
    raise KeyError("Unknown mistake exercise ID.")


def mistake_exercise_prompt(catalog: MistakeCatalog, exercise_id: str) -> MistakeExercisePrompt:
    """Build the answer-free learner projection without solving or revealing oracle fields."""

    exercise = find_mistake(catalog, exercise_id)
    steps = tuple(
        MistakePromptStep(step.id, step.kind, step.caption, step.claim, step.shown_rows)
        for step in exercise.steps
    )
    return MistakeExercisePrompt(
        exercise.id,
        exercise.title,
        exercise.prompt,
        exercise.initial_rows,
        steps,
        "intentionally incorrect work",
    )


def _row_operation(claim: MistakeOperationClaim, matrix: RationalMatrix) -> RowOperation:
    if claim.target >= len(matrix) or (claim.source is not None and claim.source >= len(matrix)):
        raise IndexError("row claim is outside the exercise matrix.")
    if claim.kind == "swap":
        assert claim.source is not None
        return RowOperation("swap", claim.target, claim.source)
    assert claim.factor is not None
    factor = check_rational_complexity(parse_exact(claim.factor))
    return RowOperation(claim.kind, claim.target, claim.source, factor)


def _same_rows(left: RationalMatrix, right_raw: tuple[tuple[str, ...], ...], cancellation: CancellationToken | None) -> bool:
    return left == _fraction_rows(right_raw, cancellation)


def _failure(
    exercise: MistakeExercise,
    *,
    prefix_valid: bool,
    marked_step_invalid: bool = False,
    issue: str,
) -> MistakeIntegrityCheck:
    return MistakeIntegrityCheck(
        exercise.id,
        prefix_valid,
        marked_step_invalid,
        False,
        (issue,),
    )


def _fault_assessment(
    exercise: MistakeExercise,
    prefix: RationalMatrix,
    step: MistakeStep,
    cancellation: CancellationToken | None,
) -> tuple[bool, bool]:
    """Return whether the step is invalid and whether its declared reason fits."""

    if step.kind == "classification":
        assert type(step.claim) is MistakeClassificationClaim
        result = _solve_exact(prefix, cancellation)
        if step.claim.classification == result.kind:
            return False, True
        if exercise.kind == "contradiction_labeled_infinite":
            return True, step.claim.classification == "infinite" and result.kind == "no_solution" and result.contradiction_row is not None
        if exercise.kind == "free_variable_labeled_unique":
            return True, step.claim.classification == "unique" and result.kind == "infinite" and bool(result.free_columns)
        return True, False

    assert type(step.claim) is MistakeOperationClaim and step.shown_rows is not None
    claim = step.claim
    if claim.target >= len(prefix) or (claim.source is not None and claim.source >= len(prefix)):
        return False, False
    shown = _fraction_rows(step.shown_rows, cancellation)
    try:
        operation = _row_operation(claim, prefix)
    except ExactNumberLimitError:
        raise
    except ValueError:
        is_zero_scale = claim.kind == "scale" and claim.factor is not None and parse_exact(claim.factor) == 0
        display_matches_zero_scale = (
            is_zero_scale
            and all(shown[row] == prefix[row] for row in range(len(prefix)) if row != claim.target)
            and all(value == 0 for value in shown[claim.target])
        )
        return True, exercise.kind == "zero_scaling" and display_matches_zero_scale
    correct = apply_operation(prefix, operation, cancellation=cancellation)
    if correct == shown:
        return False, True

    if exercise.kind == "omitted_rhs_scaling":
        if claim.kind != "scale" or any(
            shown[row] != correct[row]
            for row in range(len(prefix))
            if row != claim.target
        ):
            return True, False
        before_rhs = prefix[claim.target][-1]
        shown_rhs = shown[claim.target][-1]
        correct_rhs = correct[claim.target][-1]
        reason_matches = (
            shown[claim.target][:-1] == correct[claim.target][:-1]
            and shown_rhs == before_rhs
            and shown_rhs != correct_rhs
        )
        return True, reason_matches
    if exercise.kind == "subtraction_sign":
        if claim.kind != "replace" or claim.factor is None:
            return True, False
        opposite = RowOperation(
            "replace", claim.target, claim.source, -parse_exact(claim.factor)
        )
        return True, apply_operation(prefix, opposite, cancellation=cancellation) == shown
    if exercise.kind == "wrong_row_updated":
        if claim.kind != "replace":
            return True, False
        for wrong_target in range(len(prefix)):
            _check_cancel(cancellation)
            if wrong_target == claim.target or wrong_target == claim.source:
                continue
            wrong_row_operation = RowOperation(
                "replace", wrong_target, claim.source, parse_exact(claim.factor or "")
            )
            if apply_operation(prefix, wrong_row_operation, cancellation=cancellation) == shown:
                return True, True
        return True, False
    return True, False


def _solve_exact(rows: RationalMatrix, cancellation: CancellationToken | None):
    _check_cancel(cancellation)
    # Keep the solver import local: static content parsing and prompt projection
    # remain answer-safe and do not load or call the mathematical classifier.
    from core.exact_solver import solve_exact

    return solve_exact(rows, cancellation=cancellation)


def _canonical_rref(result: object, cancellation: CancellationToken | None) -> RationalMatrix:
    """Reduce the exact solver's certified REF using its pivot records only."""

    rows = result.echelon_matrix
    for pivot_row, pivot_column in reversed(result.pivot_positions):
        _check_cancel(cancellation)
        pivot = rows[pivot_row][pivot_column]
        if pivot == 0:
            raise ArithmeticError("Exact solver returned a zero pivot record.")
        if pivot != 1:
            rows = apply_operation(
                rows,
                RowOperation("scale", pivot_row, factor=check_rational_complexity(Fraction(1, 1) / pivot)),
                cancellation=cancellation,
            )
        for above_row in range(pivot_row):
            _check_cancel(cancellation)
            value = rows[above_row][pivot_column]
            if value != 0:
                rows = apply_operation(
                    rows,
                    RowOperation("replace", above_row, pivot_row, -value),
                    cancellation=cancellation,
                )
    return rows


def _outcome_matches(
    expected: MistakeOutcome,
    result: object,
    cancellation: CancellationToken | None,
) -> bool:
    def parse_vector(values: tuple[str, ...]) -> tuple[Fraction, ...]:
        parsed: list[Fraction] = []
        for value in values:
            _check_cancel(cancellation)
            parsed.append(parse_exact(value))
        return tuple(parsed)

    _check_cancel(cancellation)
    if (
        expected.kind != result.kind
        or expected.coefficient_rank != result.coefficient_rank
        or expected.augmented_rank != result.augmented_rank
    ):
        return False
    if result.kind == "unique":
        return expected.solution is not None and parse_vector(expected.solution) == result.solution
    if result.kind == "infinite":
        family = result.family
        return (
            family is not None
            and expected.pivot_columns == tuple(result.pivot_columns)
            and expected.free_columns == tuple(result.free_columns)
            and expected.particular is not None
            and parse_vector(expected.particular) == family.particular
            and expected.basis_vectors is not None
            and tuple(parse_vector(vector) for vector in expected.basis_vectors) == family.basis_vectors
        )
    return (
        result.contradiction_row is not None
        and expected.contradiction_row is not None
        and parse_vector(expected.contradiction_row) == result.contradiction_row
    )


def _verified_exercise(
    exercise: MistakeExercise,
    cancellation: CancellationToken | None,
) -> tuple[MistakeIntegrityCheck, RationalMatrix | None, tuple[str, ...] | None, object | None]:
    _check_cancel(cancellation)
    prefix = _fraction_rows(exercise.initial_rows, cancellation)
    row_ids = tuple(f"row-{index}" for index in range(len(prefix)))
    mark = exercise.oracle.first_invalid_step_index

    for index, step in enumerate(exercise.steps[:mark]):
        _check_cancel(cancellation)
        if step.kind != "row_operation" or type(step.claim) is not MistakeOperationClaim or step.shown_rows is None:
            return _failure(exercise, prefix_valid=False, issue="prefix_step_invalid"), None, None, None
        try:
            operation = _row_operation(step.claim, prefix)
            after = apply_operation(prefix, operation, cancellation=cancellation)
        except ExactNumberLimitError:
            raise
        except (TypeError, ValueError, IndexError, ArithmeticError):
            return _failure(exercise, prefix_valid=False, issue="prefix_step_invalid"), None, None, None
        if after != _fraction_rows(step.shown_rows, cancellation):
            return _failure(exercise, prefix_valid=False, issue="prefix_step_invalid"), None, None, None
        if operation.kind == "swap":
            mutable_ids = list(row_ids)
            assert operation.source is not None
            mutable_ids[operation.target], mutable_ids[operation.source] = (
                mutable_ids[operation.source], mutable_ids[operation.target]
            )
            row_ids = tuple(mutable_ids)
        prefix = after

    marked = exercise.steps[mark]
    marked_invalid, declared_reason_matches = _fault_assessment(exercise, prefix, marked, cancellation)
    if not marked_invalid:
        return _failure(exercise, prefix_valid=True, issue="marked_step_valid"), prefix, row_ids, None
    if not declared_reason_matches:
        return _failure(exercise, prefix_valid=True, issue="marked_reason_mismatch"), prefix, row_ids, None

    repair = exercise.oracle.repair
    if repair.kind == "row_operation":
        assert repair.operation is not None and repair.rows is not None
        if repair.operation.kind == "scale" and parse_exact(repair.operation.factor or "") == 0:
            return _failure(exercise, prefix_valid=True, marked_step_invalid=True, issue="repair_invalid"), prefix, row_ids, None
        try:
            repair_operation = _row_operation(repair.operation, prefix)
            repaired_rows = apply_operation(prefix, repair_operation, cancellation=cancellation)
        except ExactNumberLimitError:
            raise
        except (TypeError, ValueError, IndexError, ArithmeticError):
            return _failure(exercise, prefix_valid=True, marked_step_invalid=True, issue="repair_invalid"), prefix, row_ids, None
        if repaired_rows != _fraction_rows(repair.rows, cancellation):
            return _failure(exercise, prefix_valid=True, marked_step_invalid=True, issue="repair_rows_mismatch"), prefix, row_ids, None
        if exercise.kind != "zero_scaling":
            if type(marked.claim) is not MistakeOperationClaim or not _same_claim(marked.claim, repair.operation):
                return _failure(exercise, prefix_valid=True, marked_step_invalid=True, issue="repair_invalid"), prefix, row_ids, None
        elif (
            type(marked.claim) is not MistakeOperationClaim
            or repair.operation.kind != "scale"
            or repair.operation.target != marked.claim.target
            or parse_exact(repair.operation.factor or "") == 0
        ):
            return _failure(exercise, prefix_valid=True, marked_step_invalid=True, issue="repair_invalid"), prefix, row_ids, None
        corrected_matrix = repaired_rows
        solved = _solve_exact(corrected_matrix, cancellation)
    else:
        if type(marked.claim) is not MistakeClassificationClaim:
            return _failure(exercise, prefix_valid=True, marked_step_invalid=True, issue="repair_classification_mismatch"), prefix, row_ids, None
        solved = _solve_exact(prefix, cancellation)
        if repair.classification != solved.kind or repair.classification == marked.claim.classification:
            return _failure(exercise, prefix_valid=True, marked_step_invalid=True, issue="repair_classification_mismatch"), prefix, row_ids, solved
        if repair.evidence is None or not _outcome_matches(repair.evidence, solved, cancellation):
            return _failure(exercise, prefix_valid=True, marked_step_invalid=True, issue="repair_classification_mismatch"), prefix, row_ids, solved
        corrected_matrix = prefix

    expected_rref = _canonical_rref(solved, cancellation)
    if expected_rref != _fraction_rows(exercise.oracle.corrected_result.rref_rows, cancellation):
        return _failure(exercise, prefix_valid=True, marked_step_invalid=True, issue="corrected_rref_mismatch"), prefix, row_ids, solved
    if not _outcome_matches(exercise.oracle.corrected_result.outcome, solved, cancellation):
        return _failure(exercise, prefix_valid=True, marked_step_invalid=True, issue="corrected_outcome_mismatch"), prefix, row_ids, solved

    check = MistakeIntegrityCheck(exercise.id, True, True, True, ())
    return check, prefix, row_ids, solved


def verify_mistake_catalog(
    catalog: MistakeCatalog,
    *,
    cancellation: CancellationToken | None = None,
) -> MistakeCatalogIntegrity:
    """Explicitly verify every valid prefix, first fault, repair, RREF, and outcome."""

    token = _check_cancellation(cancellation)
    _check_cancel(token)
    checked = _revalidate_catalog(catalog, token)
    checks: list[MistakeIntegrityCheck] = []
    for exercise in checked.exercises:
        _check_cancel(token)
        check, _prefix, _row_ids, _solved = _verified_exercise(exercise, token)
        checks.append(check)
    _check_cancel(token)
    return MistakeCatalogIntegrity(tuple(checks))


def _verified_for_action(
    catalog: MistakeCatalog,
    exercise_id: str,
    cancellation: CancellationToken | None,
) -> tuple[MistakeExercise, MistakeIntegrityCheck, RationalMatrix, tuple[str, ...], object]:
    """Re-prove content integrity for an explicit learner action; never trust its oracle."""

    exercise = _find_revalidated(catalog, exercise_id, cancellation)
    check, prefix, row_ids, solved = _verified_exercise(exercise, cancellation)
    if not (check.prefix_valid and check.marked_step_invalid and check.corrected_result_valid) or prefix is None or row_ids is None or solved is None:
        raise MistakeIntegrityError(check.issues)
    return exercise, check, prefix, row_ids, solved


def check_first_mistake_selection(
    catalog: MistakeCatalog,
    exercise_id: str,
    selected_step_index: int,
    *,
    cancellation: CancellationToken | None = None,
) -> MistakeSelectionFeedback:
    if type(selected_step_index) is not int:
        raise TypeError("selected_step_index must be an integer, not a boolean.")
    exercise, check, _prefix, _rows, _solved = _verified_for_action(catalog, exercise_id, _check_cancellation(cancellation))
    if not 0 <= selected_step_index < len(exercise.steps):
        raise ValueError("selected_step_index is outside the displayed exercise steps.")
    first_invalid_step_index = exercise.oracle.first_invalid_step_index
    if selected_step_index < first_invalid_step_index:
        status = "valid_prefix"
    elif selected_step_index == first_invalid_step_index:
        status = "first_mistake_selected"
    else:
        status = "later_step"
    return MistakeSelectionFeedback(exercise.id, status)


def _snapshot(
    matrix: RationalMatrix,
    row_ids: tuple[str, ...],
    accepted_step_id: str | None,
) -> AcceptedExactSnapshot:
    variable_count = len(matrix[0]) - 1
    return AcceptedExactSnapshot(
        session_id="mistake-session",
        branch_id="mistake-prefix",
        accepted_step_id=accepted_step_id,
        result_id="mistake-result",
        generation_id=0,
        matrix=matrix,
        row_ids=row_ids,
        column_ids=tuple([f"x{index + 1}" for index in range(variable_count)] + ["rhs"]),
    )


def check_mistake_repair(
    catalog: MistakeCatalog,
    exercise_id: str,
    *,
    selected_step_index: int,
    operation: SessionAttemptSubmission | None = None,
    entered_rows: tuple[SessionEnteredRow, ...] = (),
    classification: str | None = None,
    cancellation: CancellationToken | None = None,
) -> MistakeRepairFeedback:
    """Check a submitted repair against the verified prefix and exact exercise objective."""

    if type(selected_step_index) is not int:
        raise TypeError("selected_step_index must be an integer, not a boolean.")
    token = _check_cancellation(cancellation)
    exercise, integrity, prefix, row_ids, solved = _verified_for_action(catalog, exercise_id, token)
    if not 0 <= selected_step_index < len(exercise.steps):
        raise ValueError("selected_step_index is outside the displayed exercise steps.")
    first_invalid_step_index = exercise.oracle.first_invalid_step_index
    if selected_step_index != first_invalid_step_index:
        code = "valid_prefix" if selected_step_index < first_invalid_step_index else "later_step"
        return MistakeRepairFeedback(exercise.id, "wrong_step", False, (code,))

    marked = exercise.steps[first_invalid_step_index]
    if marked.kind == "classification":
        if operation is not None or entered_rows != ():
            raise ValueError("A classification repair does not accept row-operation inputs.")
        if type(classification) is not str or classification not in _SOLUTION_KINDS:
            raise ValueError("A submitted classification must be a supported exact outcome kind.")
        if classification == solved.kind:
            return MistakeRepairFeedback(exercise.id, "correct", True, ())
        return MistakeRepairFeedback(exercise.id, "incorrect", False, ("wrong_classification",))

    if classification is not None:
        raise ValueError("A row repair does not accept a classification answer.")
    if type(operation) is not SessionAttemptSubmission:
        raise TypeError("A row repair needs a validated SessionAttemptSubmission.")
    if type(entered_rows) is not tuple or len(entered_rows) > 2 or any(type(item) is not SessionEnteredRow for item in entered_rows):
        raise TypeError("entered_rows must be a bounded immutable tuple of Task21 entered rows.")

    accepted_step_id = exercise.steps[first_invalid_step_index - 1].id if first_invalid_step_index else None
    before = _snapshot(prefix, row_ids, accepted_step_id)
    practice = check_attempt(before, operation, entered_rows, cancellation=token)
    if practice.status not in {"correct-progress", "correct-no-progress"}:
        code = "invalid-operation" if practice.status == "invalid-operation" else "arithmetic-error"
        return MistakeRepairFeedback(exercise.id, "incorrect", False, (code,), practice)
    assert practice.operation is not None
    after = apply_operation(prefix, practice.operation, cancellation=token)
    objective_met = False
    if exercise.kind == "zero_scaling":
        claim = marked.claim
        assert type(claim) is MistakeOperationClaim
        objective_met = (
            practice.operation.kind == "scale"
            and practice.operation.target == claim.target
            and practice.operation.factor is not None
            and practice.operation.factor != 0
        )
    else:
        repair = exercise.oracle.repair
        assert repair.kind == "row_operation" and repair.rows is not None
        objective_met = after == _fraction_rows(repair.rows, token)
    if objective_met:
        return MistakeRepairFeedback(exercise.id, "correct", True, (), practice)
    return MistakeRepairFeedback(
        exercise.id,
        "incorrect",
        False,
        ("repair-objective-not-met",),
        practice,
    )


def reveal_mistake(
    catalog: MistakeCatalog,
    exercise_id: str,
    *,
    cancellation: CancellationToken | None = None,
) -> MistakeReveal:
    """Explicitly reveal only after independently verifying the selected exercise."""

    exercise, check, prefix, _row_ids, _solved = _verified_for_action(
        catalog, exercise_id, _check_cancellation(cancellation)
    )
    if exercise.oracle.repair.kind == "row_operation":
        assert exercise.oracle.repair.rows is not None
        repair_rows = exercise.oracle.repair.rows
    else:
        repair_rows = tuple(tuple(_fraction_text(value) for value in row) for row in prefix)
    return MistakeReveal(
        exercise.id,
        exercise.oracle.first_invalid_step_index,
        repair_rows,
        exercise.oracle.repair,
        exercise.oracle.corrected_result,
    )


DEFAULT_MISTAKE_CATALOG_PATH: Final[Path] = (
    Path(__file__).resolve().parents[1] / "content" / "mistake_exercises.json"
)

DIAGNOSIS_OPTIONS: Final[tuple[tuple[MistakeKind, str, str], ...]] = (
    (
        "omitted_rhs_scaling",
        "Omitted right-hand side constant while scaling the row",
        "The left-hand side coefficients were scaled correctly, but the augmented constant (RHS) was not updated.",
    ),
    (
        "subtraction_sign",
        "Sign error during row replacement",
        "An incorrect sign was used when adding or subtracting the scaled multiple of another row.",
    ),
    (
        "wrong_row_updated",
        "Updated the wrong row instead of the target row",
        "The row operation was applied to an unintended row rather than the specified target row.",
    ),
    (
        "zero_scaling",
        "Scaled a row by zero",
        "Scaling a row by zero is not an invertible elementary row operation because it destroys information.",
    ),
    (
        "contradiction_labeled_infinite",
        "Mislabeled a contradiction as infinitely many solutions",
        "A row of the form [0 ... 0 | c] with c != 0 represents 0 = c, which is a contradiction meaning the system has no solution.",
    ),
    (
        "free_variable_labeled_unique",
        "Mislabeled a system with free variables as unique",
        "A consistent system with fewer non-zero pivot rows than variables has free variables, meaning infinitely many solutions.",
    ),
)


@dataclass(frozen=True, slots=True)
class StepInspectionData:
    step_index: int
    step_id: str
    caption: str
    kind: str
    claim: MistakeClaim
    shown_rows: tuple[tuple[str, ...], ...] | None
    matrix: tuple[tuple[str, ...], ...]
    is_divergence_selected: bool = False


@dataclass(frozen=True, slots=True)
class DivergenceResult:
    exercise_id: str
    selected_step_index: int
    status: str
    is_correct: bool
    feedback_message: str


@dataclass(frozen=True, slots=True)
class DiagnosisResult:
    exercise_id: str
    submitted_diagnosis: str
    expected_kind: str
    is_correct: bool
    feedback_message: str
    explanation: str
    repair: MistakeRepair | None = None
    reveal: MistakeReveal | None = None


class MistakeSession:
    """Manages learner state and interaction for a single find-the-mistake exercise."""

    def __init__(self, catalog: MistakeCatalog, exercise: MistakeExercise) -> None:
        self.catalog = catalog
        self.exercise = exercise
        self.prompt = mistake_exercise_prompt(catalog, exercise.id)
        self.current_step_index: int = 0
        self.selected_divergence_index: int | None = None
        self.divergence_result: DivergenceResult | None = None
        self.diagnosis_result: DiagnosisResult | None = None

    @property
    def exercise_id(self) -> str:
        return self.exercise.id

    @property
    def total_steps(self) -> int:
        return len(self.prompt.steps)

    @property
    def completed(self) -> bool:
        return (
            self.divergence_result is not None
            and self.divergence_result.is_correct
            and self.diagnosis_result is not None
            and self.diagnosis_result.is_correct
        )

    def matrix_at(self, step_index: int) -> tuple[tuple[str, ...], ...]:
        if not 0 <= step_index < len(self.prompt.steps):
            raise IndexError("step_index is outside the exercise steps.")
        step = self.prompt.steps[step_index]
        if step.shown_rows is not None:
            return step.shown_rows
        for prev in reversed(self.prompt.steps[:step_index]):
            if prev.shown_rows is not None:
                return prev.shown_rows
        return self.prompt.initial_rows


def load_exercise_catalog(path: str | Path | None = None) -> MistakeCatalog:
    """Load and parse the mistake catalog from a JSON file path or default content location."""
    file_path = Path(path) if path is not None else DEFAULT_MISTAKE_CATALOG_PATH
    return parse_mistake_catalog(file_path.read_bytes())


def start_exercise(catalog: MistakeCatalog, exercise_id: str) -> MistakeSession:
    """Initialize a student session for a specific mistake exercise."""
    exercise = find_mistake(catalog, exercise_id)
    return MistakeSession(catalog, exercise)


def inspect_step(session: MistakeSession, step_index: int) -> StepInspectionData:
    """Inspect a step in the active mistake session."""
    if not 0 <= step_index < session.total_steps:
        raise IndexError("step_index is outside the exercise steps.")
    session.current_step_index = step_index
    step = session.prompt.steps[step_index]
    matrix = session.matrix_at(step_index)
    is_divergence = session.selected_divergence_index == step_index
    return StepInspectionData(
        step_index=step_index,
        step_id=step.id,
        caption=step.caption,
        kind=step.kind,
        claim=step.claim,
        shown_rows=step.shown_rows,
        matrix=matrix,
        is_divergence_selected=is_divergence,
    )


def select_divergence_point(
    session: MistakeSession,
    step_index: int,
    *,
    cancellation: CancellationToken | None = None,
) -> DivergenceResult:
    """Evaluate whether the selected step index is the first mistake."""
    feedback = check_first_mistake_selection(
        session.catalog, session.exercise_id, step_index, cancellation=cancellation
    )
    is_correct = feedback.status == "first_mistake_selected"
    if is_correct:
        msg = "Correct! This is the first step where the solution work diverges from valid mathematics."
    elif feedback.status == "valid_prefix":
        msg = "This step is valid. The error occurs later in the sequence."
    else:
        msg = "An error has already occurred prior to this step. Find the very first invalid step."

    result = DivergenceResult(
        exercise_id=session.exercise_id,
        selected_step_index=step_index,
        status=feedback.status,
        is_correct=is_correct,
        feedback_message=msg,
    )
    session.selected_divergence_index = step_index
    session.divergence_result = result
    return result


def diagnose_error(
    session: MistakeSession,
    diagnosis: str,
    *,
    cancellation: CancellationToken | None = None,
) -> DiagnosisResult:
    """Evaluate the student's diagnosis for the identified error."""
    expected_kind = session.exercise.kind
    is_correct = diagnosis == expected_kind
    desc_dict = {kind: (label, exp) for kind, label, exp in DIAGNOSIS_OPTIONS}
    expected_label, expected_explanation = desc_dict.get(
        expected_kind, (expected_kind, "")
    )

    repair: MistakeRepair | None = None
    reveal: MistakeReveal | None = None
    if is_correct:
        feedback_msg = f"Correct diagnosis! {expected_label}."
        reveal = reveal_mistake(
            session.catalog, session.exercise_id, cancellation=cancellation
        )
        repair = reveal.repair
        explanation = expected_explanation
    else:
        feedback_msg = (
            "Incorrect diagnosis. Review the specific operation or claim made at the divergence point."
        )
        explanation = (
            "Consider whether this is an arithmetic calculation error, row target confusion, zero multiplication, or classification error."
        )

    result = DiagnosisResult(
        exercise_id=session.exercise_id,
        submitted_diagnosis=diagnosis,
        expected_kind=expected_kind,
        is_correct=is_correct,
        feedback_message=feedback_msg,
        explanation=explanation,
        repair=repair,
        reveal=reveal,
    )
    session.diagnosis_result = result
    return result


__all__ = [
    "DEFAULT_MISTAKE_CATALOG_PATH",
    "DIAGNOSIS_OPTIONS",
    "DiagnosisResult",
    "DivergenceResult",
    "MAX_MISTAKE_CATALOG_BYTES",
    "MAX_MISTAKE_CATALOG_DEPTH",
    "MAX_MISTAKE_CATALOG_NODES",
    "MAX_MISTAKE_EXERCISES",
    "MAX_MISTAKE_STEPS",
    "MistakeCatalog",
    "MistakeCatalogError",
    "MistakeCatalogIntegrity",
    "MistakeClassificationClaim",
    "MistakeCorrectedResult",
    "MistakeExercise",
    "MistakeExercisePrompt",
    "MistakeIntegrityCheck",
    "MistakeIntegrityError",
    "MistakeKind",
    "MistakeOperationClaim",
    "MistakeOracle",
    "MistakeOutcome",
    "MistakePromptStep",
    "MistakeRepair",
    "MistakeRepairFeedback",
    "MistakeReveal",
    "MistakeSelectionFeedback",
    "MistakeSession",
    "MistakeStep",
    "StepInspectionData",
    "check_first_mistake_selection",
    "check_mistake_repair",
    "diagnose_error",
    "find_mistake",
    "inspect_step",
    "load_exercise_catalog",
    "mistake_exercise_prompt",
    "parse_mistake_catalog",
    "reveal_mistake",
    "select_divergence_point",
    "start_exercise",
    "verify_mistake_catalog",
]

