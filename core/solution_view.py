"""Immutable, display-independent adapters for exact and approximate results.

The view owns native snapshots only. Consumers choose formatting at render
time with :mod:`core.number_presentation`, so changing display preferences
does not rebuild a result, its step IDs, or playback state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import math
from typing import Literal, TypeAlias

from core.back_substitution import BackSubstitutionResult, BackSubstitutionStep
from core.exact_numbers import check_rational_complexity, parse_exact
from core.exact_solution import (
    ExactAffineExpression,
    ExactContradictionEvidence,
    ExactSolutionFamily,
    ExactSolutionResult,
    ExactSubstitutionTrace,
    ExactVerificationEvidence,
)
from core.exact_operations import RowOperation
from core.gaussian_solver import EliminationResult
from core.learning_records import (
    ApproximateStepMetadata,
    RecordedOperation,
    adapt_approximate_step,
)
from core.number_presentation import present_number
from core.parametric_solution import (
    AffineExpression,
    ParametricDerivationStep,
    ParametricSolutionResult,
)
from core.solution_classifier import ClassificationResult, ExactClassification
from core.solution_verifier import (
    EquationVerification,
    SolutionCheck,
    VerificationResult,
)
from core.step_recorder import Step
from core.matrix_model import parse_number
from core.numerical_policy import NumericalWarning


ArithmeticMode: TypeAlias = Literal["exact", "approximate"]
NativeValue: TypeAlias = Fraction | int | float
NativeMatrix: TypeAlias = tuple[tuple[NativeValue, ...], ...]


def _mode(value: object) -> ArithmeticMode:
    if value not in {"exact", "approximate"}:
        raise ValueError("A solution view mode must be exact or approximate.")
    return value  # type: ignore[return-value]


def _nonnegative_index(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be a nonnegative integer.")
    if value < 0:
        raise ValueError(f"{name} must be a nonnegative integer.")
    return value


def _freeze_matrix(matrix: object, *, mode: ArithmeticMode, label: str) -> NativeMatrix:
    if isinstance(matrix, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a bounded numeric matrix.")
    try:
        row_iterator = iter(matrix)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a bounded numeric matrix.") from None
    rows: list[tuple[NativeValue, ...]] = []
    width: int | None = None
    for raw_row in row_iterator:
        if len(rows) >= 20:
            raise ValueError(f"{label} may contain at most 20 rows.")
        if isinstance(raw_row, (str, bytes, bytearray)):
            raise TypeError(f"{label} rows must be numeric sequences.")
        try:
            cell_iterator = iter(raw_row)
        except TypeError:
            raise TypeError(f"{label} rows must be numeric sequences.") from None
        cells: list[NativeValue] = []
        for raw_value in cell_iterator:
            if len(cells) >= 21:
                raise ValueError(f"{label} may contain at most 21 columns.")
            if mode == "exact":
                if type(raw_value) is not Fraction:
                    raise TypeError(f"Every {label} cell must remain a Fraction in exact mode.")
                cells.append(check_rational_complexity(raw_value))
            else:
                if type(raw_value) is int:
                    cells.append(raw_value)
                elif type(raw_value) is float and math.isfinite(raw_value):
                    cells.append(raw_value)
                elif type(raw_value) is float:
                    raise ValueError(f"Every {label} cell must be finite in approximate mode.")
                else:
                    raise TypeError(
                        f"Every {label} cell must remain an integer or float in approximate mode."
                    )
        if not cells:
            raise ValueError(f"{label} rows must contain at least one column.")
        if width is None:
            width = len(cells)
        elif len(cells) != width:
            raise ValueError(f"{label} must be rectangular.")
        rows.append(tuple(cells))
    if not rows or width is None or width < 2:
        raise ValueError(f"{label} must contain an augmented matrix.")
    return tuple(rows)


def _freeze_vector(values: object, *, mode: ArithmeticMode, label: str) -> tuple[NativeValue, ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a bounded numeric vector.")
    try:
        iterator = iter(values)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a bounded numeric vector.") from None
    result: list[NativeValue] = []
    for value in iterator:
        if len(result) >= 20:
            raise ValueError(f"{label} may contain at most 20 values.")
        if mode == "exact":
            if type(value) is not Fraction:
                raise TypeError(f"Every {label} value must remain a Fraction in exact mode.")
            result.append(check_rational_complexity(value))
        elif type(value) is int:
            result.append(value)
        elif type(value) is float and math.isfinite(value):
            result.append(value)
        elif type(value) is float:
            raise ValueError(f"Every {label} value must be finite in approximate mode.")
        else:
            raise TypeError(
                f"Every {label} value must remain an integer or float in approximate mode."
            )
    return tuple(result)


def _freeze_positions(values: object, label: str, width: int, height: int) -> tuple[tuple[int, int], ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a sequence of row/column pairs.")
    try:
        iterator = iter(values)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a sequence of row/column pairs.") from None
    positions: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for raw_pair in iterator:
        if len(positions) >= 21:
            raise ValueError(f"{label} contains too many pivots.")
        if not isinstance(raw_pair, (tuple, list)) or len(raw_pair) != 2:
            raise ValueError(f"{label} entries must be row/column pairs.")
        row = _nonnegative_index("pivot row", raw_pair[0])
        column = _nonnegative_index("pivot column", raw_pair[1])
        if row >= height or column >= width:
            raise ValueError(f"A {label} entry is outside the matrix.")
        pair = (row, column)
        if pair in seen:
            raise ValueError(f"{label} entries must be unique.")
        seen.add(pair)
        positions.append(pair)
    return tuple(positions)


def _freeze_cells(values: object, label: str, width: int, height: int) -> tuple[tuple[int, int], ...]:
    """Freeze up to every cell in a bounded matrix (up to 420 coordinates)."""

    if isinstance(values, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a sequence of row/column pairs.")
    try:
        iterator = iter(values)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a sequence of row/column pairs.") from None
    maximum = height * width
    cells: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for raw_pair in iterator:
        if len(cells) >= maximum:
            raise ValueError(f"{label} exceeds the matrix cell count.")
        if not isinstance(raw_pair, (tuple, list)) or len(raw_pair) != 2:
            raise ValueError(f"{label} entries must be row/column pairs.")
        row = _nonnegative_index("cell row", raw_pair[0])
        column = _nonnegative_index("cell column", raw_pair[1])
        if row >= height or column >= width:
            raise ValueError(f"A {label} entry is outside the matrix.")
        pair = (row, column)
        if pair in seen:
            raise ValueError(f"{label} entries must be unique.")
        seen.add(pair)
        cells.append(pair)
    return tuple(cells)


def _freeze_columns(values: object, label: str, width: int) -> tuple[int, ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a sequence of column indices.")
    try:
        iterator = iter(values)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a sequence of column indices.") from None
    columns: list[int] = []
    for raw_column in iterator:
        column = _nonnegative_index(label, raw_column)
        if column >= width or column in columns:
            raise ValueError(f"{label} values must be unique in-range columns.")
        columns.append(column)
    return tuple(columns)


def _freeze_indices(values: object, label: str, upper_bound: int) -> tuple[int, ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a sequence of row indices.")
    try:
        iterator = iter(values)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a sequence of row indices.") from None
    result: list[int] = []
    for value in iterator:
        index = _nonnegative_index(label, value)
        if index >= upper_bound or index in result:
            raise ValueError(f"{label} values must be unique in-range rows.")
        result.append(index)
    return tuple(result)


def _safe_input_text(value: object, *, mode: ArithmeticMode) -> str:
    if type(value) is str:
        return value
    if mode == "exact":
        if type(value) is int or type(value) is Fraction:
            return present_number(value, mode="exact").full_text
        raise TypeError("Exact original spellings must be text or exact integer/Fraction values.")
    if type(value) is int:
        return present_number(value, mode="exact").full_text
    if type(value) is float and math.isfinite(value):
        return repr(value)
    if isinstance(value, Decimal) and value.is_finite():
        return str(value)
    raise TypeError("Approximate original spellings must be text or finite numeric inputs.")


def _freeze_original_spelling(
    spelling: object,
    original_matrix: NativeMatrix,
    *,
    mode: ArithmeticMode,
    native_fallback: bool = False,
) -> tuple[tuple[str, ...], ...]:
    if isinstance(spelling, (str, bytes, bytearray)):
        raise TypeError("Original spelling must be a matrix matching the native input snapshot.")
    try:
        row_iterator = iter(spelling)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError("Original spelling must be a matrix matching the native input snapshot.") from None
    raw_rows: list[object] = []
    for row in row_iterator:
        if len(raw_rows) >= 20:
            raise ValueError("Original spelling may contain at most 20 rows.")
        raw_rows.append(row)
    if len(raw_rows) != len(original_matrix):
        raise ValueError("Original spelling shape must match the submitted matrix.")
    frozen_rows: list[tuple[str, ...]] = []
    for row_index, (raw_row, native_row) in enumerate(zip(raw_rows, original_matrix)):
        if isinstance(raw_row, (str, bytes, bytearray)):
            raise TypeError("Original spelling rows must be sequences of cell tokens.")
        try:
            cell_iterator = iter(raw_row)  # type: ignore[arg-type]
        except TypeError:
            raise TypeError("Original spelling rows must be sequences of cell tokens.") from None
        cells: list[object] = []
        for raw_value in cell_iterator:
            if len(cells) >= len(native_row):
                raise ValueError("Original spelling shape must match the submitted matrix.")
            cells.append(raw_value)
        if len(cells) != len(native_row):
            raise ValueError("Original spelling shape must match the submitted matrix.")
        texts: list[str] = []
        for column_index, (raw_value, native_value) in enumerate(zip(cells, native_row)):
            if type(raw_value) is not str:
                raise TypeError("Original spelling cells must be immutable text tokens.")
            if native_fallback:
                expected = present_number(native_value, mode=mode).full_text
                if raw_value != expected:
                    raise ValueError("A generated native fallback must match its native matrix cell.")
            elif mode == "exact":
                parsed = parse_exact(raw_value)
                if parsed != native_value:
                    raise ValueError(
                        f"Original spelling at row {row_index + 1}, column {column_index + 1} "
                        "does not represent the exact submitted value."
                    )
            else:
                parsed = parse_number(raw_value, "Original input")
                if parsed != native_value:
                    raise ValueError(
                        f"Original spelling at row {row_index + 1}, column {column_index + 1} "
                        "does not represent the approximate submitted value."
                    )
            texts.append(raw_value)
        frozen_rows.append(tuple(texts))
    return tuple(frozen_rows)


def _default_spelling(original_matrix: NativeMatrix, *, mode: ArithmeticMode) -> tuple[tuple[str, ...], ...]:
    return tuple(
        tuple(present_number(value, mode=mode).full_text for value in row)
        for row in original_matrix
    )


@dataclass(frozen=True, slots=True)
class ClassificationView:
    """Immutable classification facts, including the full pivot coordinates."""

    mode: ArithmeticMode
    kind: Literal["unique", "infinite", "no_solution"]
    pivot_positions: tuple[tuple[int, int], ...]
    coefficient_pivots: tuple[tuple[int, int], ...]
    pivot_columns: tuple[int, ...]
    free_columns: tuple[int, ...]
    inconsistent_rows: tuple[int, ...]
    coefficient_rank: int
    augmented_rank: int
    uncertain: bool
    numerical_warnings: tuple[NumericalWarning, ...]
    input_precision: str
    exact_classification: ExactClassification | Literal["unique", "infinite", "no_solution"] | None = None

    def __post_init__(self) -> None:
        mode = _mode(self.mode)
        if self.kind not in {"unique", "infinite", "no_solution"}:
            raise ValueError("A classification view needs a supported solution kind.")
        pivot_columns = _freeze_columns(self.pivot_columns, "Pivot columns", 20)
        free_columns = _freeze_columns(self.free_columns, "Free columns", 20)
        variable_count = len(pivot_columns) + len(free_columns)
        full = _freeze_positions(self.pivot_positions, "pivot positions", 21, 20)
        coefficient = _freeze_positions(
            self.coefficient_pivots, "coefficient pivots", 20, 20
        )
        expected_coefficient = tuple(pair for pair in full if pair[1] < variable_count)
        if coefficient != expected_coefficient:
            raise ValueError("Coefficient pivots must filter full pivots by variable columns.")
        if pivot_columns != tuple(column for _row, column in coefficient):
            raise ValueError("Pivot columns must follow the coefficient pivot order.")
        inconsistent_rows = _freeze_indices(self.inconsistent_rows, "Inconsistent rows", 20)
        if set(pivot_columns) & set(free_columns):
            raise ValueError("Pivot and free columns cannot overlap.")
        if set(pivot_columns) | set(free_columns) != set(range(variable_count)):
            raise ValueError("Pivot and free columns must cover every variable.")
        coefficient_rank = _nonnegative_index("Coefficient rank", self.coefficient_rank)
        augmented_rank = _nonnegative_index("Augmented rank", self.augmented_rank)
        if coefficient_rank != len(coefficient):
            raise ValueError("Coefficient rank must match coefficient pivot positions.")
        if augmented_rank < coefficient_rank:
            raise ValueError("Augmented rank cannot be less than coefficient rank.")
        if self.kind == "no_solution" and augmented_rank <= coefficient_rank:
            raise ValueError("An inconsistent classification needs a larger augmented rank.")
        if self.kind != "no_solution" and augmented_rank != coefficient_rank:
            raise ValueError("A consistent classification must have equal coefficient and augmented ranks.")
        if self.kind == "unique" and (free_columns or len(pivot_columns) != variable_count):
            raise ValueError("A unique classification needs a pivot for every variable.")
        if self.kind == "infinite" and not free_columns:
            raise ValueError("An infinite classification needs at least one free variable.")
        if self.kind == "no_solution" and not inconsistent_rows:
            raise ValueError("An inconsistent classification needs at least one contradictory row.")
        if self.kind != "no_solution" and inconsistent_rows:
            raise ValueError("A consistent classification cannot list contradictory rows.")
        if type(self.uncertain) is not bool or type(self.input_precision) is not str:
            raise TypeError("Classification uncertainty and precision labels have invalid types.")
        warnings = tuple(self.numerical_warnings)
        if any(not isinstance(item, NumericalWarning) for item in warnings):
            raise TypeError("Classification warnings must be immutable NumericalWarning records.")
        if mode == "exact" and (warnings or self.uncertain or self.exact_classification is not None):
            raise ValueError("Exact classification cannot carry approximate uncertainty or shadow tags.")
        shadow = self.exact_classification
        if type(shadow) is str:
            if shadow not in {"unique", "infinite", "no_solution"}:
                raise ValueError("An exact shadow classification has an unsupported kind.")
        elif shadow is not None and not isinstance(shadow, ExactClassification):
            raise TypeError(
                "An exact shadow cross-check must be a supported kind or ExactClassification record."
            )
        if shadow is not None:
            if isinstance(shadow, ExactClassification):
                if shadow.kind not in {"unique", "infinite", "no_solution"}:
                    raise ValueError("Exact shadow classification has an unsupported kind.")
                shadow_columns = _freeze_columns(shadow.coefficient_pivots, "Shadow pivots", 20)
                shadow = ExactClassification(
                    shadow.kind,
                    shadow_columns,
                    _nonnegative_index("Shadow coefficient rank", shadow.coefficient_rank),
                    _nonnegative_index("Shadow augmented rank", shadow.augmented_rank),
                )
                if shadow.coefficient_rank != len(shadow_columns):
                    raise ValueError("Exact shadow rank must match its pivot columns.")
        if mode == "exact" and shadow is not None:
            raise ValueError("Exact classification cannot carry an approximate shadow tag.")
        object.__setattr__(self, "pivot_positions", full)
        object.__setattr__(self, "coefficient_pivots", coefficient)
        object.__setattr__(self, "pivot_columns", pivot_columns)
        object.__setattr__(self, "free_columns", free_columns)
        object.__setattr__(self, "inconsistent_rows", inconsistent_rows)
        object.__setattr__(self, "numerical_warnings", warnings)
        object.__setattr__(self, "coefficient_rank", coefficient_rank)
        object.__setattr__(self, "augmented_rank", augmented_rank)
        object.__setattr__(self, "exact_classification", shadow)


@dataclass(frozen=True, slots=True)
class SolutionStepView:
    """Common immutable step protocol for playback and downstream renderers.

    ``factor_semantics`` distinguishes exact/approximate multipliers from the
    legacy approximate divisor used by ``divide`` operations. ``zero_cells``
    lists native zeros in the after-snapshot; ``certified_zero_columns`` stays
    separate and carries only zero claims explicitly supplied by the
    approximate step recorder.
    """

    id: str
    mode: ArithmeticMode
    kind: str
    description: str
    matrix_before: NativeMatrix
    matrix_after: NativeMatrix
    pivot_row: int | None
    pivot_col: int | None
    source_row: int | None
    target_row: int | None
    factor: NativeValue | None
    factor_semantics: Literal["none", "multiplier", "divisor", "opaque"]
    affected_rows: tuple[int, ...]
    affected_cells: tuple[tuple[int, int], ...]
    certified_zero_columns: tuple[int, ...]
    exact_operation: RowOperation | None = None
    zero_cells: tuple[tuple[int, int], ...] = field(init=False)
    changed_cells: tuple[tuple[int, int], ...] = field(init=False)
    changed_rows: tuple[int, ...] = field(init=False)

    def __post_init__(self) -> None:
        mode = _mode(self.mode)
        if type(self.id) is not str or not self.id.strip() or len(self.id) > 128:
            raise ValueError("A solution step needs a nonblank stable ID of at most 128 characters.")
        if type(self.kind) is not str or not self.kind.strip():
            raise ValueError("A solution step needs a nonblank operation kind.")
        if type(self.description) is not str:
            raise TypeError("A solution step description must be text.")
        before = _freeze_matrix(self.matrix_before, mode=mode, label="Step before-snapshot")
        after = _freeze_matrix(self.matrix_after, mode=mode, label="Step after-snapshot")
        height, width = len(before), len(before[0])
        if len(after) != height or len(after[0]) != width:
            raise ValueError("Step before and after snapshots must have matching dimensions.")
        if mode == "exact":
            if not isinstance(self.exact_operation, RowOperation):
                raise TypeError("An exact solution step must retain its exact RowOperation.")
            operation = self.exact_operation
            expected_semantics = "multiplier" if operation.kind in {"scale", "replace"} else "none"
            if (
                self.kind != operation.kind
                or self.target_row != operation.target
                or self.source_row != operation.source
                or self.factor != operation.factor
                or self.factor_semantics != expected_semantics
            ):
                raise ValueError("Exact step operation fields must match its RowOperation.")
            if self.factor is not None:
                if type(self.factor) is not Fraction:
                    raise TypeError("Exact step factors must remain Fractions.")
                check_rational_complexity(self.factor)
        else:
            if self.exact_operation is not None:
                raise ValueError("Approximate solution steps cannot carry exact RowOperations.")
            expected_semantics = (
                "divisor" if self.kind == "divide"
                else "multiplier" if self.kind in {"scale", "replace"}
                else "none" if self.factor is None
                else "opaque"
            )
            if self.factor_semantics != expected_semantics:
                raise ValueError("Approximate step factor semantics must match its operation kind.")
            if self.factor is not None:
                _approx_value(self.factor, "Approximate step factor")

        for name in ("pivot_row", "target_row", "source_row"):
            value = getattr(self, name)
            if value is not None:
                checked = _nonnegative_index(name, value)
                if checked >= height:
                    raise ValueError(f"{name} is outside the step snapshots.")
        if self.pivot_col is not None:
            pivot_col = _nonnegative_index("pivot column", self.pivot_col)
            if pivot_col >= width:
                raise ValueError("Pivot column is outside the step snapshots.")
            object.__setattr__(self, "pivot_col", pivot_col)

        cells = _freeze_cells(self.affected_cells, "affected/highlight cells", width, height)
        rows = _freeze_indices(self.affected_rows, "affected rows", height)
        expected_cells = tuple(
            (row, column)
            for row in range(height)
            for column in range(width)
            if before[row][column] != after[row][column]
        )
        expected_rows = tuple(dict.fromkeys(row for row, _column in expected_cells))
        if mode == "exact" and cells != expected_cells:
            raise ValueError("Exact affected cells must match the native before/after snapshots.")
        if mode == "exact" and rows != expected_rows:
            raise ValueError("Exact affected rows must match changed native cells.")
        certified = _freeze_columns(self.certified_zero_columns, "Certified zero columns", width)
        if certified and (self.target_row is None or any(after[self.target_row][column] != 0 for column in certified)):
            raise ValueError("Certified zero columns must identify zeros in the target after-row.")
        zero_cells = tuple(
            (row, column)
            for row in range(height)
            for column in range(width)
            if after[row][column] == 0
        )
        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "matrix_before", before)
        object.__setattr__(self, "matrix_after", after)
        object.__setattr__(self, "affected_rows", rows)
        object.__setattr__(self, "affected_cells", cells)
        object.__setattr__(self, "certified_zero_columns", certified)
        object.__setattr__(self, "zero_cells", zero_cells)
        object.__setattr__(self, "changed_cells", expected_cells)
        object.__setattr__(self, "changed_rows", expected_rows)

    @property
    def operation(self) -> str:
        return self.kind

    @property
    def highlight_rows(self) -> tuple[int, ...]:
        return self.affected_rows

    @property
    def highlight_cells(self) -> tuple[tuple[int, int], ...]:
        return self.affected_cells


@dataclass(frozen=True, slots=True)
class ApproximateKnownTermView:
    coefficient: NativeValue
    variable_index: int
    value: NativeValue
    product: NativeValue

    def __post_init__(self) -> None:
        object.__setattr__(self, "coefficient", _approx_value(self.coefficient, "Substitution coefficient"))
        object.__setattr__(
            self,
            "variable_index",
            _nonnegative_index("Substitution variable index", self.variable_index),
        )
        object.__setattr__(self, "value", _approx_value(self.value, "Known variable value"))
        object.__setattr__(self, "product", _approx_value(self.product, "Known term product"))


@dataclass(frozen=True, slots=True)
class ApproximateSubstitutionStepView:
    raw_row: tuple[NativeValue, ...]
    row_index: int
    variable_index: int
    pivot: NativeValue
    constant: NativeValue
    known_terms: tuple[ApproximateKnownTermView, ...]
    remaining_numerator: NativeValue
    answer: NativeValue
    mode: Literal["approximate"] = "approximate"

    def __post_init__(self) -> None:
        if self.mode != "approximate":
            raise ValueError("Approximate substitution steps need an approximate mode tag.")
        row = _freeze_matrix((self.raw_row,), mode="approximate", label="Substitution row")[0]
        terms = tuple(self.known_terms)
        if any(not isinstance(term, ApproximateKnownTermView) for term in terms):
            raise TypeError("Approximate known terms must be frozen view records.")
        object.__setattr__(self, "raw_row", row)
        object.__setattr__(self, "row_index", _nonnegative_index("Substitution row", self.row_index))
        object.__setattr__(
            self, "variable_index", _nonnegative_index("Substitution variable", self.variable_index)
        )
        for name in ("pivot", "constant", "remaining_numerator", "answer"):
            object.__setattr__(self, name, _approx_value(getattr(self, name), name))
        object.__setattr__(self, "known_terms", terms)


@dataclass(frozen=True, slots=True)
class ApproximateExpressionView:
    constant: NativeValue
    coefficients: tuple[NativeValue, ...]
    mode: Literal["approximate"] = "approximate"

    def __post_init__(self) -> None:
        if self.mode != "approximate":
            raise ValueError("Approximate expressions need an approximate mode tag.")
        coefficients = tuple(_approx_value(value, "Affine coefficient") for value in self.coefficients)
        object.__setattr__(self, "constant", _approx_value(self.constant, "Affine constant"))
        object.__setattr__(self, "coefficients", coefficients)


@dataclass(frozen=True, slots=True)
class ApproximateDerivationStepView:
    row_index: int
    variable_index: int
    raw_row: tuple[NativeValue, ...]
    pivot: NativeValue
    numerator_constant: NativeValue
    numerator_coefficients: tuple[NativeValue, ...]
    expression: ApproximateExpressionView
    mode: Literal["approximate"] = "approximate"

    def __post_init__(self) -> None:
        if self.mode != "approximate":
            raise ValueError("Approximate family derivations need an approximate mode tag.")
        row = _freeze_matrix((self.raw_row,), mode="approximate", label="Family derivation row")[0]
        if not isinstance(self.expression, ApproximateExpressionView):
            raise TypeError("A family derivation needs an immutable approximate expression.")
        object.__setattr__(self, "row_index", _nonnegative_index("Family derivation row", self.row_index))
        object.__setattr__(
            self, "variable_index", _nonnegative_index("Family derivation variable", self.variable_index)
        )
        object.__setattr__(self, "raw_row", row)
        object.__setattr__(self, "pivot", _approx_value(self.pivot, "Family derivation pivot"))
        object.__setattr__(
            self,
            "numerator_constant",
            _approx_value(self.numerator_constant, "Family numerator constant"),
        )
        object.__setattr__(
            self,
            "numerator_coefficients",
            tuple(_approx_value(value, "Family numerator coefficient") for value in self.numerator_coefficients),
        )


@dataclass(frozen=True, slots=True)
class ApproximateFamilyView:
    particular: tuple[NativeValue, ...]
    basis_vectors: tuple[tuple[NativeValue, ...], ...]
    free_columns: tuple[int, ...]
    expressions: tuple[ApproximateExpressionView, ...]
    derivation_steps: tuple[ApproximateDerivationStepView, ...]
    mode: Literal["approximate"] = "approximate"

    def __post_init__(self) -> None:
        if self.mode != "approximate":
            raise ValueError("Approximate families need an approximate mode tag.")
        particular = _freeze_vector(self.particular, mode="approximate", label="Particular solution")
        basis = tuple(
            _freeze_vector(vector, mode="approximate", label="Family basis vector")
            for vector in self.basis_vectors
        )
        free_columns = _freeze_columns(self.free_columns, "Family free columns", len(particular))
        expressions = tuple(self.expressions)
        steps = tuple(self.derivation_steps)
        if any(not isinstance(item, ApproximateExpressionView) for item in expressions):
            raise TypeError("Approximate family expressions must be frozen view records.")
        if any(not isinstance(item, ApproximateDerivationStepView) for item in steps):
            raise TypeError("Approximate family derivations must be frozen view records.")
        if not free_columns or len(basis) != len(free_columns):
            raise ValueError("An approximate family needs one basis vector per free column.")
        if any(len(vector) != len(particular) for vector in basis):
            raise ValueError("Approximate basis vectors must match the particular vector width.")
        if len(expressions) != len(particular):
            raise ValueError("An approximate family needs one expression per variable.")
        if tuple(sorted(free_columns)) != free_columns:
            raise ValueError("Approximate family free columns must be in ascending order.")
        for variable_index, expression in enumerate(expressions):
            expected_coefficients = tuple(
                vector[variable_index] for vector in basis
            )
            if (
                expression.constant != particular[variable_index]
                or expression.coefficients != expected_coefficients
            ):
                raise ValueError("Approximate expressions must match the native particular and basis.")
        for basis_index, free_column in enumerate(free_columns):
            for vector_index, vector in enumerate(basis):
                expected = 1.0 if basis_index == vector_index else 0.0
                if vector[free_column] != expected:
                    raise ValueError("Approximate basis vectors must use their ordered unit free values.")
        if any(step.variable_index >= len(particular) for step in steps):
            raise ValueError("An approximate derivation variable is outside the family vector.")
        if any(
            step.expression != expressions[step.variable_index]
            for step in steps
        ):
            raise ValueError("Approximate derivation expressions must match the family expressions.")
        object.__setattr__(self, "particular", particular)
        object.__setattr__(self, "basis_vectors", basis)
        object.__setattr__(self, "free_columns", free_columns)
        object.__setattr__(self, "expressions", expressions)
        object.__setattr__(self, "derivation_steps", steps)

    @property
    def substitution_records(self) -> tuple[ApproximateDerivationStepView, ...]:
        return self.derivation_steps


@dataclass(frozen=True, slots=True)
class ApproximateEquationResidualView:
    equation_index: int
    left_hand_side: float | None
    right_hand_side: float
    residual: float | None
    normalized_residual: float
    kind: str
    basis_index: int | None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "equation_index", _nonnegative_index("Verification equation", self.equation_index)
        )
        for name in ("right_hand_side", "normalized_residual"):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"Approximate {name} must be finite.")
        for name in ("left_hand_side", "residual"):
            value = getattr(self, name)
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                raise ValueError(f"Approximate {name} must be finite or unavailable.")
        if type(self.kind) is not str:
            raise TypeError("Residual kind must be text.")
        if self.basis_index is not None:
            object.__setattr__(
                self,
                "basis_index",
                _nonnegative_index("Verification basis index", self.basis_index),
            )


@dataclass(frozen=True, slots=True)
class ApproximateCheckView:
    kind: str
    maximum_normalized_residual: float
    equations: tuple[ApproximateEquationResidualView, ...]
    message: str

    def __post_init__(self) -> None:
        if type(self.kind) is not str or type(self.message) is not str:
            raise TypeError("Approximate check labels must be text.")
        if type(self.maximum_normalized_residual) not in (int, float) or not math.isfinite(
            self.maximum_normalized_residual
        ):
            raise ValueError("Approximate check residual must be finite.")
        equations = tuple(self.equations)
        if any(not isinstance(item, ApproximateEquationResidualView) for item in equations):
            raise TypeError("Approximate check equations must be frozen residual records.")
        object.__setattr__(self, "equations", equations)


@dataclass(frozen=True, slots=True)
class ApproximateVerificationView:
    """Frozen numeric residual evidence; never an exact equality proof."""

    status: Literal["passed", "warning", "unavailable"]
    maximum_normalized_residual: float | None
    equations: tuple[ApproximateEquationResidualView, ...]
    message: str
    family_check: ApproximateCheckView | None
    basis_checks: tuple[ApproximateCheckView, ...]
    numerical_warnings: tuple[NumericalWarning, ...]
    provenance: Literal["approximate_residual"] = "approximate_residual"

    def __post_init__(self) -> None:
        if self.status not in {"passed", "warning", "unavailable"}:
            raise ValueError("Approximate residual status is unsupported.")
        if self.provenance != "approximate_residual":
            raise ValueError("Approximate verification cannot carry exact proof provenance.")
        if self.maximum_normalized_residual is not None and (
            type(self.maximum_normalized_residual) not in (int, float)
            or not math.isfinite(self.maximum_normalized_residual)
        ):
            raise ValueError("Approximate maximum residual must be finite or unavailable.")
        if type(self.message) is not str:
            raise TypeError("Approximate verification message must be text.")
        equations = tuple(self.equations)
        basis_checks = tuple(self.basis_checks)
        warnings = tuple(self.numerical_warnings)
        if any(not isinstance(item, ApproximateEquationResidualView) for item in equations):
            raise TypeError("Approximate verification equations must be frozen residual records.")
        if self.family_check is not None and not isinstance(self.family_check, ApproximateCheckView):
            raise TypeError("Approximate family check must be a frozen residual group.")
        if any(not isinstance(item, ApproximateCheckView) for item in basis_checks):
            raise TypeError("Approximate basis checks must be frozen residual groups.")
        if any(not isinstance(item, NumericalWarning) for item in warnings):
            raise TypeError("Approximate warnings must be immutable NumericalWarning records.")
        object.__setattr__(self, "equations", equations)
        object.__setattr__(self, "basis_checks", basis_checks)
        object.__setattr__(self, "numerical_warnings", warnings)


@dataclass(frozen=True, slots=True)
class ApproximateContradictionView:
    """A tolerance-classified approximate row, not an exact certificate."""

    row_index: int
    row: tuple[NativeValue, ...]
    provenance: Literal["approximate_classification"] = "approximate_classification"

    def __post_init__(self) -> None:
        if self.provenance != "approximate_classification":
            raise ValueError("Approximate contradiction rows cannot be relabeled as exact proofs.")
        object.__setattr__(self, "row_index", _nonnegative_index("Contradiction row", self.row_index))
        row = _freeze_matrix((self.row,), mode="approximate", label="Approximate contradiction row")[0]
        if len(row) < 2:
            raise ValueError("An approximate contradiction row needs an augmented value.")
        object.__setattr__(self, "row", row)


def _freeze_approx_substitution_step(step: BackSubstitutionStep) -> ApproximateSubstitutionStepView:
    raw_row = _freeze_matrix(
        (step.raw_row,), mode="approximate", label="Substitution row"
    )[0]
    known_terms = tuple(
        ApproximateKnownTermView(
            _approx_value(term.coefficient, "Substitution coefficient"),
            _nonnegative_index("Substitution variable index", term.variable_index),
            _approx_value(term.value, "Known variable value"),
            _approx_value(term.product, "Known term product"),
        )
        for term in step.known_terms
    )
    return ApproximateSubstitutionStepView(
        raw_row=raw_row,
        row_index=_nonnegative_index("Substitution row index", step.row_index),
        variable_index=_nonnegative_index("Substitution variable index", step.variable_index),
        pivot=_approx_value(step.pivot, "Substitution pivot"),
        constant=_approx_value(step.constant, "Substitution constant"),
        known_terms=known_terms,
        remaining_numerator=_approx_value(step.remaining_numerator, "Remaining numerator"),
        answer=_approx_value(step.answer, "Substitution answer"),
    )


def _approx_value(value: object, label: str) -> NativeValue:
    if type(value) is int:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if type(value) is float:
        raise ValueError(f"{label} must be finite.")
    raise TypeError(f"{label} must remain an approximate integer or float.")


def _freeze_approx_family(result: ParametricSolutionResult) -> ApproximateFamilyView:
    if not isinstance(result, ParametricSolutionResult):
        raise TypeError("An approximate family adapter needs a ParametricSolutionResult.")
    particular = _freeze_vector(result.particular, mode="approximate", label="Particular solution")
    basis = tuple(
        _freeze_vector(vector, mode="approximate", label="Family basis vector")
        for vector in result.basis_vectors
    )
    free_columns = tuple(_nonnegative_index("Family free column", item) for item in result.free_columns)
    expressions = tuple(
        ApproximateExpressionView(
            _approx_value(expression.constant, "Affine constant"),
            tuple(_approx_value(value, "Affine coefficient") for value in expression.coefficients),
        )
        for expression in result.expressions
    )
    steps = tuple(
        ApproximateDerivationStepView(
            row_index=_nonnegative_index("Family derivation row", step.row_index),
            variable_index=_nonnegative_index("Family derivation variable", step.variable_index),
            raw_row=_freeze_matrix(
                (step.raw_row,), mode="approximate", label="Family derivation row"
            )[0],
            pivot=_approx_value(step.pivot, "Family derivation pivot"),
            numerator_constant=_approx_value(step.numerator_constant, "Family numerator constant"),
            numerator_coefficients=tuple(
                _approx_value(value, "Family numerator coefficient")
                for value in step.numerator_coefficients
            ),
            expression=ApproximateExpressionView(
                _approx_value(step.expression.constant, "Family expression constant"),
                tuple(
                    _approx_value(value, "Family expression coefficient")
                    for value in step.expression.coefficients
                ),
            ),
        )
        for step in result.steps
    )
    if not free_columns or len(basis) != len(free_columns):
        raise ValueError("An approximate family needs one basis vector per free column.")
    if any(len(vector) != len(particular) for vector in basis):
        raise ValueError("Approximate basis vectors must match the particular vector width.")
    if len(expressions) != len(particular):
        raise ValueError("An approximate family needs one expression per variable.")
    return ApproximateFamilyView(particular, basis, free_columns, expressions, steps)


def _freeze_approx_equation(item: EquationVerification) -> ApproximateEquationResidualView:
    if not isinstance(item, EquationVerification):
        raise TypeError("Approximate residual equations must use EquationVerification records.")
    for name, value in (
        ("right-hand side", item.right_hand_side),
        ("normalized residual", item.normalized_residual),
    ):
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"Approximate {name} must be finite.")
    for name, value in (("left-hand side", item.left_hand_side), ("residual", item.residual)):
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError(f"Approximate {name} must be finite or unavailable.")
    return ApproximateEquationResidualView(
        equation_index=_nonnegative_index("Verification equation", item.equation_index),
        left_hand_side=item.left_hand_side,
        right_hand_side=float(item.right_hand_side),
        residual=item.residual,
        normalized_residual=float(item.normalized_residual),
        kind=item.kind,
        basis_index=(
            None if item.basis_index is None
            else _nonnegative_index("Verification basis index", item.basis_index)
        ),
    )


def _freeze_approx_check(item: SolutionCheck) -> ApproximateCheckView:
    if type(item.maximum_normalized_residual) not in (int, float) or not math.isfinite(
        item.maximum_normalized_residual
    ):
        raise ValueError("Approximate check residual must be finite.")
    return ApproximateCheckView(
        kind=item.kind,
        maximum_normalized_residual=float(item.maximum_normalized_residual),
        equations=tuple(_freeze_approx_equation(value) for value in item.equations),
        message=item.message,
    )


def _freeze_approx_verification(
    value: VerificationResult | None,
) -> ApproximateVerificationView | None:
    if value is None:
        return None
    if not isinstance(value, VerificationResult):
        raise TypeError("Approximate verification must be a legacy VerificationResult.")
    maximum = value.maximum_normalized_residual
    if maximum is not None and (type(maximum) not in (int, float) or not math.isfinite(maximum)):
        raise ValueError("Approximate maximum residual must be finite or unavailable.")
    family_check = _freeze_approx_check(value.family_check) if value.family_check is not None else None
    return ApproximateVerificationView(
        status=value.status,
        maximum_normalized_residual=None if maximum is None else float(maximum),
        equations=tuple(_freeze_approx_equation(item) for item in value.equations),
        message=value.message,
        family_check=family_check,
        basis_checks=tuple(_freeze_approx_check(item) for item in value.basis_checks),
        numerical_warnings=tuple(value.numerical_warnings),
    )


def freeze_approximate_verification(
    value: VerificationResult | None,
) -> ApproximateVerificationView | None:
    """Return the deeply immutable public view of numeric residual evidence."""

    return _freeze_approx_verification(value)


def _freeze_classification_exact(result: ExactSolutionResult) -> ClassificationView:
    return ClassificationView(
        mode="exact",
        kind=result.kind,
        pivot_positions=result.pivot_positions,
        coefficient_pivots=result.coefficient_pivots,
        pivot_columns=tuple(column for _row, column in result.coefficient_pivots),
        free_columns=result.free_columns,
        inconsistent_rows=result.inconsistent_rows,
        coefficient_rank=result.coefficient_rank,
        augmented_rank=result.augmented_rank,
        uncertain=False,
        numerical_warnings=(),
        input_precision="exact rational input",
    )


def _freeze_classification_approximate(
    elimination: EliminationResult,
    classification: ClassificationResult,
) -> ClassificationView:
    if not isinstance(classification, ClassificationResult):
        raise TypeError("Approximate views need the legacy ClassificationResult.")
    width = elimination.variable_count + 1
    height = elimination.equation_count
    full = _freeze_positions(elimination.pivot_positions, "pivot positions", width, height)
    coefficient = _freeze_positions(
        elimination.coefficient_pivots, "coefficient pivots", width - 1, height
    )
    pivot_columns = _freeze_columns(classification.pivot_columns, "Pivot columns", width - 1)
    free_columns = _freeze_columns(classification.free_columns, "Free columns", width - 1)
    inconsistent_rows = _freeze_indices(
        classification.inconsistent_rows, "Inconsistent rows", height
    )
    coefficient_rank = len(coefficient)
    augmented_rank = coefficient_rank + (1 if classification.kind == "no_solution" else 0)
    if type(classification.uncertain) is not bool:
        raise TypeError("Approximate uncertainty must be a boolean.")
    warnings = tuple(classification.numerical_warnings)
    if any(not isinstance(item, NumericalWarning) for item in warnings):
        raise TypeError("Approximate warnings must be NumericalWarning records.")
    shadow = classification.exact_classification
    return ClassificationView(
        mode="approximate",
        kind=classification.kind,
        pivot_positions=full,
        coefficient_pivots=coefficient,
        pivot_columns=pivot_columns,
        free_columns=free_columns,
        inconsistent_rows=inconsistent_rows,
        coefficient_rank=coefficient_rank,
        augmented_rank=augmented_rank,
        uncertain=classification.uncertain,
        numerical_warnings=warnings,
        input_precision=classification.input_precision,
        exact_classification=shadow,
    )


def _exact_step_view(record: RecordedOperation) -> SolutionStepView:
    if not isinstance(record, RecordedOperation):
        raise TypeError("Exact step adaptation needs a RecordedOperation.")
    operation = record.operation
    return SolutionStepView(
        id=record.operation_id,
        mode="exact",
        kind=operation.kind,
        description="Recorded exact row operation.",
        matrix_before=record.matrix_before,
        matrix_after=record.matrix_after,
        pivot_row=record.pivot_row,
        pivot_col=record.pivot_col,
        source_row=operation.source,
        target_row=operation.target,
        factor=operation.factor,
        factor_semantics=(
            "multiplier" if operation.kind in {"scale", "replace"} else "none"
        ),
        affected_rows=record.affected_rows,
        affected_cells=record.affected_cells,
        certified_zero_columns=(),
        exact_operation=operation,
    )


def _approximate_step_view(record: ApproximateStepMetadata) -> SolutionStepView:
    if not isinstance(record, ApproximateStepMetadata):
        raise TypeError("Approximate step adaptation needs frozen Task06 step metadata.")
    return SolutionStepView(
        id=record.id,
        mode="approximate",
        kind=record.kind,
        description=record.description,
        matrix_before=record.matrix_before,
        matrix_after=record.matrix_after,
        pivot_row=record.pivot_row,
        pivot_col=record.pivot_col,
        source_row=record.source_row,
        target_row=record.target_row,
        factor=record.factor,
        factor_semantics=record.factor_semantics,
        affected_rows=record.affected_rows,
        affected_cells=record.affected_cells,
        certified_zero_columns=record.certified_zero_columns,
    )


def _validate_result_id(value: object) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError("A solution view needs a nonblank stable result ID.")
    if len(value) > 128:
        raise ValueError("A solution result ID may contain at most 128 characters.")
    return value


def _generated_approximate_step_id(result_id: str, index: int) -> str:
    suffix = f":step:{index}"
    if len(result_id) + len(suffix) <= 128:
        return f"{result_id}{suffix}"
    anchor = sha256(result_id.encode("utf-8", errors="surrogatepass")).hexdigest()
    return f"sha256:{anchor}{suffix}"


@dataclass(frozen=True, slots=True)
class SolutionView:
    """Deeply immutable native snapshots for one trusted solver result."""

    mode: ArithmeticMode
    result_id: str
    generation_id: int | None
    original_spelling: tuple[tuple[str, ...], ...]
    original_matrix: NativeMatrix
    echelon_matrix: NativeMatrix
    steps: tuple[SolutionStepView, ...]
    classification: ClassificationView
    solution: tuple[NativeValue, ...] | None = None
    substitution_records: tuple[object, ...] | None = None
    family: ExactSolutionFamily | ApproximateFamilyView | None = None
    contradiction: ExactContradictionEvidence | tuple[ApproximateContradictionView, ...] | None = None
    verification: ExactVerificationEvidence | ApproximateVerificationView | None = None
    original_spelling_provenance: Literal["submitted", "native_fallback"] = "submitted"

    def __post_init__(self) -> None:
        mode = _mode(self.mode)
        result_id = _validate_result_id(self.result_id)
        generation_id = (
            None if self.generation_id is None
            else _nonnegative_index("Generation ID", self.generation_id)
        )
        original = _freeze_matrix(self.original_matrix, mode=mode, label="Original matrix")
        echelon = _freeze_matrix(self.echelon_matrix, mode=mode, label="Echelon matrix")
        if len(original) != len(echelon) or len(original[0]) != len(echelon[0]):
            raise ValueError("Original and echelon matrices must have matching dimensions.")
        variable_count = len(original[0]) - 1
        height = len(original)
        if self.original_spelling_provenance not in {"submitted", "native_fallback"}:
            raise ValueError("Original spelling provenance must be submitted or native_fallback.")
        spelling = _freeze_original_spelling(
            self.original_spelling,
            original,
            mode=mode,
            native_fallback=self.original_spelling_provenance == "native_fallback",
        )
        if not isinstance(self.classification, ClassificationView):
            raise TypeError("A solution view needs an immutable ClassificationView.")
        classification = self.classification
        if classification.mode != mode or classification.kind not in {
            "unique", "infinite", "no_solution"
        }:
            raise ValueError("View and classification mode/kind tags must agree.")
        if len(classification.pivot_positions) and any(
            row >= height or column >= variable_count + 1
            for row, column in classification.pivot_positions
        ):
            raise ValueError("A classification pivot lies outside the augmented matrix.")
        if any(row >= height for row in classification.inconsistent_rows):
            raise ValueError("An inconsistent row lies outside the echelon matrix.")
        expected_coefficient = tuple(
            pair for pair in classification.pivot_positions if pair[1] < variable_count
        )
        if classification.coefficient_pivots != expected_coefficient:
            raise ValueError("Coefficient pivots must filter the full pivot sequence by variable columns.")
        if classification.pivot_columns != tuple(column for _row, column in expected_coefficient):
            raise ValueError("Pivot columns must follow coefficient pivot order.")
        if set(classification.pivot_columns) | set(classification.free_columns) != set(
            range(variable_count)
        ):
            raise ValueError("Pivot and free columns must cover every variable exactly once.")
        if set(classification.pivot_columns) & set(classification.free_columns):
            raise ValueError("Pivot and free columns cannot overlap.")

        steps = tuple(self.steps)
        if len(steps) > 2000:
            raise ValueError("A solution view may contain at most 2,000 operation steps.")
        if any(not isinstance(step, SolutionStepView) for step in steps):
            raise TypeError("Solution views may contain only immutable SolutionStepView records.")
        if any(step.mode != mode for step in steps):
            raise ValueError("Every step mode must match its solution view.")
        if len({step.id for step in steps}) != len(steps):
            raise ValueError("Solution step IDs must be unique within their trusted result.")
        expected_before = original
        for step in steps:
            if step.matrix_before != expected_before:
                raise ValueError("Operation history must start at the original matrix and remain continuous.")
            expected_before = step.matrix_after
        if expected_before != echelon:
            raise ValueError("Operation history endpoint must equal the echelon matrix.")
        if mode == "exact":
            if not isinstance(self.verification, ExactVerificationEvidence):
                raise TypeError("An exact view needs Task07 exact verification evidence.")
            if not self.verification.verified:
                raise ValueError("An exact view cannot publish failed equality proofs.")
            if self.family is not None and not isinstance(self.family, ExactSolutionFamily):
                raise TypeError("Exact views may only carry an ExactSolutionFamily.")
            if self.contradiction is not None and not isinstance(
                self.contradiction, ExactContradictionEvidence
            ):
                raise TypeError("Exact views may only carry exact contradiction evidence.")
            if self.classification.uncertain or self.classification.numerical_warnings:
                raise ValueError("Exact view classifications cannot carry tolerance uncertainty.")
            solution = (
                None if self.solution is None
                else _freeze_vector(self.solution, mode="exact", label="Exact solution")
            )
            records = None if self.substitution_records is None else tuple(self.substitution_records)
            if records is not None and any(not isinstance(item, ExactSubstitutionTrace) for item in records):
                raise TypeError("Exact substitution records must be immutable Task07 traces.")
            if self.classification.kind == "unique":
                if solution is None or len(solution) != variable_count or self.family is not None:
                    raise ValueError("A unique exact view needs one solution vector and no family.")
                if records is None or len(records) != 1:
                    raise ValueError("A unique exact view needs its substitution trace.")
                if self.verification.method != "unique_substitution":
                    raise ValueError("A unique exact view needs its exact substitution proof.")
                contradiction = None
            elif self.classification.kind == "infinite":
                if solution is not None or not isinstance(self.family, ExactSolutionFamily):
                    raise ValueError("An infinite exact view needs a family and no unique vector.")
                if self.family.free_columns != classification.free_columns:
                    raise ValueError("Exact family free columns must match the classification.")
                if records != self.family.substitution_records:
                    raise ValueError("Exact family views need their particular and basis traces.")
                if self.verification.method != "affine_family":
                    raise ValueError("An infinite exact view needs affine-family equality proofs.")
                contradiction = None
            else:
                if solution is not None or self.family is not None or records:
                    raise ValueError("An inconsistent exact view cannot carry solution derivations.")
                contradiction = self.contradiction
                if contradiction is None or self.verification.contradiction != contradiction:
                    raise ValueError("An inconsistent exact view needs its actual exact contradiction.")
                row_index = contradiction.echelon_row_index
                if row_index >= height or contradiction.echelon_row != echelon[row_index]:
                    raise ValueError("Exact contradiction evidence must identify an actual echelon row.")
            if self.classification.kind != "no_solution" and self.contradiction is not None:
                raise ValueError("A consistent exact view cannot carry contradiction evidence.")
            if self.verification.contradiction != contradiction:
                raise ValueError("Exact verification and view contradiction facts must agree.")
            exact_steps = tuple(
                RecordedOperation(
                    operation_id=step.id,
                    operation=step.exact_operation,
                    matrix_before=step.matrix_before,
                    matrix_after=step.matrix_after,
                    pivot_row=step.pivot_row,
                    pivot_col=step.pivot_col,
                )
                for step in steps
            )
            ExactSolutionResult(
                kind=classification.kind,
                original_matrix=original,
                echelon_matrix=echelon,
                steps=exact_steps,
                pivot_positions=classification.pivot_positions,
                coefficient_pivots=classification.coefficient_pivots,
                free_columns=classification.free_columns,
                coefficient_rank=classification.coefficient_rank,
                augmented_rank=classification.augmented_rank,
                solution=solution,
                substitution_records=records or (),
                family=self.family,
                verification=self.verification,
            )
        else:
            if isinstance(self.verification, ExactVerificationEvidence):
                raise TypeError("Exact equality proofs cannot be relabeled as approximate residuals.")
            if self.verification is not None and not isinstance(
                self.verification, ApproximateVerificationView
            ):
                raise TypeError("Approximate views need frozen numeric residual evidence.")
            if self.family is not None and not isinstance(self.family, ApproximateFamilyView):
                raise TypeError("Approximate views may only carry a frozen approximate family.")
            if self.contradiction is not None and not (
                isinstance(self.contradiction, tuple)
                and all(isinstance(item, ApproximateContradictionView) for item in self.contradiction)
            ):
                raise TypeError("Approximate views may carry only approximate classified rows.")
            solution = (
                None if self.solution is None
                else _freeze_vector(self.solution, mode="approximate", label="Approximate solution")
            )
            records = None if self.substitution_records is None else tuple(self.substitution_records)
            if records is not None and any(
                not isinstance(item, (ApproximateSubstitutionStepView, ApproximateDerivationStepView))
                for item in records
            ):
                raise TypeError("Approximate substitution details must be deeply frozen view records.")
            if self.classification.kind == "unique":
                if self.family is not None:
                    raise ValueError("A unique approximate view cannot contain a family.")
                if solution is not None and len(solution) != variable_count:
                    raise ValueError("An approximate solution vector must match the variable count.")
                if records is not None:
                    if any(not isinstance(item, ApproximateSubstitutionStepView) for item in records):
                        raise TypeError("Unique approximate substitution details need back-substitution records.")
                    if solution is None or len(records) != variable_count:
                        raise ValueError("A complete approximate substitution trace needs its full solution.")
                    for item in records:
                        if item.variable_index >= variable_count or item.row_index >= height:
                            raise ValueError("An approximate substitution trace lies outside the result.")
                        if item.raw_row != echelon[item.row_index]:
                            raise ValueError("An approximate substitution trace must use an actual echelon row.")
                        if item.answer != solution[item.variable_index]:
                            raise ValueError("Approximate substitution answers must match the returned vector.")
                contradiction = None
            elif self.classification.kind == "infinite":
                if solution is not None:
                    raise ValueError("An infinite approximate view cannot contain a unique vector.")
                if self.family is not None and self.family.free_columns != classification.free_columns:
                    raise ValueError("Approximate family free columns must match the classification.")
                if records is not None and (
                    self.family is None or records != self.family.derivation_steps
                ):
                    raise ValueError("Approximate family derivations must match the returned family.")
                contradiction = None
            else:
                if solution is not None or self.family is not None:
                    raise ValueError("An inconsistent approximate view cannot contain a solution family.")
                if self.classification.inconsistent_rows:
                    expected_rows = tuple(
                        ApproximateContradictionView(row, echelon[row])
                        for row in self.classification.inconsistent_rows
                    )
                    if self.contradiction is not None and self.contradiction != expected_rows:
                        raise ValueError("Approximate classified rows must match the echelon snapshot.")
                    contradiction = expected_rows
                else:
                    contradiction = ()
            if self.classification.kind != "no_solution" and self.contradiction is not None:
                raise ValueError("A consistent approximate view cannot carry contradiction rows.")

        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "result_id", result_id)
        object.__setattr__(self, "generation_id", generation_id)
        object.__setattr__(self, "original_spelling", spelling)
        object.__setattr__(self, "original_matrix", original)
        object.__setattr__(self, "echelon_matrix", echelon)
        object.__setattr__(self, "steps", steps)
        object.__setattr__(self, "solution", solution)
        object.__setattr__(self, "substitution_records", records)
        object.__setattr__(self, "contradiction", contradiction)
        object.__setattr__(self, "original_spelling_provenance", self.original_spelling_provenance)

    @classmethod
    def from_exact(
        cls,
        result: ExactSolutionResult,
        *,
        result_id: str,
        generation_id: int | None = None,
        original_spelling: object | None = None,
    ) -> "SolutionView":
        if not isinstance(result, ExactSolutionResult):
            raise TypeError("from_exact expects a Task07 ExactSolutionResult.")
        original = _freeze_matrix(result.original_matrix, mode="exact", label="Original matrix")
        spelling = (
            _default_spelling(original, mode="exact")
            if original_spelling is None
            else _freeze_original_spelling(original_spelling, original, mode="exact")
        )
        contradiction = result.contradiction
        return cls(
            mode="exact",
            result_id=result_id,
            generation_id=generation_id,
            original_spelling=spelling,
            original_matrix=original,
            echelon_matrix=result.echelon_matrix,
            steps=tuple(_exact_step_view(record) for record in result.steps),
            classification=_freeze_classification_exact(result),
            solution=result.solution,
            substitution_records=result.substitution_records,
            family=result.family,
            contradiction=contradiction,
            verification=result.verification,
            original_spelling_provenance=(
                "native_fallback" if original_spelling is None else "submitted"
            ),
        )

    @classmethod
    def from_approximate(
        cls,
        elimination: EliminationResult,
        classification: ClassificationResult,
        *,
        result_id: str,
        generation_id: int | None = None,
        step_ids: object | None = None,
        original_spelling: object | None = None,
        solution: BackSubstitutionResult | object | None = None,
        family: ParametricSolutionResult | None = None,
        verification: VerificationResult | None = None,
    ) -> "SolutionView":
        if not isinstance(elimination, EliminationResult):
            raise TypeError("from_approximate expects an EliminationResult.")
        stable_result_id = _validate_result_id(result_id)
        original = _freeze_matrix(
            elimination.original_matrix, mode="approximate", label="Original matrix"
        )
        echelon = _freeze_matrix(
            elimination.ref_matrix, mode="approximate", label="Echelon matrix"
        )
        if len(original) != elimination.equation_count or len(original[0]) != elimination.variable_count + 1:
            raise ValueError("Approximate elimination dimensions disagree with its original matrix.")
        if original_spelling is None:
            submitted = elimination.submitted_matrix
            if submitted is None:
                spelling = _default_spelling(original, mode="approximate")
                spelling_provenance: Literal["submitted", "native_fallback"] = "native_fallback"
            else:
                fallback = tuple(
                    tuple(_safe_input_text(value, mode="approximate") for value in row)
                    for row in submitted
                )
                spelling = _freeze_original_spelling(
                    fallback, original, mode="approximate"
                )
                spelling_provenance = "submitted"
        else:
            spelling = _freeze_original_spelling(
                original_spelling, original, mode="approximate"
            )
            spelling_provenance = "submitted"
        if step_ids is None:
            assigned_ids = tuple(
                _generated_approximate_step_id(stable_result_id, index + 1)
                for index in range(len(elimination.steps))
            )
        else:
            if isinstance(step_ids, (str, bytes, bytearray)):
                raise TypeError("Approximate step IDs must be a bounded sequence, not scalar text.")
            try:
                id_iterator = iter(step_ids)  # type: ignore[arg-type]
            except TypeError:
                raise TypeError("Approximate step IDs must be a bounded sequence.") from None
            bounded_ids: list[object] = []
            for item in id_iterator:
                if len(bounded_ids) >= len(elimination.steps):
                    raise ValueError("Approximate step IDs exceed the trusted operation count.")
                bounded_ids.append(item)
            assigned_ids = tuple(bounded_ids)
        if len(assigned_ids) != len(elimination.steps):
            raise ValueError("Approximate step IDs must match the trusted result's operation count.")
        if any(type(value) is not str or not value.strip() for value in assigned_ids):
            raise ValueError("Every approximate step ID must be nonblank text.")
        if len(set(assigned_ids)) != len(assigned_ids):
            raise ValueError("Approximate step IDs must be unique within the result.")
        metadata_steps = tuple(
            adapt_approximate_step(step, step_id=assigned_id)
            for step, assigned_id in zip(elimination.steps, assigned_ids)
        )
        steps = tuple(_approximate_step_view(record) for record in metadata_steps)
        frozen_classification = _freeze_classification_approximate(
            elimination, classification
        )
        frozen_solution: tuple[NativeValue, ...] | None
        substitution_records: tuple[object, ...] | None
        if solution is None:
            frozen_solution = None
            substitution_records = None
        elif isinstance(solution, BackSubstitutionResult):
            frozen_solution = _freeze_vector(
                solution.solution, mode="approximate", label="Approximate solution"
            )
            substitution_records = tuple(
                _freeze_approx_substitution_step(step) for step in solution.steps
            )
        else:
            frozen_solution = _freeze_vector(
                solution, mode="approximate", label="Approximate solution"
            )
            substitution_records = None
        frozen_family = _freeze_approx_family(family) if family is not None else None
        if frozen_family is not None:
            substitution_records = frozen_family.derivation_steps
        residual = _freeze_approx_verification(verification)
        contradiction: tuple[ApproximateContradictionView, ...] | None = None
        if frozen_classification.kind == "no_solution":
            contradiction = tuple(
                ApproximateContradictionView(row_index, echelon[row_index])
                for row_index in frozen_classification.inconsistent_rows
            )
        return cls(
            mode="approximate",
            result_id=stable_result_id,
            generation_id=generation_id,
            original_spelling=spelling,
            original_matrix=original,
            echelon_matrix=echelon,
            steps=steps,
            classification=frozen_classification,
            solution=frozen_solution,
            substitution_records=substitution_records,
            family=frozen_family,
            contradiction=contradiction,
            verification=residual,
            original_spelling_provenance=spelling_provenance,
        )

    @property
    def source_mode(self) -> ArithmeticMode:
        return self.mode

    @property
    def provenance(self) -> Literal["exact_solver", "legacy_approximate_solver"]:
        return "exact_solver" if self.mode == "exact" else "legacy_approximate_solver"

    @property
    def equation_count(self) -> int:
        return len(self.original_matrix)

    @property
    def variable_count(self) -> int:
        return len(self.original_matrix[0]) - 1

    @property
    def variable_names(self) -> tuple[str, ...]:
        return tuple(f"x{index + 1}" for index in range(self.variable_count))

    @property
    def ref_matrix(self) -> NativeMatrix:
        """Compatibility alias for legacy consumers of ``EliminationResult``."""

        return self.echelon_matrix

    @property
    def pivot_positions(self) -> tuple[tuple[int, int], ...]:
        return self.classification.pivot_positions

    @property
    def coefficient_pivots(self) -> tuple[tuple[int, int], ...]:
        return self.classification.coefficient_pivots

    @property
    def pivot_columns(self) -> tuple[int, ...]:
        return self.classification.pivot_columns

    @property
    def free_columns(self) -> tuple[int, ...]:
        return self.classification.free_columns

    @property
    def contradiction_rows(self) -> tuple[int, ...]:
        if self.mode == "exact":
            evidence = self.contradiction
            return (evidence.echelon_row_index,) if evidence is not None else ()  # type: ignore[union-attr]
        return self.classification.inconsistent_rows

    @property
    def proof(self) -> ExactVerificationEvidence | None:
        return self.verification if isinstance(self.verification, ExactVerificationEvidence) else None

    @property
    def verification_kind(self) -> Literal["exact_proof", "numeric_residual", "unavailable"]:
        if isinstance(self.verification, ExactVerificationEvidence):
            return "exact_proof"
        if isinstance(self.verification, ApproximateVerificationView):
            return "numeric_residual"
        return "unavailable"

    @property
    def verified(self) -> bool | None:
        """Exact proof result, or ``None`` when only numeric residuals exist."""

        return self.verification.verified if isinstance(self.verification, ExactVerificationEvidence) else None

    @property
    def residual_status(self) -> str | None:
        return self.verification.status if isinstance(self.verification, ApproximateVerificationView) else None


__all__ = [
    "ApproximateCheckView",
    "ApproximateContradictionView",
    "ApproximateDerivationStepView",
    "ApproximateEquationResidualView",
    "ApproximateExpressionView",
    "ApproximateFamilyView",
    "ApproximateKnownTermView",
    "ApproximateSubstitutionStepView",
    "ApproximateVerificationView",
    "ClassificationView",
    "SolutionStepView",
    "SolutionView",
    "freeze_approximate_verification",
]
