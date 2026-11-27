"""Parsing and serialization for matrix clipboard text."""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Iterable
from typing import Literal

from core.exact_numbers import parse_exact


class ClipboardMatrixError(ValueError):
    """Clipboard input is not a finite, rectangular matrix."""

    def __init__(
        self,
        message: str,
        *,
        row: int | None = None,
        column: int | None = None,
    ) -> None:
        super().__init__(message)
        self.row = row
        self.column = column


def parse_matrix_clipboard(
    text: str,
    *,
    require_augmented: bool = True,
    allow_incomplete: bool = False,
    arithmetic_mode: Literal["approximate", "exact"] = "approximate",
    max_rows: int = 20,
    max_columns: int = 21,
    max_cell_characters: int = 256,
) -> list[list[str]]:
    """Parse tab, CSV, or whitespace-separated text into raw cell strings.

    Tabs and commas preserve empty fields. Values are returned as trimmed
    strings so scientific notation and the user's chosen numeric spelling
    survive copy and undo. Blank cells are accepted only for editing routes.
    Approximate mode keeps its finite-float and underflow guards; exact mode
    validates each nonblank token with the bounded rational parser.
    """

    if not isinstance(text, str):
        raise TypeError("Clipboard matrix content must be text.")
    if arithmetic_mode not in ("approximate", "exact"):
        raise ValueError("Clipboard arithmetic mode must be 'approximate' or 'exact'.")

    if not text.strip():
        raise ClipboardMatrixError("Clipboard does not contain a matrix.")

    lines = text.splitlines()
    # Ignore formatting-only trailing lines, but a line containing separators
    # is a real row even when every cell in it is blank (for example '\t\t').
    while (
        lines
        and not lines[-1].strip()
        and "\t" not in lines[-1]
        and "," not in lines[-1]
    ):
        lines.pop()
    if not lines:
        raise ClipboardMatrixError("Clipboard does not contain a matrix.")
    for row_index, line in enumerate(lines):
        if not line.strip() and "\t" not in line and "," not in line:
            raise ClipboardMatrixError(
                f"Row {row_index + 1} is blank inside the matrix.", row=row_index
            )

    if len(lines) > max_rows:
        raise ClipboardMatrixError(
            f"Matrix has {len(lines)} rows; the maximum is {max_rows}."
        )

    has_tabs = any("\t" in line for line in lines)
    has_commas = any("," in line for line in lines)
    if has_tabs and has_commas:
        raise ClipboardMatrixError(
            "Ambiguous separators: use tabs or commas, not both."
        )
    if has_tabs:
        rows = [line.split("\t") for line in lines]
    elif has_commas:
        try:
            rows = list(csv.reader(io.StringIO("\n".join(lines)), strict=True))
        except csv.Error as error:
            raise ClipboardMatrixError(f"CSV matrix is malformed: {error}.") from None
    else:
        rows = [_split_whitespace_row(line, index) for index, line in enumerate(lines)]

    raw_rows = rows
    for row_index, row in enumerate(raw_rows):
        for column_index, value in enumerate(row):
            if len(value) > max_cell_characters:
                raise ClipboardMatrixError(
                    f"Row {row_index + 1}, column {column_index + 1} exceeds "
                    f"the {max_cell_characters}-character cell limit.",
                    row=row_index,
                    column=column_index,
                )

    rows = [[cell.strip() for cell in row] for row in rows]
    if not rows or not rows[0]:
        raise ClipboardMatrixError("Clipboard does not contain any matrix cells.")
    column_count = len(rows[0])
    if require_augmented and column_count < 2:
        raise ClipboardMatrixError(
            "An augmented matrix needs at least one variable column and a constant column."
        )
    if column_count > max_columns:
        raise ClipboardMatrixError(
            f"Matrix has {column_count} columns; the maximum is {max_columns}."
        )
    for row_index, row in enumerate(rows):
        if len(row) != column_count:
            raise ClipboardMatrixError(
                f"Row {row_index + 1} has {len(row)} cells; expected {column_count}.",
                row=row_index,
            )

    for row_index, row in enumerate(rows):
        for column_index, value in enumerate(row):
            if not value and allow_incomplete:
                continue
            if arithmetic_mode == "exact":
                _validate_exact_cell(raw_rows[row_index][column_index], row_index, column_index)
            else:
                _validate_cell(value, row_index, column_index)
    return rows


def _split_whitespace_row(line: str, row_index: int) -> list[str]:
    if "|" not in line:
        return line.split()
    if line.count("|") != 1:
        raise ClipboardMatrixError(
            f"Row {row_index + 1} may contain only one constant-column marker '|'.",
            row=row_index,
        )
    left, right = line.split("|")
    coefficients = left.split()
    constant = right.split()
    if not coefficients or len(constant) != 1:
        raise ClipboardMatrixError(
            f"Row {row_index + 1} must place '|' immediately before its one constant value.",
            row=row_index,
        )
    return coefficients + constant


def _validate_cell(value: str, row_index: int, column_index: int) -> None:
    if not value:
        raise ClipboardMatrixError(
            f"Row {row_index + 1}, column {column_index + 1} is blank.",
            row=row_index,
            column=column_index,
        )
    try:
        parsed = float(value)
    except ValueError:
        raise ClipboardMatrixError(
            f"Row {row_index + 1}, column {column_index + 1} is not a number.",
            row=row_index,
            column=column_index,
        ) from None
    if not math.isfinite(parsed):
        raise ClipboardMatrixError(
            f"Row {row_index + 1}, column {column_index + 1} must be finite.",
            row=row_index,
            column=column_index,
        )
    if parsed == 0.0 and any(digit in value.split("e", 1)[0].split("E", 1)[0] for digit in "123456789"):
        raise ClipboardMatrixError(
            f"Row {row_index + 1}, column {column_index + 1} underflows to zero.",
            row=row_index,
            column=column_index,
        )


def _validate_exact_cell(value: str, row_index: int, column_index: int) -> None:
    try:
        parse_exact(value)
    except (TypeError, ValueError) as error:
        raise ClipboardMatrixError(
            f"Row {row_index + 1}, column {column_index + 1}: {error}",
            row=row_index,
            column=column_index,
        ) from None


def serialize_matrix_clipboard(matrix: Iterable[Iterable[object]]) -> str:
    """Serialize raw cells as tab-separated rows without losing empty cells."""

    rows = [[str(value) for value in row] for row in matrix]
    if not rows:
        return ""
    width = len(rows[0])
    if any(len(row) != width for row in rows):
        raise ValueError("Clipboard output must be rectangular.")
    return "\n".join("\t".join(row) for row in rows)


__all__ = [
    "ClipboardMatrixError",
    "parse_matrix_clipboard",
    "serialize_matrix_clipboard",
]
