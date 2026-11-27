"""Bounded adapter for equation-text input in the web application.

The native parser remains the authority for linear syntax and exact arithmetic.
This module only maps the web token aliases and preserves their original spans.
"""
from __future__ import annotations

import re
from typing import Any

from core.linear_equation_parser import EquationParseError, parse_linear_system
from pydantic import ValidationError
from web_api.schemas import InputError, SolveRequest


class EquationInputError(ValueError):
    """A web-facing equation diagnostic with original source coordinates."""

    def __init__(self, message: str, *, line: int = 1, start: int = 0,
                 end: int = 0, reason: str = "syntax") -> None:
        super().__init__(message[:512])
        self.detail = {"code": "invalid_equation", "message": str(self)[:512],
                       "line": line, "start": start, "end": end, "reason": reason}


_ALIAS = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_NUMBER = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_SOURCE_TOKEN = re.compile(_NUMBER.pattern + r"|(?P<alias>" + _ALIAS.pattern + r")")
_PAREN_NUMBER = re.compile(
    r"\(\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:\s*/\s*[+-]?\d+)?(?:[eE][+-]?\d+)?\s*\)\s*(?=[xyz])"
)
_KNOWN_VARIABLES = {"x", "y", "z", *(f"x{i}" for i in range(1, 21))}
_VARIABLE_PRODUCT = re.compile(r"\b(?:x|y|z|x[1-9]\d?)\s*\*\s*(?:x|y|z|x[1-9]\d?)\b")


def discover_variables(source: str) -> list[str]:
    """Find supported aliases in source order using the adapter's token grammar.

    Discovery is available for invalid drafts too; it does not assert that an
    equation is valid or change the explicitly declared coefficient order.
    """
    if type(source) is not str or len(source) > 65536:
        return []
    return list(dict.fromkeys(match.group("alias") for match in _SOURCE_TOKEN.finditer(source)
                             if match.group("alias") in _KNOWN_VARIABLES))


def _variables(values: Any) -> list[str]:
    if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= 20:
        raise EquationInputError("Choose between 1 and 20 ordered variables.", reason="variable")
    result: list[str] = []
    allowed = {"x", "y", "z", *(f"x{i}" for i in range(1, 21))}
    for value in values:
        if type(value) is not str or value not in allowed:
            raise EquationInputError("Variables must be x, y, z, or x1 through x20.", reason="variable")
        if value in result:
            raise EquationInputError("Ordered variables must be unique.", reason="variable")
        result.append(value)
    return result


def _rewrite(line: str, variables: list[str], line_number: int,
             source_offset: int = 0) -> tuple[str, list[int]]:
    """Rewrite aliases/parenthetical scalar syntax; map each output char to source."""
    aliases = {name: f"x{index + 1}" for index, name in enumerate(variables)}
    out: list[str] = []
    offsets: list[int] = []
    i = 0
    while i < len(line):
        paren = _PAREN_NUMBER.match(line, i)
        if paren:
            raw = paren.group(0)
            inner_start = raw.find("(") + 1
            inner_end = raw.rfind(")")
            # Keep the numeric spelling, dropping the supported grouping only.
            first_character = True
            for j in range(inner_start, inner_end):
                if not line[i + j].isspace():
                    out.append(line[i + j])
                    # Associate the first transformed number character with
                    # the opening parenthesis so term selection includes it.
                    offsets.append(i if first_character else i + j)
                    first_character = False
            i += len(raw)
            continue
        number = _NUMBER.match(line, i)
        if number:
            out.extend(number.group(0)); offsets.extend(range(i, number.end()))
            i = number.end()
            continue
        token = _ALIAS.match(line, i)
        if token:
            name = token.group(0)
            canonical = aliases.get(name)
            if canonical is not None:
                for j, char in enumerate(canonical):
                    out.append(char); offsets.append(i + min(j, len(name) - 1))
            else:
                if name in _KNOWN_VARIABLES:
                    raise EquationInputError(
                        f"Variable {name} is not in the declared column order.",
                        line=line_number, start=source_offset + i,
                        end=source_offset + token.end(), reason="variable",
                    )
                out.extend(name); offsets.extend(range(i, i + len(name)))
            i = token.end()
            continue
        out.append(line[i]); offsets.append(i); i += 1
    return "".join(out), offsets


def _default_labels(variables: list[str]) -> list[str]:
    return list(variables)


def _parse_equations(source: str, variables: list[str], labels: list[str] | None = None,
                    revision: int = 0) -> dict[str, Any]:
    """Parse newline-separated equations into the canonical web problem DTO.

    Row/column and term offsets are zero-based; line numbers are one-based and
    count blank physical lines in the original source.
    """
    if type(source) is not str:
        raise EquationInputError("Equation source must be text.")
    if len(source) > 65536:
        raise EquationInputError("Equation input may contain at most 65536 characters.", reason="resource")
    if type(revision) is not int or not 0 <= revision <= 2**53 - 1:
        raise EquationInputError("Revision must be a nonnegative safe integer.")
    variables = _variables(variables)
    if labels is None:
        labels = _default_labels(variables)
    if (not isinstance(labels, (list, tuple)) or len(labels) != len(variables)
            or any(type(label) is not str or not label.strip() or len(label) > 80 for label in labels)
            or len(set(labels)) != len(labels)):
        raise EquationInputError("Provide one unique, nonblank display label per variable.", reason="variable")
    physical: list[str] = []
    bases: list[int] = []
    base = 0
    for raw_line in source.splitlines(keepends=True):
        bases.append(base)
        physical.append(raw_line.rstrip("\r\n"))
        base += len(raw_line)
    if not physical and source == "":
        physical = [""]; bases = [0]
    equations: list[str] = []
    line_numbers: list[int] = []
    maps: list[list[int]] = []
    for line_no, line in enumerate(physical, start=1):
        if not line.strip():
            continue
        if len(line) > 8192:
            raise EquationInputError("An equation may contain at most 8192 characters.", line=line_no,
                                     start=8192, end=8193, reason="resource")
        product = _VARIABLE_PRODUCT.search(line)
        if product:
            raise EquationInputError(
                "Variable products are nonlinear. Enter scalar terms such as 2x + 3y.",
                line=line_no, start=bases[line_no - 1] + product.start(),
                end=bases[line_no - 1] + product.end(), reason="nonlinear",
            )
        rewritten, offset_map = _rewrite(line, variables, line_no, bases[line_no - 1])
        equations.append(rewritten); line_numbers.append(line_no); maps.append(offset_map)
    if not 1 <= len(equations) <= 20:
        raise EquationInputError("Enter between 1 and 20 nonblank equations.",
                                 line=max(1, len(physical)), reason="resource")
    try:
        parsed = parse_linear_system(equations, variable_count=len(variables))
    except EquationParseError as exc:
        row = min(exc.equation_index, len(line_numbers) - 1)
        mapping = maps[row]
        start = mapping[exc.start] if exc.start < len(mapping) else len(physical[row]) if row < len(physical) else 0
        stop_index = max(exc.start, exc.end - 1)
        end = (mapping[stop_index] + 1) if stop_index < len(mapping) else start
        message, reason = str(exc), exc.reason
        if re.search(r"\b(?:x|y|z|x\d+)\s*\*\s*(?:x|y|z|x\d+)\b", physical[line_numbers[row] - 1]):
            message, reason = "Variable products are nonlinear. Enter scalar terms such as 2x + 3y.", "nonlinear"
        raise EquationInputError(message, line=line_numbers[row], start=bases[line_numbers[row] - 1] + start,
                                 end=bases[line_numbers[row] - 1] + max(start, end),
                                 reason=reason) from exc
    n = len(variables)
    a = [[str(parsed.matrix[r][c].numerator) if parsed.matrix[r][c].denominator == 1 else
          f"{parsed.matrix[r][c].numerator}/{parsed.matrix[r][c].denominator}"
          for c in range(n)] for r in range(len(equations))]
    b = [str(row[n].numerator) if row[n].denominator == 1 else
         f"{row[n].numerator}/{row[n].denominator}" for row in parsed.matrix]
    terms = [{"row": item.row, "column": item.column,
              "start": bases[line_numbers[item.row] - 1] + (maps[item.row][item.term.start] if item.term.start < len(maps[item.row]) else 0),
              "end": bases[line_numbers[item.row] - 1] + ((maps[item.row][item.term.end - 1] + 1) if item.term.end and item.term.end - 1 < len(maps[item.row]) else 0),
              "line": line_numbers[item.row]} for item in parsed.term_to_cell]
    return {"problem": {"a": a, "b": b, "labels": list(labels)}, "revision": revision,
            "terms": terms, "variables": list(variables)}


def parse_equations(source: str, variables: list[str], labels: list[str] | None = None,
                    revision: int = 0) -> dict[str, Any]:
    """Return parser-authoritative variable discovery with valid or invalid input."""
    discovered = discover_variables(source)
    try:
        result = _parse_equations(source, variables, labels, revision)
    except EquationInputError as exc:
        exc.detail["discovered_variables"] = discovered
        raise
    result["discovered_variables"] = discovered
    return result


def preview_grid(problem: dict[str, Any], revision: int) -> dict[str, Any]:
    """Validate raw grid strings with the same bounded contract as solving."""
    if type(revision) is not int or not 0 <= revision <= 2**53 - 1:
        raise EquationInputError("Revision must be a nonnegative safe integer.")
    if not isinstance(problem, dict):
        raise EquationInputError("Problem must be an object.")
    try:
        # Generation is a submission concern, not part of editable grid input.
        if set(problem) != {"a", "b", "labels"}:
            raise InputError("Provide only A, B and variable labels.")
        from web_api.workspace_routes import WorkspaceRequest
        validated = WorkspaceRequest.model_validate({**problem,"task":"system"})
        validated.validate_values()
    except (InputError, ValidationError) as exc:
        if isinstance(exc, InputError):
            detail = exc.detail
        else:
            first = exc.errors()[0]
            location = first.get("loc", ())
            field = location[0] if location and location[0] in ("a", "b", "labels") else None
            indices = [value for value in location[1:] if type(value) is int]
            detail = {"code": "invalid_input", "message": first["msg"]}
            if field:
                detail["field"] = field
                if indices:
                    if field == "labels":
                        detail["column"] = indices[0]
                        detail["message"] = f"Variable label {indices[0]+1}: {first['msg']}"
                    else:
                        detail["row"] = indices[0]
                        if field == "a" and len(indices) > 1:
                            detail["column"] = indices[1]
                        context = f"A row {indices[0]+1}, column {indices[1]+1}" if field == "a" and len(indices) > 1 else f"{field.upper()} row {indices[0]+1}"
                        detail["message"] = f"{context}: {first['msg']}"
        error = EquationInputError(detail["message"])
        error.detail = detail
        raise error from exc
    # Preserve raw spelling for draft recovery and editing; parse_exact remains
    # the numerical authority and does not rewrite the learner's input.
    return {"problem": {"a": [list(row) for row in validated.a], "b": list(validated.b), "labels": list(validated.labels)},
            "revision": revision, "terms": [], "variables": list(validated.labels)}


__all__ = ["EquationInputError", "discover_variables", "parse_equations", "preview_grid"]
