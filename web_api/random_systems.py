"""Reproducible bounded exact linear-system examples for the web API."""
from __future__ import annotations

from fractions import Fraction
from random import Random
from typing import Any

from core.exact_solver import solve_exact

VERSION = 1
ALGORITHM = "python-random-mt19937-v1"
_TYPES = {"unique", "infinite", "no_solution", "surprise"}
_STYLES = {"integer", "fraction", "decimal"}
_DIFFICULTIES = {"beginner", "intermediate", "challenge"}


class RandomSystemError(ValueError):
    """Invalid options or an example that exceeds its declared bounds."""
    def __init__(self, message: str) -> None:
        super().__init__(message[:512])
        self.detail = {"code": "invalid_generation", "message": str(self)[:512]}


def _normalize(options: dict[str, Any]) -> tuple[int, str, str, str, int, dict[str, Any]]:
    if not isinstance(options, dict):
        raise RandomSystemError("Generation options must be an object.")
    allowed = {"size", "type", "kind", "number_style", "numberStyle", "difficulty", "seed"}
    if set(options) - allowed:
        raise RandomSystemError("Generation options contain an unsupported field.")
    if "type" in options and "kind" in options:
        raise RandomSystemError("Provide system type using only one of type or kind.")
    if "number_style" in options and "numberStyle" in options:
        raise RandomSystemError("Provide number style using only one of number_style or numberStyle.")
    size = options.get("size", 2)
    kind = options.get("type", options.get("kind", "unique"))
    style = options.get("number_style", options.get("numberStyle", "integer"))
    difficulty = options.get("difficulty", "beginner")
    seed = options.get("seed", 0)
    if type(kind) is not str or type(style) is not str or type(difficulty) is not str:
        raise RandomSystemError("System type, number style, and difficulty must be text values.")
    aliases = {"unique solution": "unique", "infinitely many solutions": "infinite",
               "no solution": "no_solution", "surprise me": "surprise",
               "small integers": "integer", "bounded fractions": "fraction",
               "finite decimals": "decimal"}
    kind, style = aliases.get(kind, kind), aliases.get(style, style)
    if type(size) is not int or not 1 <= size <= 20:
        raise RandomSystemError("Size must be an integer from 1 to 20.")
    if kind not in _TYPES or style not in _STYLES or difficulty not in _DIFFICULTIES:
        raise RandomSystemError("Choose a supported system type, number style, and difficulty.")
    if type(seed) not in (int, str) or (isinstance(seed, str) and len(seed) > 128):
        raise RandomSystemError("Seed must be an integer or a string of at most 128 characters.")
    if isinstance(seed, int) and not -(2**63) <= seed <= 2**63 - 1:
        raise RandomSystemError("Integer seed must fit in a signed 64-bit value.")
    normalized_seed = seed if isinstance(seed, int) else int.from_bytes(seed.encode("utf-8"), "little") % (2**63)
    normalized = {"size": size, "type": kind, "number_style": style,
                  "difficulty": difficulty, "seed": seed}
    return size, kind, style, difficulty, normalized_seed, normalized


def _value(rng: Random, style: str, difficulty: str) -> Fraction:
    bound = 2 if difficulty == "beginner" else (4 if difficulty == "intermediate" else 7)
    numerator = rng.randint(-bound, bound) or 1
    if style == "integer":
        return Fraction(numerator)
    if style == "fraction":
        return Fraction(numerator, rng.choice((2, 3, 4, 5) if difficulty != "challenge" else (2, 3, 5, 7)))
    return Fraction(numerator, 10 if difficulty == "beginner" else 100)


def _make_matrix(size: int, kind: str, rng: Random, difficulty: str) -> list[list[Fraction]]:
    rows = [[Fraction(i == j) for j in range(size)] for i in range(size)]
    if kind != "unique":
        rows[-1] = [Fraction(0) for _ in range(size)]
    # Unimodular row additions preserve the seeded matrix's exact rank.
    steps = min(2 * size, 12 if difficulty == "beginner" else 30)
    for _ in range(steps):
        if size < 2:
            break
        target, source = rng.sample(range(size), 2)
        factor = rng.choice((-2, -1, 1, 2))
        rows[target] = [a + factor * b for a, b in zip(rows[target], rows[source])]
    if difficulty != "beginner" and size > 1 and rng.random() < 0.55:
        i, j = rng.sample(range(size), 2)
        rows[i], rows[j] = rows[j], rows[i]
    return rows


def _text(value: Fraction, style: str, scale: int) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    if style == "fraction":
        return f"{value.numerator}/{value.denominator}"
    scaled = value * (10 ** scale)
    if scaled.denominator != 1:
        raise RandomSystemError("Could not preserve finite decimal output for the selected options.")
    number = scaled.numerator
    sign = "-" if number < 0 else ""
    digits = str(abs(number)).rjust(scale + 1, "0")
    return sign + digits[:-scale] + "." + digits[-scale:]


def generate_system(options: dict[str, Any]) -> dict[str, Any]:
    """Return a deterministic exact problem, recipe, and verified solution class."""
    size, requested, style, difficulty, seed, normalized = _normalize(options)
    rng = Random(seed)
    kind = rng.choice(("unique", "infinite", "no_solution")) if requested == "surprise" else requested
    a = _make_matrix(size, kind, rng, difficulty)
    solution = [_value(rng, style, difficulty) for _ in range(size)]
    b = [sum((a[r][c] * solution[c] for c in range(size)), Fraction(0)) for r in range(size)]
    if kind == "no_solution":
        a[-1] = [Fraction(0) for _ in range(size)]
        b[-1] = Fraction(1, 10) if style == "decimal" else Fraction(1)
    elif kind == "infinite" and size == 1:
        b = [Fraction(0)]
    augmented = [row + [b[i]] for i, row in enumerate(a)]
    # Reuse the authoritative bounded exact solver as the outcome verifier.
    # It also supplies a direct proof for unique/family/contradiction cases.
    verification = solve_exact(augmented)
    verified = verification.kind
    if verified != kind or not verification.verification.verified:
        raise RandomSystemError("Generated system failed exact classification verification.")
    scale = 1 if difficulty == "beginner" else 2
    cells = [[_text(value, style, scale) for value in row] for row in a]
    rhs = [_text(value, style, scale) for value in b]
    if any(len(value) > 256 for row in cells for value in row) or any(len(value) > 256 for value in rhs):
        raise RandomSystemError("Generated values exceeded the supported cell size.")
    labels = (["x", "y", "z"][:size] if size <= 3 else [f"x{i}" for i in range(1, size + 1)])
    problem = {"a": cells, "b": rhs, "labels": labels}
    return {"problem": problem,
            "recipe": {"version": VERSION, "algorithm": ALGORITHM,
                       "seed": normalized["seed"], "options": normalized},
            "classification": {"kind": verified}}


__all__ = ["ALGORITHM", "VERSION", "RandomSystemError", "generate_system"]
