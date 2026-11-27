"""Strict, versioned storage for editable Gaussian Visual Solver problems."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile
from collections.abc import Mapping, Sequence


DOCUMENT_FORMAT = "gaussian-visual-solver"
DOCUMENT_VERSION = 1
MIN_EQUATIONS = 1
MAX_EQUATIONS = 20
MIN_VARIABLES = 1
MAX_VARIABLES = 20
MAX_CELL_CHARS = 256
MAX_DOCUMENT_BYTES = 1024 * 1024
_EXPECTED_KEYS = frozenset(
    {"format", "version", "equation_count", "variable_count", "cells"}
)


class ProblemDocumentError(ValueError):
    """A problem file does not satisfy the version 1 document contract."""


class ProblemDocumentIOError(OSError):
    """A problem document could not be read or safely replaced."""


def _dimension(value: object, name: str, lower: int, upper: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ProblemDocumentError(f"{name} must be an integer.")
    if not lower <= value <= upper:
        raise ProblemDocumentError(f"{name} must be between {lower} and {upper}.")
    return value


@dataclass(frozen=True)
class ProblemDocument:
    """Immutable copy of a raw editable matrix, including blank/invalid cells."""

    equation_count: int
    variable_count: int
    cells: tuple[tuple[str, ...], ...]

    def __post_init__(self) -> None:
        equations = _dimension(
            self.equation_count, "equation_count", MIN_EQUATIONS, MAX_EQUATIONS
        )
        variables = _dimension(
            self.variable_count, "variable_count", MIN_VARIABLES, MAX_VARIABLES
        )
        if not isinstance(self.cells, Sequence) or isinstance(self.cells, (str, bytes)):
            raise ProblemDocumentError("cells must be a rectangular list of rows.")
        if len(self.cells) != equations:
            raise ProblemDocumentError(
                f"cells has {len(self.cells)} rows; expected {equations}."
            )
        frozen_rows: list[tuple[str, ...]] = []
        expected_width = variables + 1
        for row_index, row in enumerate(self.cells):
            if not isinstance(row, Sequence) or isinstance(row, (str, bytes)):
                raise ProblemDocumentError(f"cells row {row_index + 1} must be a list.")
            if len(row) != expected_width:
                raise ProblemDocumentError(
                    f"cells row {row_index + 1} has {len(row)} cells; expected {expected_width}."
                )
            frozen_row: list[str] = []
            for column_index, cell in enumerate(row):
                if not isinstance(cell, str):
                    raise ProblemDocumentError(
                        f"Cell ({row_index + 1}, {column_index + 1}) must be a string."
                    )
                if len(cell) > MAX_CELL_CHARS:
                    raise ProblemDocumentError(
                        f"Cell ({row_index + 1}, {column_index + 1}) exceeds {MAX_CELL_CHARS} characters."
                    )
                frozen_row.append(cell)
            frozen_rows.append(tuple(frozen_row))
        object.__setattr__(self, "cells", tuple(frozen_rows))

    @classmethod
    def from_cells(
        cls,
        cells: Sequence[Sequence[str]],
        equation_count: int | None = None,
        variable_count: int | None = None,
    ) -> "ProblemDocument":
        """Copy rows into an immutable document, inferring omitted dimensions."""

        if not isinstance(cells, Sequence) or isinstance(cells, (str, bytes)) or not cells:
            raise ProblemDocumentError("cells must contain at least one equation row.")
        inferred_equations = len(cells)
        first_row = cells[0]
        if not isinstance(first_row, Sequence) or isinstance(first_row, (str, bytes)):
            raise ProblemDocumentError("Each cell row must be a sequence of strings.")
        inferred_variables = len(first_row) - 1
        return cls(
            inferred_equations if equation_count is None else equation_count,
            inferred_variables if variable_count is None else variable_count,
            tuple(tuple(row) if isinstance(row, Sequence) and not isinstance(row, (str, bytes)) else row for row in cells),
        )

    @classmethod
    def from_mapping(cls, value: object) -> "ProblemDocument":
        if not isinstance(value, Mapping):
            raise ProblemDocumentError("The problem file must contain a JSON object.")
        keys = frozenset(value.keys())
        if keys != _EXPECTED_KEYS:
            missing = sorted(_EXPECTED_KEYS - keys)
            unexpected = sorted(str(key) for key in keys - _EXPECTED_KEYS)
            details = []
            if missing:
                details.append("missing " + ", ".join(missing))
            if unexpected:
                details.append("unexpected " + ", ".join(unexpected))
            raise ProblemDocumentError("Invalid problem document fields: " + "; ".join(details) + ".")
        if value["format"] != DOCUMENT_FORMAT:
            raise ProblemDocumentError("This is not a Gaussian Visual Solver problem file.")
        version = value["version"]
        if not isinstance(version, int) or isinstance(version, bool) or version != DOCUMENT_VERSION:
            raise ProblemDocumentError(
                f"Unsupported problem file version {version!r}; this app supports version {DOCUMENT_VERSION}."
            )
        equations = _dimension(
            value["equation_count"], "equation_count", MIN_EQUATIONS, MAX_EQUATIONS
        )
        variables = _dimension(
            value["variable_count"], "variable_count", MIN_VARIABLES, MAX_VARIABLES
        )
        cells = value["cells"]
        if not isinstance(cells, list):
            raise ProblemDocumentError("cells must be a list of rows.")
        if any(not isinstance(row, list) for row in cells):
            raise ProblemDocumentError("Each cells row must be a list.")
        return cls(equations, variables, tuple(tuple(row) for row in cells))

    def to_mapping(self) -> dict[str, object]:
        return {
            "format": DOCUMENT_FORMAT,
            "version": DOCUMENT_VERSION,
            "equation_count": self.equation_count,
            "variable_count": self.variable_count,
            "cells": [list(row) for row in self.cells],
        }

    def to_json(self) -> str:
        """Encode a readable UTF-8 JSON document with a trailing newline."""

        try:
            data = json.dumps(self.to_mapping(), ensure_ascii=False, indent=2) + "\n"
            encoded = data.encode("utf-8", errors="strict")
        except (UnicodeError, ValueError) as error:
            raise ProblemDocumentError(f"Problem file cannot be encoded as UTF-8: {error}") from None
        if len(encoded) > MAX_DOCUMENT_BYTES:
            raise ProblemDocumentError(
                f"Problem file exceeds the {MAX_DOCUMENT_BYTES // 1024} KiB size limit."
            )
        return data


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ProblemDocumentError(f"Duplicate JSON field {key!r} is not allowed.")
        result[key] = value
    return result


def parse_problem_document(data: str | bytes | bytearray) -> ProblemDocument:
    """Parse and validate a complete version 1 JSON document before use."""

    if isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
        if len(raw) > MAX_DOCUMENT_BYTES:
            raise ProblemDocumentError("Problem file exceeds the 1 MiB size limit.")
        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise ProblemDocumentError(f"Problem file is not valid UTF-8: {error}.") from None
    elif isinstance(data, str):
        try:
            raw = data.encode("utf-8", errors="strict")
        except UnicodeEncodeError as error:
            raise ProblemDocumentError(f"Problem file is not valid UTF-8 text: {error}.") from None
        if len(raw) > MAX_DOCUMENT_BYTES:
            raise ProblemDocumentError("Problem file exceeds the 1 MiB size limit.")
        text = data
    else:
        raise TypeError("Problem document data must be str or bytes.")
    try:
        payload = json.loads(text, object_pairs_hook=_reject_duplicate_keys)
    except ProblemDocumentError:
        raise
    except (json.JSONDecodeError, ValueError) as error:
        raise ProblemDocumentError(f"Problem file is not valid JSON: {error}.") from None
    return ProblemDocument.from_mapping(payload)


def encode_problem_document(document: ProblemDocument) -> bytes:
    if not isinstance(document, ProblemDocument):
        raise TypeError("encode_problem_document expects a ProblemDocument.")
    return document.to_json().encode("utf-8")


def load_problem_document(path: str | os.PathLike[str]) -> ProblemDocument:
    """Read at most one MiB and return only after full structural validation."""

    target = Path(path)
    try:
        with target.open("rb") as stream:
            data = stream.read(MAX_DOCUMENT_BYTES + 1)
    except OSError as error:
        raise ProblemDocumentIOError(f"Could not read {target}: {error}") from error
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ProblemDocumentError("Problem file exceeds the 1 MiB size limit.")
    return parse_problem_document(data)


def save_problem_document(
    path: str | os.PathLike[str], document: ProblemDocument
) -> Path:
    """Atomically replace ``path`` after serializing a valid document."""

    target = Path(path)
    payload = encode_problem_document(document)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=f".{target.name}.",
            suffix=".tmp",
            dir=target.parent,
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, target)
        temporary_path = None
    except OSError as error:
        raise ProblemDocumentIOError(f"Could not safely save {target}: {error}") from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except OSError:
                pass
    return target


__all__ = [
    "DOCUMENT_FORMAT",
    "DOCUMENT_VERSION",
    "MAX_CELL_CHARS",
    "MAX_DOCUMENT_BYTES",
    "MAX_EQUATIONS",
    "MAX_VARIABLES",
    "ProblemDocument",
    "ProblemDocumentError",
    "ProblemDocumentIOError",
    "encode_problem_document",
    "load_problem_document",
    "parse_problem_document",
    "save_problem_document",
]
