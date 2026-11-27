"""Structural checks for claims about displayed augmented matrices."""

from __future__ import annotations

from collections.abc import Iterable
from fractions import Fraction
import math

from core.exact_numbers import check_rational_complexity


def is_augmented_row_echelon(
    matrix: Iterable[Iterable[object]], *, mode: str = "approximate"
) -> bool:
    """Check REF of every displayed column, including the constant column.

    This is deliberately a structural check of stored values. Tolerance-based
    near-zeros do not justify calling a displayed matrix exact REF. The
    default approximate branch retains its historical float conversion;
    exact callers must opt in and provide only bounded Fractions or integers.
    """

    if mode not in {"approximate", "exact"}:
        raise ValueError("REF check mode must be 'approximate' or 'exact'.")
    rows = [list(row) for row in matrix]
    if not rows:
        return False
    width = len(rows[0])
    if width < 2 or any(len(row) != width for row in rows):
        return False

    if mode == "exact":
        for row in rows:
            for value in row:
                if type(value) is int:
                    check_rational_complexity(Fraction(value))
                elif type(value) is Fraction:
                    check_rational_complexity(value)
                else:
                    raise TypeError(
                        "Exact REF checks accept only bounded Fractions and integers; "
                        "booleans and inexact numeric values are not allowed."
                    )

        last_lead = -1
        zero_row_seen = False
        for row in rows:
            lead = next((index for index, value in enumerate(row) if value != 0), None)
            if lead is None:
                zero_row_seen = True
                continue
            if zero_row_seen or lead <= last_lead:
                return False
            if row[lead] != 1:
                return False
            last_lead = lead
        return True

    last_lead = -1
    zero_row_seen = False
    for row in rows:
        try:
            values = [float(value) for value in row]
        except (TypeError, ValueError, OverflowError):
            return False
        if any(not math.isfinite(value) for value in values):
            return False
        lead = next((index for index, value in enumerate(values) if value != 0.0), None)
        if lead is None:
            zero_row_seen = True
            continue
        if zero_row_seen or lead <= last_lead:
            return False
        if values[lead] != 1.0:
            return False
        last_lead = lead
    return True
