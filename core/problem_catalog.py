"""Bounded, Qt-free metadata catalogue for local problem/session paths.

This module stores local aliases and path metadata only. It never opens,
parses, writes, or deletes a referenced problem or session source.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import errno
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata
from typing import ContextManager, Literal, Protocol, TypeAlias, runtime_checkable
import uuid


CATALOG_FORMAT = "gaussian-visual-solver-catalog"
CATALOG_VERSION = 1
MAX_CATALOG_BYTES = 8 * 1024 * 1024
MAX_CATALOG_ENTRIES = 200
MAX_CATALOG_REVISION = 2**63 - 1
MAX_JSON_DEPTH = 8
MAX_JSON_NODES = 10_000
MAX_ENTRY_ID_BYTES = 36
MAX_EXTERNAL_ID_BYTES = 128
MAX_TITLE_CHARS = 200
MAX_TITLE_BYTES = 512
MAX_TAGS = 20
MAX_TAG_CHARS = 40
MAX_TAG_BYTES = 128
MAX_PATH_CHARS = 4_096
MAX_PATH_BYTES = 16 * 1024
MAX_QUERY_CHARS = 512
MAX_QUERY_BYTES = 2 * 1024

_CATALOG_KEYS = frozenset({"format", "version", "revision", "entries"})
_ENTRY_KEYS = frozenset(
    {
        "entry_id",
        "title",
        "tags",
        "path",
        "source_kind",
        "session_id",
        "last_opened_utc",
    }
)
_SESSION_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)
_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z",
    re.ASCII,
)
_TIMESTAMP_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z\Z",
    re.ASCII,
)
_JSON_NUMBER_RE = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")


CatalogSourceKind: TypeAlias = Literal["problem-v1", "session-v1"]


class CatalogError(ValueError):
    """A bounded, metadata-only catalogue error."""

    def __init__(self, message: str) -> None:
        text = message if type(message) is str else "Catalogue operation failed."
        super().__init__(text[:512])


class CatalogCorruptError(CatalogError):
    """The complete catalogue metadata is malformed or unsupported."""


class CatalogConflictError(CatalogError):
    """The expected revision is stale or exhausted."""


class CatalogBusyError(CatalogConflictError):
    """Another process currently owns the nonblocking metadata lock."""


class DuplicateCatalogPathError(CatalogError):
    """A normalized source path is already indexed."""

    def __init__(self, existing_entry_id: str) -> None:
        self.existing_entry_id = existing_entry_id
        super().__init__(f"That source path is already listed by entry {existing_entry_id}.")


class CatalogIdentityChangedError(CatalogError):
    """A relink would change a full session's cached identity."""


class CatalogRootError(CatalogError):
    """An internal metadata path escaped or changed beneath its injected root."""


class CatalogEntryNotFoundError(CatalogError):
    """The requested metadata entry is not present."""


def _real_int(value: object) -> bool:
    return type(value) is int


def _scalar_text(
    value: object,
    label: str,
    *,
    max_chars: int | None = None,
    max_bytes: int | None = None,
) -> str:
    if type(value) is not str:
        raise CatalogError(f"{label} must be text.")
    raw_limit = None if max_chars is None else max_chars * 2
    if max_bytes is not None:
        raw_limit = max_bytes if raw_limit is None else min(raw_limit, max_bytes)
    if raw_limit is not None and len(value) > raw_limit:
        raise CatalogError(f"{label} exceeds its storage limit.")

    out: list[str] | None = None
    index = 0
    while index < len(value):
        code = ord(value[index])
        if 0xD800 <= code <= 0xDBFF:
            if index + 1 >= len(value):
                raise CatalogError(f"{label} must contain Unicode scalar values.")
            low = ord(value[index + 1])
            if not 0xDC00 <= low <= 0xDFFF:
                raise CatalogError(f"{label} must contain Unicode scalar values.")
            if out is None:
                out = list(value[:index])
            out.append(chr(0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)))
            index += 2
            continue
        if 0xDC00 <= code <= 0xDFFF:
            raise CatalogError(f"{label} must contain Unicode scalar values.")
        if out is not None:
            out.append(value[index])
        index += 1
    return value if out is None else "".join(out)


def _utf8_size(value: str, label: str) -> int:
    try:
        return len(value.encode("utf-8", errors="strict"))
    except UnicodeEncodeError:
        raise CatalogError(f"{label} must contain Unicode scalar values.") from None


def _has_control(value: str) -> bool:
    return any(unicodedata.category(character) == "Cc" for character in value)


def _entry_id(value: object) -> str:
    text = _scalar_text(value, "entry_id", max_chars=MAX_ENTRY_ID_BYTES, max_bytes=MAX_ENTRY_ID_BYTES)
    if len(text.encode("ascii", errors="ignore")) != len(text) or _UUID_RE.fullmatch(text) is None:
        raise CatalogError("entry_id must be a canonical lowercase UUID.")
    try:
        if str(uuid.UUID(text)) != text:
            raise ValueError
    except (ValueError, AttributeError):
        raise CatalogError("entry_id must be a canonical lowercase UUID.") from None
    if len(text) != MAX_ENTRY_ID_BYTES:
        raise CatalogError("entry_id must be a canonical lowercase UUID.")
    return text


def _session_id(value: object) -> str:
    text = _scalar_text(value, "session_id", max_chars=MAX_EXTERNAL_ID_BYTES, max_bytes=MAX_EXTERNAL_ID_BYTES)
    if _SESSION_ID_RE.fullmatch(text) is None or len(text.encode("ascii")) > MAX_EXTERNAL_ID_BYTES:
        raise CatalogError("session_id must be a bounded ASCII stable ID.")
    return text


def _canonical_path(value: object) -> Path:
    if not isinstance(value, Path):
        raise CatalogError("path must be an absolute Path.")
    try:
        raw = os.fspath(value)
    except (TypeError, ValueError):
        raise CatalogError("path must be an absolute Path.") from None
    if type(raw) is not str:
        raise CatalogError("path must be Unicode text.")
    raw = _scalar_text(raw, "path", max_chars=MAX_PATH_CHARS, max_bytes=MAX_PATH_BYTES)
    if len(raw) > MAX_PATH_CHARS or _utf8_size(raw, "path") > MAX_PATH_BYTES:
        raise CatalogError("path exceeds its storage limit.")
    candidate = Path(raw)
    if not candidate.is_absolute():
        raise CatalogError("path must be absolute.")
    try:
        normalized = candidate.resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        raise CatalogError("path could not be normalized.") from None
    normalized_text = _scalar_text(os.fspath(normalized), "path")
    if len(normalized_text) > MAX_PATH_CHARS or _utf8_size(normalized_text, "path") > MAX_PATH_BYTES:
        raise CatalogError("normalized path exceeds its storage limit.")
    if not normalized.is_absolute():
        raise CatalogError("path must be absolute.")
    return normalized


def _path_key(path: Path) -> str:
    return os.path.normcase(os.path.normpath(os.fspath(path)))


def _validate_timestamp(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise CatalogError("last_opened_utc must be an aware UTC datetime or None.")
    try:
        offset = value.utcoffset()
    except (OverflowError, ValueError):
        offset = None
    if value.tzinfo is None or offset != timedelta(0):
        raise CatalogError("last_opened_utc must use UTC.")
    try:
        return value.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        raise CatalogError("last_opened_utc must be a valid UTC datetime.") from None


def _timestamp_text(value: datetime | None) -> str | None:
    if value is None:
        return None
    utc_value = _validate_timestamp(value)
    assert utc_value is not None
    return (
        f"{utc_value.year:04d}-{utc_value.month:02d}-{utc_value.day:02d}"
        f"T{utc_value.hour:02d}:{utc_value.minute:02d}:{utc_value.second:02d}"
        f".{utc_value.microsecond:06d}Z"
    )


def _parse_timestamp(value: object) -> datetime | None:
    if value is None:
        return None
    text = _scalar_text(value, "last_opened_utc", max_chars=27, max_bytes=27)
    if _TIMESTAMP_RE.fullmatch(text) is None:
        raise CatalogCorruptError("last_opened_utc must use canonical UTC microseconds.")
    try:
        parsed = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError:
        raise CatalogCorruptError("last_opened_utc is not a valid calendar timestamp.") from None
    return parsed.replace(tzinfo=timezone.utc)


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    entry_id: str
    title: str
    tags: tuple[str, ...]
    path: Path
    source_kind: CatalogSourceKind
    session_id: str | None
    last_opened_utc: datetime | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "entry_id", _entry_id(self.entry_id))

        if type(self.title) is str and len(self.title) > MAX_TITLE_BYTES:
            raise CatalogError("title raw input exceeds its storage limit.")
        raw_title = self.title.strip() if type(self.title) is str else self.title
        title = _scalar_text(
            raw_title,
            "title",
            max_chars=MAX_TITLE_CHARS,
            max_bytes=MAX_TITLE_BYTES,
        )
        if (
            not title
            or len(title) > MAX_TITLE_CHARS
            or _utf8_size(title, "title") > MAX_TITLE_BYTES
            or _has_control(title)
        ):
            raise CatalogError("title must be 1–200 characters, at most 512 UTF-8 bytes, without controls.")
        object.__setattr__(self, "title", title)

        if type(self.tags) not in {tuple, list}:
            raise CatalogError("tags must be a bounded tuple or list.")
        if len(self.tags) > MAX_TAGS:
            raise CatalogError(f"tags may contain at most {MAX_TAGS} items.")
        frozen_tags: list[str] = []
        tag_keys: set[str] = set()
        for tag in self.tags:
            text = _scalar_text(tag, "tag", max_chars=MAX_TAG_CHARS, max_bytes=MAX_TAG_BYTES)
            if (
                not text.strip()
                or len(text) > MAX_TAG_CHARS
                or _utf8_size(text, "tag") > MAX_TAG_BYTES
                or _has_control(text)
            ):
                raise CatalogError("each tag must be 1–40 characters, at most 128 UTF-8 bytes, without controls.")
            key = unicodedata.normalize("NFKC", text).casefold()
            if key in tag_keys:
                continue
            tag_keys.add(key)
            frozen_tags.append(text)
        object.__setattr__(self, "tags", tuple(frozen_tags))

        object.__setattr__(self, "path", _canonical_path(self.path))

        if type(self.source_kind) is not str or self.source_kind not in {"problem-v1", "session-v1"}:
            raise CatalogError("source_kind must be problem-v1 or session-v1.")
        if self.source_kind == "problem-v1":
            if self.session_id is not None:
                raise CatalogError("problem-v1 entries cannot have a session_id.")
        else:
            object.__setattr__(self, "session_id", _session_id(self.session_id))

        object.__setattr__(self, "last_opened_utc", _validate_timestamp(self.last_opened_utc))


@dataclass(frozen=True, slots=True)
class CatalogSnapshot:
    revision: int
    entries: tuple[CatalogEntry, ...]

    def __post_init__(self) -> None:
        if not _real_int(self.revision) or not 0 <= self.revision <= MAX_CATALOG_REVISION:
            raise CatalogError(f"revision must be an exact integer from 0 to {MAX_CATALOG_REVISION}.")
        if type(self.entries) not in {tuple, list}:
            raise CatalogError("entries must be a bounded tuple or list.")
        if len(self.entries) > MAX_CATALOG_ENTRIES:
            raise CatalogError(f"catalogue may contain at most {MAX_CATALOG_ENTRIES} entries.")
        frozen_entries: list[CatalogEntry] = []
        ids: set[str] = set()
        paths: dict[str, str] = {}
        session_ids: set[str] = set()
        for entry in self.entries:
            if type(entry) is not CatalogEntry:
                raise CatalogError("entries must contain CatalogEntry values.")
            if entry.entry_id in ids:
                raise CatalogError("entry IDs must be unique.")
            ids.add(entry.entry_id)
            key = _path_key(entry.path)
            if key in paths:
                raise DuplicateCatalogPathError(paths[key])
            paths[key] = entry.entry_id
            if entry.session_id is not None:
                if entry.session_id in session_ids:
                    raise CatalogError("session IDs must be unique.")
                session_ids.add(entry.session_id)
            frozen_entries.append(entry)
        object.__setattr__(self, "entries", tuple(frozen_entries))


@dataclass(frozen=True, slots=True)
class CatalogLoadResult:
    snapshot: CatalogSnapshot
    recovered_from_previous: bool

    def __post_init__(self) -> None:
        if type(self.snapshot) is not CatalogSnapshot:
            raise CatalogError("snapshot must be a CatalogSnapshot.")
        if type(self.recovered_from_previous) is not bool:
            raise CatalogError("recovered_from_previous must be true or false.")


def _entry_to_mapping(entry: CatalogEntry) -> dict[str, object]:
    return {
        "entry_id": entry.entry_id,
        "title": entry.title,
        "tags": list(entry.tags),
        "path": os.fspath(entry.path),
        "source_kind": entry.source_kind,
        "session_id": entry.session_id,
        "last_opened_utc": _timestamp_text(entry.last_opened_utc),
    }


def encode_catalog(snapshot: CatalogSnapshot) -> bytes:
    if type(snapshot) is not CatalogSnapshot:
        raise TypeError("encode_catalog expects a CatalogSnapshot.")
    mapping = {
        "format": CATALOG_FORMAT,
        "version": CATALOG_VERSION,
        "revision": snapshot.revision,
        "entries": [_entry_to_mapping(entry) for entry in snapshot.entries],
    }
    try:
        encoded = (json.dumps(mapping, ensure_ascii=False, indent=2) + "\n").encode(
            "utf-8", errors="strict"
        )
    except (UnicodeError, TypeError, ValueError, OverflowError):
        raise CatalogError("Catalogue metadata cannot be encoded as strict UTF-8 JSON.") from None
    if len(encoded) > MAX_CATALOG_BYTES:
        raise CatalogError("Catalogue metadata exceeds its 8 MiB limit.")
    return encoded
def _scan_json_string(text: str, index: int) -> int:
    index += 1
    while index < len(text):
        character = text[index]
        if character == '"':
            return index + 1
        if character == "\\":
            index += 1
            if index >= len(text):
                break
            if text[index] == "u":
                index += 5
            else:
                index += 1
            continue
        index += 1
    raise CatalogCorruptError("Catalogue JSON contains an unterminated string.")


def _preflight_json(text: str) -> None:
    """Check JSON structure/count limits without constructing a JSON tree."""

    index = 0
    nodes = 0
    length = len(text)

    def skip_whitespace() -> None:
        nonlocal index
        while index < length and text[index] in " \t\r\n":
            index += 1

    def parse_value(container_depth: int) -> None:
        nonlocal index, nodes
        skip_whitespace()
        if index >= length:
            raise CatalogCorruptError("Catalogue JSON is incomplete.")
        nodes += 1
        if nodes > MAX_JSON_NODES:
            raise CatalogCorruptError("Catalogue JSON exceeds its value-node limit.")
        character = text[index]

        if character == "{":
            depth = container_depth + 1
            if depth > MAX_JSON_DEPTH:
                raise CatalogCorruptError("Catalogue JSON exceeds its nesting-depth limit.")
            index += 1
            skip_whitespace()
            if index < length and text[index] == "}":
                index += 1
                return
            while True:
                skip_whitespace()
                if index >= length or text[index] != '"':
                    raise CatalogCorruptError("Catalogue JSON object syntax is invalid.")
                index = _scan_json_string(text, index)
                skip_whitespace()
                if index >= length or text[index] != ":":
                    raise CatalogCorruptError("Catalogue JSON object syntax is invalid.")
                index += 1
                parse_value(depth)
                skip_whitespace()
                if index >= length:
                    raise CatalogCorruptError("Catalogue JSON object is incomplete.")
                if text[index] == "}":
                    index += 1
                    return
                if text[index] != ",":
                    raise CatalogCorruptError("Catalogue JSON object syntax is invalid.")
                index += 1

        if character == "[":
            depth = container_depth + 1
            if depth > MAX_JSON_DEPTH:
                raise CatalogCorruptError("Catalogue JSON exceeds its nesting-depth limit.")
            index += 1
            skip_whitespace()
            if index < length and text[index] == "]":
                index += 1
                return
            while True:
                parse_value(depth)
                skip_whitespace()
                if index >= length:
                    raise CatalogCorruptError("Catalogue JSON array is incomplete.")
                if text[index] == "]":
                    index += 1
                    return
                if text[index] != ",":
                    raise CatalogCorruptError("Catalogue JSON array syntax is invalid.")
                index += 1

        if character == '"':
            index = _scan_json_string(text, index)
            return
        for literal in ("true", "false", "null"):
            if text.startswith(literal, index):
                index += len(literal)
                return
        match = _JSON_NUMBER_RE.match(text, index)
        if match is not None:
            index = match.end()
            return
        raise CatalogCorruptError("Catalogue JSON value syntax is invalid.")

    parse_value(0)
    skip_whitespace()
    if index != length:
        raise CatalogCorruptError("Catalogue JSON contains trailing data.")


def _json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        normalized_key = _scalar_text(key, "JSON field name")
        if normalized_key in result:
            raise CatalogCorruptError("Catalogue JSON contains duplicate fields.")
        result[normalized_key] = value
    return result


def _reject_json_constant(_value: str) -> object:
    raise CatalogCorruptError("Catalogue JSON contains a nonstandard numeric constant.")


def _normalize_json_strings(value: object) -> object:
    if type(value) is str:
        try:
            return _scalar_text(value, "catalogue text")
        except CatalogError as error:
            raise CatalogCorruptError(str(error)) from None
    if type(value) is list:
        return [_normalize_json_strings(item) for item in value]
    if type(value) is dict:
        return {key: _normalize_json_strings(item) for key, item in value.items()}
    return value


def _require_exact_fields(value: object, expected: frozenset[str], label: str) -> dict[str, object]:
    if type(value) is not dict:
        raise CatalogCorruptError(f"{label} must be a JSON object.")
    if set(value) != expected:
        raise CatalogCorruptError(f"{label} has unknown or missing fields.")
    return value


def _entry_from_mapping(value: object) -> CatalogEntry:
    fields = _require_exact_fields(value, _ENTRY_KEYS, "entry")
    title = fields["title"]
    tags = fields["tags"]
    path = fields["path"]
    source_kind = fields["source_kind"]
    session_id = fields["session_id"]
    timestamp = fields["last_opened_utc"]
    if type(title) is not str:
        raise CatalogCorruptError("entry title must be text.")
    if type(tags) is not list:
        raise CatalogCorruptError("entry tags must be an array.")
    if len(tags) > MAX_TAGS:
        raise CatalogCorruptError(f"entry tags exceed the limit of {MAX_TAGS}.")
    if type(path) is not str:
        raise CatalogCorruptError("entry path must be text.")
    if type(source_kind) is not str:
        raise CatalogCorruptError("entry source_kind must be text.")
    if session_id is not None and type(session_id) is not str:
        raise CatalogCorruptError("entry session_id must be text or null.")
    try:
        return CatalogEntry(
            entry_id=fields["entry_id"],  # type: ignore[arg-type]
            title=title,
            tags=tuple(tags),
            path=Path(path),
            source_kind=source_kind,  # type: ignore[arg-type]
            session_id=session_id,
            last_opened_utc=_parse_timestamp(timestamp),
        )
    except CatalogCorruptError:
        raise
    except CatalogError as error:
        raise CatalogCorruptError(str(error)) from None
    except (OSError, RuntimeError, TypeError, ValueError, OverflowError):
        raise CatalogCorruptError("entry contains an invalid metadata value.") from None


def parse_catalog(data: bytes | str) -> CatalogSnapshot:
    if isinstance(data, bytes):
        if len(data) > MAX_CATALOG_BYTES:
            raise CatalogCorruptError("Catalogue metadata exceeds its 8 MiB limit.")
        try:
            text = data.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise CatalogCorruptError("Catalogue metadata is not valid UTF-8.") from None
    elif type(data) is str:
        if len(data) > MAX_CATALOG_BYTES:
            raise CatalogCorruptError("Catalogue metadata exceeds its 8 MiB limit.")
        try:
            if len(data.encode("utf-8", errors="strict")) > MAX_CATALOG_BYTES:
                raise CatalogCorruptError("Catalogue metadata exceeds its 8 MiB limit.")
        except UnicodeEncodeError:
            raise CatalogCorruptError("Catalogue metadata is not valid Unicode scalar text.") from None
        text = data
    else:
        raise TypeError("parse_catalog expects bytes or str.")

    _preflight_json(text)
    try:
        payload = json.loads(
            text,
            object_pairs_hook=_json_object,
            parse_constant=_reject_json_constant,
        )
    except CatalogCorruptError:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError, TypeError, OverflowError):
        raise CatalogCorruptError("Catalogue metadata is not valid strict JSON.") from None
    payload = _normalize_json_strings(payload)
    fields = _require_exact_fields(payload, _CATALOG_KEYS, "catalogue")
    if type(fields["format"]) is not str or fields["format"] != CATALOG_FORMAT:
        raise CatalogCorruptError("Catalogue format is unsupported.")
    version = fields["version"]
    if not _real_int(version) or version != CATALOG_VERSION:
        raise CatalogCorruptError("Catalogue version is unsupported.")
    revision = fields["revision"]
    entries = fields["entries"]
    if not _real_int(revision) or not 0 <= revision <= MAX_CATALOG_REVISION:
        raise CatalogCorruptError("Catalogue revision is outside its supported range.")
    if type(entries) is not list:
        raise CatalogCorruptError("Catalogue entries must be an array.")
    if len(entries) > MAX_CATALOG_ENTRIES:
        raise CatalogCorruptError(f"Catalogue contains more than {MAX_CATALOG_ENTRIES} entries.")
    try:
        return CatalogSnapshot(revision, tuple(_entry_from_mapping(item) for item in entries))
    except CatalogCorruptError:
        raise
    except CatalogError as error:
        raise CatalogCorruptError(str(error)) from None
    except (OSError, RuntimeError, TypeError, ValueError, OverflowError):
        raise CatalogCorruptError("Catalogue metadata contains an invalid entry.") from None


def _normalized_search_text(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def _opened_sort_number(value: datetime | None) -> int:
    if value is None:
        return 0
    utc_value = value.astimezone(timezone.utc)
    return (
        utc_value.toordinal() * 86_400_000_000
        + utc_value.hour * 3_600_000_000
        + utc_value.minute * 60_000_000
        + utc_value.second * 1_000_000
        + utc_value.microsecond
    )


def search_catalog(
    snapshot: CatalogSnapshot, query: str = "", *, limit: int | None = None
) -> tuple[CatalogEntry, ...]:
    if type(snapshot) is not CatalogSnapshot:
        raise TypeError("search_catalog expects a CatalogSnapshot.")
    text = _scalar_text(
        query,
        "query",
        max_chars=MAX_QUERY_CHARS,
        max_bytes=MAX_QUERY_BYTES,
    )
    if len(text) > MAX_QUERY_CHARS or _utf8_size(text, "query") > MAX_QUERY_BYTES:
        raise CatalogError("Search query exceeds its storage limit.")
    if limit is not None and (not _real_int(limit) or not 0 <= limit <= MAX_CATALOG_ENTRIES):
        raise CatalogError(f"limit must be an exact integer from 0 to {MAX_CATALOG_ENTRIES} or None.")

    tokens = tuple(_normalized_search_text(token) for token in text.split())
    matches: list[CatalogEntry] = []
    for entry in snapshot.entries:
        searchable = tuple(
            _normalized_search_text(item) for item in (entry.title, *entry.tags)
        )
        if all(any(token in field for field in searchable) for token in tokens):
            matches.append(entry)
    matches.sort(key=lambda item: (_normalized_search_text(item.title), item.entry_id))
    matches.sort(
        key=lambda item: (
            item.last_opened_utc is None,
            -_opened_sort_number(item.last_opened_utc),
        )
    )
    if limit is not None:
        matches = matches[:limit]
    return tuple(matches)
@runtime_checkable
class CatalogLockProvider(Protocol):
    """A bounded nonblocking OS-style lock supplied to CatalogStore."""

    def acquire(self, lock_path: Path) -> ContextManager[None]:
        ...


class NativeCatalogLockProvider:
    """Nonblocking process lock released by the operating system on close."""

    @contextmanager
    def acquire(self, lock_path: Path) -> Iterator[None]:
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0)
        try:
            descriptor = os.open(os.fspath(lock_path), flags, 0o600)
        except OSError:
            raise CatalogError("Catalogue metadata lock could not be opened.") from None
        acquired = False
        unlock_error = False
        try:
            if os.name == "nt":
                import msvcrt

                if os.fstat(descriptor).st_size == 0:
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    os.write(descriptor, b"\0")
                os.lseek(descriptor, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                except OSError as error:
                    if error.errno in {
                        errno.EACCES,
                        errno.EAGAIN,
                        getattr(errno, "EDEADLK", errno.EACCES),
                    } or getattr(error, "winerror", None) == 33:
                        raise CatalogBusyError("Catalogue metadata is busy.") from None
                    raise CatalogError("Catalogue metadata lock could not be acquired.") from None
                acquired = True
            elif os.name == "posix":
                try:
                    import fcntl
                except ImportError:
                    raise CatalogError("This platform has no supported native catalogue lock.") from None
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as error:
                    if error.errno in {
                        errno.EACCES,
                        errno.EAGAIN,
                        getattr(errno, "EWOULDBLOCK", errno.EAGAIN),
                    }:
                        raise CatalogBusyError("Catalogue metadata is busy.") from None
                    raise CatalogError("Catalogue metadata lock could not be acquired.") from None
                acquired = True
            else:
                raise CatalogError("This platform has no supported native catalogue lock.")

            yield
        finally:
            if acquired:
                try:
                    if os.name == "nt":
                        import msvcrt

                        os.lseek(descriptor, 0, os.SEEK_SET)
                        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(descriptor, fcntl.LOCK_UN)
                except OSError:
                    unlock_error = True
            try:
                os.close(descriptor)
            except OSError:
                unlock_error = True
            if unlock_error:
                raise CatalogError("Catalogue metadata lock could not be cleanly released.")


@dataclass(frozen=True, slots=True)
class _FileRead:
    present: bool
    snapshot: CatalogSnapshot | None


@dataclass(frozen=True, slots=True)
class _DiskState:
    result: CatalogLoadResult
    current_valid: bool


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class CatalogStore:
    """Metadata-only JSON catalogue rooted at an injected local directory."""

    __slots__ = ("_root", "_lock_provider")

    def __init__(
        self,
        root: Path,
        *,
        lock_provider: CatalogLockProvider | None = None,
    ) -> None:
        try:
            self._root = Path(root).expanduser().resolve(strict=False)
        except (OSError, RuntimeError, TypeError, ValueError):
            raise CatalogRootError("Injected catalogue root is invalid.") from None
        if lock_provider is not None and not callable(getattr(lock_provider, "acquire", None)):
            raise TypeError("lock_provider must implement acquire(Path).")
        self._lock_provider = NativeCatalogLockProvider() if lock_provider is None else lock_provider

    @property
    def root(self) -> Path:
        return self._root

    def _ensure_root(self) -> None:
        try:
            if self._root.resolve(strict=False) != self._root:
                raise CatalogRootError("Injected catalogue root changed after construction.")
            self._root.mkdir(parents=True, exist_ok=True)
            if not self._root.is_dir() or self._root.resolve(strict=True) != self._root:
                raise CatalogRootError("Injected catalogue root is not a stable directory.")
        except CatalogRootError:
            raise
        except (OSError, RuntimeError, ValueError):
            raise CatalogRootError("Injected catalogue root is unavailable or changed.") from None

    def _check_internal_target(self, target: Path) -> None:
        try:
            if target.parent != self._root:
                raise CatalogRootError("Catalogue internal target is outside its root.")
            if target.is_symlink() or (
                callable(getattr(target, "is_junction", None)) and target.is_junction()
            ):
                raise CatalogRootError("Catalogue internal targets cannot be links.")
            resolved = target.resolve(strict=False)
            if not _is_within(resolved, self._root):
                raise CatalogRootError("Catalogue internal target escaped its root.")
            if resolved.parent != self._root:
                raise CatalogRootError("Catalogue internal target is not a direct child of its root.")
        except CatalogRootError:
            raise
        except (OSError, RuntimeError, ValueError):
            raise CatalogRootError("Catalogue internal target could not be verified.") from None

    def _internal_path(self, name: str) -> Path:
        if name not in {"catalog.lock", "catalog.json", "catalog.previous.json"}:
            raise CatalogRootError("Catalogue internal filename is not allowed.")
        self._ensure_root()
        target = self._root / name
        self._check_internal_target(target)
        return target

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self._ensure_root()
        lock_path = self._internal_path("catalog.lock")
        try:
            with self._lock_provider.acquire(lock_path):
                self._ensure_root()
                self._internal_path("catalog.json")
                self._internal_path("catalog.previous.json")
                yield
        except CatalogError:
            raise
        except OSError:
            raise CatalogError("Catalogue metadata operation failed.") from None

    def _read_file(self, name: str) -> _FileRead:
        path = self._internal_path(name)
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_CATALOG_BYTES + 1)
        except FileNotFoundError:
            return _FileRead(False, None)
        except OSError:
            return _FileRead(True, None)
        if len(data) > MAX_CATALOG_BYTES:
            return _FileRead(True, None)
        try:
            return _FileRead(True, parse_catalog(data))
        except CatalogError:
            return _FileRead(True, None)

    def _load_state(self) -> _DiskState:
        current = self._read_file("catalog.json")
        if current.snapshot is not None:
            return _DiskState(CatalogLoadResult(current.snapshot, False), True)
        previous = self._read_file("catalog.previous.json")
        if previous.snapshot is not None:
            return _DiskState(CatalogLoadResult(previous.snapshot, True), False)
        if not current.present and not previous.present:
            return _DiskState(CatalogLoadResult(CatalogSnapshot(0, ()), False), False)
        raise CatalogCorruptError("No valid catalogue metadata revision is available.")

    def load(self) -> CatalogLoadResult:
        with self._locked():
            return self._load_state().result

    def _mutate(self, expected_revision: int, operation) -> CatalogSnapshot:
        if not _real_int(expected_revision) or not 0 <= expected_revision <= MAX_CATALOG_REVISION:
            raise CatalogConflictError("expected_revision must be an exact supported integer.")
        with self._locked():
            state = self._load_state()
            before = state.result.snapshot
            if expected_revision != before.revision:
                raise CatalogConflictError("Catalogue revision is stale; reload before retrying.")
            if before.revision == MAX_CATALOG_REVISION:
                raise CatalogConflictError("Catalogue revision is exhausted.")
            next_entries = operation(before.entries)
            candidate = CatalogSnapshot(before.revision + 1, tuple(next_entries))
            payload = encode_catalog(candidate)
            self._publish(payload, rotate_current=state.current_valid)
            return candidate

    def _publish(self, payload: bytes, *, rotate_current: bool) -> None:
        self._ensure_root()
        temporary_path: Path | None = None
        descriptor: int | None = None
        try:
            descriptor, raw_temp_path = tempfile.mkstemp(
                prefix=".catalog-", suffix=".tmp", dir=self._root
            )
            temporary_path = Path(raw_temp_path)
            self._ensure_root()
            self._check_internal_target(temporary_path)
            stream = os.fdopen(descriptor, "wb")
            descriptor = None
            with stream:
                written = stream.write(payload)
                if written != len(payload):
                    raise OSError("short catalogue metadata write")
                stream.flush()
                os.fsync(stream.fileno())

            current_path = self._internal_path("catalog.json")
            previous_path = self._internal_path("catalog.previous.json")
            if rotate_current:
                os.replace(current_path, previous_path)
                self._fsync_directory()
            current_path = self._internal_path("catalog.json")
            os.replace(temporary_path, current_path)
            temporary_path = None
            self._fsync_directory()
        except CatalogError:
            raise
        except OSError:
            raise CatalogError("Catalogue metadata could not be safely published.") from None
        finally:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass
            if temporary_path is not None:
                try:
                    if (
                        temporary_path.parent == self._root
                        and temporary_path.name.startswith(".catalog-")
                        and temporary_path.name.endswith(".tmp")
                    ):
                        temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _fsync_directory(self) -> None:
        if os.name == "nt":
            return
        self._ensure_root()
        descriptor: int | None = None
        try:
            flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
            descriptor = os.open(os.fspath(self._root), flags)
            os.fsync(descriptor)
        except OSError:
            raise CatalogError("Catalogue directory could not be durably synchronized.") from None
        finally:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass

    def add(self, entry: CatalogEntry, *, expected_revision: int) -> CatalogSnapshot:
        if type(entry) is not CatalogEntry:
            raise TypeError("add expects a CatalogEntry.")
        return self._mutate(expected_revision, lambda entries: (*entries, entry))

    def rename(self, entry_id: str, title: str, *, expected_revision: int) -> CatalogSnapshot:
        normalized_id = _entry_id(entry_id)

        def operation(entries: tuple[CatalogEntry, ...]) -> tuple[CatalogEntry, ...]:
            existing = self._find(entries, normalized_id)
            changed = CatalogEntry(
                existing.entry_id,
                title,
                existing.tags,
                existing.path,
                existing.source_kind,
                existing.session_id,
                existing.last_opened_utc,
            )
            return tuple(changed if item.entry_id == normalized_id else item for item in entries)

        return self._mutate(expected_revision, operation)

    def set_tags(
        self,
        entry_id: str,
        tags: tuple[str, ...],
        *,
        expected_revision: int,
    ) -> CatalogSnapshot:
        normalized_id = _entry_id(entry_id)

        def operation(entries: tuple[CatalogEntry, ...]) -> tuple[CatalogEntry, ...]:
            existing = self._find(entries, normalized_id)
            changed = CatalogEntry(
                existing.entry_id,
                existing.title,
                tags,
                existing.path,
                existing.source_kind,
                existing.session_id,
                existing.last_opened_utc,
            )
            return tuple(changed if item.entry_id == normalized_id else item for item in entries)

        return self._mutate(expected_revision, operation)

    def relink(
        self,
        entry_id: str,
        path: Path,
        source_kind: CatalogSourceKind,
        validated_session_id: str | None,
        *,
        expected_revision: int,
    ) -> CatalogSnapshot:
        normalized_id = _entry_id(entry_id)

        def operation(entries: tuple[CatalogEntry, ...]) -> tuple[CatalogEntry, ...]:
            existing = self._find(entries, normalized_id)
            if source_kind != existing.source_kind:
                raise CatalogIdentityChangedError("Relink source kind does not match the indexed entry.")
            if existing.source_kind == "session-v1" and validated_session_id != existing.session_id:
                raise CatalogIdentityChangedError("Relinked full-session identity does not match.")
            changed = CatalogEntry(
                existing.entry_id,
                existing.title,
                existing.tags,
                path,
                source_kind,
                validated_session_id,
                existing.last_opened_utc,
            )
            return tuple(changed if item.entry_id == normalized_id else item for item in entries)

        return self._mutate(expected_revision, operation)

    def forget(self, entry_id: str, *, expected_revision: int) -> CatalogSnapshot:
        normalized_id = _entry_id(entry_id)

        def operation(entries: tuple[CatalogEntry, ...]) -> tuple[CatalogEntry, ...]:
            self._find(entries, normalized_id)
            return tuple(item for item in entries if item.entry_id != normalized_id)

        return self._mutate(expected_revision, operation)

    def record_opened(
        self,
        entry_id: str,
        when_utc: datetime | None,
        *,
        expected_revision: int,
    ) -> CatalogSnapshot:
        normalized_id = _entry_id(entry_id)
        opened = _validate_timestamp(when_utc)

        def operation(entries: tuple[CatalogEntry, ...]) -> tuple[CatalogEntry, ...]:
            existing = self._find(entries, normalized_id)
            changed = CatalogEntry(
                existing.entry_id,
                existing.title,
                existing.tags,
                existing.path,
                existing.source_kind,
                existing.session_id,
                opened,
            )
            return tuple(changed if item.entry_id == normalized_id else item for item in entries)

        return self._mutate(expected_revision, operation)

    @staticmethod
    def _find(entries: tuple[CatalogEntry, ...], entry_id: str) -> CatalogEntry:
        for entry in entries:
            if entry.entry_id == entry_id:
                return entry
        raise CatalogEntryNotFoundError("Catalogue entry was not found.")


__all__ = [
    "CATALOG_FORMAT",
    "CATALOG_VERSION",
    "MAX_CATALOG_BYTES",
    "MAX_CATALOG_ENTRIES",
    "MAX_CATALOG_REVISION",
    "MAX_JSON_DEPTH",
    "MAX_JSON_NODES",
    "MAX_ENTRY_ID_BYTES",
    "MAX_EXTERNAL_ID_BYTES",
    "MAX_TITLE_CHARS",
    "MAX_TITLE_BYTES",
    "MAX_TAGS",
    "MAX_TAG_CHARS",
    "MAX_TAG_BYTES",
    "MAX_PATH_CHARS",
    "MAX_PATH_BYTES",
    "MAX_QUERY_CHARS",
    "MAX_QUERY_BYTES",
    "CatalogBusyError",
    "CatalogConflictError",
    "CatalogCorruptError",
    "CatalogEntry",
    "CatalogEntryNotFoundError",
    "CatalogError",
    "CatalogIdentityChangedError",
    "CatalogLoadResult",
    "CatalogLockProvider",
    "CatalogRootError",
    "CatalogSnapshot",
    "CatalogSourceKind",
    "CatalogStore",
    "DuplicateCatalogPathError",
    "NativeCatalogLockProvider",
    "encode_catalog",
    "parse_catalog",
    "search_catalog",
]
