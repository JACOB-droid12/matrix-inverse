"""Strict immutable session records and a bounded version-1 JSON codec.

This module owns only the in-memory document shape. It never opens files and
does not import Qt. Full operation-history validation lives in
``core.session_replay``; serialization invokes that validator before producing
bytes.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
from fractions import Fraction
from typing import Literal, TypeAlias

from core.exact_numbers import decode_rational, encode_rational, parse_exact
from core.job_control import CancellationToken
from core.matrix_model import parse_matrix
from core.problem_document import (
    MAX_CELL_CHARS,
    ProblemDocument,
    ProblemDocumentError,
)


SESSION_FORMAT = "gaussian-visual-solver-session"
SESSION_VERSION = 1
INVERSE_SESSION_VERSION = 2
MAX_SESSION_BYTES = 8 * 1024 * 1024
MAX_NESTING_DEPTH = 16
MAX_JSON_VALUE_NODES = 200_000
MAX_BRANCHES = 32
MAX_STORED_OPERATIONS = 2_000
MAX_BOOKMARKS = 1_000
MAX_NOTES = 500
MAX_NOTE_CHARS = 4_000
MAX_ATTEMPTS = 1_000
MAX_ATTEMPT_ROWS = 2
MAX_HINTS = 32
MAX_TEXT_CHARS = 120
MAX_STABLE_ID_CHARS = 128

ArithmeticMode: TypeAlias = Literal["exact", "approximate"]
SessionMethod: TypeAlias = Literal["gaussian", "matrix_inverse"]
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)
_SLUG_RE = _ID_RE
_JSON_WHITESPACE = " \t\r\n"


class SessionDocumentError(ValueError):
    """A session document is malformed, unsupported, or over a public bound."""


def _is_real_int(value: object) -> bool:
    return type(value) is int


def _bounded_index(value: object, label: str, upper: int | None = None) -> int:
    if not _is_real_int(value):
        raise SessionDocumentError(f"{label} must be an integer, not a boolean.")
    if value < 0 or (upper is not None and value >= upper):
        bound = "nonnegative" if upper is None else f"between 0 and {upper - 1}"
        raise SessionDocumentError(f"{label} must be {bound}.")
    return value


def _stable_id(value: object, label: str) -> str:
    if type(value) is not str or _ID_RE.fullmatch(value) is None:
        raise SessionDocumentError(
            f"{label} must be a 1–{MAX_STABLE_ID_CHARS} character stable ASCII ID."
        )
    return value


def _slug(value: object, label: str) -> str:
    return _stable_id(value, label)


def _label(value: object, label: str, *, maximum: int = MAX_TEXT_CHARS, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise SessionDocumentError(f"{label} must be text.")
    if (not allow_empty and not value.strip()) or len(value) > maximum:
        lower = 0 if allow_empty else 1
        raise SessionDocumentError(f"{label} must contain {lower}–{maximum} characters.")
    return value


def _field_object(value: object, fields: set[str], label: str) -> dict[str, object]:
    if type(value) is not dict:
        raise SessionDocumentError(f"{label} must be an object.")
    keys = set(value)
    if keys != fields:
        missing = sorted(fields - keys)
        unknown = sorted(str(item) for item in keys - fields)
        parts: list[str] = []
        if missing:
            parts.append("missing " + ", ".join(missing))
        if unknown:
            parts.append("unknown " + ", ".join(unknown))
        raise SessionDocumentError(f"Invalid {label} fields: " + "; ".join(parts) + ".")
    return value


def _array(value: object, label: str, maximum: int) -> tuple[object, ...]:
    if type(value) is not list:
        raise SessionDocumentError(f"{label} must be an array.")
    if len(value) > maximum:
        raise SessionDocumentError(f"{label} exceeds its limit of {maximum} items.")
    return tuple(value)


def _canonical_binary64(value: object) -> float:
    if type(value) is not str:
        raise SessionDocumentError("An approximate factor value must be shortest-form text.")
    try:
        parsed = float(value)
    except (ValueError, OverflowError):
        raise SessionDocumentError("An approximate factor must be a finite binary64 value.") from None
    if not math.isfinite(parsed):
        raise SessionDocumentError("An approximate factor must be finite.")
    if repr(parsed) != value:
        raise SessionDocumentError("An approximate factor must use Python's canonical shortest spelling.")
    return parsed


@dataclass(frozen=True, slots=True)
class SessionDraft:
    mode: ArithmeticMode
    input: ProblemDocument

    def __post_init__(self) -> None:
        if type(self.mode) is not str or self.mode not in {"exact", "approximate"}:
            raise SessionDocumentError("Draft mode must be exact or approximate.")
        if not isinstance(self.input, ProblemDocument):
            raise SessionDocumentError("Draft input must be a ProblemDocument.")


@dataclass(frozen=True, slots=True)
class InverseSessionState:
    """Durable inverse solve intent and selected trace position."""

    calculation_requested: bool = False
    stage: Literal[1, 2, 3] = 1
    operation_index: int = 0
    variable_labels: tuple[str, ...] = ()
    prior_gaussian_mode: ArithmeticMode = "exact"

    def __post_init__(self) -> None:
        if type(self.calculation_requested) is not bool:
            raise SessionDocumentError("Inverse calculation_requested must be boolean.")
        if type(self.prior_gaussian_mode) is not str or self.prior_gaussian_mode not in {"exact", "approximate"}:
            raise SessionDocumentError("Prior Gaussian arithmetic mode must be exact or approximate.")
        if type(self.stage) is not int or self.stage not in {1, 2, 3}:
            raise SessionDocumentError("Inverse stage must be 1, 2, or 3.")
        _bounded_index(self.operation_index, "Inverse operation_index")
        labels = tuple(self.variable_labels)
        if len(labels) > 20 or any(type(item) is not str or not item.strip() or len(item) > MAX_TEXT_CHARS for item in labels):
            raise SessionDocumentError("Inverse variable labels must be nonempty text, up to 120 characters and 20 labels.")
        if len(set(labels)) != len(labels):
            raise SessionDocumentError("Inverse variable labels must be unique.")
        if not self.calculation_requested and (self.stage != 1 or self.operation_index != 0):
            raise SessionDocumentError("An unsolved inverse draft must remain at stage 1 and operation 0.")
        object.__setattr__(self, "variable_labels", labels)


@dataclass(frozen=True, slots=True)
class SessionPosition:
    history_id: str
    branch_id: str
    step_id: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "history_id", _stable_id(self.history_id, "history_id"))
        object.__setattr__(self, "branch_id", _stable_id(self.branch_id, "branch_id"))
        if self.step_id is not None:
            object.__setattr__(self, "step_id", _stable_id(self.step_id, "step_id"))


@dataclass(frozen=True, slots=True)
class SessionAnchor:
    branch_id: str
    step_id: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "branch_id", _stable_id(self.branch_id, "anchor branch_id"))
        if self.step_id is not None:
            object.__setattr__(self, "step_id", _stable_id(self.step_id, "anchor step_id"))


@dataclass(frozen=True, slots=True)
class SessionOperation:
    kind: Literal["swap", "scale", "replace", "divide"]
    target: int
    source: int | None = None
    factor: object | None = None

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in {"swap", "scale", "replace", "divide"}:
            raise SessionDocumentError("Operation kind must be swap, scale, replace, or divide.")
        _bounded_index(self.target, "Operation target")
        if self.kind == "swap":
            _bounded_index(self.source, "Operation source")
            if self.target == self.source or self.factor is not None:
                raise SessionDocumentError("A swap needs distinct rows and has no factor.")
        elif self.kind == "scale" or self.kind == "divide":
            if self.source is not None:
                raise SessionDocumentError(f"A {self.kind} operation has no source row.")
            self._check_factor()
            if self.factor == 0:
                raise SessionDocumentError(f"A {self.kind} factor cannot be zero.")
        else:
            _bounded_index(self.source, "Operation source")
            if self.target == self.source:
                raise SessionDocumentError("A replacement needs distinct source and target rows.")
            self._check_factor()

    def _check_factor(self) -> None:
        if type(self.factor) is not Fraction and type(self.factor) is not float:
            raise SessionDocumentError("Operation factor must be a canonical Fraction or binary64 float.")
        if type(self.factor) is float and not math.isfinite(self.factor):
            raise SessionDocumentError("Approximate operation factors must be finite.")


@dataclass(frozen=True, slots=True)
class SessionPivot:
    row: int
    column: int

    def __post_init__(self) -> None:
        _bounded_index(self.row, "Pivot row")
        _bounded_index(self.column, "Pivot column")


@dataclass(frozen=True, slots=True)
class LegacySolverOrigin:
    input_semantics: Literal["guarded_decimal", "binary_float_or_mixed"]
    kind: Literal["legacy_solver"] = "legacy_solver"
    algorithm: Literal["legacy-gaussian-elimination-v1"] = "legacy-gaussian-elimination-v1"
    policy: Literal["default-numerical-policy-v1"] = "default-numerical-policy-v1"

    def __post_init__(self) -> None:
        if type(self.input_semantics) is not str or self.input_semantics not in {"guarded_decimal", "binary_float_or_mixed"}:
            raise SessionDocumentError("Legacy solver input_semantics is unsupported.")
        if (type(self.kind) is not str or type(self.algorithm) is not str or type(self.policy) is not str
                or self.kind != "legacy_solver" or self.algorithm != "legacy-gaussian-elimination-v1"
                or self.policy != "default-numerical-policy-v1"):
            raise SessionDocumentError("Legacy solver origin must identify the supported algorithm and policy.")


StepOrigin: TypeAlias = Literal["manual"] | LegacySolverOrigin | None


@dataclass(frozen=True, slots=True)
class SessionStep:
    step_id: str
    operation: SessionOperation
    pivot: SessionPivot | None
    origin: StepOrigin = None
    forced_zero_column: int | None = None
    certified_zero_columns: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "step_id", _stable_id(self.step_id, "step_id"))
        if not isinstance(self.operation, SessionOperation):
            raise SessionDocumentError("A session step needs a validated operation.")
        if self.pivot is not None and not isinstance(self.pivot, SessionPivot):
            raise SessionDocumentError("A step pivot must be a validated pivot or null.")
        if self.origin is not None and self.origin != "manual" and not isinstance(self.origin, LegacySolverOrigin):
            raise SessionDocumentError("Step origin must be manual, a legacy solver origin, or absent.")
        if self.forced_zero_column is not None:
            _bounded_index(self.forced_zero_column, "Forced zero column")
        columns = tuple(self.certified_zero_columns)
        for column in columns:
            _bounded_index(column, "Certified zero column")
        if len(set(columns)) != len(columns):
            raise SessionDocumentError("Certified zero columns may not repeat.")
        if self.forced_zero_column in columns:
            raise SessionDocumentError("A forced pivot zero cannot also be listed as certified.")
        object.__setattr__(self, "certified_zero_columns", columns)


@dataclass(frozen=True, slots=True)
class SessionBranch:
    branch_id: str
    name: str
    anchor: SessionAnchor | None
    steps: tuple[SessionStep, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "branch_id", _stable_id(self.branch_id, "branch_id"))
        object.__setattr__(self, "name", _label(self.name, "Branch name"))
        if self.anchor is not None and not isinstance(self.anchor, SessionAnchor):
            raise SessionDocumentError("A branch anchor must be a validated anchor or null.")
        steps = tuple(self.steps)
        if any(not isinstance(step, SessionStep) for step in steps):
            raise SessionDocumentError("A branch may contain only validated session steps.")
        object.__setattr__(self, "steps", steps)


@dataclass(frozen=True, slots=True)
class SessionRoot:
    branch_id: str
    mode: ArithmeticMode
    input: ProblemDocument

    def __post_init__(self) -> None:
        object.__setattr__(self, "branch_id", _stable_id(self.branch_id, "root branch_id"))
        if type(self.mode) is not str or self.mode not in {"exact", "approximate"}:
            raise SessionDocumentError("Committed root mode must be exact or approximate.")
        if not isinstance(self.input, ProblemDocument):
            raise SessionDocumentError("Committed root input must be a ProblemDocument.")
        validate_committed_root(self)


@dataclass(frozen=True, slots=True)
class SessionHistory:
    history_id: str
    root: SessionRoot
    branches: tuple[SessionBranch, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "history_id", _stable_id(self.history_id, "history_id"))
        if not isinstance(self.root, SessionRoot):
            raise SessionDocumentError("History root must be a validated committed root.")
        branches = tuple(self.branches)
        if not branches or any(not isinstance(branch, SessionBranch) for branch in branches):
            raise SessionDocumentError("A history needs at least one validated branch.")
        object.__setattr__(self, "branches", branches)


@dataclass(frozen=True, slots=True)
class SessionBookmark:
    bookmark_id: str
    label: str
    position: SessionPosition

    def __post_init__(self) -> None:
        object.__setattr__(self, "bookmark_id", _stable_id(self.bookmark_id, "bookmark_id"))
        object.__setattr__(self, "label", _label(self.label, "Bookmark label"))
        if not isinstance(self.position, SessionPosition):
            raise SessionDocumentError("Bookmark position must be validated.")


@dataclass(frozen=True, slots=True)
class SessionNote:
    note_id: str
    text: str
    position: SessionPosition

    def __post_init__(self) -> None:
        object.__setattr__(self, "note_id", _stable_id(self.note_id, "note_id"))
        object.__setattr__(self, "text", _label(self.text, "Note text", maximum=MAX_NOTE_CHARS, allow_empty=True))
        if not isinstance(self.position, SessionPosition):
            raise SessionDocumentError("Note position must be validated.")


@dataclass(frozen=True, slots=True)
class SessionLessonContext:
    lesson_id: str
    exercise_id: str
    activity: Literal["worked_example", "guided", "challenge"]
    progress: Literal["not_started", "in_progress", "completed"]
    resume_position: SessionPosition | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "lesson_id", _slug(self.lesson_id, "lesson_id"))
        object.__setattr__(self, "exercise_id", _slug(self.exercise_id, "exercise_id"))
        if type(self.activity) is not str or self.activity not in {"worked_example", "guided", "challenge"}:
            raise SessionDocumentError("Lesson activity is unsupported.")
        if type(self.progress) is not str or self.progress not in {"not_started", "in_progress", "completed"}:
            raise SessionDocumentError("Lesson progress is unsupported.")
        if self.resume_position is not None and not isinstance(self.resume_position, SessionPosition):
            raise SessionDocumentError("Lesson resume position must be validated or null.")


@dataclass(frozen=True, slots=True)
class SessionAttemptSubmission:
    kind: Literal["swap", "scale", "replace"]
    target: int
    source: int | None = None
    factor_text: str | None = None

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in {"swap", "scale", "replace"}:
            raise SessionDocumentError("Practice submission kind must be swap, scale, or replace.")
        _bounded_index(self.target, "Attempt target")
        if self.kind == "swap":
            _bounded_index(self.source, "Attempt source")
            if self.source == self.target or self.factor_text is not None:
                raise SessionDocumentError("Swap submissions need distinct rows and no factor text.")
        elif self.kind == "scale":
            if self.source is not None or self.factor_text is None:
                raise SessionDocumentError("Scale submissions need factor text and no source row.")
            _label(self.factor_text, "Attempt factor text", maximum=MAX_CELL_CHARS, allow_empty=True)
        else:
            _bounded_index(self.source, "Attempt source")
            if self.source == self.target or self.factor_text is None:
                raise SessionDocumentError("Replace submissions need distinct rows and factor text.")
            _label(self.factor_text, "Attempt factor text", maximum=MAX_CELL_CHARS, allow_empty=True)


@dataclass(frozen=True, slots=True)
class SessionEnteredRow:
    row: int
    cells: tuple[str, ...]

    def __post_init__(self) -> None:
        _bounded_index(self.row, "Entered row")
        cells = tuple(self.cells)
        if any(type(cell) is not str or len(cell) > MAX_CELL_CHARS for cell in cells):
            raise SessionDocumentError("Entered row cells must be strings of at most 256 characters.")
        object.__setattr__(self, "cells", cells)


@dataclass(frozen=True, slots=True)
class SessionAttempt:
    attempt_id: str
    lesson_id: str
    exercise_id: str
    position: SessionPosition
    submission: SessionAttemptSubmission
    entered_rows: tuple[SessionEnteredRow, ...]
    hints_used: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "attempt_id", _stable_id(self.attempt_id, "attempt_id"))
        object.__setattr__(self, "lesson_id", _slug(self.lesson_id, "lesson_id"))
        object.__setattr__(self, "exercise_id", _slug(self.exercise_id, "exercise_id"))
        if not isinstance(self.position, SessionPosition):
            raise SessionDocumentError("Attempt position must be validated.")
        if not isinstance(self.submission, SessionAttemptSubmission):
            raise SessionDocumentError("Attempt submission must be a validated raw proposal.")
        rows = tuple(self.entered_rows)
        if len(rows) > MAX_ATTEMPT_ROWS or any(not isinstance(row, SessionEnteredRow) for row in rows):
            raise SessionDocumentError("An attempt may contain at most two validated entered rows.")
        if len({row.row for row in rows}) != len(rows):
            raise SessionDocumentError("An attempt cannot repeat an entered row.")
        hints = tuple(self.hints_used)
        if len(hints) > MAX_HINTS or any(
            type(item) is not str or item not in {"purpose", "operation", "arithmetic"}
            for item in hints
        ):
            raise SessionDocumentError("Attempt hints must be a bounded sequence of supported hint levels.")
        object.__setattr__(self, "entered_rows", rows)
        object.__setattr__(self, "hints_used", hints)


@dataclass(frozen=True, slots=True)
class SessionDocument:
    session_id: str
    title: str
    draft: SessionDraft
    histories: tuple[SessionHistory, ...] = ()
    active_position: SessionPosition | None = None
    bookmarks: tuple[SessionBookmark, ...] = ()
    notes: tuple[SessionNote, ...] = ()
    lesson_context: SessionLessonContext | None = None
    attempts: tuple[SessionAttempt, ...] = ()
    method: SessionMethod = "gaussian"
    inverse_state: InverseSessionState | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "session_id", _stable_id(self.session_id, "session_id"))
        object.__setattr__(self, "title", _label(self.title, "Session title"))
        if not isinstance(self.draft, SessionDraft):
            raise SessionDocumentError("A session needs a validated editable draft.")
        if type(self.method) is not str or self.method not in {"gaussian", "matrix_inverse"}:
            raise SessionDocumentError("Session method must be gaussian or matrix_inverse.")
        if self.method == "gaussian" and self.inverse_state is not None:
            raise SessionDocumentError("Gaussian sessions cannot carry inverse state.")
        if self.method == "matrix_inverse" and not isinstance(self.inverse_state, InverseSessionState):
            raise SessionDocumentError("Matrix-inverse sessions require validated inverse state.")
        histories = tuple(self.histories)
        bookmarks = tuple(self.bookmarks)
        notes = tuple(self.notes)
        attempts = tuple(self.attempts)
        if any(not isinstance(item, SessionHistory) for item in histories):
            raise SessionDocumentError("Session histories must be validated history records.")
        if self.active_position is not None and not isinstance(self.active_position, SessionPosition):
            raise SessionDocumentError("Active position must be validated or null.")
        if any(not isinstance(item, SessionBookmark) for item in bookmarks):
            raise SessionDocumentError("Bookmarks must be validated records.")
        if any(not isinstance(item, SessionNote) for item in notes):
            raise SessionDocumentError("Notes must be validated records.")
        if self.lesson_context is not None and not isinstance(self.lesson_context, SessionLessonContext):
            raise SessionDocumentError("Lesson context must be validated or null.")
        if any(not isinstance(item, SessionAttempt) for item in attempts):
            raise SessionDocumentError("Attempts must be validated records.")
        object.__setattr__(self, "histories", histories)
        object.__setattr__(self, "bookmarks", bookmarks)
        object.__setattr__(self, "notes", notes)
        object.__setattr__(self, "attempts", attempts)
        validate_session_document(self)


def validate_committed_root(root: SessionRoot) -> None:
    """Validate a committed matrix completely in its recorded arithmetic mode."""

    if not isinstance(root, SessionRoot):
        raise SessionDocumentError("Expected a validated committed root.")
    try:
        if root.mode == "exact":
            for row in root.input.cells:
                for cell in row:
                    parse_exact(cell)
        else:
            parse_matrix(root.input.cells, variable_count=root.input.variable_count,
                         equation_count=root.input.equation_count)
    except (ArithmeticError, TypeError, ValueError) as error:
        raise SessionDocumentError(f"Committed {root.mode} root input is invalid: {error}") from None


def validate_session_document(document: SessionDocument) -> None:
    """Validate global IDs, operation modes, anchors, positions, and all count bounds."""

    if document.method == "matrix_inverse":
        raw = document.draft.input
        state = document.inverse_state
        assert state is not None
        if state.calculation_requested and raw.equation_count != raw.variable_count:
            raise SessionDocumentError("Matrix-inverse input must be square.")
        if state.variable_labels and len(state.variable_labels) != raw.variable_count:
            raise SessionDocumentError("Inverse variable-label count must match the coefficient-matrix dimension.")

    if len(document.histories) > MAX_BRANCHES:
        raise SessionDocumentError("A session cannot contain more histories than its 32-branch limit.")
    if len(document.bookmarks) > MAX_BOOKMARKS:
        raise SessionDocumentError(f"A session may contain at most {MAX_BOOKMARKS} bookmarks.")
    if len(document.notes) > MAX_NOTES:
        raise SessionDocumentError(f"A session may contain at most {MAX_NOTES} notes.")
    if len(document.attempts) > MAX_ATTEMPTS:
        raise SessionDocumentError(f"A session may contain at most {MAX_ATTEMPTS} attempts.")

    defined_ids: set[str] = {document.session_id}
    histories: dict[str, SessionHistory] = {}
    branch_count = 0
    operation_count = 0
    positions: dict[tuple[str, str], set[str | None]] = {}

    def define(identifier: str) -> None:
        if identifier in defined_ids:
            raise SessionDocumentError(f"Stable ID {identifier!r} is defined more than once.")
        defined_ids.add(identifier)

    for history in document.histories:
        define(history.history_id)
        if history.history_id in histories:
            raise SessionDocumentError("History IDs must be unique.")
        histories[history.history_id] = history
        branches: dict[str, SessionBranch] = {}
        root_branches: list[SessionBranch] = []
        direct_steps: dict[str, set[str]] = {}
        for branch in history.branches:
            branch_count += 1
            if branch_count > MAX_BRANCHES:
                raise SessionDocumentError(f"A session may contain at most {MAX_BRANCHES} branches including roots.")
            define(branch.branch_id)
            if branch.branch_id in branches:
                raise SessionDocumentError("Branch IDs must be unique within a history.")
            branches[branch.branch_id] = branch
            if branch.anchor is None:
                root_branches.append(branch)
            step_ids: set[str] = set()
            for step in branch.steps:
                define(step.step_id)
                step_ids.add(step.step_id)
                operation_count += 1
                if operation_count > MAX_STORED_OPERATIONS:
                    raise SessionDocumentError(f"A session may contain at most {MAX_STORED_OPERATIONS} stored operations.")
                _validate_step_for_history(step, history.root)
            direct_steps[branch.branch_id] = step_ids
        if len(root_branches) != 1 or root_branches[0].branch_id != history.root.branch_id:
            raise SessionDocumentError("Each history must define exactly its referenced root branch with a null anchor.")
        if len(branches) != len(history.branches):
            raise SessionDocumentError("Branch IDs must be unique within a history.")
        if history.root.branch_id not in branches:
            raise SessionDocumentError("A history root must reference one defined branch.")
        _validate_branch_graph(history, branches, direct_steps)
        for branch in branches.values():
            positions[(history.history_id, branch.branch_id)] = {None, *direct_steps[branch.branch_id]}

    if branch_count > MAX_BRANCHES:
        raise SessionDocumentError(f"A session may contain at most {MAX_BRANCHES} branches including roots.")

    def check_position(position: SessionPosition | None, label: str) -> None:
        if position is None:
            return
        valid_steps = positions.get((position.history_id, position.branch_id))
        if valid_steps is None or position.step_id not in valid_steps:
            raise SessionDocumentError(f"{label} must reference a defined branch and one of its direct steps or its start snapshot.")

    check_position(document.active_position, "Active position")
    for bookmark in document.bookmarks:
        define(bookmark.bookmark_id)
        check_position(bookmark.position, "Bookmark position")
    for note in document.notes:
        define(note.note_id)
        check_position(note.position, "Note position")
    if document.lesson_context is not None:
        check_position(document.lesson_context.resume_position, "Lesson resume position")
    for attempt in document.attempts:
        define(attempt.attempt_id)
        check_position(attempt.position, "Attempt position")
        history = histories[attempt.position.history_id]
        width = history.root.input.variable_count + 1
        height = history.root.input.equation_count
        if attempt.submission.target >= height or (attempt.submission.source is not None and attempt.submission.source >= height):
            raise SessionDocumentError("Attempt row indexes must fit the committed matrix.")
        if any(row.row >= height or len(row.cells) != width for row in attempt.entered_rows):
            raise SessionDocumentError("Attempt entered rows must fit the committed matrix dimensions.")


def _validate_step_for_history(step: SessionStep, root: SessionRoot) -> None:
    height = root.input.equation_count
    width = root.input.variable_count + 1
    operation = step.operation
    if operation.target >= height or (operation.source is not None and operation.source >= height):
        raise SessionDocumentError("Operation row indexes must fit the committed root.")
    if step.pivot is not None and (step.pivot.row >= height or step.pivot.column >= width):
        raise SessionDocumentError("Explanatory pivot coordinates must fit the committed root.")
    if step.forced_zero_column is not None and step.forced_zero_column >= width:
        raise SessionDocumentError("Forced zero column must fit the committed root.")
    if any(column >= width for column in step.certified_zero_columns):
        raise SessionDocumentError("Certified zero columns must fit the committed root.")
    if root.mode == "exact":
        if operation.kind not in {"swap", "scale", "replace"} or step.origin is not None or step.forced_zero_column is not None or step.certified_zero_columns:
            raise SessionDocumentError("Exact steps require exact swap/scale/replace operations without approximate provenance.")
        if operation.factor is not None and type(operation.factor) is not Fraction:
            raise SessionDocumentError("Exact step factors must be canonical Fractions.")
        if operation.kind == "scale" and operation.factor == 0:
            raise SessionDocumentError("Exact scale factors cannot be zero.")
    else:
        if type(step.origin) is str and step.origin == "manual":
            if step.forced_zero_column is not None or step.certified_zero_columns:
                raise SessionDocumentError("Manual approximate steps cannot import zero-forcing or certification claims.")
        elif isinstance(step.origin, LegacySolverOrigin):
            if operation.kind not in {"swap", "divide", "replace"}:
                raise SessionDocumentError("The legacy solver origin has an unsupported operation kind.")
            if operation.factor is not None and type(operation.factor) is not float:
                raise SessionDocumentError("Legacy solver factors must be binary64 values.")
            if operation.kind != "replace" and (step.forced_zero_column is not None or step.certified_zero_columns):
                raise SessionDocumentError("Only regenerated replacement steps may claim forced or certified zeros.")
            if operation.kind == "replace" and step.forced_zero_column != (None if step.pivot is None else step.pivot.column):
                raise SessionDocumentError("A solver replacement's forced-zero column must equal its recorded pivot column.")
            if step.forced_zero_column in step.certified_zero_columns:
                raise SessionDocumentError("A forced zero cannot also be a certified shadow zero.")
        else:
            raise SessionDocumentError("Approximate steps must explicitly identify manual or trusted solver origin.")
        if operation.factor is not None and type(operation.factor) is not float:
            raise SessionDocumentError("Approximate operation factors must remain binary64 floats.")
        if operation.kind in {"scale", "divide"} and operation.factor == 0.0:
            raise SessionDocumentError(f"Approximate {operation.kind} factors cannot be zero.")


def _validate_branch_graph(
    history: SessionHistory,
    branches: dict[str, SessionBranch],
    direct_steps: dict[str, set[str]],
) -> None:
    state: dict[str, int] = {}

    def visit(branch_id: str, trail: tuple[str, ...]) -> None:
        marker = state.get(branch_id, 0)
        if marker == 2:
            return
        if marker == 1:
            raise SessionDocumentError("Branch anchors contain a cycle: " + " -> ".join((*trail, branch_id)))
        branch = branches.get(branch_id)
        if branch is None:
            raise SessionDocumentError("A branch anchor names a missing parent branch.")
        state[branch_id] = 1
        anchor = branch.anchor
        if anchor is None:
            if branch_id != history.root.branch_id:
                raise SessionDocumentError("Only the defined root branch may have a null anchor.")
        else:
            if anchor.branch_id == branch_id:
                raise SessionDocumentError("A branch cannot anchor to itself.")
            if anchor.branch_id not in branches:
                raise SessionDocumentError("A branch anchor must stay inside its history.")
            if anchor.step_id is not None and anchor.step_id not in direct_steps[anchor.branch_id]:
                raise SessionDocumentError("A branch must anchor to a direct parent step, not an inherited step.")
            visit(anchor.branch_id, (*trail, branch_id))
        state[branch_id] = 2

    for branch_id in branches:
        visit(branch_id, ())


def _parse_input(value: object, label: str) -> ProblemDocument:
    mapping = _field_object(value, {"format", "version", "equation_count", "variable_count", "cells"}, label)
    try:
        return ProblemDocument.from_mapping(mapping)
    except (ProblemDocumentError, TypeError, ValueError) as error:
        raise SessionDocumentError(f"{label} is invalid: {error}") from None


def _parse_position(value: object, label: str) -> SessionPosition:
    fields = _field_object(value, {"history_id", "branch_id", "step_id"}, label)
    try:
        return SessionPosition(fields["history_id"], fields["branch_id"], fields["step_id"])
    except (TypeError, ValueError) as error:
        raise SessionDocumentError(f"{label} is invalid: {error}") from None


def _parse_operation(value: object, mode: ArithmeticMode) -> SessionOperation:
    if type(value) is not dict:
        raise SessionDocumentError("An operation must be an object.")
    kind = value.get("kind")
    if type(kind) is not str:
        raise SessionDocumentError("Operation kind must be text.")
    if kind == "swap":
        fields = _field_object(value, {"kind", "target", "source"}, "swap operation")
        return SessionOperation("swap", _bounded_index(fields["target"], "Operation target"), _bounded_index(fields["source"], "Operation source"))
    if kind in {"scale", "divide"}:
        if kind == "divide" and mode != "approximate":
            raise SessionDocumentError("Legacy divide is only valid in approximate histories.")
        fields = _field_object(value, {"kind", "target", "factor"}, f"{kind} operation")
        factor = _parse_factor(fields["factor"], mode)
        return SessionOperation(kind, _bounded_index(fields["target"], "Operation target"), factor=factor)
    if kind == "replace":
        fields = _field_object(value, {"kind", "target", "source", "factor"}, "replace operation")
        factor = _parse_factor(fields["factor"], mode)
        return SessionOperation("replace", _bounded_index(fields["target"], "Operation target"), _bounded_index(fields["source"], "Operation source"), factor)
    raise SessionDocumentError("Operation kind must be swap, scale, replace, or approximate divide.")


def _parse_factor(value: object, mode: ArithmeticMode) -> Fraction | float:
    try:
        if mode == "exact":
            return decode_rational(value)
        fields = _field_object(value, {"encoding", "value"}, "approximate factor")
        if fields["encoding"] != "binary64-shortest":
            raise SessionDocumentError("Approximate factors must use binary64-shortest encoding.")
        return _canonical_binary64(fields["value"])
    except SessionDocumentError:
        raise
    except (ArithmeticError, TypeError, ValueError) as error:
        raise SessionDocumentError(f"Operation factor is invalid: {error}") from None


def _parse_step(value: object, mode: ArithmeticMode) -> SessionStep:
    if mode == "exact":
        fields = _field_object(value, {"step_id", "operation", "pivot"}, "exact step")
        origin = None
        forced = None
        certified: tuple[int, ...] = ()
    else:
        fields = _field_object(value, {"step_id", "operation", "pivot", "origin", "forced_zero_column", "certified_zero_columns"}, "approximate step")
        raw_origin = fields["origin"]
        if raw_origin == "manual":
            origin: StepOrigin = "manual"
        else:
            origin_fields = _field_object(raw_origin, {"kind", "algorithm", "policy", "input_semantics"}, "legacy solver origin")
            try:
                origin = LegacySolverOrigin(
                    origin_fields["input_semantics"],
                    origin_fields["kind"],
                    origin_fields["algorithm"],
                    origin_fields["policy"],
                )
            except (TypeError, ValueError) as error:
                raise SessionDocumentError(f"Legacy solver origin is invalid: {error}") from None
        forced = None if fields["forced_zero_column"] is None else _bounded_index(fields["forced_zero_column"], "Forced zero column")
        certified = tuple(_bounded_index(item, "Certified zero column") for item in _array(fields["certified_zero_columns"], "Certified zero columns", 21))
    pivot_value = fields["pivot"]
    if pivot_value is None:
        pivot = None
    else:
        pivot_fields = _field_object(pivot_value, {"row", "column"}, "pivot")
        pivot = SessionPivot(_bounded_index(pivot_fields["row"], "Pivot row"), _bounded_index(pivot_fields["column"], "Pivot column"))
    try:
        return SessionStep(
            _stable_id(fields["step_id"], "step_id"),
            _parse_operation(fields["operation"], mode),
            pivot,
            origin,
            forced,
            certified,
        )
    except (TypeError, ValueError) as error:
        raise SessionDocumentError(f"Session step is invalid: {error}") from None


def _parse_history(value: object) -> SessionHistory:
    fields = _field_object(value, {"history_id", "root", "branches"}, "history")
    root_fields = _field_object(fields["root"], {"branch_id", "mode", "input"}, "history root")
    mode = root_fields["mode"]
    try:
        root = SessionRoot(_stable_id(root_fields["branch_id"], "root branch_id"), mode, _parse_input(root_fields["input"], "committed root input"))
    except (TypeError, ValueError) as error:
        raise SessionDocumentError(f"Committed root is invalid: {error}") from None
    branches: list[SessionBranch] = []
    for raw_branch in _array(fields["branches"], "History branches", MAX_BRANCHES):
        branch_fields = _field_object(raw_branch, {"branch_id", "name", "anchor", "steps"}, "branch")
        anchor_value = branch_fields["anchor"]
        if anchor_value is None:
            anchor = None
        else:
            anchor_fields = _field_object(anchor_value, {"branch_id", "step_id"}, "branch anchor")
            try:
                anchor = SessionAnchor(anchor_fields["branch_id"], anchor_fields["step_id"])
            except (TypeError, ValueError) as error:
                raise SessionDocumentError(f"Branch anchor is invalid: {error}") from None
        steps = tuple(_parse_step(raw_step, mode) for raw_step in _array(branch_fields["steps"], "Branch steps", MAX_STORED_OPERATIONS))
        branches.append(SessionBranch(branch_fields["branch_id"], branch_fields["name"], anchor, steps))
    try:
        return SessionHistory(fields["history_id"], root, tuple(branches))
    except (TypeError, ValueError) as error:
        raise SessionDocumentError(f"History is invalid: {error}") from None


def _parse_bookmark(value: object) -> SessionBookmark:
    fields = _field_object(value, {"bookmark_id", "label", "position"}, "bookmark")
    return SessionBookmark(fields["bookmark_id"], fields["label"], _parse_position(fields["position"], "bookmark position"))


def _parse_note(value: object) -> SessionNote:
    fields = _field_object(value, {"note_id", "text", "position"}, "note")
    return SessionNote(fields["note_id"], fields["text"], _parse_position(fields["position"], "note position"))


def _parse_lesson(value: object) -> SessionLessonContext | None:
    if value is None:
        return None
    fields = _field_object(value, {"lesson_id", "exercise_id", "activity", "progress", "resume_position"}, "lesson context")
    resume = None if fields["resume_position"] is None else _parse_position(fields["resume_position"], "lesson resume position")
    return SessionLessonContext(fields["lesson_id"], fields["exercise_id"], fields["activity"], fields["progress"], resume)


def _parse_attempt(value: object) -> SessionAttempt:
    fields = _field_object(value, {"attempt_id", "lesson_id", "exercise_id", "position", "submission", "entered_rows", "hints_used"}, "attempt")
    submission_fields = fields["submission"]
    if type(submission_fields) is not dict:
        raise SessionDocumentError("Attempt submission must be an object.")
    kind = submission_fields.get("kind")
    expected = {"kind", "target", "source"} if kind == "swap" else {"kind", "target", "factor_text"} if kind == "scale" else {"kind", "target", "source", "factor_text"} if kind == "replace" else set()
    submission_fields = _field_object(submission_fields, expected, "attempt submission")
    submission = SessionAttemptSubmission(
        kind,
        _bounded_index(submission_fields["target"], "Attempt target"),
        None if "source" not in submission_fields else _bounded_index(submission_fields["source"], "Attempt source"),
        submission_fields.get("factor_text"),
    )
    rows: list[SessionEnteredRow] = []
    for item in _array(fields["entered_rows"], "Attempt entered rows", MAX_ATTEMPT_ROWS):
        row_fields = _field_object(item, {"row", "cells"}, "entered row")
        cells = _array(row_fields["cells"], "Entered row cells", 21)
        rows.append(SessionEnteredRow(_bounded_index(row_fields["row"], "Entered row"), cells))
    hints = _array(fields["hints_used"], "Attempt hints", MAX_HINTS)
    return SessionAttempt(fields["attempt_id"], fields["lesson_id"], fields["exercise_id"],
                          _parse_position(fields["position"], "attempt position"), submission,
                          tuple(rows), hints)


def _preflight_json(text: str) -> None:
    """Count JSON value nodes and nesting before handing text to json.loads."""

    length = len(text)
    index = 0
    nodes = 0
    stack: list[list[str]] = []
    root_state = "value"

    def skip_space(position: int) -> int:
        while position < length and text[position] in _JSON_WHITESPACE:
            position += 1
        return position

    def string_end(position: int) -> int:
        position += 1
        while position < length:
            char = text[position]
            if char == '"':
                return position + 1
            if char == "\\":
                position += 2
            else:
                position += 1
        return length

    def value_end(position: int) -> tuple[int, bool]:
        nonlocal nodes
        if position >= length:
            return position, False
        char = text[position]
        nodes += 1
        if nodes > MAX_JSON_VALUE_NODES:
            raise SessionDocumentError(f"Session JSON exceeds the {MAX_JSON_VALUE_NODES}-node limit.")
        if char == "{":
            if len(stack) + 1 > MAX_NESTING_DEPTH:
                raise SessionDocumentError(f"Session JSON exceeds the {MAX_NESTING_DEPTH}-level nesting limit.")
            stack.append(["object", "key_or_end"])
            return position + 1, True
        if char == "[":
            if len(stack) + 1 > MAX_NESTING_DEPTH:
                raise SessionDocumentError(f"Session JSON exceeds the {MAX_NESTING_DEPTH}-level nesting limit.")
            stack.append(["array", "value_or_end"])
            return position + 1, True
        if char == '"':
            return string_end(position), False
        while position < length and text[position] not in _JSON_WHITESPACE + ",]}:":
            position += 1
        return position, False

    index = skip_space(index)
    if index >= length:
        raise SessionDocumentError("Session document is empty.")
    index, opened = value_end(index)
    root_state = "inside" if opened else "done"
    while stack:
        index = skip_space(index)
        if index >= length:
            break
        kind, state = stack[-1]
        char = text[index]
        if kind == "object":
            if state == "key_or_end":
                if char == "}":
                    stack.pop()
                    index += 1
                elif char == '"':
                    index = string_end(index)
                    stack[-1][1] = "colon"
                else:
                    break
            elif state == "colon":
                if char != ":":
                    break
                stack[-1][1] = "value"
                index += 1
            elif state == "value":
                stack[-1][1] = "comma_or_end"
                index, _opened = value_end(index)
            else:
                if char == ",":
                    stack[-1][1] = "key_or_end"
                    index += 1
                elif char == "}":
                    stack.pop()
                    index += 1
                else:
                    break
        else:
            if state in {"value_or_end", "value"}:
                if state == "value_or_end" and char == "]":
                    stack.pop()
                    index += 1
                else:
                    stack[-1][1] = "comma_or_end"
                    index, _opened = value_end(index)
            else:
                if char == ",":
                    stack[-1][1] = "value"
                    index += 1
                elif char == "]":
                    stack.pop()
                    index += 1
                else:
                    break
    index = skip_space(index)
    if root_state == "done":
        if index != length:
            raise SessionDocumentError("Session JSON has trailing data.")
    elif stack or index != length:
        # json.loads supplies the exact syntax diagnostic after bounded preflight.
        return


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise SessionDocumentError(f"Duplicate JSON key {key!r} is not allowed.")
        result[key] = value
    return result


def _reject_constant(value: str) -> object:
    raise SessionDocumentError(f"Non-finite JSON number {value} is not allowed.")


def parse_session_document(data: bytes | str) -> SessionDocument:
    """Decode one strict, bounded session document without opening any file."""

    if type(data) is bytes:
        if len(data) > MAX_SESSION_BYTES:
            raise SessionDocumentError(f"Session exceeds the {MAX_SESSION_BYTES}-byte limit.")
        try:
            text = data.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise SessionDocumentError(f"Session is not valid UTF-8: {error}") from None
    elif type(data) is str:
        try:
            encoded = data.encode("utf-8", errors="strict")
        except UnicodeEncodeError as error:
            raise SessionDocumentError(f"Session text is not valid UTF-8: {error}") from None
        if len(encoded) > MAX_SESSION_BYTES:
            raise SessionDocumentError(f"Session exceeds the {MAX_SESSION_BYTES}-byte limit.")
        text = data
    else:
        raise TypeError("Session input must be UTF-8 bytes or text.")
    _preflight_json(text)
    try:
        payload = json.loads(text, object_pairs_hook=_reject_duplicate_keys, parse_constant=_reject_constant)
    except SessionDocumentError:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError) as error:
        raise SessionDocumentError(f"Session JSON is invalid or too deeply nested: {error}") from None
    if type(payload) is not dict:
        raise SessionDocumentError("session document must be an object.")
    common_fields = {
        "format", "version", "session_id", "title", "draft", "histories",
        "active_position", "bookmarks", "notes", "lesson_context", "attempts",
    }
    version_value = payload.get("version")
    fields = _field_object(payload, common_fields if version_value == SESSION_VERSION else common_fields | {"method", "inverse_state"}, "session document")
    if fields["format"] != SESSION_FORMAT:
        raise SessionDocumentError("Unsupported session document format.")
    if not _is_real_int(fields["version"]) or fields["version"] not in {SESSION_VERSION, INVERSE_SESSION_VERSION}:
        raise SessionDocumentError(f"Unsupported session version {fields['version']!r}.")
    method: SessionMethod = "gaussian"
    inverse_state: InverseSessionState | None = None
    if fields["version"] == INVERSE_SESSION_VERSION:
        if fields["method"] != "matrix_inverse":
            raise SessionDocumentError("Version 2 is reserved for the matrix-inverse method.")
        state_fields = _field_object(fields["inverse_state"], {
            "calculation_requested", "stage", "operation_index", "variable_labels", "prior_gaussian_mode",
        }, "inverse_state")
        try:
            inverse_state = InverseSessionState(
                state_fields["calculation_requested"], state_fields["stage"], state_fields["operation_index"],
                tuple(_array(state_fields["variable_labels"], "Inverse variable labels", 20)),
                state_fields["prior_gaussian_mode"],
            )
        except (TypeError, ValueError) as error:
            raise SessionDocumentError(f"Inverse state is invalid: {error}") from None
        method = "matrix_inverse"
    draft_fields = _field_object(fields["draft"], {"mode", "input"}, "draft")
    try:
        draft = SessionDraft(draft_fields["mode"], _parse_input(draft_fields["input"], "draft input"))
    except (TypeError, ValueError) as error:
        raise SessionDocumentError(f"Draft is invalid: {error}") from None
    histories = tuple(_parse_history(item) for item in _array(fields["histories"], "Histories", MAX_BRANCHES))
    active_position = None if fields["active_position"] is None else _parse_position(fields["active_position"], "active position")
    bookmarks = tuple(_parse_bookmark(item) for item in _array(fields["bookmarks"], "Bookmarks", MAX_BOOKMARKS))
    notes = tuple(_parse_note(item) for item in _array(fields["notes"], "Notes", MAX_NOTES))
    lesson = _parse_lesson(fields["lesson_context"])
    attempts = tuple(_parse_attempt(item) for item in _array(fields["attempts"], "Attempts", MAX_ATTEMPTS))
    try:
        return SessionDocument(fields["session_id"], fields["title"], draft, histories,
                               active_position, bookmarks, notes, lesson, attempts, method, inverse_state)
    except (TypeError, ValueError) as error:
        raise SessionDocumentError(f"Session document is invalid: {error}") from None


def _factor_mapping(factor: Fraction | float, mode: ArithmeticMode) -> dict[str, object]:
    if mode == "exact":
        if type(factor) is not Fraction:
            raise SessionDocumentError("Exact factors must remain rational values.")
        return encode_rational(factor)
    if type(factor) is not float or not math.isfinite(factor):
        raise SessionDocumentError("Approximate factors must be finite binary64 values.")
    return {"encoding": "binary64-shortest", "value": repr(factor)}


def _operation_mapping(operation: SessionOperation, mode: ArithmeticMode) -> dict[str, object]:
    value: dict[str, object] = {"kind": operation.kind, "target": operation.target}
    if operation.source is not None:
        value["source"] = operation.source
    if operation.factor is not None:
        value["factor"] = _factor_mapping(operation.factor, mode)
    return value


def _step_mapping(step: SessionStep, mode: ArithmeticMode) -> dict[str, object]:
    pivot = None if step.pivot is None else {"row": step.pivot.row, "column": step.pivot.column}
    value: dict[str, object] = {
        "step_id": step.step_id,
        "operation": _operation_mapping(step.operation, mode),
        "pivot": pivot,
    }
    if mode == "approximate":
        if isinstance(step.origin, LegacySolverOrigin):
            origin: object = {"kind": step.origin.kind, "algorithm": step.origin.algorithm,
                              "policy": step.origin.policy, "input_semantics": step.origin.input_semantics}
        else:
            origin = step.origin
        value.update({"origin": origin, "forced_zero_column": step.forced_zero_column,
                      "certified_zero_columns": list(step.certified_zero_columns)})
    return value


def _position_mapping(position: SessionPosition | None) -> object:
    if position is None:
        return None
    return {"history_id": position.history_id, "branch_id": position.branch_id, "step_id": position.step_id}


def session_document_to_mapping(document: SessionDocument) -> dict[str, object]:
    """Return the exact version-1 wire object for inspection and tests."""

    if not isinstance(document, SessionDocument):
        raise TypeError("Expected a validated SessionDocument.")
    histories: list[dict[str, object]] = []
    for history in document.histories:
        histories.append({
            "history_id": history.history_id,
            "root": {"branch_id": history.root.branch_id, "mode": history.root.mode,
                     "input": history.root.input.to_mapping()},
            "branches": [{
                "branch_id": branch.branch_id,
                "name": branch.name,
                "anchor": None if branch.anchor is None else {
                    "branch_id": branch.anchor.branch_id, "step_id": branch.anchor.step_id,
                },
                "steps": [_step_mapping(step, history.root.mode) for step in branch.steps],
            } for branch in history.branches],
        })
    result = {
        "format": SESSION_FORMAT,
        "version": INVERSE_SESSION_VERSION if document.method == "matrix_inverse" else SESSION_VERSION,
        "session_id": document.session_id,
        "title": document.title,
        "draft": {"mode": document.draft.mode, "input": document.draft.input.to_mapping()},
        "histories": histories,
        "active_position": _position_mapping(document.active_position),
        "bookmarks": [{"bookmark_id": item.bookmark_id, "label": item.label,
                       "position": _position_mapping(item.position)} for item in document.bookmarks],
        "notes": [{"note_id": item.note_id, "text": item.text,
                   "position": _position_mapping(item.position)} for item in document.notes],
        "lesson_context": None if document.lesson_context is None else {
            "lesson_id": document.lesson_context.lesson_id,
            "exercise_id": document.lesson_context.exercise_id,
            "activity": document.lesson_context.activity,
            "progress": document.lesson_context.progress,
            "resume_position": _position_mapping(document.lesson_context.resume_position),
        },
        "attempts": [{
            "attempt_id": item.attempt_id,
            "lesson_id": item.lesson_id,
            "exercise_id": item.exercise_id,
            "position": _position_mapping(item.position),
            "submission": _submission_mapping(item.submission),
            "entered_rows": [{"row": row.row, "cells": list(row.cells)} for row in item.entered_rows],
            "hints_used": list(item.hints_used),
        } for item in document.attempts],
    }
    if document.method == "matrix_inverse":
        assert document.inverse_state is not None
        result["method"] = "matrix_inverse"
        result["inverse_state"] = {
            "calculation_requested": document.inverse_state.calculation_requested,
            "stage": document.inverse_state.stage,
            "operation_index": document.inverse_state.operation_index,
            "variable_labels": list(document.inverse_state.variable_labels),
            "prior_gaussian_mode": document.inverse_state.prior_gaussian_mode,
        }
    return result


def _submission_mapping(submission: SessionAttemptSubmission) -> dict[str, object]:
    value: dict[str, object] = {"kind": submission.kind, "target": submission.target}
    if submission.source is not None:
        value["source"] = submission.source
    if submission.factor_text is not None:
        value["factor_text"] = submission.factor_text
    return value


def serialize_session_document(
    document: SessionDocument,
    *,
    cancellation: CancellationToken | None = None,
) -> bytes:
    """Encode only after the complete model and every stored branch replay pass."""

    if not isinstance(document, SessionDocument):
        raise TypeError("Expected a validated SessionDocument.")
    # Imported lazily to keep the model module independent from replay internals.
    from core.session_replay import validate_all_session_replays

    if cancellation is not None:
        cancellation.check()
    validate_all_session_replays(document, cancellation=cancellation)
    try:
        if cancellation is not None:
            cancellation.check()
        text = json.dumps(session_document_to_mapping(document), ensure_ascii=False,
                          allow_nan=False, indent=2) + "\n"
        result = text.encode("utf-8", errors="strict")
        if cancellation is not None:
            cancellation.check()
    except (UnicodeError, TypeError, ValueError, OverflowError) as error:
        raise SessionDocumentError(f"Session cannot be encoded as valid UTF-8 JSON: {error}") from None
    if len(result) > MAX_SESSION_BYTES:
        raise SessionDocumentError(f"Session exceeds the {MAX_SESSION_BYTES}-byte limit.")
    return result


__all__ = [
    "ArithmeticMode", "LegacySolverOrigin", "MAX_ATTEMPTS", "MAX_BOOKMARKS",
    "MAX_BRANCHES", "MAX_JSON_VALUE_NODES", "MAX_NESTING_DEPTH", "MAX_NOTES",
    "MAX_NOTE_CHARS", "MAX_SESSION_BYTES", "MAX_STORED_OPERATIONS", "SessionAnchor",
    "SessionAttempt", "SessionAttemptSubmission", "SessionBookmark", "SessionBranch",
    "SessionDocument", "SessionDocumentError", "SessionDraft", "SessionEnteredRow", "SessionMethod",
    "SessionHistory", "SessionLessonContext", "SessionNote", "SessionOperation",
    "SessionPivot", "SessionPosition", "SessionRoot", "SessionStep", "InverseSessionState", "parse_session_document",
    "serialize_session_document", "session_document_to_mapping", "validate_committed_root",
    "validate_session_document",
]
