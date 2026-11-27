"""Bounded, Qt-free file I/O for complete learning sessions and legacy inputs.

The codec and replay modules own wire and arithmetic truth. This module only
routes bounded file contents through their public APIs and publishes complete
session bytes through one same-directory atomic filesystem operation.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import uuid
import weakref
from typing import BinaryIO, Literal, TypeAlias

from core.job_control import CancellationToken
from core.problem_document import (
    MAX_DOCUMENT_BYTES,
    ProblemDocument,
    parse_problem_document,
)
from core.session_document import (
    ArithmeticMode,
    MAX_JSON_VALUE_NODES,
    MAX_NESTING_DEPTH,
    MAX_SESSION_BYTES,
    SessionDocument,
    SessionDocumentError,
    parse_session_document,
    serialize_session_document,
)
from core.session_replay import ValidatedSessionReplay, validate_all_session_replays


DEFAULT_LEGACY_MODE: ArithmeticMode = "exact"
_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)
_JSON_WHITESPACE = " \t\r\n"
_RECEIPT_ISSUE_SEAL = object()


class SessionStoreError(ValueError):
    """A bounded learning-file request is invalid or cannot be trusted."""


class SessionStoreFormatError(SessionStoreError):
    """The input is not valid JSON with a supported top-level format."""


class SessionStoreLimitError(SessionStoreError):
    """A file exceeds a public byte, nesting, or JSON-value bound."""


class SessionStoreAuthorityError(SessionStoreError):
    """A save receipt was not issued for the exact request being verified."""


class SessionStoreIOError(OSError):
    """A learning file could not be safely read or published."""


@dataclass(frozen=True, slots=True)
class LoadedSessionFile:
    """Immutable session candidate with replay validation tied to its document."""

    path: Path | None
    document: SessionDocument
    replay_validation: ValidatedSessionReplay
    mode_source: Literal["stored"] = field(default="stored", init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.document, SessionDocument):
            raise TypeError("A loaded session needs a validated SessionDocument.")
        if not isinstance(self.replay_validation, ValidatedSessionReplay):
            raise TypeError("A loaded session needs a validated replay result.")
        if self.replay_validation.document is not self.document:
            raise SessionStoreError("Replay validation must belong to this exact session document.")
        _validate_result_path(self.path)


@dataclass(frozen=True, slots=True)
class LoadedLegacyProblemFile:
    """Raw legacy problem cells plus the explicit mode chosen by the caller."""

    path: Path | None
    document: ProblemDocument
    mode: ArithmeticMode
    disclosure: str
    mode_source: Literal["caller_default"] = field(default="caller_default", init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.document, ProblemDocument):
            raise TypeError("A legacy result needs a validated ProblemDocument.")
        _validate_mode(self.mode)
        if type(self.disclosure) is not str or not self.disclosure.strip():
            raise SessionStoreError("A legacy mode choice must be disclosed to the user.")
        _validate_result_path(self.path)


LoadedLearningFile: TypeAlias = LoadedSessionFile | LoadedLegacyProblemFile


def _validate_mode(mode: object) -> ArithmeticMode:
    if type(mode) is not str or mode not in {"exact", "approximate"}:
        raise ValueError("Arithmetic mode must be exactly 'exact' or 'approximate'.")
    return mode  # type: ignore[return-value]


def _validate_result_path(path: object) -> None:
    if path is not None and (not isinstance(path, Path) or not path.is_absolute()):
        raise TypeError("Load-result provenance must be an absolute Path or None.")


def _check(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _scan_string(text: str, position: int) -> int:
    """Skip a JSON string without decoding escapes; json.loads checks syntax."""

    position += 1
    length = len(text)
    while position < length:
        char = text[position]
        if char == '"':
            return position + 1
        if char == "\\":
            position += 2
        else:
            position += 1
    return length


def _preflight_json_bounds(text: str) -> None:
    """Bound nesting and value count before handing text to recursive JSON code."""

    length = len(text)
    position = 0
    value_nodes = 0
    # Each frame is ["object"|"array", expected-token-state]. Object keys
    # are strings but are not JSON values, matching the session wire bound.
    stack: list[list[str]] = []

    def skip_space(index: int) -> int:
        while index < length and text[index] in _JSON_WHITESPACE:
            index += 1
        return index

    def begin_value(index: int) -> tuple[int, bool]:
        nonlocal value_nodes
        if index >= length:
            return index, False
        value_nodes += 1
        if value_nodes > MAX_JSON_VALUE_NODES:
            raise SessionStoreLimitError(
                f"JSON exceeds the {MAX_JSON_VALUE_NODES}-value limit."
            )
        char = text[index]
        if char == "{":
            if len(stack) + 1 > MAX_NESTING_DEPTH:
                raise SessionStoreLimitError(
                    f"JSON exceeds the {MAX_NESTING_DEPTH}-level nesting limit."
                )
            stack.append(["object", "key_or_end"])
            return index + 1, True
        if char == "[":
            if len(stack) + 1 > MAX_NESTING_DEPTH:
                raise SessionStoreLimitError(
                    f"JSON exceeds the {MAX_NESTING_DEPTH}-level nesting limit."
                )
            stack.append(["array", "value_or_end"])
            return index + 1, True
        if char == '"':
            return _scan_string(text, index), False
        while index < length and text[index] not in _JSON_WHITESPACE + ",]}:":
            index += 1
        return index, False

    position = skip_space(position)
    if position >= length:
        raise SessionStoreFormatError("Learning file is empty.")
    position, _ = begin_value(position)
    while stack:
        position = skip_space(position)
        if position >= length:
            break
        kind, state = stack[-1]
        char = text[position]
        if kind == "object":
            if state == "key_or_end":
                if char == "}":
                    stack.pop()
                    position += 1
                elif char == '"':
                    position = _scan_string(text, position)
                    stack[-1][1] = "colon"
                else:
                    break
            elif state == "colon":
                if char != ":":
                    break
                stack[-1][1] = "value"
                position += 1
            elif state == "value":
                stack[-1][1] = "comma_or_end"
                position, _ = begin_value(position)
            else:
                if char == ",":
                    stack[-1][1] = "key_or_end"
                    position += 1
                elif char == "}":
                    stack.pop()
                    position += 1
                else:
                    break
        elif state in {"value_or_end", "value"}:
            if state == "value_or_end" and char == "]":
                stack.pop()
                position += 1
            else:
                stack[-1][1] = "comma_or_end"
                position, _ = begin_value(position)
        elif char == ",":
            stack[-1][1] = "value"
            position += 1
        elif char == "]":
            stack.pop()
            position += 1
        else:
            break

    # Syntax and trailing-data diagnostics belong to the standard decoder.
    # This pass only enforces resource bounds; json.loads runs next in all cases
    # that stay within them.


def _reject_duplicate_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise SessionStoreFormatError(f"Duplicate JSON key {key!r} is not allowed.")
        result[key] = value
    return result


def _reject_constant(value: str) -> object:
    raise SessionStoreFormatError(f"Non-finite JSON value {value} is not allowed.")


def _parse_finite_float(value: str) -> float:
    try:
        parsed = float(value)
    except (ValueError, OverflowError):
        raise SessionStoreFormatError("JSON contains an invalid number.") from None
    if not math.isfinite(parsed):
        raise SessionStoreFormatError("JSON numbers must remain finite.")
    return parsed


def _validate_unicode_scalar_string(value: str) -> None:
    """Reject decoded lone surrogates while allowing paired UTF-16 escapes."""

    index = 0
    while index < len(value):
        codepoint = ord(value[index])
        if 0xD800 <= codepoint <= 0xDBFF:
            if index + 1 >= len(value) or not 0xDC00 <= ord(value[index + 1]) <= 0xDFFF:
                raise SessionStoreFormatError(
                    "Decoded JSON strings must contain only Unicode scalar values."
                )
            index += 2
        elif 0xDC00 <= codepoint <= 0xDFFF:
            raise SessionStoreFormatError(
                "Decoded JSON strings must contain only Unicode scalar values."
            )
        else:
            index += 1


def _validate_unicode_scalars(value: dict[str, object]) -> None:
    """Iteratively validate all decoded JSON keys and string values."""

    pending: list[object] = [value]
    while pending:
        item = pending.pop()
        if type(item) is str:
            _validate_unicode_scalar_string(item)
        elif type(item) is dict:
            for key, child in item.items():
                # JSON object keys are strings, including when schema-unknown.
                _validate_unicode_scalar_string(key)
                pending.append(child)
        elif type(item) is list:
            pending.extend(item)


def _routing_mapping(raw: bytes) -> dict[str, object]:
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise SessionStoreFormatError(f"Learning file is not valid UTF-8: {error}") from None
    _preflight_json_bounds(text)
    try:
        value = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_constant,
            parse_float=_parse_finite_float,
        )
    except SessionStoreError:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError, OverflowError) as error:
        raise SessionStoreFormatError(f"Learning file is not valid JSON: {error}") from None
    if type(value) is not dict:
        raise SessionStoreFormatError("Learning file must be a JSON object.")
    _validate_unicode_scalars(value)
    return value


def _legacy_disclosure(mode: ArithmeticMode) -> str:
    label = "Exact" if mode == "exact" else "Approximate"
    return (
        "This input-only file does not record arithmetic mode; "
        f"it is being opened in {label} mode using the caller's default."
    )


def validate_session_candidate(
    document: SessionDocument,
    *,
    path: Path | None = None,
    cancellation: CancellationToken | None = None,
) -> LoadedSessionFile:
    """Validate every stored branch and return a pathless or explicit candidate."""

    if not isinstance(document, SessionDocument):
        raise TypeError("Session validation requires a SessionDocument.")
    _validate_result_path(path)
    _check(cancellation)
    replay_validation = validate_all_session_replays(document, cancellation=cancellation)
    _check(cancellation)
    return LoadedSessionFile(path, document, replay_validation)


def parse_learning_file_bytes(
    raw: bytes,
    *,
    legacy_mode: ArithmeticMode = DEFAULT_LEGACY_MODE,
    cancellation: CancellationToken | None = None,
) -> LoadedLearningFile:
    """Parse bounded bytes by their validated format, never by a filename."""

    if type(raw) is not bytes:
        raise TypeError("Learning-file input must be immutable bytes.")
    mode = _validate_mode(legacy_mode)
    if len(raw) > MAX_SESSION_BYTES:
        raise SessionStoreLimitError(f"Learning file exceeds the {MAX_SESSION_BYTES}-byte limit.")
    _check(cancellation)
    mapping = _routing_mapping(raw)
    file_format = mapping.get("format")
    if type(file_format) is not str:
        raise SessionStoreFormatError("Learning file needs a supported top-level format field.")

    if file_format == "gaussian-visual-solver-session":
        # The public parser is deliberately noncancellable but bounded; check
        # immediately before and after it, then keep replay work cancellable.
        _check(cancellation)
        document = parse_session_document(raw)
        _check(cancellation)
        return validate_session_candidate(document, cancellation=cancellation)

    if file_format == "gaussian-visual-solver":
        if len(raw) > MAX_DOCUMENT_BYTES:
            raise SessionStoreLimitError(
                f"Legacy problem file exceeds the {MAX_DOCUMENT_BYTES}-byte limit."
            )
        _check(cancellation)
        document = parse_problem_document(raw)
        _check(cancellation)
        return LoadedLegacyProblemFile(None, document, mode, _legacy_disclosure(mode))

    raise SessionStoreFormatError(f"Unsupported learning-file format {file_format!r}.")


def _absolute_target(target: str | os.PathLike[str]) -> Path:
    if isinstance(target, bytes):
        raise TypeError("Learning-file paths must be text paths.")
    try:
        raw = os.fspath(target)
    except TypeError:
        raise TypeError("Learning-file target must be a text path.") from None
    if type(raw) is not str or not raw:
        raise ValueError("Learning-file target must be a nonempty text path.")
    return Path(os.path.abspath(os.path.expanduser(raw)))


def _resolved_input_path(path: str | os.PathLike[str]) -> Path:
    target = _absolute_target(path)
    try:
        return target.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise SessionStoreIOError(f"Could not resolve learning file {target}: {error}") from error


def load_learning_file(
    path: str | os.PathLike[str],
    *,
    legacy_mode: ArithmeticMode = DEFAULT_LEGACY_MODE,
    cancellation: CancellationToken | None = None,
) -> LoadedLearningFile:
    """Read at most the complete-session bound, then use the public byte parser."""

    mode = _validate_mode(legacy_mode)
    target = _resolved_input_path(path)
    _check(cancellation)
    try:
        with target.open("rb") as stream:
            raw = stream.read(MAX_SESSION_BYTES + 1)
    except OSError as error:
        raise SessionStoreIOError(f"Could not read learning file {target}: {error}") from error
    _check(cancellation)
    result = parse_learning_file_bytes(raw, legacy_mode=mode, cancellation=cancellation)
    if isinstance(result, LoadedSessionFile):
        return LoadedSessionFile(target, result.document, result.replay_validation)
    return LoadedLegacyProblemFile(target, result.document, result.mode, result.disclosure)


@dataclass(frozen=True, slots=True)
class SessionFileSaveRequest:
    """Immutable captured save intent; target is made absolute at construction."""

    target: Path | str | os.PathLike[str]
    document: SessionDocument
    correlation_id: str
    disposition: Literal["replace", "create_only"]

    def __post_init__(self) -> None:
        object.__setattr__(self, "target", _absolute_target(self.target))
        if not isinstance(self.document, SessionDocument):
            raise TypeError("Session save requests require a SessionDocument.")
        if (
            type(self.correlation_id) is not str
            or _REQUEST_ID_RE.fullmatch(self.correlation_id) is None
        ):
            raise ValueError("Save correlation IDs must be 1–128 stable ASCII characters.")
        if type(self.disposition) is not str or self.disposition not in {"replace", "create_only"}:
            raise ValueError("Save disposition must be replace or create_only.")
        if not self.target.name:
            raise ValueError("A session save target must name a file.")

    @classmethod
    def capture(
        cls,
        target: str | os.PathLike[str],
        document: SessionDocument,
        *,
        correlation_id: str,
        disposition: Literal["replace", "create_only"],
    ) -> SessionFileSaveRequest:
        """Capture the caller's current working directory into the immutable path."""

        return cls(target, document, correlation_id, disposition)


class SessionFileSaveReceipt:
    """Immutable, store-issued evidence that one exact request was published."""

    __slots__ = (
        "request", "payload_sha256", "byte_count", "committed",
        "late_cancel_requested", "cleanup_warning", "__weakref__",
    )

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise TypeError("Save receipts are issued only after successful atomic publication.")

    @classmethod
    def _issue(
        cls,
        request: SessionFileSaveRequest,
        payload_sha256: str,
        byte_count: int,
        late_cancel_requested: bool,
        cleanup_warning: str | None,
        *,
        _seal: object = None,
    ) -> SessionFileSaveReceipt:
        if _seal is not _RECEIPT_ISSUE_SEAL:
            raise TypeError("Save receipts are issued only by the session file service.")
        receipt = object.__new__(cls)
        object.__setattr__(receipt, "request", request)
        object.__setattr__(receipt, "payload_sha256", payload_sha256)
        object.__setattr__(receipt, "byte_count", byte_count)
        object.__setattr__(receipt, "committed", True)
        object.__setattr__(receipt, "late_cancel_requested", late_cancel_requested)
        object.__setattr__(receipt, "cleanup_warning", cleanup_warning)
        with _RECEIPT_LOCK:
            _RECEIPT_OWNERS[receipt] = request
        return receipt

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("Session file save receipts are immutable.")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("Session file save receipts are immutable.")

    def __copy__(self) -> SessionFileSaveReceipt:
        raise TypeError("Save receipts cannot be copied; verify the issued object.")

    def __deepcopy__(self, _memo: dict[int, object]) -> SessionFileSaveReceipt:
        raise TypeError("Save receipts cannot be copied; verify the issued object.")

    def __reduce_ex__(self, _protocol: int) -> object:
        raise TypeError("Save receipts are process-local and cannot be serialized.")


_RECEIPT_LOCK = threading.RLock()
_RECEIPT_OWNERS: weakref.WeakKeyDictionary[
    SessionFileSaveReceipt, SessionFileSaveRequest
] = weakref.WeakKeyDictionary()


def verify_session_file_save_receipt(
    receipt: object,
    request: SessionFileSaveRequest,
    *,
    document: SessionDocument | None = None,
) -> SessionFileSaveReceipt:
    """Accept only an issued receipt paired with its exact captured request.

    Callers that retain a separate document capture can pass it as ``document``
    to make that association explicit at their acknowledgement boundary.
    """

    if type(receipt) is not SessionFileSaveReceipt:
        raise SessionStoreAuthorityError("Expected an authentic session file save receipt.")
    if type(request) is not SessionFileSaveRequest:
        raise TypeError("Receipt verification requires a SessionFileSaveRequest.")
    if document is not None and type(document) is not SessionDocument:
        raise TypeError("Receipt document verification requires a SessionDocument.")
    with _RECEIPT_LOCK:
        owner = _RECEIPT_OWNERS.get(receipt)
    if owner is not request or receipt.request is not request:
        raise SessionStoreAuthorityError(
            "Receipt is unknown or belongs to a different request object."
        )
    if document is not None and request.document is not document:
        raise SessionStoreAuthorityError("Receipt request belongs to a different document object.")
    return receipt


def _create_temporary_file(target: Path) -> tuple[int, Path]:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    return descriptor, Path(temporary_name)


def _write_payload(stream: BinaryIO, payload: bytes) -> None:
    written = stream.write(payload)
    if written != len(payload):
        raise OSError("Short write while creating the session file.")


def _flush_output(stream: BinaryIO) -> None:
    stream.flush()


def _fsync_output(stream: BinaryIO) -> None:
    os.fsync(stream.fileno())


def _write_flush_fsync(descriptor: int, payload: bytes) -> None:
    try:
        stream = os.fdopen(descriptor, "wb")
    except BaseException:
        # Ownership transfers to fdopen only when it returns a stream.
        try:
            os.close(descriptor)
        except OSError:
            pass
        raise
    with stream:
        _write_payload(stream, payload)
        _flush_output(stream)
        _fsync_output(stream)


def _atomic_replace(temporary: Path, target: Path) -> None:
    os.replace(temporary, target)


def _atomic_create_only(temporary: Path, target: Path) -> None:
    # Same-directory hard-link publication is atomic and cannot replace a name.
    # If the filesystem does not support it, fail safely rather than emulate it
    # with an exists() check followed by an overwriting rename.
    os.link(temporary, target)


def _unlink_owned_temporary(path: Path) -> None:
    path.unlink()


def _cleanup_before_publish(
    temporary: Path | None,
    descriptor: int | None,
    error: BaseException,
) -> None:
    if descriptor is not None:
        try:
            os.close(descriptor)
        except OSError as cleanup_error:
            error.add_note(f"Could not close owned temporary descriptor: {cleanup_error}")
    if temporary is not None:
        try:
            _unlink_owned_temporary(temporary)
        except FileNotFoundError:
            pass
        except OSError as cleanup_error:
            error.add_note(f"Could not remove owned temporary file {temporary}: {cleanup_error}")


def save_session_file(
    request: SessionFileSaveRequest,
    *,
    cancellation: CancellationToken | None = None,
) -> SessionFileSaveReceipt:
    """Replay-validate once, then atomically replace or exclusively create."""

    if type(request) is not SessionFileSaveRequest:
        raise TypeError("Session save requires a captured SessionFileSaveRequest.")
    _check(cancellation)
    payload = serialize_session_document(request.document, cancellation=cancellation)
    # Serialization is cancellable and performs the single all-branch replay.
    # Temp creation/write are still reversible; check again before opening them.
    _check(cancellation)

    temporary: Path | None = None
    descriptor: int | None = None
    committed = False
    cleanup_warning: str | None = None
    try:
        descriptor, temporary = _create_temporary_file(request.target)
        _write_write_descriptor = descriptor
        descriptor = None  # fdopen owns and closes it, including on write errors.
        _write_flush_fsync(_write_write_descriptor, payload)
        _check(cancellation)

        if request.disposition == "replace":
            _atomic_replace(temporary, request.target)
            temporary = None
            committed = True
        else:
            _atomic_create_only(temporary, request.target)
            committed = True
            try:
                _unlink_owned_temporary(temporary)
                temporary = None
            except OSError as error:
                cleanup_warning = (
                    "Session file was created; owned temporary link cleanup is pending: "
                    f"{error}"
                )
    except BaseException as error:
        if not committed:
            _cleanup_before_publish(temporary, descriptor, error)
        if isinstance(error, FileExistsError):
            raise
        if isinstance(error, OSError) and not isinstance(error, SessionStoreIOError):
            raise SessionStoreIOError(
                f"Could not safely publish session file {request.target}: {error}"
            ) from error
        raise

    # Once the atomic name is visible, cancellation is metadata on a successful
    # receipt; it must never convert a committed write into a cancelled error.
    late_cancel_requested = cancellation is not None and cancellation.cancelled
    return SessionFileSaveReceipt._issue(
        request,
        hashlib.sha256(payload).hexdigest(),
        len(payload),
        late_cancel_requested,
        cleanup_warning,
        _seal=_RECEIPT_ISSUE_SEAL,
    )


def prepare_session_clone(
    target: str | os.PathLike[str],
    source: SessionDocument,
    *,
    correlation_id: str,
    new_session_id: str | None = None,
) -> SessionFileSaveRequest:
    """Prepare a full-session clone with a fresh identity and no-clobber write."""

    if not isinstance(source, SessionDocument):
        raise TypeError("Cloning requires a SessionDocument.")
    clone_id = uuid.uuid4().hex if new_session_id is None else new_session_id
    if type(clone_id) is not str or clone_id == source.session_id:
        raise ValueError("A session clone must use a new stable session ID.")
    cloned = replace(source, session_id=clone_id)
    return SessionFileSaveRequest.capture(
        target,
        cloned,
        correlation_id=correlation_id,
        disposition="create_only",
    )


__all__ = [
    "DEFAULT_LEGACY_MODE",
    "LoadedLearningFile",
    "LoadedLegacyProblemFile",
    "LoadedSessionFile",
    "SessionFileSaveReceipt",
    "SessionFileSaveRequest",
    "SessionStoreAuthorityError",
    "SessionStoreError",
    "SessionStoreFormatError",
    "SessionStoreIOError",
    "SessionStoreLimitError",
    "load_learning_file",
    "parse_learning_file_bytes",
    "prepare_session_clone",
    "save_session_file",
    "validate_session_candidate",
    "verify_session_file_save_receipt",
]
