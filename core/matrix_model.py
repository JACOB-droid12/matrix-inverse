"""Parsing and validation helpers for editable augmented matrices.

This module deliberately stops at input validation.  Gaussian elimination and
all later numerical operations use the validated, independent snapshot.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation


class MatrixValueError(ValueError):
    """A matrix cell could not be parsed as a finite number."""

    def __init__(
        self,
        message: str,
        *,
        row: int | None = None,
        column: int | None = None,
        reason: str | None = None,
    ):
        super().__init__(message)
        self.row = row
        self.column = column
        self.reason = reason


def parse_number(value: object, field_name: str) -> float:
    """Parse one cell and reject blanks, malformed values, and non-finite floats."""

    text = "" if value is None else str(value).strip()
    if not text:
        raise MatrixValueError(
            f"{field_name} is blank. Enter a finite number.", reason="blank"
        )

    try:
        number = float(text)
    except (TypeError, ValueError):
        raise MatrixValueError(
            f"{field_name} must be a number (integer, decimal, or scientific notation).",
            reason="number",
        ) from None

    if not math.isfinite(number):
        raise MatrixValueError(
            f"{field_name} must be finite; NaN and infinity are not supported.",
            reason="finite",
        )

    if number == 0.0:
        # ``float`` accepts magnitudes below its subnormal range as zero.  That
        # silently changes a submitted equation, so distinguish a literal zero
        # from a nonzero decimal that underflowed during conversion.
        try:
            exact_decimal = Decimal(text)
        except (InvalidOperation, ValueError):
            exact_decimal = Decimal(0)
        if exact_decimal != 0:
            raise MatrixValueError(
                f"{field_name} is too small to represent as a nonzero float (underflow). Enter a larger magnitude.",
                reason="underflow",
            )

    # Text, integers, and Decimal objects express an exact decimal value. A
    # float is already an approximation, so do not reinterpret its repr as an
    # exact value here. For exact inputs, Python's shortest round-trip form
    # must describe the same decimal number; otherwise conversion would
    # silently collapse submitted digits (for example 9007199254740993).
    exact_decimal_input = isinstance(value, (str, int, Decimal)) and not isinstance(
        value, bool
    )
    if exact_decimal_input:
        try:
            exact_decimal = Decimal(text)
            represented_decimal = Decimal(repr(number))
        except (InvalidOperation, ValueError):
            # The float parser has already accepted this token. If Decimal
            # cannot inspect it, fail closed instead of silently losing the
            # exact-input contract.
            raise MatrixValueError(
                f"{field_name} cannot be checked for decimal precision loss.",
                reason="precision",
            ) from None
        if exact_decimal != represented_decimal:
            raise MatrixValueError(
                f"{field_name} loses submitted decimal precision when converted "
                f"to a floating-point value ({number!r}). Use a value whose "
                f"decimal digits are preserved.",
                reason="precision",
            )
    return number


def has_exact_decimal_inputs(values: Iterable[Iterable[object]]) -> bool:
    """Return whether every submitted cell is an exact decimal or integer.

    Programmatic floats are deliberately treated as approximate numerical
    inputs. Strings from the editable grid, Python integers, and Decimal
    values carry exact decimal semantics.
    """

    rows = [list(row) for row in values]
    return bool(rows) and all(
        isinstance(value, (str, int, Decimal)) and not isinstance(value, bool)
        for row in rows
        for value in row
    )


def cell_label(row: int, column: int, variable_count: int) -> str:
    """Return the user-facing label for a zero-based matrix coordinate."""

    variable = "b" if column == variable_count else f"x{column + 1}"
    return f"Eq {row + 1}, {variable}"


def parse_matrix(
    values: Iterable[Iterable[object]],
    *,
    variable_count: int | None = None,
    equation_count: int | None = None,
) -> list[list[float]]:
    """Parse a rectangular augmented matrix into a new list of finite floats.

    ``variable_count`` and ``equation_count`` are optional shape assertions.
    The first invalid cell is reported with its equation and coefficient label.
    """

    rows = [list(row) for row in values]
    if not rows:
        raise ValueError("A matrix must contain at least one equation.")
    if equation_count is not None and len(rows) != equation_count:
        raise ValueError(
            f"Expected {equation_count} equations, received {len(rows)}."
        )

    column_count = len(rows[0])
    if column_count < 2:
        raise ValueError("A matrix must contain at least one variable and one constant.")
    if variable_count is not None and column_count != variable_count + 1:
        raise ValueError(
            f"Expected {variable_count + 1} columns, received {column_count}."
        )

    variables = column_count - 1 if variable_count is None else variable_count
    parsed: list[list[float]] = []
    for row_index, row in enumerate(rows):
        if len(row) != column_count:
            raise ValueError(
                f"Equation {row_index + 1} has {len(row)} cells; expected {column_count}."
            )
        parsed_row: list[float] = []
        for column_index, value in enumerate(row):
            label = cell_label(row_index, column_index, variables)
            try:
                parsed_row.append(parse_number(value, label))
            except MatrixValueError as error:
                raise MatrixValueError(
                    str(error),
                    row=row_index,
                    column=column_index,
                    reason=error.reason,
                ) from None
        parsed.append(parsed_row)
    return parsed
