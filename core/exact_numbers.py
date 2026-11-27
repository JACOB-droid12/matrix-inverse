"""Bounded exact rational parsing and canonical persistence helpers.

Computational values may use up to 16,384 bits per reduced numerator and
denominator. Persisted values use a separate 2,048-decimal-digit wire limit.
The wire limit is intentionally smaller so JSON integer strings stay portable
and can be validated before allocating large integers.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction
from typing import Final


MAX_EXACT_TEXT_CHARS: Final = 256
MAX_EXACT_EXPONENT: Final = 1000
MAX_RATIONAL_BITS: Final = 16384
MAX_WIRE_INTEGER_DIGITS: Final = 2048

_RATIONAL_RE = re.compile(r"(?P<numerator>[+-]?[0-9]+)\s*/\s*(?P<denominator>[+-]?[0-9]+)\Z", re.ASCII)
_DECIMAL_RE = re.compile(
    r"(?P<sign>[+-]?)(?P<mantissa>(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))(?P<exponent>[eE][+-]?[0-9]+)?\Z",
    re.ASCII,
)
_CANONICAL_NUMERATOR_RE = re.compile(r"(?:0|-?[1-9][0-9]*)\Z", re.ASCII)
_CANONICAL_DENOMINATOR_RE = re.compile(r"[1-9][0-9]*\Z", re.ASCII)
_WIRE_MAX_VALUE: Final = 10**MAX_WIRE_INTEGER_DIGITS


class ExactNumberLimitError(ValueError):
    """An explicit exact arithmetic or persistence resource limit was reached."""

    def __init__(self, message: str, *, budget: str) -> None:
        super().__init__(message)
        self.budget = budget


def _limit_error(message: str, *, budget: str) -> ExactNumberLimitError:
    return ExactNumberLimitError(message, budget=budget)


def check_rational_complexity(value: Fraction) -> Fraction:
    """Require a Fraction within the computational numerator/denominator cap.

    This helper is deliberately strict: integers, booleans, floats, and other
    numeric objects are not silently promoted into exact values.
    """

    if type(value) is not Fraction:
        raise TypeError("Exact rational complexity checks require a Fraction value.")
    numerator_bits = abs(value.numerator).bit_length()
    denominator_bits = value.denominator.bit_length()
    if numerator_bits > MAX_RATIONAL_BITS:
        raise _limit_error(
            "Exact computational resource limit exceeded: numerator requires "
            f"{numerator_bits} bits; maximum is {MAX_RATIONAL_BITS}.",
            budget="computational",
        )
    if denominator_bits > MAX_RATIONAL_BITS:
        raise _limit_error(
            "Exact computational resource limit exceeded: denominator requires "
            f"{denominator_bits} bits; maximum is {MAX_RATIONAL_BITS}.",
            budget="computational",
        )
    return value


def _check_raw_text(text: str) -> str:
    if type(text) is not str:
        raise TypeError("Exact numeric input must be text; binary floats are not accepted.")
    if len(text) > MAX_EXACT_TEXT_CHARS:
        raise _limit_error(
            "Exact input resource limit exceeded: raw text has "
            f"{len(text)} characters; maximum is {MAX_EXACT_TEXT_CHARS}.",
            budget="input",
        )
    return text.strip()


def _parse_exponent(token: str | None) -> int:
    if token is None:
        return 0
    sign = -1 if token.startswith("-") else 1
    digits = token.lstrip("+-")
    significant = digits.lstrip("0") or "0"
    # Compare lengths before int conversion. Leading zeroes remain harmless,
    # while arbitrarily large exponent spellings never reach int() or pow().
    if len(significant) > 4:
        raise _limit_error(
            "Exact computational resource limit exceeded: decimal exponent "
            f"magnitude exceeds {MAX_EXACT_EXPONENT}.",
            budget="computational",
        )
    exponent = sign * int(significant)
    if abs(exponent) > MAX_EXACT_EXPONENT:
        raise _limit_error(
            "Exact computational resource limit exceeded: decimal exponent "
            f"magnitude exceeds {MAX_EXACT_EXPONENT}.",
            budget="computational",
        )
    return exponent


def _check_power_budget(power: int, coefficient_bits: int = 0) -> None:
    """Prove a bounded power/product fits before constructing a power of ten."""

    if power < 0:
        raise AssertionError("Power budget expects a nonnegative exponent.")
    # log2(10) is less than 3.322, so this integer estimate is a safe upper
    # bound on bit length without constructing 10**power.
    power_bits_upper = (power * 3322 + 999) // 1000 + 1
    if max(power_bits_upper, coefficient_bits + power_bits_upper) > MAX_RATIONAL_BITS:
        raise _limit_error(
            "Exact computational resource limit exceeded: decimal scaling would "
            f"exceed {MAX_RATIONAL_BITS} bits.",
            budget="computational",
        )


def _decimal_integer(text: str) -> int:
    """Parse an already length-bounded ASCII decimal integer without large str()."""

    negative = text.startswith("-")
    digits = text[1:] if text[:1] in "+-" else text
    number = 0
    for offset in range(0, len(digits), 9):
        chunk = digits[offset : offset + 9]
        number = number * (10 ** len(chunk)) + int(chunk)
    return -number if negative else number


def _int_to_decimal(value: int) -> str:
    """Convert a previously wire-bounded integer without Python's digit guard."""

    negative = value < 0
    remainder = abs(value)
    chunks: list[int] = []
    while remainder:
        remainder, chunk = divmod(remainder, 1_000_000_000)
        chunks.append(chunk)
    if not chunks:
        return "0"
    result = str(chunks[-1]) + "".join(f"{chunk:09d}" for chunk in reversed(chunks[:-1]))
    return f"-{result}" if negative else result


def _require_wire_digit_budget(value: int, component: str) -> None:
    magnitude = abs(value)
    if magnitude >= _WIRE_MAX_VALUE:
        raise _limit_error(
            "Exact persistence resource limit exceeded: "
            f"{component} exceeds {MAX_WIRE_INTEGER_DIGITS} canonical decimal digits.",
            budget="persistence",
        )


def parse_exact(text: str) -> Fraction:
    """Parse integer, decimal/scientific, or rational text into a bounded Fraction."""

    stripped = _check_raw_text(text)
    if not stripped:
        raise ValueError("Exact numeric input is blank.")

    rational_match = _RATIONAL_RE.fullmatch(stripped)
    if rational_match is not None:
        numerator = _decimal_integer(rational_match.group("numerator"))
        denominator = _decimal_integer(rational_match.group("denominator"))
        if denominator == 0:
            raise ValueError("Exact rational denominator must not be zero.")
        value = Fraction(numerator, denominator)
        return check_rational_complexity(value)

    decimal_match = _DECIMAL_RE.fullmatch(stripped)
    if decimal_match is None:
        raise ValueError("Expected a signed integer, finite decimal, or integer ratio.")

    mantissa = decimal_match.group("mantissa")
    if "." in mantissa:
        whole, fractional = mantissa.split(".", 1)
    else:
        whole, fractional = mantissa, ""
    coefficient_digits = (whole or "0") + fractional
    coefficient = _decimal_integer(coefficient_digits)
    if decimal_match.group("sign") == "-":
        coefficient = -coefficient
    exponent = _parse_exponent(
        decimal_match.group("exponent")[1:]
        if decimal_match.group("exponent") is not None
        else None
    )
    if coefficient == 0:
        return Fraction(0)

    scale = len(fractional) - exponent
    if scale > 0:
        _check_power_budget(scale, coefficient.bit_length())
        denominator = 10**scale
        value = Fraction(coefficient, denominator)
    elif scale < 0:
        power = -scale
        _check_power_budget(power, coefficient.bit_length())
        value = Fraction(coefficient * (10**power), 1)
    else:
        value = Fraction(coefficient, 1)
    return check_rational_complexity(value)


def encode_rational(value: Fraction) -> dict[str, str]:
    """Encode a Fraction using canonical, reduced integer strings."""

    check_rational_complexity(value)
    _require_wire_digit_budget(value.numerator, "numerator")
    _require_wire_digit_budget(value.denominator, "denominator")
    return {
        "numerator": _int_to_decimal(value.numerator),
        "denominator": _int_to_decimal(value.denominator),
    }


def decode_rational(value: object) -> Fraction:
    """Decode exactly one canonical reduced rational wire object."""

    if type(value) is not dict:
        raise TypeError("Encoded rational must be an object with numerator and denominator strings.")
    if len(value) != 2 or set(value) != {"numerator", "denominator"}:
        raise ValueError("Encoded rational must contain exactly numerator and denominator keys.")
    numerator_text = value["numerator"]
    denominator_text = value["denominator"]
    if type(numerator_text) is not str or type(denominator_text) is not str:
        raise TypeError("Encoded rational numerator and denominator must be strings.")

    numerator_digits = len(numerator_text) - (1 if numerator_text.startswith("-") else 0)
    if numerator_digits > MAX_WIRE_INTEGER_DIGITS:
        raise _limit_error(
            "Exact persistence resource limit exceeded: numerator has "
            f"{numerator_digits} digits; maximum is {MAX_WIRE_INTEGER_DIGITS}.",
            budget="persistence",
        )
    if len(denominator_text) > MAX_WIRE_INTEGER_DIGITS:
        raise _limit_error(
            "Exact persistence resource limit exceeded: denominator has "
            f"{len(denominator_text)} digits; maximum is {MAX_WIRE_INTEGER_DIGITS}.",
            budget="persistence",
        )

    if _CANONICAL_NUMERATOR_RE.fullmatch(numerator_text) is None:
        raise ValueError("Encoded rational numerator is not canonically spelled.")
    if denominator_text == "0":
        raise ValueError("Encoded rational denominator must not be zero.")
    if _CANONICAL_DENOMINATOR_RE.fullmatch(denominator_text) is None:
        raise ValueError("Encoded rational denominator must be a canonical positive integer.")

    numerator = _decimal_integer(numerator_text)
    denominator = _decimal_integer(denominator_text)
    if math.gcd(abs(numerator), denominator) != 1:
        raise ValueError("Encoded rational is not reduced to canonical form.")
    result = Fraction(numerator, denominator)
    return check_rational_complexity(result)


__all__ = [
    "MAX_EXACT_EXPONENT",
    "MAX_EXACT_TEXT_CHARS",
    "MAX_RATIONAL_BITS",
    "MAX_WIRE_INTEGER_DIGITS",
    "ExactNumberLimitError",
    "check_rational_complexity",
    "decode_rational",
    "encode_rational",
    "parse_exact",
]
