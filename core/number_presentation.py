"""Pure formatting and native-value predicates shared by solution views.

Exact values stay as integers/Fractions. Decimal display rounds a local
``Decimal`` calculation and records that fact; it never converts through
binary floating point or changes solver/classification state. Approximate
values stay integers/floats and are never promoted to exact rational claims.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Context, Decimal, Inexact, ROUND_HALF_EVEN, localcontext
from fractions import Fraction
import math
from typing import Literal, TypeAlias

from core.exact_numbers import check_rational_complexity


ArithmeticMode: TypeAlias = Literal["exact", "approximate"]
DisplayMode: TypeAlias = Literal["fraction", "decimal"]
DEFAULT_DISPLAY_PRECISION = 10
MIN_DISPLAY_PRECISION = 1
MAX_DISPLAY_PRECISION = 15
DEFAULT_EPSILON = 1e-10


@dataclass(frozen=True, slots=True)
class PresentedNumber:
    """A rendering and provenance snapshot for one unchanged native value."""

    value: int | Fraction | float
    text: str
    full_text: str
    mode: ArithmeticMode
    display: DisplayMode
    rounded: bool
    tolerance_zeroed: bool
    significant_digits: int


@dataclass(frozen=True, slots=True)
class PresentedExpression:
    """Formatted affine equation plus component-level rounding disclosure."""

    text: str
    full_text: str
    mode: ArithmeticMode
    display: DisplayMode
    rounded: bool
    rounded_components: tuple[str, ...]
    significant_digits: int
    tolerance_zeroed_components: tuple[str, ...]


def _validate_mode(mode: object) -> ArithmeticMode:
    if mode not in {"exact", "approximate"}:
        raise ValueError("Arithmetic mode must be exact or approximate.")
    return mode  # type: ignore[return-value]


def _validate_native(value: object, mode: ArithmeticMode) -> int | Fraction | float:
    if mode == "exact":
        if type(value) is int:
            check_rational_complexity(Fraction(value))
            return value
        if type(value) is Fraction:
            return check_rational_complexity(value)
        raise TypeError("Exact presentation accepts only bounded integers and Fractions.")
    if type(value) is int:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if type(value) is float:
        raise ValueError("Approximate presentation requires a finite value.")
    raise TypeError("Approximate presentation accepts only integers and finite floats.")


def _validate_precision(significant_digits: object) -> int:
    if (
        isinstance(significant_digits, bool)
        or not isinstance(significant_digits, int)
        or not MIN_DISPLAY_PRECISION <= significant_digits <= MAX_DISPLAY_PRECISION
    ):
        raise ValueError("Display precision must be between 1 and 15 significant digits.")
    return significant_digits


def _validate_epsilon(epsilon: object) -> float:
    if isinstance(epsilon, bool) or not isinstance(epsilon, (int, float)):
        raise ValueError("Display tolerance must be a finite nonnegative number.")
    converted = float(epsilon)
    if not math.isfinite(converted) or converted < 0.0:
        raise ValueError("Display tolerance must be a finite nonnegative number.")
    return converted


def _safe_integer_text(value: int) -> str:
    """Render any supported integer without using Python's global digit guard."""

    if value == 0:
        return "0"
    negative = value < 0
    remainder = -value if negative else value
    chunks: list[int] = []
    while remainder:
        remainder, chunk = divmod(remainder, 1_000_000_000)
        chunks.append(chunk)
    text = str(chunks[-1]) + "".join(f"{chunk:09d}" for chunk in reversed(chunks[:-1]))
    return f"-{text}" if negative else text


def _exact_full_text(value: int | Fraction) -> str:
    fraction = Fraction(value)
    check_rational_complexity(fraction)
    numerator = _safe_integer_text(fraction.numerator)
    if fraction.denominator == 1:
        return numerator
    return f"{numerator}/{_safe_integer_text(fraction.denominator)}"


def _decimal_significant_text(value: Decimal, digits: int) -> tuple[str, bool]:
    """Round a Decimal locally and report whether any nonzero digits were lost."""

    with localcontext(_fresh_context(digits)) as context:
        context.clear_flags()
        rounded_value = +value
        was_inexact = bool(context.flags[Inexact])
        return _readable_decimal(rounded_value, digits), was_inexact


def _exact_decimal_text(value: int | Fraction, digits: int) -> tuple[str, bool]:
    fraction = Fraction(value)
    with localcontext(_fresh_context(digits)) as context:
        context.clear_flags()
        decimal_value = Decimal(fraction.numerator) / Decimal(fraction.denominator)
        was_inexact = bool(context.flags[Inexact])
        return _readable_decimal(decimal_value, digits), was_inexact


def _approximate_decimal_text(value: int | float, digits: int) -> tuple[str, bool]:
    if type(value) is int:
        return _decimal_significant_text(Decimal(value), digits)
    with localcontext(_fresh_context(digits)) as context:
        context.clear_flags()
        rounded_decimal = +Decimal.from_float(value)
        was_inexact = bool(context.flags[Inexact])
        return _readable_decimal(rounded_decimal, digits), was_inexact


def _fresh_context(digits: int) -> Context:
    """Build deterministic decimal settings independent of ambient callers."""

    context = Context(prec=digits, rounding=ROUND_HALF_EVEN)
    defaults = Context()
    context.Emin = defaults.Emin
    context.Emax = defaults.Emax
    context.clamp = 0
    return context


def _readable_decimal(value: Decimal, digits: int) -> str:
    """Match significant-digit notation while keeping ordinary integers plain."""

    text = format(value, f".{digits}g")
    if "e" in text.lower():
        mantissa, exponent = text.lower().split("e", 1)
        if "." in mantissa:
            mantissa = mantissa.rstrip("0").rstrip(".")
        exponent_value = int(exponent)
        return f"{mantissa}e{exponent_value:+d}"
    if "." in text:
        return text.rstrip("0").rstrip(".")
    return text


def present_number(
    value: object,
    *,
    mode: ArithmeticMode,
    display: DisplayMode = "fraction",
    significant_digits: int = DEFAULT_DISPLAY_PRECISION,
    tolerance_zero: bool = False,
    epsilon: float = DEFAULT_EPSILON,
) -> PresentedNumber:
    """Present one native value without changing its arithmetic provenance.

    ``display='fraction'`` is the exact default. In approximate mode it is
    resolved to decimal display, because an approximate value cannot be
    truthfully presented as an exact fraction. Callers should request
    ``display='decimal'`` explicitly when constructing approximate screens.
    Exact values ignore ``tolerance_zero`` entirely; approximate zeroing is a
    display-only choice and is disclosed in the returned provenance fields.
    """

    checked_mode = _validate_mode(mode)
    if display not in {"fraction", "decimal"}:
        raise ValueError("Display mode must be fraction or decimal.")
    if type(tolerance_zero) is not bool:
        raise TypeError("tolerance_zero must be a boolean.")
    precision = _validate_precision(significant_digits)
    checked_epsilon = _validate_epsilon(epsilon)
    native = _validate_native(value, checked_mode)
    resolved_display: DisplayMode = display
    if checked_mode == "approximate" and display == "fraction":
        resolved_display = "decimal"

    if checked_mode == "exact":
        assert type(native) in (int, Fraction)
        full_text = _exact_full_text(native)
        if resolved_display == "fraction":
            return PresentedNumber(
                native, full_text, full_text, checked_mode, resolved_display,
                False, False, precision,
            )
        text, rounded = _exact_decimal_text(native, precision)
        return PresentedNumber(
            native, text, full_text, checked_mode, resolved_display,
            rounded, False, precision,
        )

    assert type(native) in (int, float)
    full_text = _safe_integer_text(native) if type(native) is int else repr(native)
    tolerance_zeroed = (
        tolerance_zero and native != 0 and abs(native) <= checked_epsilon
    )
    if tolerance_zeroed:
        return PresentedNumber(
            native, "0", full_text, checked_mode, resolved_display,
            True, True, precision,
        )
    text, rounded = _approximate_decimal_text(native, precision)
    return PresentedNumber(
        native, text, full_text, checked_mode, resolved_display,
        rounded, False, precision,
    )


def number_sign(value: object, *, mode: ArithmeticMode) -> int:
    """Return the native sign without applying display tolerance or rounding."""

    checked_mode = _validate_mode(mode)
    native = _validate_native(value, checked_mode)
    return (native > 0) - (native < 0)


def is_zero(value: object, *, mode: ArithmeticMode) -> bool:
    """Test native mathematical zero; this never uses approximate tolerance."""

    checked_mode = _validate_mode(mode)
    return _validate_native(value, checked_mode) == 0


def is_unit_magnitude(value: object, *, mode: ArithmeticMode) -> bool:
    """Test native absolute value one; rounded text never affects the result."""

    checked_mode = _validate_mode(mode)
    return abs(_validate_native(value, checked_mode)) == 1


def _component_display(
    value: int | Fraction | float,
    *,
    mode: ArithmeticMode,
    display: DisplayMode,
    significant_digits: int,
    tolerance_zero: bool,
    epsilon: float,
) -> PresentedNumber:
    return present_number(
        value,
        mode=mode,
        display=display,
        significant_digits=significant_digits,
        tolerance_zero=tolerance_zero,
        epsilon=epsilon,
    )


def present_affine_expression(
    variable_name: str,
    constant: object,
    terms: object,
    *,
    mode: ArithmeticMode,
    display: DisplayMode = "fraction",
    significant_digits: int = DEFAULT_DISPLAY_PRECISION,
    tolerance_zero: bool = False,
    epsilon: float = DEFAULT_EPSILON,
) -> PresentedExpression:
    """Format ``x = c + Σ(a*t)`` and aggregate component rounding evidence.

    The signs and unit-coefficient decisions use native values. In
    approximate mode, tolerance-zeroed terms are omitted only from the text;
    their component names remain in the returned disclosure metadata.
    """

    if type(variable_name) is not str or not variable_name.strip() or "\n" in variable_name:
        raise ValueError("An affine expression needs a single-line variable name.")
    checked_mode = _validate_mode(mode)
    if display not in {"fraction", "decimal"}:
        raise ValueError("Display mode must be fraction or decimal.")
    if type(tolerance_zero) is not bool:
        raise TypeError("tolerance_zero must be a boolean.")
    precision = _validate_precision(significant_digits)
    checked_epsilon = _validate_epsilon(epsilon)
    constant_value = _validate_native(constant, checked_mode)
    if isinstance(terms, (str, bytes, bytearray)):
        raise TypeError("Affine terms must be parameter/coefficient pairs.")
    try:
        iterator = iter(terms)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError("Affine terms must be parameter/coefficient pairs.") from None
    normalized_terms: list[tuple[str, int | Fraction | float]] = []
    for pair in iterator:
        if len(normalized_terms) >= 20:
            raise ValueError("An affine expression may contain at most 20 terms.")
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError("Each affine term must be a parameter/coefficient pair.")
        parameter_name, raw_coefficient = pair
        if (
            type(parameter_name) is not str
            or not parameter_name.strip()
            or "\n" in parameter_name
        ):
            raise ValueError("Affine parameter names must be nonblank single-line text.")
        normalized_terms.append(
            (parameter_name, _validate_native(raw_coefficient, checked_mode))
        )

    resolved_display: DisplayMode = display
    if checked_mode == "approximate" and display == "fraction":
        resolved_display = "decimal"

    def render(*, full: bool) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
        component_display: DisplayMode = "fraction" if full else resolved_display
        component_precision = MAX_DISPLAY_PRECISION if full else precision
        component_tolerance = False if full else tolerance_zero
        component_names: list[str] = []
        zeroed_names: list[str] = []
        constant_presented = _component_display(
            constant_value,
            mode=checked_mode,
            display=component_display,
            significant_digits=component_precision,
            tolerance_zero=component_tolerance,
            epsilon=checked_epsilon,
        )
        if constant_presented.rounded or constant_presented.tolerance_zeroed:
            component_names.append("constant")
        if constant_presented.tolerance_zeroed:
            zeroed_names.append("constant")
        if constant_presented.tolerance_zeroed or is_zero(constant_value, mode=checked_mode):
            right = "0"
        else:
            sign = number_sign(constant_value, mode=checked_mode)
            magnitude = _component_display(
                abs(constant_value),
                mode=checked_mode,
                display=component_display,
                significant_digits=component_precision,
                tolerance_zero=False,
                epsilon=checked_epsilon,
            )
            right = ("-" if sign < 0 else "") + (
                magnitude.full_text if full else magnitude.text
            )

        for parameter_name, coefficient in normalized_terms:
            presented = _component_display(
                coefficient,
                mode=checked_mode,
                display=component_display,
                significant_digits=component_precision,
                tolerance_zero=component_tolerance,
                epsilon=checked_epsilon,
            )
            if presented.rounded or presented.tolerance_zeroed:
                component_names.append(parameter_name)
            if presented.tolerance_zeroed:
                zeroed_names.append(parameter_name)
                continue
            if is_zero(coefficient, mode=checked_mode):
                continue
            sign = number_sign(coefficient, mode=checked_mode)
            magnitude_value = abs(coefficient)
            if is_unit_magnitude(magnitude_value, mode=checked_mode):
                term_text = parameter_name
            else:
                magnitude = _component_display(
                    magnitude_value,
                    mode=checked_mode,
                    display=component_display,
                    significant_digits=component_precision,
                    tolerance_zero=False,
                    epsilon=checked_epsilon,
                )
                rendered_magnitude = magnitude.full_text if full else magnitude.text
                term_text = f"{rendered_magnitude} {parameter_name}"
            right += (" - " if sign < 0 else " + ") + term_text
        return f"{variable_name} = {right}", tuple(component_names), tuple(zeroed_names)

    text, rounded_components, zeroed_components = render(full=False)
    full_text, _full_components, _full_zeroed = render(full=True)
    return PresentedExpression(
        text=text,
        full_text=full_text,
        mode=checked_mode,
        display=resolved_display,
        rounded=bool(rounded_components),
        rounded_components=rounded_components,
        significant_digits=precision,
        tolerance_zeroed_components=zeroed_components,
    )


__all__ = [
    "ArithmeticMode",
    "DEFAULT_DISPLAY_PRECISION",
    "DEFAULT_EPSILON",
    "DisplayMode",
    "MAX_DISPLAY_PRECISION",
    "MIN_DISPLAY_PRECISION",
    "PresentedExpression",
    "PresentedNumber",
    "is_unit_magnitude",
    "is_zero",
    "number_sign",
    "present_affine_expression",
    "present_number",
]
