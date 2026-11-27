"""Parse bounded linear equations into immutable exact augmented rows.

The accepted language is deliberately small: finite exact rational constants,
canonical variables ``x1`` through ``x20``, signed sums, and one equality.
This module never evaluates Python expressions, solves a system, or performs
I/O. Source spans use half-open offsets into the original equation string.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Final, Iterable, Iterator, Literal, TypeAlias

from core.exact_matrix_model import MAX_EXACT_EQUATIONS, MAX_EXACT_VARIABLES
from core.exact_numbers import (
    MAX_EXACT_TEXT_CHARS,
    ExactNumberLimitError,
    check_rational_complexity,
    parse_exact,
)
from core.job_control import CancellationToken
from core.problem_document import MAX_CELL_CHARS, ProblemDocument


MAX_EQUATION_CHARS: Final = 8192
MAX_SYSTEM_CHARS: Final = 65536
MAX_TERMS_PER_EQUATION: Final = 1024
MAX_SYSTEM_TERMS: Final = 4096
MAX_EQUATIONS: Final = MAX_EXACT_EQUATIONS
MAX_VARIABLES: Final = MAX_EXACT_VARIABLES

ErrorReason: TypeAlias = Literal["syntax", "nonlinear", "variable", "resource", "number"]
EquationSide: TypeAlias = Literal["left", "right"]
SparseCoefficients: TypeAlias = tuple[tuple[int, Fraction], ...]
RationalMatrix: TypeAlias = tuple[tuple[Fraction, ...], ...]

_ERROR_REASONS: Final = frozenset({"syntax", "nonlinear", "variable", "resource", "number"})
_MAX_CANONICAL_COMPONENT: Final = 10**MAX_CELL_CHARS
_SCAN_CHECKPOINT_CHARS: Final = 256


class EquationParseError(ValueError):
    """A bounded parser diagnostic with zero-based equation and source offsets."""

    __slots__ = ("equation_index", "start", "end", "reason")

    def __init__(
        self,
        message: str,
        *,
        equation_index: int,
        start: int,
        end: int,
        reason: ErrorReason,
    ) -> None:
        if reason not in _ERROR_REASONS:
            raise ValueError("Unknown equation parse error reason.")
        bounded_message = message[:512] if type(message) is str else "Equation input is invalid."
        super().__init__(bounded_message)
        self.equation_index = equation_index
        self.start = start
        self.end = end
        self.reason = reason

    @property
    def offsets(self) -> tuple[int, int]:
        """Return the half-open source span for this diagnostic."""

        return self.start, self.end


@dataclass(frozen=True, slots=True)
class EquationTerm:
    """One signed source term and its contribution to a normalized matrix cell.

    ``signed_value`` is the value on the side where the user typed the term.
    ``matrix_delta`` includes the exact sign change from moving right-side
    variables left, or left-side constants to the right-hand side.
    Variable indices are one-based; source offsets are half-open.
    """

    equation_index: int
    side: EquationSide
    start: int
    end: int
    variable_index: int | None
    signed_value: Fraction
    matrix_delta: Fraction


@dataclass(frozen=True, slots=True)
class ParsedLinearEquation:
    """One normalized equation with sparse one-based variable coefficients."""

    equation_index: int
    coefficients: SparseCoefficients
    constant: Fraction
    variable_count: int
    terms: tuple[EquationTerm, ...]


@dataclass(frozen=True, slots=True)
class TermMatrixCell:
    """The zero-based augmented-matrix cell selected by an original source term."""

    term: EquationTerm
    row: int
    column: int

    @property
    def cell(self) -> tuple[int, int]:
        return self.row, self.column


@dataclass(frozen=True, slots=True)
class ParsedLinearSystem:
    """Immutable exact augmented matrix, canonical editable cells, and source map."""

    equations: tuple[ParsedLinearEquation, ...]
    matrix: RationalMatrix
    problem_document: ProblemDocument
    term_to_cell: tuple[TermMatrixCell, ...]
    variable_count: int


def _check_cancel(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _raise_error(
    text: str | None,
    equation_index: int,
    start: int,
    end: int,
    reason: ErrorReason,
    message: str,
) -> None:
    source_length = len(text) if type(text) is str else 0
    bounded_start = max(0, min(start, source_length))
    bounded_end = max(bounded_start, min(end, source_length))
    raise EquationParseError(
        message,
        equation_index=equation_index,
        start=bounded_start,
        end=bounded_end,
        reason=reason,
    )


def _is_ascii_digit(character: str) -> bool:
    return "0" <= character <= "9"


def _is_identifier_character(character: str) -> bool:
    return character == "_" or character.isalnum()


def _skip_whitespace(
    text: str,
    position: int,
    stop: int,
    equation_index: int,
    cancellation: CancellationToken | None,
) -> int:
    checkpoint = position
    while position < stop and text[position].isspace():
        position += 1
        if position - checkpoint >= _SCAN_CHECKPOINT_CHARS:
            _check_cancel(cancellation)
            checkpoint = position
    return position


def _scan_identifier_end(
    text: str,
    position: int,
    stop: int,
    equation_index: int,
    cancellation: CancellationToken | None,
) -> int:
    checkpoint = position
    while position < stop and _is_identifier_character(text[position]):
        position += 1
        if position - checkpoint >= _SCAN_CHECKPOINT_CHARS:
            _check_cancel(cancellation)
            checkpoint = position
    return position


def _scan_ascii_digits(
    text: str,
    position: int,
    stop: int,
    budget_start: int,
    equation_index: int,
    cancellation: CancellationToken | None,
) -> int:
    checkpoint = position
    while position < stop and _is_ascii_digit(text[position]):
        position += 1
        if position - budget_start > MAX_EXACT_TEXT_CHARS:
            _raise_error(
                text,
                equation_index,
                budget_start,
                budget_start + MAX_EXACT_TEXT_CHARS + 1,
                "resource",
                f"A numeric token may contain at most {MAX_EXACT_TEXT_CHARS} characters.",
            )
        if position - checkpoint >= _SCAN_CHECKPOINT_CHARS:
            _check_cancel(cancellation)
            checkpoint = position
    return position


def _check_numeric_token_length(
    text: str,
    budget_start: int,
    end: int,
    equation_index: int,
) -> None:
    if end - budget_start > MAX_EXACT_TEXT_CHARS:
        _raise_error(
            text,
            equation_index,
            budget_start,
            budget_start + MAX_EXACT_TEXT_CHARS + 1,
            "resource",
            f"A numeric token may contain at most {MAX_EXACT_TEXT_CHARS} characters.",
        )


def _scan_number(
    text: str,
    position: int,
    stop: int,
    equation_index: int,
    cancellation: CancellationToken | None,
    *,
    budget_start: int,
) -> tuple[Fraction, int]:
    """Scan one unsigned exact-number token without normalizing its source text."""

    token_start = position
    cursor = position
    has_decimal_point = False
    has_exponent = False

    if text[cursor] == ".":
        has_decimal_point = True
        cursor += 1
        fractional_start = cursor
        cursor = _scan_ascii_digits(
            text, cursor, stop, budget_start, equation_index, cancellation
        )
        if cursor == fractional_start:
            _raise_error(
                text,
                equation_index,
                token_start,
                cursor,
                "number",
                "A decimal point must be followed by ASCII digits.",
            )
    else:
        cursor = _scan_ascii_digits(
            text, cursor, stop, budget_start, equation_index, cancellation
        )
        if cursor < stop and text[cursor] == ".":
            has_decimal_point = True
            cursor += 1
            cursor = _scan_ascii_digits(
                text, cursor, stop, budget_start, equation_index, cancellation
            )

    if cursor < stop and text[cursor] in "eE":
        has_exponent = True
        exponent_start = cursor
        cursor += 1
        if cursor < stop and text[cursor] in "+-":
            cursor += 1
        exponent_digits = cursor
        cursor = _scan_ascii_digits(
            text, cursor, stop, budget_start, equation_index, cancellation
        )
        if cursor == exponent_digits:
            _raise_error(
                text,
                equation_index,
                exponent_start,
                cursor,
                "number",
                "A decimal exponent must contain ASCII digits.",
            )

    # Integer ratios are the only place whitespace is allowed inside a number.
    # Probe without rewriting or compacting that original spelling.
    if not has_decimal_point and not has_exponent:
        slash_probe = _skip_whitespace(
            text, cursor, stop, equation_index, cancellation
        )
        if slash_probe < stop and text[slash_probe] == "/":
            cursor = slash_probe + 1
            _check_numeric_token_length(text, budget_start, cursor, equation_index)
            cursor = _skip_whitespace(text, cursor, stop, equation_index, cancellation)
            if cursor < stop and text[cursor] in "+-":
                cursor += 1
            denominator_start = cursor
            cursor = _scan_ascii_digits(
                text, cursor, stop, budget_start, equation_index, cancellation
            )
            if cursor == denominator_start:
                _raise_error(
                    text,
                    equation_index,
                    slash_probe,
                    min(stop, max(slash_probe + 1, cursor)),
                    "number",
                    "An integer ratio needs an integer denominator.",
                )

    _check_numeric_token_length(text, budget_start, cursor, equation_index)
    token = text[token_start:cursor]
    try:
        value = parse_exact(token)
    except ExactNumberLimitError as error:
        _raise_error(
            text,
            equation_index,
            token_start,
            cursor,
            "resource",
            str(error),
        )
    except ValueError as error:
        _raise_error(
            text,
            equation_index,
            token_start,
            cursor,
            "number",
            str(error),
        )
    return value, cursor


def _apply_signs(
    value: Fraction,
    *,
    binary_sign: int,
    unary_sign: int,
    text: str,
    equation_index: int,
    start: int,
    end: int,
) -> Fraction:
    result = value
    if unary_sign < 0:
        try:
            result = check_rational_complexity(-result)
        except ExactNumberLimitError as error:
            _raise_error(text, equation_index, start, end, "resource", str(error))
    if binary_sign < 0:
        try:
            result = check_rational_complexity(-result)
        except ExactNumberLimitError as error:
            _raise_error(text, equation_index, start, end, "resource", str(error))
    return result


def _variable_at(
    text: str,
    position: int,
    stop: int,
    equation_index: int,
    cancellation: CancellationToken | None,
) -> tuple[int, int]:
    token_start = position
    if text[position] not in "xX":
        token_end = _scan_identifier_end(
            text, position, stop, equation_index, cancellation
        )
        if token_end == position:
            token_end = min(stop, position + 1)
        token = text[position:token_end]
        reason: ErrorReason = "number" if token.lower() in {"nan", "inf", "infinity"} else "variable"
        message = (
            "Non-finite numeric values are not accepted."
            if reason == "number"
            else "Only canonical variables x1 through x20 are accepted."
        )
        _raise_error(text, equation_index, position, token_end, reason, message)

    cursor = position + 1
    digits_start = cursor
    while cursor < stop and _is_ascii_digit(text[cursor]):
        cursor += 1
        if cursor - digits_start > 2:
            token_end = _scan_identifier_end(
                text, cursor, stop, equation_index, cancellation
            )
            _raise_error(
                text,
                equation_index,
                token_start,
                max(cursor, token_end),
                "variable",
                "Variable indices must be from 1 to 20 without leading zeroes.",
            )
    if cursor == digits_start:
        token_end = _scan_identifier_end(
            text, cursor, stop, equation_index, cancellation
        )
        _raise_error(
            text,
            equation_index,
            token_start,
            max(position + 1, token_end),
            "variable",
            "A variable must use a canonical ASCII name such as x1.",
        )

    index_text = text[digits_start:cursor]
    if text[token_start] != "x" or index_text.startswith("0"):
        _raise_error(
            text,
            equation_index,
            token_start,
            cursor,
            "variable",
            "Variables must be spelled x1 through x20, with no leading zeroes.",
        )
    variable_index = int(index_text)
    if not 1 <= variable_index <= MAX_VARIABLES:
        _raise_error(
            text,
            equation_index,
            token_start,
            cursor,
            "variable",
            f"Variable indices must be from 1 to {MAX_VARIABLES}.",
        )

    if cursor < stop and _is_identifier_character(text[cursor]):
        token_end = _scan_identifier_end(
            text, cursor, stop, equation_index, cancellation
        )
        if text[cursor] == "x":
            _raise_error(
                text,
                equation_index,
                cursor,
                token_end,
                "nonlinear",
                "Adjacent variables imply multiplication; separate terms with + or -.",
            )
        _raise_error(
            text,
            equation_index,
            cursor,
            token_end,
            "variable",
            "Variable names cannot have identifier suffixes.",
        )
    return variable_index, cursor


def _parse_term(
    text: str,
    position: int,
    stop: int,
    *,
    equation_index: int,
    side: EquationSide,
    span_start: int,
    binary_sign: int,
    cancellation: CancellationToken | None,
) -> tuple[EquationTerm, int, int]:
    _check_cancel(cancellation)
    cursor = position
    unary_sign = 1
    numeric_budget_start: int | None = None
    if cursor < stop and text[cursor] in "+-":
        numeric_budget_start = cursor
        unary_sign = -1 if text[cursor] == "-" else 1
        cursor += 1
        cursor = _skip_whitespace(text, cursor, stop, equation_index, cancellation)
        if cursor >= stop:
            _raise_error(
                text,
                equation_index,
                cursor,
                cursor,
                "syntax",
                "A sign must be followed by a number or variable.",
            )
        if text[cursor] in "+-":
            _raise_error(
                text,
                equation_index,
                cursor,
                cursor + 1,
                "syntax",
                "Use at most one unary sign for each term.",
            )

    if cursor >= stop:
        _raise_error(
            text,
            equation_index,
            cursor,
            cursor,
            "syntax",
            "An equation side cannot be empty.",
        )

    if _is_ascii_digit(text[cursor]) or text[cursor] == ".":
        coefficient, number_end = _scan_number(
            text,
            cursor,
            stop,
            equation_index,
            cancellation,
            budget_start=cursor if numeric_budget_start is None else numeric_budget_start,
        )
        separator_probe = _skip_whitespace(
            text, number_end, stop, equation_index, cancellation
        )
        if separator_probe < stop and text[separator_probe] == "*":
            variable_start = _skip_whitespace(
                text,
                separator_probe + 1,
                stop,
                equation_index,
                cancellation,
            )
            if variable_start >= stop:
                _raise_error(
                    text,
                    equation_index,
                    separator_probe,
                    separator_probe + 1,
                    "syntax",
                    "A multiplication mark must join a numeric coefficient to one variable.",
                )
            if text[variable_start] not in "xX":
                if _is_ascii_digit(text[variable_start]) or text[variable_start] == ".":
                    reason: ErrorReason = "syntax"
                    message = "Only a numeric coefficient times one variable is allowed."
                else:
                    reason = "variable"
                    message = "A multiplication mark must be followed by x1 through x20."
                _raise_error(
                    text,
                    equation_index,
                    variable_start,
                    min(stop, variable_start + 1),
                    reason,
                    message,
                )
            variable_index, cursor = _variable_at(
                text, variable_start, stop, equation_index, cancellation
            )
            variable_value = _apply_signs(
                coefficient,
                binary_sign=binary_sign,
                unary_sign=unary_sign,
                text=text,
                equation_index=equation_index,
                start=span_start,
                end=cursor,
            )
        else:
            if separator_probe < stop and text[separator_probe] in "xX":
                variable_index, cursor = _variable_at(
                    text, separator_probe, stop, equation_index, cancellation
                )
                variable_value = _apply_signs(
                    coefficient,
                    binary_sign=binary_sign,
                    unary_sign=unary_sign,
                    text=text,
                    equation_index=equation_index,
                    start=span_start,
                    end=cursor,
                )
            else:
                variable_index = None
                cursor = number_end
                variable_value = _apply_signs(
                    coefficient,
                    binary_sign=binary_sign,
                    unary_sign=unary_sign,
                    text=text,
                    equation_index=equation_index,
                    start=span_start,
                    end=cursor,
                )
    elif text[cursor] in "xX":
        variable_index, cursor = _variable_at(
            text, cursor, stop, equation_index, cancellation
        )
        variable_value = _apply_signs(
            Fraction(1),
            binary_sign=binary_sign,
            unary_sign=unary_sign,
            text=text,
            equation_index=equation_index,
            start=span_start,
            end=cursor,
        )
    elif text[cursor].isdigit() and not _is_ascii_digit(text[cursor]):
        token_end = _scan_identifier_end(
            text, cursor, stop, equation_index, cancellation
        )
        _raise_error(
            text,
            equation_index,
            cursor,
            token_end,
            "number",
            "Numeric tokens use ASCII digits only.",
        )
    else:
        token_end = _scan_identifier_end(
            text, cursor, stop, equation_index, cancellation
        )
        if token_end == cursor:
            token_end = min(stop, cursor + 1)
        token = text[cursor:token_end]
        if token.lower() in {"nan", "inf", "infinity"}:
            reason: ErrorReason = "number"
            message = "Non-finite numeric values are not accepted."
        elif _is_identifier_character(text[cursor]):
            reason = "variable"
            message = "Expected a number or canonical variable x1 through x20."
        else:
            reason = "syntax"
            message = "Expected a number or canonical variable x1 through x20."
        _raise_error(text, equation_index, cursor, token_end, reason, message)

    if variable_index is None:
        matrix_delta = variable_value if side == "right" else -variable_value
    else:
        matrix_delta = variable_value if side == "left" else -variable_value
    try:
        matrix_delta = check_rational_complexity(matrix_delta)
    except ExactNumberLimitError as error:
        _raise_error(text, equation_index, span_start, cursor, "resource", str(error))

    term = EquationTerm(
        equation_index=equation_index,
        side=side,
        start=span_start,
        end=cursor,
        variable_index=variable_index,
        signed_value=variable_value,
        matrix_delta=matrix_delta,
    )
    return term, cursor, variable_index or 0


def _unexpected_after_term(
    text: str,
    position: int,
    stop: int,
    *,
    equation_index: int,
    previous_term: EquationTerm,
    cancellation: CancellationToken | None,
) -> None:
    character = text[position]
    token_end = _scan_identifier_end(
        text, position, stop, equation_index, cancellation
    )
    if token_end == position:
        token_end = min(stop, position + 1)

    if character == "^" and previous_term.variable_index is not None:
        _raise_error(
            text,
            equation_index,
            position,
            token_end,
            "nonlinear",
            "Powers of variables are not linear terms.",
        )
    if character == "*":
        factor_start = _skip_whitespace(
            text, position + 1, stop, equation_index, cancellation
        )
        if factor_start < stop and text[factor_start] in "xX":
            _raise_error(
                text,
                equation_index,
                position,
                factor_start + 1,
                "nonlinear",
                "A product of variables is not a linear term.",
            )
        _raise_error(
            text,
            equation_index,
            position,
            min(stop, position + 1),
            "syntax",
            "Only a numeric coefficient may multiply one variable.",
        )
    if character == "/" and previous_term.variable_index is not None:
        next_start = _skip_whitespace(
            text, position + 1, stop, equation_index, cancellation
        )
        if next_start < stop and text[next_start] in "xX":
            _raise_error(
                text,
                equation_index,
                position,
                next_start + 1,
                "nonlinear",
                "Division by a variable is not a linear term.",
            )
        _raise_error(
            text,
            equation_index,
            position,
            min(stop, position + 1),
            "syntax",
            "A variable cannot be divided in this grammar; use 1/2x1 for a rational coefficient.",
        )
    if character == "^":
        _raise_error(
            text,
            equation_index,
            position,
            token_end,
            "syntax",
            "Powers are not part of the equation grammar.",
        )
    if _is_identifier_character(character):
        if character in "xX" and previous_term.variable_index is not None:
            _raise_error(
                text,
                equation_index,
                position,
                token_end,
                "nonlinear",
                "Adjacent variables imply multiplication; separate terms with + or -.",
            )
        if character == "_" and position == previous_term.end and previous_term.variable_index is None:
            _raise_error(
                text,
                equation_index,
                position,
                token_end,
                "number",
                "Numeric tokens cannot contain underscores.",
            )
        if character.isdigit() and not _is_ascii_digit(character):
            reason: ErrorReason = "number"
            message = "Numeric tokens use ASCII digits only."
        else:
            reason = "variable"
            message = "Identifiers must be canonical variables x1 through x20."
        _raise_error(text, equation_index, position, token_end, reason, message)
    _raise_error(
        text,
        equation_index,
        position,
        token_end,
        "syntax",
        "Expected +, -, or the end of this equation side.",
    )


def _parse_side(
    text: str,
    start: int,
    stop: int,
    *,
    equation_index: int,
    side: EquationSide,
    term_limit: int,
    cancellation: CancellationToken | None,
) -> tuple[tuple[EquationTerm, ...], dict[int, Fraction], Fraction, int]:
    position = _skip_whitespace(text, start, stop, equation_index, cancellation)
    if position >= stop:
        _raise_error(
            text,
            equation_index,
            position,
            position,
            "syntax",
            "Both sides of an equation must contain at least one term.",
        )

    terms: list[EquationTerm] = []
    coefficients: dict[int, Fraction] = {}
    constant = Fraction(0)
    largest_variable = 0
    next_binary_sign = 1
    next_span_start = position

    while True:
        _check_cancel(cancellation)
        position = _skip_whitespace(text, position, stop, equation_index, cancellation)
        if len(terms) >= term_limit:
            _raise_error(
                text,
                equation_index,
                position,
                min(stop, position + 1),
                "resource",
                "The equation term limit has been reached.",
            )

        term, position, encountered_variable = _parse_term(
            text,
            position,
            stop,
            equation_index=equation_index,
            side=side,
            span_start=next_span_start,
            binary_sign=next_binary_sign,
            cancellation=cancellation,
        )
        terms.append(term)
        largest_variable = max(largest_variable, encountered_variable)
        if term.variable_index is None:
            try:
                constant = check_rational_complexity(constant + term.matrix_delta)
            except ExactNumberLimitError as error:
                _raise_error(
                    text,
                    equation_index,
                    term.start,
                    term.end,
                    "resource",
                    str(error),
                )
        else:
            old_value = coefficients.get(term.variable_index, Fraction(0))
            try:
                coefficients[term.variable_index] = check_rational_complexity(
                    old_value + term.matrix_delta
                )
            except ExactNumberLimitError as error:
                _raise_error(
                    text,
                    equation_index,
                    term.start,
                    term.end,
                    "resource",
                    str(error),
                )

        position = _skip_whitespace(text, position, stop, equation_index, cancellation)
        if position >= stop:
            break
        if text[position] not in "+-":
            _unexpected_after_term(
                text,
                position,
                stop,
                equation_index=equation_index,
                previous_term=term,
                cancellation=cancellation,
            )

        separator_start = position
        next_binary_sign = -1 if text[position] == "-" else 1
        position += 1
        position = _skip_whitespace(text, position, stop, equation_index, cancellation)
        if position >= stop:
            _raise_error(
                text,
                equation_index,
                position,
                position,
                "syntax",
                "A binary sign must be followed by another term.",
            )
        next_span_start = separator_start
    sparse = tuple(
        (index, value)
        for index, value in sorted(coefficients.items())
        if value != 0
    )
    return tuple(terms), dict(sparse), constant, largest_variable


def _parse_equation(
    text: str,
    equation_index: int,
    *,
    term_limit: int,
    cancellation: CancellationToken | None,
) -> ParsedLinearEquation:
    _check_cancel(cancellation)
    if len(text) > MAX_EQUATION_CHARS:
        _raise_error(
            text,
            equation_index,
            MAX_EQUATION_CHARS,
            MAX_EQUATION_CHARS + 1,
            "resource",
            f"An equation may contain at most {MAX_EQUATION_CHARS} characters.",
        )

    equality: int | None = None
    checkpoint = 0
    for position, character in enumerate(text):
        if position - checkpoint >= _SCAN_CHECKPOINT_CHARS:
            _check_cancel(cancellation)
            checkpoint = position
        codepoint = ord(character)
        if 0xD800 <= codepoint <= 0xDFFF:
            _raise_error(
                text,
                equation_index,
                position,
                position + 1,
                "syntax",
                "Equation text must contain valid Unicode scalar values.",
            )
        if character == "=":
            if equality is not None:
                _raise_error(
                    text,
                    equation_index,
                    position,
                    position + 1,
                    "syntax",
                    "An equation must contain exactly one equality sign.",
                )
            equality = position
    _check_cancel(cancellation)
    if equality is None:
        _raise_error(
            text,
            equation_index,
            len(text),
            len(text),
            "syntax",
            "An equation must contain exactly one equality sign.",
        )

    left_terms, left_coefficients, left_constant, left_largest = _parse_side(
        text,
        0,
        equality,
        equation_index=equation_index,
        side="left",
        term_limit=term_limit,
        cancellation=cancellation,
    )
    right_terms, right_coefficients, right_constant, right_largest = _parse_side(
        text,
        equality + 1,
        len(text),
        equation_index=equation_index,
        side="right",
        term_limit=term_limit - len(left_terms),
        cancellation=cancellation,
    )

    coefficients: dict[int, Fraction] = {}
    for side_coefficients in (left_coefficients, right_coefficients):
        for index, value in side_coefficients.items():
            prior = coefficients.get(index, Fraction(0))
            try:
                coefficients[index] = check_rational_complexity(prior + value)
            except ExactNumberLimitError as error:
                source_term = next(
                    term
                    for term in reversed(left_terms + right_terms)
                    if term.variable_index == index
                )
                _raise_error(
                    text,
                    equation_index,
                    source_term.start,
                    source_term.end,
                    "resource",
                    str(error),
                )

    # _parse_side stores constants as -left+right and coefficients as
    # left-right. Combining the two side accumulations yields A*x=b.
    sparse = tuple(
        (index, value)
        for index, value in sorted(coefficients.items())
        if value != 0
    )

    try:
        constant = check_rational_complexity(left_constant + right_constant)
    except ExactNumberLimitError as error:
        source_term = next(
            (term for term in left_terms if term.variable_index is None),
            next((term for term in right_terms if term.variable_index is None), None),
        )
        _raise_error(
            text,
            equation_index,
            0 if source_term is None else source_term.start,
            0 if source_term is None else source_term.end,
            "resource",
            str(error),
        )

    return ParsedLinearEquation(
        equation_index=equation_index,
        coefficients=sparse,
        constant=constant,
        variable_count=max(left_largest, right_largest),
        terms=left_terms + right_terms,
    )


def parse_linear_equation(
    text: str,
    *,
    equation_index: int = 0,
    cancellation: CancellationToken | None = None,
) -> ParsedLinearEquation:
    """Parse one exact linear equation without solving or mutating its source."""

    if type(equation_index) is not int or equation_index < 0:
        raise ValueError("equation_index must be a nonnegative integer.")
    _check_cancel(cancellation)
    if type(text) is not str:
        _raise_error(
            None,
            equation_index,
            0,
            0,
            "syntax",
            "An equation must be supplied as text.",
        )
    return _parse_equation(
        text,
        equation_index,
        term_limit=MAX_TERMS_PER_EQUATION,
        cancellation=cancellation,
    )


def _canonical_cell(
    value: Fraction,
    *,
    equation_index: int,
    text: str,
    source_term: EquationTerm | None,
) -> str:
    try:
        check_rational_complexity(value)
    except ExactNumberLimitError as error:
        _raise_error(
            text,
            equation_index,
            0 if source_term is None else source_term.start,
            0 if source_term is None else source_term.end,
            "resource",
            str(error),
        )

    numerator = value.numerator
    denominator = value.denominator
    if abs(numerator) >= _MAX_CANONICAL_COMPONENT or denominator >= _MAX_CANONICAL_COMPONENT:
        _raise_error(
            text,
            equation_index,
            0 if source_term is None else source_term.start,
            0 if source_term is None else source_term.end,
            "resource",
            f"A canonical matrix cell may not exceed {MAX_CELL_CHARS} characters.",
        )

    # Both components are now at most 256 decimal digits, so conversion is
    # bounded and safely below Python's integer-string digit guard.
    numerator_text = str(numerator)
    if denominator == 1:
        cell = numerator_text
    else:
        cell = numerator_text + "/" + str(denominator)
    if len(cell) > MAX_CELL_CHARS:
        _raise_error(
            text,
            equation_index,
            0 if source_term is None else source_term.start,
            0 if source_term is None else source_term.end,
            "resource",
            f"A canonical matrix cell may not exceed {MAX_CELL_CHARS} characters.",
        )
    return cell


def parse_linear_system(
    equations: Iterable[str],
    *,
    variable_count: int | None = None,
    cancellation: CancellationToken | None = None,
) -> ParsedLinearSystem:
    """Parse a bounded iterable of equations into an exact augmented matrix.

    Equation and matrix indices in diagnostics and source mappings are
    zero-based. Variable names remain one-based in parsed equation terms.
    """

    _check_cancel(cancellation)
    if variable_count is not None and (
        type(variable_count) is not int or not 1 <= variable_count <= MAX_VARIABLES
    ):
        _raise_error(
            None,
            0,
            0,
            0,
            "variable",
            f"Variable count must be an integer from 1 to {MAX_VARIABLES}.",
        )
    if isinstance(equations, (str, bytes, bytearray)):
        _raise_error(
            None,
            0,
            0,
            0,
            "syntax",
            "Equations must be an iterable of individual equation strings.",
        )
    try:
        iterator: Iterator[object] = iter(equations)
    except TypeError:
        _raise_error(
            None,
            0,
            0,
            0,
            "syntax",
            "Equations must be an iterable of individual equation strings.",
        )

    parsed: list[ParsedLinearEquation] = []
    source_texts: list[str] = []
    total_characters = 0
    total_terms = 0
    for equation_index in range(MAX_EQUATIONS + 1):
        _check_cancel(cancellation)
        try:
            raw_equation = next(iterator)
        except StopIteration:
            break

        if equation_index >= MAX_EQUATIONS:
            source = raw_equation if type(raw_equation) is str else None
            _raise_error(
                source,
                equation_index,
                0,
                1 if source else 0,
                "resource",
                f"A system may contain at most {MAX_EQUATIONS} equations.",
            )
        if type(raw_equation) is not str:
            _raise_error(
                None,
                equation_index,
                0,
                0,
                "syntax",
                "Every system equation must be supplied as text.",
            )
        if len(raw_equation) > MAX_EQUATION_CHARS:
            _raise_error(
                raw_equation,
                equation_index,
                MAX_EQUATION_CHARS,
                MAX_EQUATION_CHARS + 1,
                "resource",
                f"An equation may contain at most {MAX_EQUATION_CHARS} characters.",
            )
        if total_characters + len(raw_equation) > MAX_SYSTEM_CHARS:
            allowed_here = MAX_SYSTEM_CHARS - total_characters
            _raise_error(
                raw_equation,
                equation_index,
                allowed_here,
                allowed_here + 1,
                "resource",
                f"A system may contain at most {MAX_SYSTEM_CHARS} equation characters.",
            )
        total_characters += len(raw_equation)

        remaining_terms = min(
            MAX_TERMS_PER_EQUATION,
            MAX_SYSTEM_TERMS - total_terms,
        )
        equation = _parse_equation(
            raw_equation,
            equation_index,
            term_limit=remaining_terms,
            cancellation=cancellation,
        )
        total_terms += len(equation.terms)
        parsed.append(equation)
        source_texts.append(raw_equation)

    if not parsed:
        _raise_error(None, 0, 0, 0, "syntax", "A system must contain at least one equation.")

    inferred_variables = max((equation.variable_count for equation in parsed), default=0)
    resolved_variables = max(1, inferred_variables) if variable_count is None else variable_count
    if inferred_variables > resolved_variables:
        for equation in parsed:
            for term in equation.terms:
                if term.variable_index is not None and term.variable_index > resolved_variables:
                    _raise_error(
                        source_texts[equation.equation_index],
                        equation.equation_index,
                        term.start,
                        term.end,
                        "variable",
                        f"Variable x{term.variable_index} exceeds the selected {resolved_variables}-variable width.",
                    )

    return _build_system(parsed, source_texts, resolved_variables, cancellation)


def _build_system(
    parsed: list[ParsedLinearEquation],
    source_texts: list[str],
    variable_count: int,
    cancellation: CancellationToken | None,
) -> ParsedLinearSystem:
    """Build immutable matrix/document/source mapping from parsed equations."""

    matrix_rows: list[tuple[Fraction, ...]] = []
    canonical_rows: list[tuple[str, ...]] = []
    term_mapping: list[TermMatrixCell] = []

    for row_index, equation in enumerate(parsed):
        _check_cancel(cancellation)
        cells = [Fraction(0) for _ in range(variable_count)]
        source_by_column: dict[int, EquationTerm] = {}
        for term in equation.terms:
            _check_cancel(cancellation)
            column = term.variable_index - 1 if term.variable_index is not None else variable_count
            source_by_column.setdefault(column, term)
            term_mapping.append(TermMatrixCell(term=term, row=row_index, column=column))

        for variable_index, coefficient in equation.coefficients:
            _check_cancel(cancellation)
            cells[variable_index - 1] = check_rational_complexity(coefficient)
        cells.append(check_rational_complexity(equation.constant))
        matrix_row = tuple(cells)

        canonical_cells: list[str] = []
        for column_index, value in enumerate(matrix_row):
            _check_cancel(cancellation)
            source_term = source_by_column.get(column_index)
            canonical_cells.append(
                _canonical_cell(
                    value,
                    equation_index=row_index,
                    text=source_texts[row_index],
                    source_term=source_term,
                )
            )
        matrix_rows.append(matrix_row)
        canonical_rows.append(tuple(canonical_cells))

    matrix = tuple(matrix_rows)
    document = ProblemDocument(
        equation_count=len(parsed),
        variable_count=variable_count,
        cells=tuple(canonical_rows),
    )
    _check_cancel(cancellation)
    return ParsedLinearSystem(
        equations=tuple(parsed),
        matrix=matrix,
        problem_document=document,
        term_to_cell=tuple(term_mapping),
        variable_count=variable_count,
    )


__all__ = [
    "MAX_EQUATION_CHARS",
    "MAX_EQUATIONS",
    "MAX_SYSTEM_CHARS",
    "MAX_SYSTEM_TERMS",
    "MAX_TERMS_PER_EQUATION",
    "MAX_VARIABLES",
    "EquationParseError",
    "EquationTerm",
    "ParsedLinearEquation",
    "ParsedLinearSystem",
    "RationalMatrix",
    "SparseCoefficients",
    "TermMatrixCell",
    "parse_linear_equation",
    "parse_linear_system",
]
