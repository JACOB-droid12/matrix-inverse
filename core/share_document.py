"""Pure, bounded codec for portable Gaussian Visual Solver session shares.

This module only returns share bytes or a fresh immutable session candidate.
It does not open files, inspect UI state, publish a receipt, or grant the
candidate authority over the currently open session.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
import uuid
from typing import Callable, Literal, TypeAlias

from core.job_control import CancellationToken, JobCancelledError
from core.problem_document import ProblemDocument
from core.session_document import (
    MAX_JSON_VALUE_NODES,
    MAX_NESTING_DEPTH,
    MAX_SESSION_BYTES,
    MAX_STABLE_ID_CHARS,
    LegacySolverOrigin,
    SessionAnchor,
    SessionAttempt,
    SessionBranch,
    SessionDocument,
    SessionDocumentError,
    SessionDraft,
    SessionHistory,
    SessionLessonContext,
    SessionNote,
    SessionOperation,
    SessionPivot,
    SessionPosition,
    SessionRoot,
    SessionBookmark,
    SessionAttemptSubmission,
    SessionEnteredRow,
    SessionStep,
    parse_session_document,
    session_document_to_mapping,
    validate_session_document,
)
from core.session_replay import (
    project_validated_replay,
    validate_all_session_replays,
)


SHARE_FORMAT = "gaussian-visual-solver-sharing"
SHARE_VERSION = 1
MAX_SHARE_BYTES = MAX_SESSION_BYTES

ShareIdKind: TypeAlias = Literal[
    "session", "history", "branch", "step", "bookmark", "note", "attempt"
]
ShareIdFactory: TypeAlias = Callable[[ShareIdKind, str | None], str]

_SHARE_KEYS = (
    "format", "version", "session_id", "title", "draft", "histories",
    "active_position", "bookmarks", "notes", "lesson_context", "attempts",
)
_SHARE_KEY_SET = frozenset(_SHARE_KEYS)
_JSON_WHITESPACE = " \t\r\n"
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)
_HEX = frozenset("0123456789abcdefABCDEF")
_MAX_JSON_INTEGER_CHARS = 128


class ShareDocumentError(ValueError):
    """A portable share is malformed, unsupported, invalid, or over its bounds."""

    def __init__(self, message: object) -> None:
        super().__init__(str(message)[:512])


@dataclass(frozen=True, slots=True)
class ShareInclusion:
    include_operations: bool = True
    include_bookmarks: bool = False
    include_notes: bool = False
    include_learning_context: bool = False
    include_progress: bool = False

    def __post_init__(self) -> None:
        for name in (
            "include_operations", "include_bookmarks", "include_notes",
            "include_learning_context", "include_progress",
        ):
            if type(getattr(self, name)) is not bool:
                raise ShareDocumentError(f"{name} must be an exact boolean value.")


@dataclass(frozen=True, slots=True)
class ShareOmission:
    collection: Literal["bookmarks", "notes", "lesson_context", "attempts"]
    reason: Literal[
        "option_off", "operation_history_not_included", "resume_anchor_not_included",
        "lesson_context_not_included", "lesson_context_mismatch",
    ]
    count: int

    def __post_init__(self) -> None:
        collections = {"bookmarks", "notes", "lesson_context", "attempts"}
        reasons = {
            "option_off", "operation_history_not_included", "resume_anchor_not_included",
            "lesson_context_not_included", "lesson_context_mismatch",
        }
        if type(self.collection) is not str or self.collection not in collections:
            raise ShareDocumentError("Omission collection is unsupported.")
        if type(self.reason) is not str or self.reason not in reasons:
            raise ShareDocumentError("Omission reason is unsupported.")
        if type(self.count) is not int or self.count <= 0:
            raise ShareDocumentError("Omission count must be a positive exact integer.")


@dataclass(frozen=True, slots=True)
class SharePreview:
    history_count: int
    branch_count: int
    operation_count: int
    bookmark_count: int
    note_count: int
    lesson_context_included: bool
    attempt_count: int
    omissions: tuple[ShareOmission, ...]
    active_draft_matches_history: bool | None
    encoded_bytes: int


@dataclass(frozen=True, slots=True)
class _SharePlan:
    encoded: bytes
    preview: SharePreview


def _check(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _check_public_arguments(
    document: object,
    inclusion: object,
    cancellation: object,
) -> tuple[SessionDocument, ShareInclusion, CancellationToken | None]:
    if type(document) is not SessionDocument:
        raise TypeError("Share document must be an exact SessionDocument.")
    if type(inclusion) is not ShareInclusion:
        raise TypeError("inclusion must be an exact ShareInclusion.")
    if cancellation is not None and not isinstance(cancellation, CancellationToken):
        raise TypeError("cancellation must be a CancellationToken or None.")
    for name in (
        "include_operations", "include_bookmarks", "include_notes",
        "include_learning_context", "include_progress",
    ):
        if type(getattr(inclusion, name)) is not bool:
            raise ShareDocumentError(f"{name} must be an exact boolean value.")
    return document, inclusion, cancellation


def _utf8_size(text: str, cancellation: CancellationToken | None, *, limit: int) -> int:
    size = 0
    for index, char in enumerate(text):
        codepoint = ord(char)
        if 0xD800 <= codepoint <= 0xDFFF:
            raise ShareDocumentError("Share text contains an invalid Unicode scalar.")
        if codepoint <= 0x7F:
            size += 1
        elif codepoint <= 0x7FF:
            size += 2
        elif codepoint <= 0xFFFF:
            size += 3
        else:
            size += 4
        if size > limit:
            raise ShareDocumentError(f"Share exceeds the {limit}-byte limit.")
        if (index & 0xFFF) == 0xFFF:
            _check(cancellation)
    _check(cancellation)
    return size


def _scan_json(text: str, cancellation: CancellationToken | None) -> None:
    """Validate JSON syntax and count original value nodes before json.loads."""

    length = len(text)
    index = 0
    nodes = 0
    last_cancel_check = -4096

    def periodic_check(position: int) -> None:
        nonlocal last_cancel_check
        if position - last_cancel_check >= 4096:
            _check(cancellation)
            last_cancel_check = position

    def skip_space(position: int) -> int:
        while position < length and text[position] in _JSON_WHITESPACE:
            position += 1
        periodic_check(position)
        return position

    def scan_string(position: int) -> int:
        if position >= length or text[position] != '"':
            raise ShareDocumentError("Share JSON object keys and text values must be quoted strings.")
        position += 1
        while position < length:
            periodic_check(position)
            char = text[position]
            if char == '"':
                return position + 1
            codepoint = ord(char)
            if codepoint < 0x20:
                raise ShareDocumentError("Share JSON contains an unescaped control character.")
            if char != "\\":
                position += 1
                continue
            position += 1
            if position >= length:
                raise ShareDocumentError("Share JSON ends inside a string escape.")
            escape = text[position]
            if escape in '"\\/bfnrt':
                position += 1
                continue
            if escape != "u" or position + 4 >= length:
                raise ShareDocumentError("Share JSON contains an invalid string escape.")
            digits = text[position + 1 : position + 5]
            if len(digits) != 4 or any(digit not in _HEX for digit in digits):
                raise ShareDocumentError("Share JSON contains an invalid Unicode escape.")
            position += 5
        raise ShareDocumentError("Share JSON contains an unterminated string.")

    def scan_number(position: int) -> int:
        start = position
        if position < length and text[position] == "-":
            position += 1
        if position >= length:
            raise ShareDocumentError("Share JSON contains an incomplete number.")
        if text[position] == "0":
            position += 1
            if position < length and text[position].isdigit():
                raise ShareDocumentError("Share JSON numbers may not have leading zeroes.")
        elif "1" <= text[position] <= "9":
            position += 1
            while position < length and "0" <= text[position] <= "9":
                position += 1
                periodic_check(position)
        else:
            raise ShareDocumentError("Share JSON contains an invalid number.")
        if position < length and text[position] == ".":
            position += 1
            fraction_start = position
            while position < length and "0" <= text[position] <= "9":
                position += 1
                periodic_check(position)
            if position == fraction_start:
                raise ShareDocumentError("Share JSON contains an incomplete decimal number.")
        if position < length and text[position] in "eE":
            position += 1
            if position < length and text[position] in "+-":
                position += 1
            exponent_start = position
            while position < length and "0" <= text[position] <= "9":
                position += 1
                periodic_check(position)
            if position == exponent_start:
                raise ShareDocumentError("Share JSON contains an incomplete exponent.")
        if position == start:
            raise ShareDocumentError("Share JSON contains an invalid number.")
        return position

    def scan_value(position: int, container_depth: int) -> int:
        nonlocal nodes
        nodes += 1
        if nodes > MAX_JSON_VALUE_NODES:
            raise ShareDocumentError(f"Share JSON exceeds the {MAX_JSON_VALUE_NODES}-node limit.")
        position = skip_space(position)
        if position >= length:
            raise ShareDocumentError("Share JSON ends before a value is complete.")
        char = text[position]
        if char == '"':
            return scan_string(position)
        if char == "{":
            if container_depth + 1 > MAX_NESTING_DEPTH:
                raise ShareDocumentError(f"Share JSON exceeds the {MAX_NESTING_DEPTH}-level nesting limit.")
            position = skip_space(position + 1)
            if position < length and text[position] == "}":
                return position + 1
            while True:
                position = scan_string(position)
                position = skip_space(position)
                if position >= length or text[position] != ":":
                    raise ShareDocumentError("Share JSON object key must be followed by a colon.")
                position = scan_value(position + 1, container_depth + 1)
                position = skip_space(position)
                if position < length and text[position] == "}":
                    return position + 1
                if position >= length or text[position] != ",":
                    raise ShareDocumentError("Share JSON object fields must be separated by commas.")
                position = skip_space(position + 1)
        if char == "[":
            if container_depth + 1 > MAX_NESTING_DEPTH:
                raise ShareDocumentError(f"Share JSON exceeds the {MAX_NESTING_DEPTH}-level nesting limit.")
            position = skip_space(position + 1)
            if position < length and text[position] == "]":
                return position + 1
            while True:
                position = scan_value(position, container_depth + 1)
                position = skip_space(position)
                if position < length and text[position] == "]":
                    return position + 1
                if position >= length or text[position] != ",":
                    raise ShareDocumentError("Share JSON array values must be separated by commas.")
                position = skip_space(position + 1)
        if char in "-0123456789":
            return scan_number(position)
        for literal in ("true", "false", "null"):
            if text.startswith(literal, position):
                return position + len(literal)
        raise ShareDocumentError("Share JSON contains an invalid value.")

    _check(cancellation)
    index = skip_space(index)
    if index >= length:
        raise ShareDocumentError("Share is empty.")
    index = scan_value(index, 0)
    index = skip_space(index)
    if index != length:
        raise ShareDocumentError("Share JSON has trailing or malformed data.")
    _check(cancellation)


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ShareDocumentError(f"Duplicate JSON key {key!r} is not allowed.")
        result[key] = value
    return result


def _reject_constant(value: str) -> object:
    raise ShareDocumentError(f"Non-finite JSON number {value} is not allowed.")


def _parse_int(token: str) -> int:
    digits = token[1:] if token.startswith("-") else token
    if len(digits) > _MAX_JSON_INTEGER_CHARS:
        raise ShareDocumentError("Share JSON integer exceeds its supported formatting bound.")
    try:
        return int(token)
    except ValueError as error:
        raise ShareDocumentError(f"Share JSON integer is invalid: {error}") from error


def _parse_float(token: str) -> float:
    try:
        value = float(token)
    except (ValueError, OverflowError) as error:
        raise ShareDocumentError(f"Share JSON number is invalid: {error}") from error
    if not math.isfinite(value):
        raise ShareDocumentError("Share JSON numbers must be finite.")
    return value


def _validate_json_unicode(value: object, cancellation: CancellationToken | None) -> None:
    stack = [value]
    visited = 0
    while stack:
        current = stack.pop()
        visited += 1
        if (visited & 0x3FF) == 0:
            _check(cancellation)
        if type(current) is str:
            for index, char in enumerate(current):
                codepoint = ord(char)
                if 0xD800 <= codepoint <= 0xDFFF:
                    raise ShareDocumentError("Share JSON contains an invalid Unicode scalar.")
                if (index & 0xFFF) == 0xFFF:
                    _check(cancellation)
        elif type(current) is dict:
            for key, item in current.items():
                stack.append(key)
                stack.append(item)
        elif type(current) is list:
            stack.extend(current)
    _check(cancellation)


def _bounded_json_bytes(value: object, cancellation: CancellationToken | None) -> bytes:
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    chunks: list[bytes] = []
    total_bytes = 0
    try:
        for text_chunk in encoder.iterencode(value):
            _check(cancellation)
            encoded_chunk = text_chunk.encode("utf-8", errors="strict")
            total_bytes += len(encoded_chunk)
            if total_bytes > MAX_SHARE_BYTES:
                raise ShareDocumentError(f"Share exceeds the {MAX_SHARE_BYTES}-byte limit.")
            chunks.append(encoded_chunk)
    except ShareDocumentError:
        raise
    except (UnicodeError, ValueError, TypeError, OverflowError) as error:
        raise ShareDocumentError(f"Share cannot be encoded: {error}") from error
    _check(cancellation)
    return b"".join(chunks)


def _position_key(position: SessionPosition) -> tuple[str, str, str | None]:
    return position.history_id, position.branch_id, position.step_id


def _validate_exact_record_graph(document: SessionDocument) -> None:
    """Keep ordinary public subclass constructors from bypassing record checks."""

    def exact(value: object, expected: type[object], label: str) -> None:
        if type(value) is not expected:
            raise ShareDocumentError(f"Source {label} must be an exact {expected.__name__} record.")

    def exact_position(value: SessionPosition | None, label: str) -> None:
        if value is not None:
            exact(value, SessionPosition, label)

    exact(document, SessionDocument, "document")
    exact(document.draft, SessionDraft, "draft")
    exact(document.draft.input, ProblemDocument, "draft input")
    if type(document.draft.input.equation_count) is not int or type(document.draft.input.variable_count) is not int:
        raise ShareDocumentError("Source problem dimensions must be exact integers.")
    if type(document.draft.input.cells) is not tuple or any(type(row) is not tuple for row in document.draft.input.cells):
        raise ShareDocumentError("Source problem cells must use the accepted immutable row shape.")
    if any(type(cell) is not str for row in document.draft.input.cells for cell in row):
        raise ShareDocumentError("Source problem cells must be exact text values.")
    if type(document.histories) is not tuple:
        raise ShareDocumentError("Source histories must use the accepted immutable sequence shape.")
    exact_position(document.active_position, "active position")
    for history in document.histories:
        exact(history, SessionHistory, "history")
        exact(history.root, SessionRoot, "history root")
        exact(history.root.input, ProblemDocument, "committed root input")
        if type(history.root.input.equation_count) is not int or type(history.root.input.variable_count) is not int:
            raise ShareDocumentError("Source problem dimensions must be exact integers.")
        if type(history.root.input.cells) is not tuple or any(type(row) is not tuple for row in history.root.input.cells):
            raise ShareDocumentError("Source problem cells must use the accepted immutable row shape.")
        if any(type(cell) is not str for row in history.root.input.cells for cell in row):
            raise ShareDocumentError("Source problem cells must be exact text values.")
        if type(history.branches) is not tuple:
            raise ShareDocumentError("Source branches must use the accepted immutable sequence shape.")
        for branch in history.branches:
            exact(branch, SessionBranch, "branch")
            if branch.anchor is not None:
                exact(branch.anchor, SessionAnchor, "branch anchor")
            if type(branch.steps) is not tuple:
                raise ShareDocumentError("Source steps must use the accepted immutable sequence shape.")
            for step in branch.steps:
                exact(step, SessionStep, "step")
                exact(step.operation, SessionOperation, "step operation")
                if step.pivot is not None:
                    exact(step.pivot, SessionPivot, "step pivot")
                if isinstance(step.origin, LegacySolverOrigin):
                    exact(step.origin, LegacySolverOrigin, "solver origin")
                if type(step.certified_zero_columns) is not tuple:
                    raise ShareDocumentError("Source certified columns must use the accepted immutable sequence shape.")
    if type(document.bookmarks) is not tuple or type(document.notes) is not tuple or type(document.attempts) is not tuple:
        raise ShareDocumentError("Source annotations and attempts must use accepted immutable sequence shapes.")
    for item in document.bookmarks:
        exact(item, SessionBookmark, "bookmark")
        exact(item.position, SessionPosition, "bookmark position")
    for item in document.notes:
        exact(item, SessionNote, "note")
        exact(item.position, SessionPosition, "note position")
    if document.lesson_context is not None:
        exact(document.lesson_context, SessionLessonContext, "lesson context")
        exact_position(document.lesson_context.resume_position, "lesson resume position")
    for item in document.attempts:
        exact(item, SessionAttempt, "attempt")
        exact(item.position, SessionPosition, "attempt position")
        exact(item.submission, SessionAttemptSubmission, "attempt submission")
        if type(item.entered_rows) is not tuple or type(item.hints_used) is not tuple:
            raise ShareDocumentError("Source attempt data must use accepted immutable sequence shapes.")
        for row in item.entered_rows:
            exact(row, SessionEnteredRow, "entered row")
            if type(row.cells) is not tuple or any(type(cell) is not str for cell in row.cells):
                raise ShareDocumentError("Source entered cells must be exact text values in an immutable row.")


def _share_plan(
    document: SessionDocument,
    inclusion: ShareInclusion,
    cancellation: CancellationToken | None,
) -> _SharePlan:
    _check(cancellation)
    try:
        validate_session_document(document)
        _validate_exact_record_graph(document)
        validated = validate_all_session_replays(document, cancellation=cancellation)
        _check(cancellation)
        mapping = session_document_to_mapping(document)
    except JobCancelledError:
        raise
    except ShareDocumentError:
        raise
    except (SessionDocumentError, TypeError, ValueError, ArithmeticError, OverflowError) as error:
        raise ShareDocumentError(f"Source session is invalid: {error}") from error

    omitted: dict[tuple[str, str], int] = {}

    def omit(collection: str, reason: str, count: int = 1) -> None:
        if count:
            key = (collection, reason)
            omitted[key] = omitted.get(key, 0) + count

    surviving_positions: set[tuple[str, str, str | None]] = set()
    if inclusion.include_operations:
        for history in document.histories:
            _check(cancellation)
            for branch in history.branches:
                _check(cancellation)
                surviving_positions.add((history.history_id, branch.branch_id, None))
                for step in branch.steps:
                    _check(cancellation)
                    surviving_positions.add((history.history_id, branch.branch_id, step.step_id))

    source_bookmarks = mapping["bookmarks"]
    source_notes = mapping["notes"]
    source_context = mapping["lesson_context"]
    source_attempts = mapping["attempts"]

    if not inclusion.include_bookmarks:
        bookmarks: list[object] = []
        omit("bookmarks", "option_off", len(document.bookmarks))
    else:
        bookmarks = []
        for item, wire_item in zip(document.bookmarks, source_bookmarks):
            _check(cancellation)
            if _position_key(item.position) in surviving_positions:
                bookmarks.append(wire_item)
            else:
                omit("bookmarks", "operation_history_not_included")

    if not inclusion.include_notes:
        notes: list[object] = []
        omit("notes", "option_off", len(document.notes))
    else:
        notes = []
        for item, wire_item in zip(document.notes, source_notes):
            _check(cancellation)
            if _position_key(item.position) in surviving_positions:
                notes.append(wire_item)
            else:
                omit("notes", "operation_history_not_included")

    lesson_context_included = False
    if document.lesson_context is None:
        lesson_context = None
    elif not inclusion.include_learning_context:
        lesson_context = None
        omit("lesson_context", "option_off")
    elif (
        document.lesson_context.resume_position is not None
        and _position_key(document.lesson_context.resume_position) not in surviving_positions
    ):
        lesson_context = None
        omit("lesson_context", "resume_anchor_not_included")
    else:
        lesson_context = source_context
        lesson_context_included = True

    if not inclusion.include_progress:
        attempts: list[object] = []
        omit("attempts", "option_off", len(document.attempts))
    else:
        attempts = []
        for item, wire_item in zip(document.attempts, source_attempts):
            _check(cancellation)
            if _position_key(item.position) not in surviving_positions:
                omit("attempts", "operation_history_not_included")
            elif not inclusion.include_learning_context or not lesson_context_included or document.lesson_context is None:
                omit("attempts", "lesson_context_not_included")
            elif (
                item.lesson_id != document.lesson_context.lesson_id
                or item.exercise_id != document.lesson_context.exercise_id
            ):
                omit("attempts", "lesson_context_mismatch")
            else:
                attempts.append(wire_item)

    if inclusion.include_operations:
        histories: list[object] = mapping["histories"]
        active_position = mapping["active_position"]
    else:
        histories = []
        active_position = None

    # This top-level projection deliberately names every allowed key. A future
    # SessionDocument field therefore cannot drift into the portable format.
    wire: dict[str, object] = {
        "format": SHARE_FORMAT,
        "version": SHARE_VERSION,
        "session_id": document.session_id,
        "title": document.title,
        "draft": mapping["draft"],
        "histories": histories,
        "active_position": active_position,
        "bookmarks": bookmarks,
        "notes": notes,
        "lesson_context": lesson_context,
        "attempts": attempts,
    }
    _validate_json_unicode(wire, cancellation)
    encoded = _bounded_json_bytes(wire, cancellation)

    try:
        draft_matches: bool | None = None
        if document.active_position is not None:
            draft_matches = project_validated_replay(
                validated, document.active_position, cancellation=cancellation
            ).draft_matches
    except JobCancelledError:
        raise
    except (SessionDocumentError, TypeError, ValueError, ArithmeticError, OverflowError) as error:
        raise ShareDocumentError(f"Could not project the validated active history: {error}") from error

    omissions = tuple(ShareOmission(collection, reason, count) for (collection, reason), count in omitted.items())
    history_count = 0
    branch_count = 0
    operation_count = 0
    if inclusion.include_operations:
        history_count = len(histories)
        for history in document.histories:
            _check(cancellation)
            branch_count += len(history.branches)
            for branch in history.branches:
                _check(cancellation)
                operation_count += len(branch.steps)
    preview = SharePreview(
        history_count=history_count,
        branch_count=branch_count,
        operation_count=operation_count,
        bookmark_count=len(bookmarks),
        note_count=len(notes),
        lesson_context_included=lesson_context_included,
        attempt_count=len(attempts),
        omissions=omissions,
        active_draft_matches_history=draft_matches,
        encoded_bytes=len(encoded),
    )
    return _SharePlan(encoded, preview)


def preview_share_document(
    document: SessionDocument,
    inclusion: ShareInclusion = ShareInclusion(),
    *,
    cancellation: CancellationToken | None = None,
) -> SharePreview:
    """Return the exact inclusion counts, omission reasons, and share byte size.

    Attempt omissions use this precedence: progress disabled, operation
    position absent, required lesson context absent, then lesson/exercise
    mismatch. Each source attempt is assigned to at most one omission group.
    """

    source, options, token = _check_public_arguments(document, inclusion, cancellation)
    return _share_plan(source, options, token).preview


def encode_share_document(
    document: SessionDocument,
    inclusion: ShareInclusion = ShareInclusion(),
    *,
    cancellation: CancellationToken | None = None,
) -> bytes:
    """Encode a validated session using the explicit version-1 share allowlist."""

    source, options, token = _check_public_arguments(document, inclusion, cancellation)
    return _share_plan(source, options, token).encoded


def _share_input_text(data: object, cancellation: CancellationToken | None) -> str:
    _check(cancellation)
    if type(data) is bytes:
        if len(data) > MAX_SHARE_BYTES:
            raise ShareDocumentError(f"Share exceeds the {MAX_SHARE_BYTES}-byte limit.")
        try:
            text = data.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise ShareDocumentError(f"Share is not valid UTF-8: {error}") from error
    elif type(data) is str:
        if len(data) > MAX_SHARE_BYTES:
            raise ShareDocumentError(f"Share exceeds the {MAX_SHARE_BYTES}-byte limit.")
        _utf8_size(data, cancellation, limit=MAX_SHARE_BYTES)
        text = data
    else:
        raise TypeError("Share input must be exact UTF-8 bytes or text.")
    _check(cancellation)
    return text


def _parse_share_source(data: object, cancellation: CancellationToken | None) -> SessionDocument:
    text = _share_input_text(data, cancellation)
    _scan_json(text, cancellation)
    try:
        payload = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
            parse_int=_parse_int,
            parse_float=_parse_float,
        )
    except ShareDocumentError:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError, OverflowError) as error:
        raise ShareDocumentError(f"Share JSON is invalid: {error}") from error
    _validate_json_unicode(payload, cancellation)
    if type(payload) is not dict:
        raise ShareDocumentError("Share must contain one top-level object.")
    fields = set(payload)
    if fields != _SHARE_KEY_SET:
        missing = sorted(_SHARE_KEY_SET - fields)
        unknown = sorted(str(item) for item in fields - _SHARE_KEY_SET)
        parts: list[str] = []
        if missing:
            parts.append("missing " + ", ".join(missing))
        if unknown:
            parts.append("unknown " + ", ".join(unknown))
        raise ShareDocumentError("Invalid share fields: " + "; ".join(parts) + ".")
    if type(payload["format"]) is not str or payload["format"] != SHARE_FORMAT:
        raise ShareDocumentError("Unsupported share document format.")
    if type(payload["version"]) is not int or payload["version"] != SHARE_VERSION:
        raise ShareDocumentError(f"Unsupported share version {payload['version']!r}.")

    # Do not forward the parsed object blindly: build exactly the accepted
    # session-v1 envelope and alter only its format discriminator.
    session_wire: dict[str, object] = {key: payload[key] for key in _SHARE_KEYS}
    session_wire["format"] = "gaussian-visual-solver-session"
    canonical = _bounded_json_bytes(session_wire, cancellation)
    try:
        return parse_session_document(canonical)
    except JobCancelledError:
        raise
    except (SessionDocumentError, TypeError, ValueError, ArithmeticError, OverflowError) as error:
        raise ShareDocumentError(f"Shared session is invalid: {error}") from error


def _defined_ids(document: SessionDocument, cancellation: CancellationToken | None) -> set[str]:
    result = {document.session_id}
    for history in document.histories:
        _check(cancellation)
        result.add(history.history_id)
        for branch in history.branches:
            _check(cancellation)
            result.add(branch.branch_id)
            for step in branch.steps:
                _check(cancellation)
                result.add(step.step_id)
    for item in document.bookmarks:
        _check(cancellation)
        result.add(item.bookmark_id)
    for item in document.notes:
        _check(cancellation)
        result.add(item.note_id)
    for item in document.attempts:
        _check(cancellation)
        result.add(item.attempt_id)
    return result


def _new_id_factory(id_factory: ShareIdFactory | None) -> ShareIdFactory:
    if id_factory is not None:
        if not callable(id_factory):
            raise TypeError("id_factory must be callable or None.")
        return id_factory

    def create(kind: ShareIdKind, new_session_id: str | None) -> str:
        if kind == "session":
            return uuid.uuid4().hex
        assert new_session_id is not None
        return f"{new_session_id}:{kind}:{uuid.uuid4().hex}"

    return create


def _rekey_document(
    source: SessionDocument,
    id_factory: ShareIdFactory,
    cancellation: CancellationToken | None,
) -> SessionDocument:
    source_ids = _defined_ids(source, cancellation)
    generated_ids: set[str] = set()
    id_map: dict[str, str] = {}

    def create_id(kind: ShareIdKind, old_id: str | None, new_session_id: str | None) -> str:
        _check(cancellation)
        try:
            value = id_factory(kind, new_session_id)
        except JobCancelledError:
            raise
        except TypeError:
            raise
        except Exception as error:
            raise ShareDocumentError(f"ID factory failed for {kind}: {error}") from error
        if type(value) is not str or len(value) > MAX_STABLE_ID_CHARS or _ID_RE.fullmatch(value) is None:
            raise ShareDocumentError(f"ID factory returned an invalid stable {kind} ID.")
        if value in source_ids or value in generated_ids:
            raise ShareDocumentError(f"ID factory returned a colliding {kind} ID.")
        if kind != "session":
            prefix = f"{new_session_id}:{kind}:"
            if not value.startswith(prefix):
                raise ShareDocumentError(f"Child {kind} IDs must start with {prefix!r}.")
        generated_ids.add(value)
        if old_id is not None:
            id_map[old_id] = value
        _check(cancellation)
        return value

    new_session_id = create_id("session", source.session_id, None)
    for history in source.histories:
        _check(cancellation)
        create_id("history", history.history_id, new_session_id)
        for branch in history.branches:
            _check(cancellation)
            create_id("branch", branch.branch_id, new_session_id)
            for step in branch.steps:
                _check(cancellation)
                create_id("step", step.step_id, new_session_id)
    for bookmark in source.bookmarks:
        _check(cancellation)
        create_id("bookmark", bookmark.bookmark_id, new_session_id)
    for note in source.notes:
        _check(cancellation)
        create_id("note", note.note_id, new_session_id)
    for attempt in source.attempts:
        _check(cancellation)
        create_id("attempt", attempt.attempt_id, new_session_id)

    def position(value: SessionPosition | None) -> SessionPosition | None:
        _check(cancellation)
        if value is None:
            return None
        return SessionPosition(
            id_map[value.history_id],
            id_map[value.branch_id],
            None if value.step_id is None else id_map[value.step_id],
        )

    histories: list[SessionHistory] = []
    for history in source.histories:
        _check(cancellation)
        root = SessionRoot(id_map[history.root.branch_id], history.root.mode, history.root.input)
        branches: list[SessionBranch] = []
        for branch in history.branches:
            _check(cancellation)
            anchor = None if branch.anchor is None else SessionAnchor(
                id_map[branch.anchor.branch_id],
                None if branch.anchor.step_id is None else id_map[branch.anchor.step_id],
            )
            steps: list[SessionStep] = []
            for step in branch.steps:
                _check(cancellation)
                steps.append(SessionStep(
                    id_map[step.step_id], step.operation, step.pivot, step.origin,
                    step.forced_zero_column, step.certified_zero_columns,
                ))
            branches.append(SessionBranch(id_map[branch.branch_id], branch.name, anchor, tuple(steps)))
        histories.append(SessionHistory(id_map[history.history_id], root, tuple(branches)))

    bookmarks = tuple(
        SessionBookmark(id_map[item.bookmark_id], item.label, position(item.position))  # type: ignore[arg-type]
        for item in source.bookmarks
    )
    notes = tuple(
        SessionNote(id_map[item.note_id], item.text, position(item.position))  # type: ignore[arg-type]
        for item in source.notes
    )
    lesson_context = None
    if source.lesson_context is not None:
        lesson_context = SessionLessonContext(
            source.lesson_context.lesson_id,
            source.lesson_context.exercise_id,
            source.lesson_context.activity,
            source.lesson_context.progress,
            position(source.lesson_context.resume_position),
        )
    attempts = tuple(
        SessionAttempt(
            id_map[item.attempt_id], item.lesson_id, item.exercise_id,
            position(item.position), item.submission, item.entered_rows, item.hints_used,  # type: ignore[arg-type]
        )
        for item in source.attempts
    )
    _check(cancellation)
    try:
        return SessionDocument(
            new_session_id, source.title, SessionDraft(source.draft.mode, source.draft.input),
            tuple(histories), position(source.active_position), bookmarks, notes,
            lesson_context, attempts,
        )
    except JobCancelledError:
        raise
    except (SessionDocumentError, TypeError, ValueError, ArithmeticError, OverflowError) as error:
        raise ShareDocumentError(f"Rekeyed share is invalid: {error}") from error


def import_share_document(
    data: bytes | str,
    *,
    id_factory: ShareIdFactory | None = None,
    cancellation: CancellationToken | None = None,
) -> SessionDocument:
    """Strictly parse a share and return a fully replay-validated fresh document."""

    if type(data) is not bytes and type(data) is not str:
        raise TypeError("Share input must be exact UTF-8 bytes or text.")
    if id_factory is not None and not callable(id_factory):
        raise TypeError("id_factory must be callable or None.")
    if cancellation is not None and not isinstance(cancellation, CancellationToken):
        raise TypeError("cancellation must be a CancellationToken or None.")
    factory = _new_id_factory(id_factory)
    _check(cancellation)
    source = _parse_share_source(data, cancellation)
    _check(cancellation)
    try:
        candidate = _rekey_document(source, factory, cancellation)
    except JobCancelledError:
        raise
    except ShareDocumentError:
        raise
    except (SessionDocumentError, ValueError, ArithmeticError, OverflowError) as error:
        raise ShareDocumentError(f"Could not rekey imported share: {error}") from error
    try:
        validate_all_session_replays(candidate, cancellation=cancellation)
    except JobCancelledError:
        raise
    except (SessionDocumentError, TypeError, ValueError, ArithmeticError, OverflowError) as error:
        raise ShareDocumentError(f"Imported share failed full-history validation: {error}") from error
    _check(cancellation)
    return candidate


__all__ = [
    "MAX_SHARE_BYTES", "SHARE_FORMAT", "SHARE_VERSION", "ShareDocumentError",
    "ShareIdKind", "ShareIdFactory", "ShareInclusion", "ShareOmission", "SharePreview",
    "preview_share_document", "encode_share_document", "import_share_document",
]
