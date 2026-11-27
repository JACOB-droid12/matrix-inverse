"""Shared numerical tolerances and uncertainty records for the core solver."""

from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class NumericalPolicy:
    """Release defaults for rank decisions, residuals, and visible numbers."""

    relative_rank_tolerance: float = 1e-12
    residual_warning_threshold: float = 1e-10
    display_significant_digits: int = 10

    def __post_init__(self) -> None:
        if not math.isfinite(self.relative_rank_tolerance) or self.relative_rank_tolerance < 0:
            raise ValueError("Relative rank tolerance must be finite and nonnegative.")
        if not math.isfinite(self.residual_warning_threshold) or self.residual_warning_threshold < 0:
            raise ValueError("Residual warning threshold must be finite and nonnegative.")
        if (
            not isinstance(self.display_significant_digits, int)
            or isinstance(self.display_significant_digits, bool)
            or self.display_significant_digits < 1
        ):
            raise ValueError("Display significant digits must be a positive integer.")

    def is_coefficient_zero(self, value: float, reference_scale: float) -> bool:
        """Apply this row's relative scale; zero scale allows only exact zero."""

        value = float(value)
        reference_scale = float(reference_scale)
        if not math.isfinite(value) or not math.isfinite(reference_scale) or reference_scale < 0:
            raise ValueError("Rank comparisons require finite values and scales.")
        if reference_scale == 0.0:
            return value == 0.0
        return abs(value) <= self.relative_rank_tolerance * reference_scale

    def is_rhs_zero(self, value: float, reference_scale: float) -> bool:
        """Apply the separately propagated right-hand-side reference scale."""

        return self.is_coefficient_zero(value, reference_scale)


@dataclass(frozen=True)
class NumericalWarning:
    """A stable, user-readable warning for a tolerance-dependent decision.

    Row and column coordinates are zero based, matching core result records.
    """

    code: str
    message: str
    row: int | None = None
    column: int | None = None


DEFAULT_NUMERICAL_POLICY = NumericalPolicy()
# Short alias is convenient for clients that already use "policy" terminology.
DEFAULT_POLICY = DEFAULT_NUMERICAL_POLICY


__all__ = [
    "DEFAULT_NUMERICAL_POLICY",
    "DEFAULT_POLICY",
    "NumericalPolicy",
    "NumericalWarning",
]
