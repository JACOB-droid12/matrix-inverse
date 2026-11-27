"""Pure, lossless identity remapping for recovery-session restoration."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
import re
from typing import Literal, TypeAlias
from uuid import uuid4

from core.exact_numbers import ExactNumberLimitError
from core.job_control import CancellationToken, JobCancelledError
from core.session_document import (
    SessionAnchor,
    SessionBookmark,
    SessionBranch,
    SessionDocument,
    SessionDocumentError,
    SessionHistory,
    SessionLessonContext,
    SessionNote,
    SessionPosition,
    SessionStep,
    validate_session_document,
)


RecoveryChildKind: TypeAlias = Literal[
    "history", "branch", "step", "bookmark", "note", "attempt"
]
RecoveryIdFactory: TypeAlias = Callable[[RecoveryChildKind, str], str]

_MAX_STABLE_ID_CHARS = 128
_STABLE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)


def _check(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _is_stable_id(value: object) -> bool:
    return (
        type(value) is str
        and len(value) <= _MAX_STABLE_ID_CHARS
        and _STABLE_ID_RE.fullmatch(value) is not None
    )


def _child_definitions(
    document: SessionDocument,
    cancellation: CancellationToken | None,
) -> Iterator[tuple[RecoveryChildKind, str]]:
    for history in document.histories:
        _check(cancellation)
        yield "history", history.history_id
        for branch in history.branches:
            _check(cancellation)
            yield "branch", branch.branch_id
            for step in branch.steps:
                _check(cancellation)
                yield "step", step.step_id
    for bookmark in document.bookmarks:
        _check(cancellation)
        yield "bookmark", bookmark.bookmark_id
    for note in document.notes:
        _check(cancellation)
        yield "note", note.note_id
    for attempt in document.attempts:
        _check(cancellation)
        yield "attempt", attempt.attempt_id


def _default_child_id(kind: RecoveryChildKind, fresh_session_id: str) -> str:
    """Return a bounded UUID-backed ID independent of the session ID length."""

    del fresh_session_id
    return f"{kind}:{uuid4().hex}"


def _new_child_id(
    kind: RecoveryChildKind,
    fresh_session_id: str,
    id_factory: RecoveryIdFactory,
    cancellation: CancellationToken | None,
) -> str:
    _check(cancellation)
    try:
        identifier = id_factory(kind, fresh_session_id)
    except (JobCancelledError, ExactNumberLimitError, MemoryError):
        raise
    except Exception:
        raise SessionDocumentError("Recovery identity ID factory failed.") from None
    _check(cancellation)
    if not _is_stable_id(identifier):
        raise SessionDocumentError("Recovery identity ID factory returned an invalid stable ID.")
    return identifier


def _mapped_position(
    position: SessionPosition | None,
    identities: dict[str, str],
    cancellation: CancellationToken | None,
) -> SessionPosition | None:
    _check(cancellation)
    if position is None:
        return None
    result = replace(
        position,
        history_id=identities[position.history_id],
        branch_id=identities[position.branch_id],
        step_id=None if position.step_id is None else identities[position.step_id],
    )
    _check(cancellation)
    return result


def rekey_recovery_session_document(
    source: SessionDocument,
    *,
    fresh_session_id: str,
    id_factory: RecoveryIdFactory | None = None,
    cancellation: CancellationToken | None = None,
) -> SessionDocument:
    """Return a validated copy with every defined identity and reference rekeyed.

    Session values are copied only where their own or referenced identities
    change. All raw inputs, operation values, provenance, and learning records
    are retained as-is. The function performs no replay, solving, or I/O.
    """

    if type(source) is not SessionDocument:
        raise TypeError("source must be an exact SessionDocument.")
    if cancellation is not None and type(cancellation) is not CancellationToken:
        raise TypeError("cancellation must be a CancellationToken or None.")
    if id_factory is not None and not callable(id_factory):
        raise TypeError("id_factory must be callable or None.")

    _check(cancellation)
    validate_session_document(source)
    _check(cancellation)

    if not _is_stable_id(fresh_session_id):
        raise SessionDocumentError("fresh_session_id must be a valid stable ID.")
    if not _is_stable_id(source.session_id):
        raise SessionDocumentError("Source session identity is invalid.")

    source_ids: set[str] = {source.session_id}
    definitions: list[tuple[RecoveryChildKind, str]] = []
    for kind, old_id in _child_definitions(source, cancellation):
        _check(cancellation)
        if not _is_stable_id(old_id):
            raise SessionDocumentError("Source contains an invalid stable identity.")
        if old_id in source_ids:
            raise SessionDocumentError("Source contains duplicate stable identities.")
        source_ids.add(old_id)
        definitions.append((kind, old_id))
    _check(cancellation)

    if fresh_session_id in source_ids:
        raise SessionDocumentError("fresh_session_id collides with a source identity.")

    factory = _default_child_id if id_factory is None else id_factory
    identities = {source.session_id: fresh_session_id}
    new_ids = {fresh_session_id}
    for kind, old_id in definitions:
        _check(cancellation)
        new_id = _new_child_id(kind, fresh_session_id, factory, cancellation)
        if new_id in source_ids or new_id in new_ids:
            raise SessionDocumentError("Recovery identity ID factory returned a colliding ID.")
        identities[old_id] = new_id
        new_ids.add(new_id)
    _check(cancellation)

    histories: list[SessionHistory] = []
    for history in source.histories:
        _check(cancellation)
        root = replace(history.root, branch_id=identities[history.root.branch_id])
        branches: list[SessionBranch] = []
        for branch in history.branches:
            _check(cancellation)
            anchor: SessionAnchor | None = None
            if branch.anchor is not None:
                anchor = replace(
                    branch.anchor,
                    branch_id=identities[branch.anchor.branch_id],
                    step_id=(
                        None
                        if branch.anchor.step_id is None
                        else identities[branch.anchor.step_id]
                    ),
                )
            steps: list[SessionStep] = []
            for step in branch.steps:
                _check(cancellation)
                steps.append(replace(step, step_id=identities[step.step_id]))
                _check(cancellation)
            branches.append(
                replace(
                    branch,
                    branch_id=identities[branch.branch_id],
                    anchor=anchor,
                    steps=tuple(steps),
                )
            )
            _check(cancellation)
        histories.append(
            replace(
                history,
                history_id=identities[history.history_id],
                root=root,
                branches=tuple(branches),
            )
        )
        _check(cancellation)

    bookmarks: list[SessionBookmark] = []
    for bookmark in source.bookmarks:
        _check(cancellation)
        bookmarks.append(
            replace(
                bookmark,
                bookmark_id=identities[bookmark.bookmark_id],
                position=_mapped_position(bookmark.position, identities, cancellation),
            )
        )
        _check(cancellation)

    notes: list[SessionNote] = []
    for note in source.notes:
        _check(cancellation)
        notes.append(
            replace(
                note,
                note_id=identities[note.note_id],
                position=_mapped_position(note.position, identities, cancellation),
            )
        )
        _check(cancellation)

    lesson_context: SessionLessonContext | None = None
    if source.lesson_context is not None:
        _check(cancellation)
        lesson_context = replace(
            source.lesson_context,
            resume_position=_mapped_position(
                source.lesson_context.resume_position, identities, cancellation
            ),
        )
        _check(cancellation)

    attempts = []
    for attempt in source.attempts:
        _check(cancellation)
        attempts.append(
            replace(
                attempt,
                attempt_id=identities[attempt.attempt_id],
                position=_mapped_position(attempt.position, identities, cancellation),
            )
        )
        _check(cancellation)

    _check(cancellation)
    mapped = replace(
        source,
        session_id=fresh_session_id,
        histories=tuple(histories),
        active_position=_mapped_position(source.active_position, identities, cancellation),
        bookmarks=tuple(bookmarks),
        notes=tuple(notes),
        lesson_context=lesson_context,
        attempts=tuple(attempts),
    )
    _check(cancellation)
    validate_session_document(mapped)
    _check(cancellation)
    return mapped


__all__ = [
    "RecoveryChildKind",
    "RecoveryIdFactory",
    "rekey_recovery_session_document",
]
