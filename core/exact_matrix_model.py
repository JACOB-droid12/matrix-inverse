"""Bounded validation for exact augmented-matrix input."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction

from core.exact_numbers import (
    ExactNumberLimitError,
    check_rational_complexity,
    parse_exact,
)
from core.matrix_model import MatrixValueError

MAX_EXACT_EQUATIONS = 20
MAX_EXACT_VARIABLES = 20
MAX_EXACT_AUGMENTED_COLUMNS = MAX_EXACT_VARIABLES + 1


@dataclass(frozen=True)
class ExactMatrixSnapshot:
    """One bounded exact parse with the original native cells."""

    values: tuple[tuple[Fraction, ...], ...]
    submitted: tuple[tuple[object, ...], ...]
    spelling: tuple[tuple[str, ...], ...] | None


def _validate_expected_dimension(value: int | None, label: str, maximum: int) -> None:
    if value is not None and (type(value) is not int or not 1 <= value <= maximum):
        raise ValueError(f"{label} must be an integer from 1 to {maximum}.")


def _cell_error(message: str, row: int, column: int, reason: str) -> MatrixValueError:
    return MatrixValueError(message, row=row, column=column, reason=reason)


def _parse_cell(value: object, row: int, column: int) -> Fraction:
    if type(value) is str:
        try:
            return parse_exact(value)
        except ExactNumberLimitError as error:
            failure = _cell_error(str(error), row, column, "resource")
            failure.budget = error.budget
            raise failure from None
        except (TypeError, ValueError) as error:
            reason = "blank" if not value.strip() else "number"
            raise _cell_error(str(error), row, column, reason) from None

    if type(value) is int:
        parsed = Fraction(value)
    elif type(value) is Fraction:
        parsed = value
    else:
        raise _cell_error(
            "Exact matrix cells must be text, integers, or Fraction values; "
            "booleans and binary floats are not accepted.",
            row,
            column,
            "type",
        )

    try:
        return check_rational_complexity(parsed)
    except ExactNumberLimitError as error:
        failure = _cell_error(str(error), row, column, "resource")
        failure.budget = error.budget
        raise failure from None


def freeze_exact_matrix(
    values: Iterable[Iterable[object]],
    *,
    variable_count: int | None = None,
    equation_count: int | None = None,
) -> ExactMatrixSnapshot:
    """Validate and freeze a bounded exact matrix and its submitted spelling.

    Iterators are consumed only far enough to establish the 20-by-21 shape
    limit. Each accepted cell is parsed into a budget-checked native Fraction;
    submitted spelling remains the caller's responsibility and is not changed.
    """

    _validate_expected_dimension(variable_count, "Variable count", MAX_EXACT_VARIABLES)
    _validate_expected_dimension(equation_count, "Equation count", MAX_EXACT_EQUATIONS)
    if isinstance(values, (str, bytes, bytearray)):
        raise ValueError("A matrix must be a bounded iterable of rows.")
    try:
        row_iterator = iter(values)
    except TypeError:
        raise TypeError("A matrix must be an iterable of rows.") from None

    parsed_rows: list[tuple[Fraction, ...]] = []
    submitted_rows: list[tuple[object, ...]] = []
    spelling_rows: list[tuple[str, ...]] = []
    all_text = True
    width: int | None = None
    while True:
        try:
            raw_row = next(row_iterator)
        except StopIteration:
            break
        if len(parsed_rows) >= MAX_EXACT_EQUATIONS:
            raise ValueError("Equation count must be an integer from 1 to 20.")
        row_index = len(parsed_rows)
        if isinstance(raw_row, (str, bytes, bytearray)):
            raise ValueError(f"Equation {row_index + 1} must be an iterable of cells.")
        try:
            cell_iterator = iter(raw_row)
        except TypeError:
            raise ValueError(f"Equation {row_index + 1} must be an iterable of cells.") from None

        cells: list[Fraction] = []
        submitted_cells: list[object] = []
        spelling_cells: list[str] = []
        while True:
            try:
                raw_cell = next(cell_iterator)
            except StopIteration:
                break
            if len(cells) >= MAX_EXACT_AUGMENTED_COLUMNS:
                raise ValueError(
                    f"Equation {row_index + 1} exceeds the 21-column augmented-matrix limit."
                )
            cells.append(_parse_cell(raw_cell, row_index, len(cells)))
            submitted_cells.append(raw_cell)
            if type(raw_cell) is str:
                spelling_cells.append(raw_cell)
            else:
                all_text = False

        if len(cells) < 2:
            raise ValueError("A matrix must contain at least one variable and one constant.")
        if width is None:
            width = len(cells)
            if variable_count is not None and width != variable_count + 1:
                raise ValueError(
                    f"Expected {variable_count + 1} columns, received {width}."
                )
        elif len(cells) != width:
            raise ValueError(
                f"Equation {row_index + 1} has {len(cells)} cells; expected {width}."
            )
        parsed_rows.append(tuple(cells))
        submitted_rows.append(tuple(submitted_cells))
        spelling_rows.append(tuple(spelling_cells))

    if not parsed_rows:
        raise ValueError("A matrix must contain at least one equation.")
    if equation_count is not None and len(parsed_rows) != equation_count:
        raise ValueError(
            f"Expected {equation_count} equations, received {len(parsed_rows)}."
        )
    return ExactMatrixSnapshot(
        tuple(parsed_rows),
        tuple(submitted_rows),
        tuple(spelling_rows) if all_text else None,
    )


def parse_exact_matrix(
    values: Iterable[Iterable[object]],
    *,
    variable_count: int | None = None,
    equation_count: int | None = None,
) -> tuple[tuple[Fraction, ...], ...]:
    """Return the budget-checked native values from an exact matrix input."""

    return freeze_exact_matrix(
        values,
        variable_count=variable_count,
        equation_count=equation_count,
    ).values


__all__ = [
    "MAX_EXACT_EQUATIONS",
    "MAX_EXACT_VARIABLES",
    "MAX_EXACT_AUGMENTED_COLUMNS",
    "ExactMatrixSnapshot",
    "freeze_exact_matrix",
    "parse_exact_matrix",
]
