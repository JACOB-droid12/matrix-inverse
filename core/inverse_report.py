"""Immutable, exact-evidence report model for Matrix Inverse Challenge #7."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from core.exact_numbers import parse_exact
from core.inverse_result import InverseSystemResult
from core.number_presentation import present_number
from core.problem_document import ProblemDocument


InverseDisplay = Literal["fraction", "decimal"]


@dataclass(frozen=True, slots=True)
class InverseReport:
    """Presentation settings and validated source facts for one inverse result."""

    result: InverseSystemResult
    input_document: ProblemDocument
    variable_labels: tuple[str, ...]
    display: InverseDisplay
    significant_digits: int

    @property
    def variable_count(self) -> int:
        return self.result.variable_count


def build_inverse_report(
    result: InverseSystemResult,
    input_document: ProblemDocument,
    *,
    variable_labels: tuple[str, ...] | list[str] | None = None,
    display: InverseDisplay = "fraction",
    significant_digits: int = 6,
) -> InverseReport:
    """Build a report only when the raw document exactly agrees with the result."""

    if type(result) is not InverseSystemResult:
        raise TypeError("result must be a verified InverseSystemResult.")
    if type(input_document) is not ProblemDocument:
        raise TypeError("input_document must be the original ProblemDocument.")
    n = result.variable_count
    if input_document.equation_count != n or input_document.variable_count != n:
        raise ValueError("The original problem document must be a complete square system matching the result.")
    raw = tuple(tuple(parse_exact(value) for value in row) for row in input_document.cells)
    if tuple(tuple(row[:n]) for row in raw) != result.original_matrix:
        raise ValueError("The raw coefficient cells do not match the verified inverse result.")
    if tuple(row[n] for row in raw) != result.right_hand_side:
        raise ValueError("The raw right-hand-side cells do not match the verified inverse result.")
    if variable_labels is None:
        labels = tuple(f"x{index + 1}" for index in range(n))
    else:
        labels = tuple(variable_labels)
        if len(labels) != n or any(type(label) is not str or not label.strip() for label in labels):
            raise ValueError("Provide one nonblank text label for each variable.")
        if len(set(labels)) != n:
            raise ValueError("Variable labels must be unique.")
    if display not in ("fraction", "decimal"):
        raise ValueError("display must be 'fraction' or 'decimal'.")
    if isinstance(significant_digits, bool) or not isinstance(significant_digits, int) or not 1 <= significant_digits <= 15:
        raise ValueError("significant_digits must be an integer from 1 through 15.")
    return InverseReport(result, input_document, labels, display, significant_digits)


def format_inverse_value(report: InverseReport, value: Fraction) -> str:
    """Format exact evidence according to the report's presentation-only setting."""

    exact = Fraction(value)
    if report.display == "fraction":
        return str(exact.numerator) if exact.denominator == 1 else f"{exact.numerator}/{exact.denominator}"
    return present_number(
        exact, mode="exact", display="decimal", significant_digits=report.significant_digits
    ).text


def exact_inverse_value(value: Fraction) -> str:
    """Return the canonical, non-rounded representation for audit evidence."""

    value = Fraction(value)
    return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"


__all__ = ["InverseDisplay", "InverseReport", "build_inverse_report", "exact_inverse_value", "format_inverse_value"]
