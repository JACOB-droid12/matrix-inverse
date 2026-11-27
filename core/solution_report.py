"""Immutable, widget-independent snapshot for worked-solution exports."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, is_dataclass
from fractions import Fraction
import math

from core.number_presentation import (
    ArithmeticMode,
    DisplayMode,
    PresentedNumber,
    is_unit_magnitude,
    is_zero,
    number_sign,
    present_number,
)
from core.row_forms import is_augmented_row_echelon
from core.solution_view import SolutionView


MatrixText = tuple[tuple[str, ...], ...]


def _value(record: object, name: str, default: object = None) -> object:
    if isinstance(record, Mapping):
        return record.get(name, default)
    return getattr(record, name, default)


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isfinite(value):
            rendered = repr(value)
            return rendered[:-2] if rendered.endswith(".0") else rendered
        return repr(value)
    return str(value)


def _shown_number(value: object) -> str:
    """Format learner-facing numbers while snapshots retain full precision."""

    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return _text(value)
    if not math.isfinite(number):
        return _text(value)
    if number == 0.0:
        return "0"
    return format(number, ".10g")


def _is_stored_zero(value: object) -> bool:
    try:
        return float(value) == 0.0
    except (TypeError, ValueError, OverflowError):
        return False


def _matrix(values: object, label: str) -> MatrixText:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        raise ValueError(f"{label} must be a matrix of rows.")
    rows: list[tuple[str, ...]] = []
    width: int | None = None
    for row_index, row in enumerate(values):
        if not isinstance(row, Sequence) or isinstance(row, (str, bytes)):
            raise ValueError(f"{label} row {row_index + 1} must be a sequence.")
        if width is None:
            width = len(row)
        if len(row) != width:
            raise ValueError(f"{label} row {row_index + 1} has a different width.")
        rows.append(tuple(_text(cell) for cell in row))
    if rows and width is not None and width < 2:
        raise ValueError(f"{label} must include at least one variable and the constant column.")
    return tuple(rows)


def _sequence(value: object) -> tuple[object, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)):
        return (value,)
    if isinstance(value, Sequence):
        return tuple(value)
    try:
        return tuple(value)  # type: ignore[arg-type]
    except TypeError:
        return (value,)


def _affine_value(constant: object, coefficients: object) -> str:
    terms: list[str] = []
    try:
        constant_number = float(constant)
    except (TypeError, ValueError, OverflowError):
        constant_number = math.nan
    if constant_number == 0.0:
        constant_is_zero = True
    else:
        constant_is_zero = False
        terms.append(_shown_number(constant))
    for parameter_index, raw_coefficient in enumerate(_sequence(coefficients)):
        try:
            coefficient = float(raw_coefficient)
        except (TypeError, ValueError, OverflowError):
            coefficient = math.nan
        if coefficient == 0.0 or raw_coefficient in {"0", "0.0", "-0"}:
            continue
        negative = coefficient < 0 if math.isfinite(coefficient) else _text(raw_coefficient).startswith("-")
        if math.isfinite(coefficient) and abs(coefficient) == 1.0:
            magnitude = ""
        else:
            magnitude = _shown_number(abs(coefficient)) if math.isfinite(coefficient) else _text(raw_coefficient).lstrip("-")
        body = magnitude + f"t{parameter_index + 1}"
        if not terms:
            terms.append(("-" if negative else "") + body)
        else:
            terms.append((" - " if negative else " + ") + body)
    return "".join(terms) if terms else ("0" if constant_is_zero else "0")


def _affine_equation(expression: object, variable_index: int) -> str:
    if isinstance(expression, str):
        return expression
    supplied = _value(expression, "equation", _value(expression, "text", None))
    if supplied is not None:
        return _text(supplied)
    constant = _value(expression, "constant", None)
    coefficients = _value(expression, "coefficients", None)
    if constant is None or coefficients is None:
        return _text(expression)
    return f"x{variable_index + 1} = {_affine_value(constant, coefficients)}"


def _record_items(record: object) -> tuple[tuple[str, str], ...]:
    if isinstance(record, Mapping):
        items = record.items()
    elif is_dataclass(record) and not isinstance(record, type):
        items = ((field.name, getattr(record, field.name)) for field in fields(record))
    elif hasattr(record, "__dict__"):
        items = vars(record).items()
    else:
        # Slot-based session records are handled through their common public
        # evidence fields, while an arbitrary item remains readable as text.
        public_names = (
            "equation_number", "equation_index", "basis_index", "vector_index",
            "label", "status", "left_hand_side", "calculated_left_hand_side",
            "right_hand_side", "residual", "normalized_residual", "message",
        )
        items = ((name, getattr(record, name)) for name in public_names if hasattr(record, name))
    output: list[tuple[str, str]] = []
    for raw_key, value in items:
        if value is None or value == "" or isinstance(value, (list, tuple, dict)):
            continue
        key = str(raw_key)
        if key == "equation_index":
            try:
                key, value = "equation_number", int(value) + 1
            except (TypeError, ValueError, OverflowError):
                pass
        elif key == "basis_index":
            try:
                key, value = "basis_vector", int(value) + 1
            except (TypeError, ValueError, OverflowError):
                pass
        elif key == "row" and value is not None:
            try:
                key, value = "row", int(value) + 1
            except (TypeError, ValueError, OverflowError):
                pass
        elif key == "column" and value is not None:
            try:
                key, value = "column", int(value) + 1
            except (TypeError, ValueError, OverflowError):
                pass
        output.append((key, _text(value)))
    return tuple(output)


@dataclass(frozen=True)
class ReportOperation:
    operation_type: str
    description: str
    result_matrix: MatrixText
    full_result_matrix: MatrixText = ()
    operation_id: str | None = None
    source_row: int | None = None
    target_row: int | None = None
    pivot_row: int | None = None
    pivot_col: int | None = None
    factor: str | None = None
    affected_rows: tuple[int, ...] = ()
    affected_cells: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class ReportEvidence:
    fields: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class ReportVerification:
    status: str
    message: str
    maximum_normalized_residual: str | None
    equation_evidence: tuple[ReportEvidence, ...]
    family_evidence: tuple[ReportEvidence, ...]
    numerical_warnings: tuple[str, ...]
    other_fields: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class ReportFamily:
    particular: tuple[str, ...]
    basis_vectors: tuple[tuple[str, ...], ...]
    free_columns: tuple[int, ...]
    derivation_steps: tuple[str, ...]
    expressions: tuple[str, ...]
    full_particular: tuple[str, ...] = ()
    full_basis_vectors: tuple[tuple[str, ...], ...] = ()
    full_expressions: tuple[str, ...] = ()
    rounded: bool = False


@dataclass(frozen=True)
class ReportSnapshot:
    """A deep-copied report model whose data cannot change during export."""

    title: str
    equation_count: int
    variable_count: int
    original_matrix: MatrixText
    row_operations: tuple[ReportOperation, ...]
    echelon_matrix: MatrixText
    classification_kind: str
    classification_reason: str
    unique_solution: tuple[str, ...] | None
    substitution_steps: tuple[str, ...]
    family: ReportFamily | None
    numerical_policy_note: str
    warnings: tuple[str, ...]
    verification: ReportVerification | None
    generation_id: int | None
    mode: ArithmeticMode = "approximate"
    display: DisplayMode = "decimal"
    significant_digits: int = 10
    rounded: bool = False
    rounding_note: str = ""
    result_id: str | None = None
    provenance: str = "legacy_approximate_solver"
    original_spelling: MatrixText = ()
    original_spelling_provenance: str = "not_provided"
    pivot_positions: tuple[tuple[int, int], ...] = ()
    coefficient_pivots: tuple[tuple[int, int], ...] = ()
    pivot_columns: tuple[int, ...] = ()
    free_columns: tuple[int, ...] = ()
    inconsistent_rows: tuple[int, ...] = ()
    coefficient_rank: int | None = None
    augmented_rank: int | None = None
    strict_ref: bool | None = None
    rendered_original_equations: tuple["ReportEquation", ...] = ()
    rendered_echelon_equations: tuple["ReportEquation", ...] = ()
    rendered_contradiction: "ReportEquation | None" = None
    answer: "ReportAnswer | None" = None
    exact_proofs: tuple["ReportExactProof", ...] = ()
    exact_contradiction: "ReportExactContradiction | None" = None
    approximate_contradiction: "ReportApproximateContradiction | None" = None
    exact_traces: tuple["ReportExactTrace", ...] = ()
    canonical_original_matrix: MatrixText = ()
    canonical_echelon_matrix: MatrixText = ()


@dataclass(frozen=True)
class ReportEquation:
    """One already-rendered equation, with its source values retained as text."""

    equation_number: int
    left_hand_side: str
    right_hand_side: str
    text: str
    full_left_hand_side: str
    full_right_hand_side: str
    full_text: str
    rounded: bool = False


@dataclass(frozen=True)
class ReportAnswer:
    """Display and canonical forms of the answer captured at snapshot time."""

    visible_lines: tuple[str, ...]
    canonical_lines: tuple[str, ...]
    copy_text: str


@dataclass(frozen=True)
class ReportProofEquation:
    equation_number: int
    coefficients: tuple[str, ...]
    vector: tuple[str, ...]
    left_hand_side: str
    right_hand_side: str
    expanded_identity: str
    equal: bool


@dataclass(frozen=True)
class ReportExactProof:
    role: str
    operator: str
    vector: tuple[str, ...]
    free_column: int | None
    verified: bool
    equations: tuple[ReportProofEquation, ...]


@dataclass(frozen=True)
class ReportExactContradiction:
    row_index: int
    row: tuple[str, ...]
    statement: str


@dataclass(frozen=True)
class ReportApproximateContradiction:
    row_index: int
    row: tuple[str, ...]
    statement: str
    provenance: str = "approximate_classification"


@dataclass(frozen=True)
class ReportExactTraceStep:
    row_index: int
    variable_index: int
    row: tuple[str, ...]
    pivot: str
    constant: str
    known_terms: tuple[tuple[int, str, str], ...]
    remaining_numerator: str
    answer: str
    narrative: str


@dataclass(frozen=True)
class ReportExactTrace:
    role: str
    free_column: int | None
    free_assignments: tuple[tuple[int, str], ...]
    steps: tuple[ReportExactTraceStep, ...]


def _family_snapshot(family: object | None) -> ReportFamily | None:
    if family is None:
        return None
    particular = tuple(_text(value) for value in _sequence(_value(family, "particular", ())))
    vectors_source = _sequence(_value(family, "basis_vectors", ()))
    vectors = tuple(
        tuple(_text(value) for value in _sequence(vector)) for vector in vectors_source
    )
    free_columns = tuple(
        int(value) for value in _sequence(_value(family, "free_columns", ()))
    )
    raw_steps = _value(family, "derivation_steps", _value(family, "steps", ()))
    derivation_steps = tuple(_narrative_step(value) for value in _sequence(raw_steps))
    expressions = tuple(
        _affine_equation(value, index)
        for index, value in enumerate(_sequence(_value(family, "expressions", ())))
    )
    if vectors and any(len(vector) != len(particular) for vector in vectors):
        raise ValueError("Every solution-family basis vector must match the particular vector size.")
    return ReportFamily(particular, vectors, free_columns, derivation_steps, expressions)


def _check_evidence(value: object, label: str) -> list[ReportEvidence]:
    summary = _record_items(value)
    rows = _sequence(_value(value, "equations", ()))
    result = [ReportEvidence((("check", label), *summary))]
    for row in rows:
        result.append(ReportEvidence((("check", label), *_record_items(row))))
    return result


def _verification_snapshot(value: object | None) -> ReportVerification | None:
    if value is None:
        return None
    status = _text(_value(value, "status", ""))
    message = _text(_value(value, "message", ""))
    maximum = _value(value, "maximum_normalized_residual", None)
    equation_data = _sequence(
        _value(value, "equation_evidence", _value(value, "equations", _value(value, "per_equation", ())))
    )
    raw_family = _value(value, "family_evidence", None)
    family_records: list[ReportEvidence] = []
    if raw_family is None:
        family_check = _value(value, "family_check", None)
        basis_checks = _sequence(_value(value, "basis_checks", ()))
        if family_check is not None:
            family_records.extend(_check_evidence(family_check, _text(_value(family_check, "kind", "particular"))))
        for index, check in enumerate(basis_checks):
            label = _text(_value(check, "kind", f"basis vector {index + 1}"))
            basis_index = _value(check, "basis_index", None)
            if basis_index is not None:
                label = f"basis vector {int(basis_index) + 1}"
            family_records.extend(_check_evidence(check, label))
    else:
        raw_family = _sequence(raw_family)
        family_records.extend(ReportEvidence(_record_items(item)) for item in raw_family)
    known = {
        "status", "message", "maximum_normalized_residual", "equation_evidence",
        "family_evidence", "per_equation", "basis_evidence", "equations",
        "family_check", "basis_checks", "numerical_warnings",
    }
    raw_fields = _record_items(value)
    other = tuple((key, text) for key, text in raw_fields if key not in known)
    numerical_warnings = tuple(
        _warning_text(item) for item in _sequence(_value(value, "numerical_warnings", ()))
    )
    return ReportVerification(
        status=status,
        message=message,
        maximum_normalized_residual=None if maximum is None else _text(maximum),
        equation_evidence=tuple(ReportEvidence(_record_items(item)) for item in equation_data),
        family_evidence=tuple(family_records),
        numerical_warnings=numerical_warnings,
        other_fields=other,
    )


def _narrative_step(value: object) -> str:
    if isinstance(value, str):
        return value
    variable = _value(value, "variable_index", _value(value, "variable", None))
    expression = _value(value, "expression", None)
    row = _value(value, "row_index", None)
    if expression is not None and variable is not None and row is not None:
        equation = _affine_equation(expression, int(variable))
        numerator = _affine_value(
            _value(value, "numerator_constant", 0),
            _value(value, "numerator_coefficients", ()),
        )
        pivot = _value(value, "pivot", "")
        try:
            unit_pivot = float(pivot) == 1.0
        except (TypeError, ValueError, OverflowError):
            unit_pivot = False
        if unit_pivot:
            raw_row = _sequence(_value(value, "raw_row", ()))
            variable_index = int(variable)
            if 0 <= variable_index < len(raw_row) and all(
                _is_stored_zero(item) for item in raw_row[:variable_index]
            ):
                coefficient_label = "The leading coefficient is 1"
            else:
                coefficient_label = f"The coefficient of x{int(variable) + 1} is 1"
            calculation = f"{coefficient_label}, so the numerator {numerator} gives {equation}."
        else:
            calculation = (
                f"The numerator is {numerator}; divide by pivot {_shown_number(pivot)} "
                f"to get {equation}."
            )
        return f"Use row {int(row) + 1} to express x{int(variable) + 1}. {calculation}"
    description = _value(value, "description", None)
    if description is not None:
        return _text(description)
    answer = _value(value, "answer", _value(value, "solved_value", None))
    pivot = _value(value, "pivot", None)
    constant = _value(value, "constant", None)
    if row is not None and variable is not None and answer is not None:
        remaining = _value(value, "remaining_numerator", _value(value, "numerator", constant))
        arithmetic = _shown_number(constant)
        for term in _sequence(_value(value, "known_terms", ())):
            product = _value(term, "product", None)
            if product is None:
                continue
            try:
                product_number = float(product)
            except (TypeError, ValueError, OverflowError):
                arithmetic += f" - ({_shown_number(product)})"
                continue
            if product_number > 0:
                arithmetic += f" - {_shown_number(product)}"
            elif product_number < 0:
                arithmetic += f" + {_shown_number(abs(product_number))}"
        try:
            unit_pivot = float(pivot) == 1.0
        except (TypeError, ValueError, OverflowError):
            unit_pivot = False
        if unit_pivot:
            return (
                f"Use row {int(row) + 1}: {arithmetic} = {_shown_number(remaining)}. "
                f"The coefficient of x{int(variable) + 1} is already 1, so "
                f"x{int(variable) + 1} = {_shown_number(remaining)}."
            )
        return (
            f"Use row {int(row) + 1}: {arithmetic} = {_shown_number(remaining)}. "
            f"Divide by pivot {_shown_number(pivot)} to get "
            f"x{int(variable) + 1} = {_shown_number(answer)}."
        )
    return _text(value)


def _warning_text(value: object) -> str:
    if isinstance(value, str):
        return value
    code = _value(value, "code", None)
    message = _value(value, "message", None)
    if code is not None and message is not None:
        location = []
        for key, label in (("row", "row"), ("column", "column")):
            index = _value(value, key, None)
            if index is not None:
                try:
                    location.append(f"{label} {int(index) + 1}")
                except (TypeError, ValueError, OverflowError):
                    pass
        suffix = f" ({', '.join(location)})" if location else ""
        return f"{_text(code)}{suffix}: {_text(message)}"
    return _text(value)


class _ReportValueFormatter:
    """Format native view values before they cross the frozen report boundary."""

    def __init__(
        self,
        mode: ArithmeticMode,
        display: DisplayMode,
        significant_digits: int,
    ) -> None:
        self.mode = mode
        self.display = "decimal" if mode == "approximate" and display == "fraction" else display
        self.significant_digits = significant_digits
        self._cache: dict[tuple[type[object], object], PresentedNumber] = {}
        self._rounded_labels: list[str] = []

    def number(self, value: object, label: str = "") -> PresentedNumber:
        key = (type(value), value)
        presented = self._cache.get(key)
        if presented is None:
            presented = present_number(
                value,
                mode=self.mode,
                display=self.display,
                significant_digits=self.significant_digits,
            )
            self._cache[key] = presented
        if presented.rounded and label and label not in self._rounded_labels:
            self._rounded_labels.append(label)
        return presented

    def full(self, value: object) -> str:
        return self.number(value).full_text

    def text(self, value: object, label: str = "") -> str:
        return self.number(value, label).text

    def zero(self, value: object) -> bool:
        return is_zero(value, mode=self.mode)

    def sign(self, value: object) -> int:
        return number_sign(value, mode=self.mode)

    def unit(self, value: object) -> bool:
        return is_unit_magnitude(value, mode=self.mode)

    @property
    def rounded(self) -> bool:
        return bool(self._rounded_labels)

    @property
    def rounded_labels(self) -> tuple[str, ...]:
        return tuple(self._rounded_labels)


def _formatted_matrix(
    values: Sequence[Sequence[object]],
    formatter: _ReportValueFormatter,
    label: str,
) -> tuple[MatrixText, MatrixText]:
    visible: list[tuple[str, ...]] = []
    full: list[tuple[str, ...]] = []
    for row_index, row in enumerate(values):
        visible_row: list[str] = []
        full_row: list[str] = []
        for column_index, value in enumerate(row):
            location = f"{label} R{row_index + 1}, x{column_index + 1}"
            shown = formatter.number(value, location)
            visible_row.append(shown.text)
            full_row.append(shown.full_text)
        visible.append(tuple(visible_row))
        full.append(tuple(full_row))
    return tuple(visible), tuple(full)


def _render_equation(
    row: Sequence[object],
    variable_count: int,
    equation_index: int,
    formatter: _ReportValueFormatter,
    label: str,
) -> ReportEquation:
    visible_terms: list[str] = []
    full_terms: list[str] = []
    rounded = False
    for column, coefficient in enumerate(row[:variable_count]):
        if formatter.zero(coefficient):
            continue
        negative = formatter.sign(coefficient) < 0
        magnitude = abs(coefficient)  # Native exact/approximate value only.
        is_unit = formatter.unit(magnitude)
        presented_magnitude = formatter.number(magnitude, f"{label} x{column + 1}")
        visible_magnitude = presented_magnitude.text
        rounded = rounded or presented_magnitude.rounded
        full_magnitude = formatter.full(magnitude)
        visible_body = f"x{column + 1}" if is_unit else f"{visible_magnitude}x{column + 1}"
        full_body = f"x{column + 1}" if is_unit else f"{full_magnitude}x{column + 1}"
        if not visible_terms:
            visible_terms.append(("-" if negative else "") + visible_body)
            full_terms.append(("-" if negative else "") + full_body)
        else:
            separator = " - " if negative else " + "
            visible_terms.append(separator + visible_body)
            full_terms.append(separator + full_body)
    visible_left = "".join(visible_terms) or "0"
    full_left = "".join(full_terms) or "0"
    right = row[-1]
    presented_right = formatter.number(right, f"{label} RHS")
    visible_right = presented_right.text
    rounded = rounded or presented_right.rounded
    full_right = formatter.full(right)
    number = equation_index + 1
    visible_operator = "≈" if formatter.mode == "exact" and rounded else "="
    return ReportEquation(
        equation_number=number,
        left_hand_side=visible_left,
        right_hand_side=visible_right,
        text=f"Eq {number}: {visible_left} {visible_operator} {visible_right}",
        full_left_hand_side=full_left,
        full_right_hand_side=full_right,
        full_text=f"Eq {number}: {full_left} = {full_right}",
        rounded=rounded,
    )


def _step_description(step: object, formatter: _ReportValueFormatter) -> str:
    operation = _value(step, "exact_operation", None)
    kind = _text(_value(step, "kind", _value(step, "operation", "row operation")))
    target = _value(step, "target_row", None)
    source = _value(step, "source_row", None)
    if operation is not None:
        target_number = int(operation.target) + 1
        if operation.kind == "swap":
            return f"R{target_number} <-> R{int(operation.source) + 1}"
        factor = operation.factor
        assert factor is not None
        factor_text = formatter.full(factor)
        if operation.kind == "scale":
            return f"R{target_number} <- ({factor_text})R{target_number}"
        sign = " - " if formatter.sign(factor) < 0 else " + "
        magnitude = abs(factor)
        magnitude_text = "" if formatter.unit(magnitude) else formatter.full(magnitude)
        return f"R{target_number} <- R{target_number}{sign}{magnitude_text}R{int(operation.source) + 1}"
    description = _value(step, "description", None)
    if description:
        return _text(description)
    if kind == "swap" and target is not None and source is not None:
        return f"R{int(target) + 1} <-> R{int(source) + 1}"
    return kind.replace("_", " ").capitalize()


def _exact_trace_snapshot(trace: object, formatter: _ReportValueFormatter) -> ReportExactTrace:
    role = _text(_value(trace, "purpose", "substitution"))
    free_column = _value(trace, "basis_free_column", None)
    assignments = tuple(
        (int(column), formatter.full(value))
        for column, value in _sequence(_value(trace, "free_assignments", ()))
    )
    steps: list[ReportExactTraceStep] = []
    for step in _sequence(_value(trace, "steps", ())):
        row = tuple(formatter.full(value) for value in _sequence(_value(step, "raw_row", ())))
        variable_index = int(_value(step, "variable_index", 0))
        pivot = _value(step, "pivot", Fraction(1))
        constant = _value(step, "constant", Fraction(0))
        remaining = _value(step, "remaining_numerator", Fraction(0))
        answer = _value(step, "answer", Fraction(0))
        terms: list[tuple[int, str, str]] = []
        arithmetic = formatter.full(constant)
        for term in _sequence(_value(step, "known_terms", ())):
            term_index = int(_value(term, "variable_index", 0))
            coefficient = _value(term, "coefficient", Fraction(0))
            value = _value(term, "value", Fraction(0))
            product = _value(term, "product", coefficient * value)
            terms.append((term_index, formatter.full(coefficient), formatter.full(value)))
            product_text = formatter.full(abs(product))
            if product > 0:
                arithmetic += f" - {product_text}"
            elif product < 0:
                arithmetic += f" + {product_text}"
        if pivot == 1:
            solving = f"x{variable_index + 1} = {formatter.full(remaining)}"
        else:
            solving = (
                f"x{variable_index + 1} = ({formatter.full(remaining)}) / "
                f"({formatter.full(pivot)}) = {formatter.full(answer)}"
            )
        narrative = (
            f"Use row {int(_value(step, 'row_index', 0)) + 1}: "
            f"{arithmetic} = {formatter.full(remaining)}; {solving}."
        )
        steps.append(
            ReportExactTraceStep(
                row_index=int(_value(step, "row_index", 0)),
                variable_index=variable_index,
                row=row,
                pivot=formatter.full(pivot),
                constant=formatter.full(constant),
                known_terms=tuple(terms),
                remaining_numerator=formatter.full(remaining),
                answer=formatter.full(answer),
                narrative=narrative,
            )
        )
    return ReportExactTrace(
        role=role,
        free_column=None if free_column is None else int(free_column),
        free_assignments=assignments,
        steps=tuple(steps),
    )


def _family_from_view(
    family: object,
    formatter: _ReportValueFormatter,
    traces: tuple[ReportExactTrace, ...],
) -> ReportFamily:
    particular_values = tuple(_sequence(_value(family, "particular", ())))
    basis_values = tuple(
        tuple(_sequence(vector)) for vector in _sequence(_value(family, "basis_vectors", ()))
    )
    free_columns = tuple(int(value) for value in _sequence(_value(family, "free_columns", ())))
    raw_expressions = tuple(_sequence(_value(family, "expressions", ())))
    visible_expressions: list[str] = []
    full_expressions: list[str] = []
    for variable_index, expression in enumerate(raw_expressions):
        if formatter.mode == "exact":
            terms_source = _sequence(_value(expression, "free_coefficients", ()))
            # Exact expression coefficients are (free-column, value) pairs.
            exact_terms: list[tuple[str, object]] = []
            for parameter_index, pair in enumerate(terms_source):
                if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                    raise ValueError("An exact family expression has an invalid free coefficient.")
                exact_terms.append((f"t{parameter_index + 1}", pair[1]))
            constant = _value(expression, "constant", Fraction(0))
            terms_for_display = tuple(exact_terms)
        else:
            coefficients = tuple(_sequence(_value(expression, "coefficients", ())))
            constant = _value(expression, "constant", 0.0)
            terms_for_display = tuple(
                (f"t{parameter_index + 1}", coefficient)
                for parameter_index, coefficient in enumerate(coefficients)
            )
        visible_expression, full_expression, _expression_rounded = _view_affine_expression(
            variable_index,
            constant,
            terms_for_display,
            formatter,
        )
        visible_expressions.append(visible_expression)
        full_expressions.append(full_expression)
        if formatter.rounded_labels and any(
            label.startswith(f"family expression x{variable_index + 1}")
            for label in formatter.rounded_labels
        ):
            label = f"family expression x{variable_index + 1}"
            if label not in formatter._rounded_labels:
                formatter._rounded_labels.append(label)
    derivation_steps = tuple(
        step.narrative for trace in traces for step in trace.steps
    )
    if formatter.mode == "approximate":
        derivation_steps = _approximate_family_derivations(family, formatter)
    visible_particular = tuple(
        formatter.text(value, f"particular solution x{index + 1}")
        for index, value in enumerate(particular_values)
    )
    full_particular = tuple(formatter.full(value) for value in particular_values)
    visible_basis = tuple(
        tuple(
            formatter.text(value, f"basis vector {basis_index + 1}, x{variable_index + 1}")
            for variable_index, value in enumerate(vector)
        )
        for basis_index, vector in enumerate(basis_values)
    )
    full_basis = tuple(
        tuple(formatter.full(value) for value in vector) for vector in basis_values
    )
    rounded_values = any(
        formatter.number(value).rounded
        for value in (
            *particular_values,
            *(value for vector in basis_values for value in vector),
        )
    ) or any(
        label.startswith("family expression x")
        for label in formatter.rounded_labels
    )
    if len(visible_particular) and any(
        len(vector) != len(visible_particular) for vector in visible_basis
    ):
        raise ValueError("Every solution-family basis vector must match the particular vector size.")
    return ReportFamily(
        particular=visible_particular,
        basis_vectors=visible_basis,
        free_columns=free_columns,
        derivation_steps=derivation_steps,
        expressions=tuple(visible_expressions),
        full_particular=full_particular,
        full_basis_vectors=full_basis,
        full_expressions=tuple(full_expressions),
        rounded=rounded_values,
    )


def _proof_from_view(view: SolutionView, formatter: _ReportValueFormatter) -> tuple[ReportExactProof, ...]:
    verification = view.verification
    if view.mode != "exact" or verification is None:
        return ()
    proofs: list[ReportExactProof] = []
    operator_names = {"unique": "A x = b", "particular": "A p = b", "basis": "A v = 0"}
    for proof in _sequence(_value(verification, "proofs", ())):
        role = _text(_value(proof, "role", ""))
        equations: list[ReportProofEquation] = []
        for equation in _sequence(_value(proof, "equations", ())):
            coefficients = tuple(
                _sequence(_value(equation, "coefficients", ()))
            )
            vector = tuple(_sequence(_value(equation, "vector", ())))
            terms = [
                f"({formatter.full(coefficient)})({formatter.full(value)})"
                for coefficient, value in zip(coefficients, vector)
                if coefficient != 0 and value != 0
            ]
            expanded = " + ".join(terms) or "0"
            equation_number = int(_value(equation, "equation_index", 0)) + 1
            lhs = formatter.full(_value(equation, "left_hand_side", Fraction(0)))
            rhs = formatter.full(_value(equation, "right_hand_side", Fraction(0)))
            equations.append(
                ReportProofEquation(
                    equation_number=equation_number,
                    coefficients=tuple(formatter.full(value) for value in coefficients),
                    vector=tuple(formatter.full(value) for value in vector),
                    left_hand_side=lhs,
                    right_hand_side=rhs,
                    expanded_identity=f"Eq {equation_number}: {expanded} = {lhs} = {rhs}",
                    equal=bool(_value(equation, "equal", False)),
                )
            )
        proofs.append(
            ReportExactProof(
                role=role,
                operator=operator_names.get(role, "exact identity"),
                vector=tuple(formatter.full(value) for value in _sequence(_value(proof, "vector", ()))),
                free_column=(
                    None if _value(proof, "free_column", None) is None
                    else int(_value(proof, "free_column"))
                ),
                verified=bool(_value(proof, "verified", False)),
                equations=tuple(equations),
            )
        )
    return tuple(proofs)


def _view_affine_expression(
    variable_index: int,
    constant: object,
    terms: Sequence[tuple[str, object]],
    formatter: _ReportValueFormatter,
) -> tuple[str, str, bool]:
    visible, full, rounded = _view_affine_rhs(
        variable_index,
        constant,
        terms,
        formatter,
    )
    visible_operator = "≈" if formatter.mode == "exact" and rounded else "="
    return (
        f"x{variable_index + 1} {visible_operator} {visible}",
        f"x{variable_index + 1} = {full}",
        rounded,
    )


def _view_affine_rhs(
    variable_index: int,
    constant: object,
    terms: Sequence[tuple[str, object]],
    formatter: _ReportValueFormatter,
) -> tuple[str, str, bool]:
    visible_terms: list[str] = []
    full_terms: list[str] = []
    rounded = False
    if not formatter.zero(constant):
        sign = formatter.sign(constant)
        magnitude = abs(constant)
        presented = formatter.number(magnitude, f"family expression x{variable_index + 1}")
        visible = presented.text
        rounded = rounded or presented.rounded
        full = formatter.full(magnitude)
        visible_terms.append(("-" if sign < 0 else "") + visible)
        full_terms.append(("-" if sign < 0 else "") + full)
    for parameter, coefficient in terms:
        if formatter.zero(coefficient):
            continue
        sign = formatter.sign(coefficient)
        magnitude = abs(coefficient)
        if formatter.unit(magnitude):
            visible_body = full_body = parameter
        else:
            presented = formatter.number(
                magnitude,
                f"family expression x{variable_index + 1} coefficient {parameter}",
            )
            visible_body = presented.text + parameter
            rounded = rounded or presented.rounded
            full_body = formatter.full(magnitude) + parameter
        prefix = "-" if sign < 0 else "+"
        if not visible_terms:
            visible_terms.append(visible_body if prefix == "+" else "-" + visible_body)
            full_terms.append(full_body if prefix == "+" else "-" + full_body)
        else:
            separator = " - " if prefix == "-" else " + "
            visible_terms.append(separator + visible_body)
            full_terms.append(separator + full_body)
    visible = "".join(visible_terms) or "0"
    full = "".join(full_terms) or "0"
    return visible, full, rounded


def _approximate_family_derivations(
    family: object,
    formatter: _ReportValueFormatter,
) -> tuple[str, ...]:
    narratives: list[str] = []
    for step in _sequence(_value(family, "derivation_steps", ())):
        row_index = int(_value(step, "row_index", 0))
        variable_index = int(_value(step, "variable_index", 0))
        coefficients = tuple(_sequence(_value(step, "numerator_coefficients", ())))
        terms = tuple(
            (f"t{index + 1}", coefficient)
            for index, coefficient in enumerate(coefficients)
        )
        numerator, _full_numerator, _rounded_numerator = _view_affine_rhs(
            variable_index,
            _value(step, "numerator_constant", 0.0),
            terms,
            formatter,
        )
        expression = _value(step, "expression", None)
        expression_coefficients = tuple(_sequence(_value(expression, "coefficients", ())))
        expression_terms = tuple(
            (f"t{index + 1}", coefficient)
            for index, coefficient in enumerate(expression_coefficients)
        )
        visible_expression, _full_expression, _rounded_expression = _view_affine_expression(
            variable_index,
            _value(expression, "constant", 0.0),
            expression_terms,
            formatter,
        )
        pivot = formatter.text(
            _value(step, "pivot", 0.0),
            f"family derivation pivot R{row_index + 1}",
        )
        narratives.append(
            f"Using row {row_index + 1}, numerator {numerator}, and approximate pivot {pivot} "
            f"gives {visible_expression}."
        )
    return tuple(narratives)


def _approximate_substitution_steps(
    records: object,
    formatter: _ReportValueFormatter,
) -> tuple[str, ...]:
    narratives: list[str] = []
    for step in _sequence(records):
        row_index = int(_value(step, "row_index", 0))
        variable_index = int(_value(step, "variable_index", 0))
        constant = _value(step, "constant", 0.0)
        arithmetic = formatter.text(constant, f"substitution numerator R{row_index + 1}")
        for term in _sequence(_value(step, "known_terms", ())):
            product = _value(term, "product", 0.0)
            magnitude = formatter.text(
                abs(product), f"substitution product R{row_index + 1}"
            )
            if product > 0:
                arithmetic += f" - {magnitude}"
            elif product < 0:
                arithmetic += f" + {magnitude}"
        remaining = formatter.text(
            _value(step, "remaining_numerator", 0.0),
            f"remaining numerator R{row_index + 1}",
        )
        pivot = _value(step, "pivot", 1.0)
        answer = formatter.text(
            _value(step, "answer", 0.0), f"approximate answer x{variable_index + 1}"
        )
        pivot_text = formatter.text(pivot, f"substitution pivot R{row_index + 1}")
        calculation = f"{arithmetic} gives displayed numerator {remaining}"
        if formatter.unit(pivot):
            result = f"Approximate x{variable_index + 1} = {answer}."
        else:
            result = (
                f"Dividing by approximate pivot {pivot_text} gives "
                f"x{variable_index + 1} approximately {answer}."
            )
        narratives.append(f"Use row {row_index + 1}: {calculation}. {result}")
    return tuple(narratives)


def _contradiction_from_view(view: SolutionView, formatter: _ReportValueFormatter) -> ReportExactContradiction | None:
    evidence = view.contradiction
    if view.mode != "exact" or evidence is None:
        return None
    row_index = int(_value(evidence, "echelon_row_index", 0))
    row = tuple(formatter.full(value) for value in _sequence(_value(evidence, "echelon_row", ())))
    rhs = formatter.full(_value(evidence, "right_hand_side", Fraction(0)))
    return ReportExactContradiction(
        row_index=row_index,
        row=row,
        statement=f"Eq {row_index + 1}: 0 = {rhs}",
    )


def _approximate_contradiction_from_view(
    view: SolutionView,
    formatter: _ReportValueFormatter,
) -> ReportApproximateContradiction | None:
    if view.mode != "approximate" or not isinstance(view.contradiction, tuple) or not view.contradiction:
        return None
    evidence = view.contradiction[0]
    row_index = int(evidence.row_index)
    row = tuple(formatter.full(value) for value in evidence.row)
    return ReportApproximateContradiction(
        row_index=row_index,
        row=row,
        statement=(
            f"Row {row_index + 1} is inconsistent within the selected numerical tolerance."
        ),
    )


def _exact_verification_snapshot(
    proofs: tuple[ReportExactProof, ...],
    contradiction: ReportExactContradiction | None,
    verification: object,
) -> ReportVerification:
    equation_evidence: list[ReportEvidence] = []
    family_evidence: list[ReportEvidence] = []
    for proof in proofs:
        destination = equation_evidence if proof.role == "unique" else family_evidence
        destination.append(
            ReportEvidence((("proof", proof.operator), ("verified", str(proof.verified).lower())))
        )
        for equation in proof.equations:
            destination.append(
                ReportEvidence((("proof", proof.operator), ("identity", equation.expanded_identity)))
            )
    if contradiction is not None:
        equation_evidence.append(
            ReportEvidence(
                (
                    ("proof", "exact contradiction certificate"),
                    ("actual echelon row", "[" + ", ".join(contradiction.row) + "]"),
                    ("identity", contradiction.statement),
                )
            )
        )
    return ReportVerification(
        status="verified exactly" if proofs else "contradiction certified",
        message=(
            "Direct rational identities verify the returned vector or affine family."
            if proofs
            else "The exact echelon matrix contains the actual nonzero row 0 = c."
        ),
        maximum_normalized_residual=None,
        equation_evidence=tuple(equation_evidence),
        family_evidence=tuple(family_evidence),
        numerical_warnings=(),
        other_fields=(("proof method", _text(_value(verification, "method", ""))),),
    )


def _view_answer(
    view: SolutionView,
    formatter: _ReportValueFormatter,
    reason: str,
    family: ReportFamily | None,
    contradiction: ReportExactContradiction | None,
    approximate_contradiction: ReportApproximateContradiction | None,
    rendered_contradiction: ReportEquation | None,
) -> ReportAnswer:
    if view.classification.kind == "unique":
        if view.solution is None:
            visible = canonical = ("Solution details are unavailable in this view.",)
        else:
            visible_lines: list[str] = []
            for index, value in enumerate(view.solution):
                presented = formatter.number(value, f"answer x{index + 1}")
                operator = "≈" if view.mode == "exact" and presented.rounded else "="
                visible_lines.append(f"x{index + 1} {operator} {presented.text}")
            visible = tuple(visible_lines)
            canonical = tuple(
                f"x{index + 1} = {formatter.full(value)}"
                for index, value in enumerate(view.solution)
            )
    elif view.classification.kind == "infinite":
        if family is None:
            visible = canonical = ("Solution-family details are unavailable in this view.",)
        else:
            visible = family.expressions
            canonical = family.full_expressions or family.expressions
    else:
        if contradiction is not None:
            visible = canonical = ("No solution exists for this system.", contradiction.statement)
        elif approximate_contradiction is not None:
            equation = rendered_contradiction.text if rendered_contradiction is not None else ""
            visible = canonical = (
                "The system appears inconsistent within the selected numerical tolerance.",
                approximate_contradiction.statement,
                equation,
            )
        else:
            visible = canonical = (
                "The system appears inconsistent within the selected numerical tolerance; row details are unavailable.",
            )
    classification_label = {
        "unique": "Unique solution",
        "infinite": "Infinitely many solutions",
        "no_solution": "No solution",
    }.get(view.classification.kind, view.classification.kind.replace("_", " ").capitalize())
    copy_lines = [f"Classification: {classification_label}", reason, *canonical]
    if view.mode == "exact":
        copy_lines.append(
            "Verification: exact equality proof."
            if view.classification.kind != "no_solution"
            else "Verification: actual exact contradiction certificate."
        )
    elif view.classification.uncertain:
        copy_lines.append("Numerical warning: the approximate classification is tolerance-dependent.")
    return ReportAnswer(tuple(visible), tuple(canonical), "\n".join(copy_lines))


def _view_classification_reason(
    view: SolutionView,
    contradiction: ReportExactContradiction | None,
    approximate_contradiction: ReportApproximateContradiction | None,
) -> str:
    classification = view.classification
    if view.mode == "exact":
        if classification.kind == "unique":
            return "The pivot equations determine every variable, so this system has one solution."
        if classification.kind == "infinite":
            return "At least one variable is free, so this system has infinitely many solutions."
        return (
            f"Actual exact echelon row {contradiction.row_index + 1} is "
            f"{contradiction.statement.split(':', 1)[1].strip()}."
            if contradiction is not None
            else "The exact echelon matrix contains an inconsistent equation."
        )
    if classification.kind == "unique":
        reason = "The approximate equations determine every variable."
    elif classification.kind == "infinite":
        reason = "The approximate equations leave at least one variable free."
    else:
        reason = (
            f"The system appears inconsistent within the selected numerical tolerance (row "
            f"{approximate_contradiction.row_index + 1})."
            if approximate_contradiction is not None
            else "The system appears inconsistent within the selected numerical tolerance."
        )
    if classification.uncertain:
        reason += " This rank decision is tolerance-dependent."
    return reason


def build_solution_report_from_view(
    view: SolutionView,
    *,
    title: str = "Worked solution",
    display: DisplayMode = "fraction",
    significant_digits: int = 10,
) -> ReportSnapshot:
    """Freeze an exact/approximate solution view into an export-safe report.

    All numeric formatting and semantic decisions happen here against the
    immutable native view. Exporters receive text and proof records and never
    need to infer sign, zero, unit pivots, or exactness from formatted cells.
    """

    if not isinstance(view, SolutionView):
        raise TypeError("build_solution_report_from_view expects a SolutionView.")
    if display not in {"fraction", "decimal"}:
        raise ValueError("Report display mode must be fraction or decimal.")
    formatter = _ReportValueFormatter(view.mode, display, significant_digits)
    raw_spelling = tuple(tuple(value for value in row) for row in view.original_spelling)
    original = tuple(tuple(value for value in row) for row in raw_spelling)
    _canonical_original_visible, canonical_original = _formatted_matrix(
        view.original_matrix, _ReportValueFormatter(view.mode, "fraction", significant_digits), "original matrix"
    )
    echelon, full_echelon = _formatted_matrix(view.echelon_matrix, formatter, "echelon matrix")
    rendered_original = tuple(
        _render_equation(row, view.variable_count, index, formatter, f"original equation {index + 1}")
        for index, row in enumerate(view.original_matrix)
    )
    rendered_echelon = tuple(
        _render_equation(row, view.variable_count, index, formatter, f"echelon equation {index + 1}")
        for index, row in enumerate(view.echelon_matrix)
    )
    operations: list[ReportOperation] = []
    for step in view.steps:
        result_matrix, full_result_matrix = _formatted_matrix(
            step.matrix_after,
            formatter,
            f"operation {step.id}",
        )
        factor = None if step.factor is None else formatter.full(step.factor)
        operations.append(
            ReportOperation(
                operation_type=step.kind,
                description=_step_description(step, formatter),
                result_matrix=result_matrix,
                full_result_matrix=full_result_matrix,
                operation_id=step.id,
                source_row=step.source_row,
                target_row=step.target_row,
                pivot_row=step.pivot_row,
                pivot_col=step.pivot_col,
                factor=factor,
                affected_rows=step.affected_rows,
                affected_cells=step.affected_cells,
            )
        )
    traces = (
        tuple(_exact_trace_snapshot(trace, formatter) for trace in view.substitution_records or ())
        if view.mode == "exact"
        else ()
    )
    family_snapshot = (
        _family_from_view(view.family, formatter, traces)
        if view.family is not None
        else None
    )
    contradiction = _contradiction_from_view(view, formatter)
    approximate_contradiction = _approximate_contradiction_from_view(view, formatter)
    exact_proofs = _proof_from_view(view, formatter)
    contradiction_equation: ReportEquation | None = None
    if contradiction is not None:
        contradiction_equation = ReportEquation(
            equation_number=contradiction.row_index + 1,
            left_hand_side="0",
            right_hand_side=formatter.text(
                view.echelon_matrix[contradiction.row_index][-1],
                f"contradictory equation {contradiction.row_index + 1} RHS",
            ),
            text=(
                f"Eq {contradiction.row_index + 1}: 0 "
                f"{'≈' if formatter.number(view.echelon_matrix[contradiction.row_index][-1]).rounded else '='} "
                f"{formatter.text(view.echelon_matrix[contradiction.row_index][-1])}"
            ),
            full_left_hand_side="0",
            full_right_hand_side=contradiction.row[-1],
            full_text=contradiction.statement,
            rounded=formatter.number(view.echelon_matrix[contradiction.row_index][-1]).rounded,
        )
    elif approximate_contradiction is not None:
        approximate_row = view.echelon_matrix[approximate_contradiction.row_index]
        contradiction_equation = _render_equation(
            approximate_row,
            view.variable_count,
            approximate_contradiction.row_index,
            formatter,
            f"approximate contradictory equation {approximate_contradiction.row_index + 1}",
        )
    reason = _view_classification_reason(view, contradiction, approximate_contradiction)
    answer = _view_answer(
        view,
        formatter,
        reason,
        family_snapshot,
        contradiction,
        approximate_contradiction,
        contradiction_equation,
    )
    if view.mode == "exact":
        verification_snapshot = _exact_verification_snapshot(
            exact_proofs,
            contradiction,
            view.verification,
        )
        numerical_policy_note = (
            "The system was solved with exact fractions. Each reported solution is checked "
            "in the original equations using exact arithmetic."
            if view.classification.kind != "no_solution"
            else "The system was solved with exact fractions. The contradictory transformed equation is shown exactly."
        )
        warnings: tuple[str, ...] = ()
    else:
        verification_snapshot = _verification_snapshot(view.verification)
        numerical_policy_note = view.classification.input_precision
        warnings = tuple(
            dict.fromkeys(
                _warning_text(warning)
                for warning in (
                    *view.classification.numerical_warnings,
                    *(
                        view.verification.numerical_warnings
                        if view.verification is not None
                        else ()
                    ),
                )
            )
        )
    rounding_note = ""
    if view.mode == "exact":
        if formatter.rounded:
            rounding_note = (
                f"Exact rational arithmetic is preserved. Values are rounded to at most "
                f"{significant_digits} significant {'digit' if significant_digits == 1 else 'digits'} for decimal display; "
                "rounded equations and answers use ≈; exact proofs and the copied answer use canonical fractions."
            )
        elif formatter.display == "fraction":
            rounding_note = "Exact rational values are shown as reduced fractions, with direct equality proofs."
        else:
            rounding_note = "Exact rational arithmetic is preserved; no displayed value required decimal rounding."
    else:
        rounding_note = (
            f"Approximate values are displayed to at most {significant_digits} significant digits. "
            "Classification and residual verification remain approximate."
        )
    substitution_steps = ()
    if view.classification.kind == "unique":
        substitution_steps = (
            tuple(step.narrative for trace in traces for step in trace.steps)
            if view.mode == "exact"
            else _approximate_substitution_steps(view.substitution_records, formatter)
        )
    return ReportSnapshot(
        title=str(title),
        equation_count=view.equation_count,
        variable_count=view.variable_count,
        original_matrix=original,
        row_operations=tuple(operations),
        echelon_matrix=echelon,
        classification_kind=view.classification.kind,
        classification_reason=reason,
        unique_solution=(
            None if view.solution is None
            else tuple(formatter.text(value, f"answer x{index + 1}") for index, value in enumerate(view.solution))
        ),
        substitution_steps=substitution_steps,
        family=family_snapshot,
        numerical_policy_note=numerical_policy_note,
        warnings=warnings,
        verification=verification_snapshot,
        generation_id=view.generation_id,
        mode=view.mode,
        display=formatter.display,
        significant_digits=significant_digits,
        rounded=formatter.rounded,
        rounding_note=rounding_note,
        result_id=view.result_id,
        provenance=view.provenance,
        original_spelling=raw_spelling,
        original_spelling_provenance=view.original_spelling_provenance,
        pivot_positions=view.pivot_positions,
        coefficient_pivots=view.coefficient_pivots,
        pivot_columns=view.pivot_columns,
        free_columns=view.free_columns,
        inconsistent_rows=view.contradiction_rows,
        coefficient_rank=view.classification.coefficient_rank,
        augmented_rank=view.classification.augmented_rank,
        strict_ref=is_augmented_row_echelon(view.echelon_matrix, mode=view.mode),
        rendered_original_equations=rendered_original,
        rendered_echelon_equations=rendered_echelon,
        rendered_contradiction=contradiction_equation,
        answer=answer,
        exact_proofs=exact_proofs,
        exact_contradiction=contradiction,
        approximate_contradiction=approximate_contradiction,
        exact_traces=traces,
        canonical_original_matrix=canonical_original,
        canonical_echelon_matrix=full_echelon,
    )


def build_solution_report(
    original_matrix: Sequence[Sequence[object]],
    row_operations: Sequence[object],
    echelon_matrix: Sequence[Sequence[object]],
    classification_kind: object,
    classification_reason: object,
    *,
    unique_solution: Sequence[object] | None = None,
    substitution_steps: Sequence[object] = (),
    family: object | None = None,
    verification: object | None = None,
    numerical_policy_note: object = "",
    warnings: Sequence[object] = (),
    generation_id: int | None = None,
    title: str = "Worked solution",
) -> ReportSnapshot:
    """Copy a completed session into one immutable, format-neutral snapshot.

    Matrices are row sequences. A row operation may be a mapping or a solver
    record with ``operation_type``/``description`` and ``matrix_after`` fields.
    Solution-family records use ``particular``, ``basis_vectors``,
    ``free_columns`` (zero-based), and ``derivation_steps``. Verification
    evidence may be supplied as mappings or dataclass-like records.
    """

    original = _matrix(original_matrix, "original_matrix")
    echelon = _matrix(echelon_matrix, "echelon_matrix")
    variables = len(original[0]) - 1 if original else 0
    operations: list[ReportOperation] = []
    for index, operation in enumerate(row_operations):
        result = _value(operation, "matrix_after", _value(operation, "result_matrix", None))
        if result is None:
            raise ValueError(f"Row operation {index + 1} is missing its resulting matrix.")
        operations.append(
            ReportOperation(
                operation_type=_text(_value(operation, "operation_type", _value(operation, "operation", "row operation"))),
                description=_text(_value(operation, "description", "")),
                result_matrix=_matrix(result, f"row operation {index + 1} result"),
            )
        )
    if original and (len(echelon) != len(original) or any(len(row) != variables + 1 for row in echelon)):
        raise ValueError("echelon_matrix must match the augmented shape of original_matrix.")
    for index, operation in enumerate(operations, start=1):
        if original and (
            len(operation.result_matrix) != len(original)
            or any(len(row) != variables + 1 for row in operation.result_matrix)
        ):
            raise ValueError(f"Row operation {index} result must match the augmented matrix shape.")
    if unique_solution is not None:
        solved = tuple(_text(value) for value in unique_solution)
        if variables and len(solved) != variables:
            raise ValueError("unique_solution must contain one value per variable.")
    else:
        solved = None
    classification = _text(_value(classification_kind, "kind", classification_kind))
    reason = _text(classification_reason)
    warning_values = _sequence(warnings)
    family_snapshot = _family_snapshot(family)
    if family_snapshot is not None and variables and len(family_snapshot.particular) != variables:
        raise ValueError("The solution-family particular vector must match the matrix variable count.")
    return ReportSnapshot(
        title=str(title),
        equation_count=len(original),
        variable_count=variables,
        original_matrix=original,
        row_operations=tuple(operations),
        echelon_matrix=echelon,
        classification_kind=classification,
        classification_reason=reason,
        unique_solution=solved,
        substitution_steps=tuple(_narrative_step(step) for step in _sequence(substitution_steps)),
        family=family_snapshot,
        numerical_policy_note=_text(numerical_policy_note),
        warnings=tuple(_warning_text(warning) for warning in warning_values),
        verification=_verification_snapshot(verification),
        generation_id=generation_id,
    )


__all__ = [
    "ReportEvidence",
    "ReportAnswer",
    "ReportApproximateContradiction",
    "ReportEquation",
    "ReportExactContradiction",
    "ReportExactProof",
    "ReportExactTrace",
    "ReportExactTraceStep",
    "ReportFamily",
    "ReportOperation",
    "ReportProofEquation",
    "ReportSnapshot",
    "ReportVerification",
    "build_solution_report",
    "build_solution_report_from_view",
]
