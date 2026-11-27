"""Pure, bounded lesson-catalogue parsing and exact-content verification.

This module owns immutable lesson data only. It has no filesystem, UI,
controller, session, or progress side effects. A future host may load the
catalogue and decide how to persist real learner activity.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Final

from core.exact_numbers import check_rational_complexity, decode_rational, encode_rational, parse_exact
from core.exact_solver import solve_exact
from core.job_control import CancellationToken


MAX_CATALOG_BYTES: Final = 256 * 1024
MAX_JSON_DEPTH: Final = 16
MAX_JSON_NODES: Final = 100_000
MAX_LESSONS: Final = 7
MAX_ENTRIES_PER_LESSON: Final = 9
MAX_CATALOG_ENTRIES: Final = MAX_LESSONS * MAX_ENTRIES_PER_LESSON
MAX_TITLE_CHARS: Final = 80
MAX_CONCEPT_CHARS: Final = 4_000
MAX_PROMPT_CHARS: Final = 600
MAX_OBJECTIVES_PER_LESSON: Final = 8
MAX_OBJECTIVE_REFS_PER_ENTRY: Final = 8

LESSON_IDS: Final = (
    "augmented-notation",
    "row-swaps",
    "signed-pivot-normalization",
    "row-replacement-constants",
    "back-substitution",
    "contradictions",
    "free-variables",
)
ACTIVITIES: Final = ("worked_example", "guided", "independent_challenge")
OUTCOME_KINDS: Final = ("unique", "infinite", "no_solution")
_GOAL_KINDS: Final = frozenset({
    "swap_for_pivot",
    "normalize_pivot",
    "clear_below_pivot",
    "move_contradiction",
    "normalize_contradiction",
    "clear_below_contradiction",
    "completed_unique",
    "completed_infinite",
    "completed_no_solution",
})
_EVIDENCE_VALUES: Final = {
    "goal_plan.kind": _GOAL_KINDS,
    "exact_solution_result.kind": frozenset(OUTCOME_KINDS),
    "exact_substitution_trace.purpose": frozenset({"unique", "particular", "basis"}),
}
_ID_RE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)
_NUMBER_TOKEN_CHARS: Final = frozenset("0123456789+-.eE")


class LessonCatalogError(ValueError):
    """A bounded catalogue-shape, content, or parser error."""


def _text(value: object, maximum: int, *, nonempty: bool = True) -> str:
    if type(value) is not str or len(value) > maximum or (nonempty and not value):
        raise ValueError("Invalid bounded catalogue text.")
    index = 0
    while index < len(value):
        code = ord(value[index])
        if 0xD800 <= code <= 0xDBFF:
            if index + 1 >= len(value) or not 0xDC00 <= ord(value[index + 1]) <= 0xDFFF:
                raise ValueError("Catalogue text contains an unpaired surrogate.")
            index += 2
            continue
        if 0xDC00 <= code <= 0xDFFF:
            raise ValueError("Catalogue text contains an unpaired surrogate.")
        index += 1
    return value


def _stable_id(value: object) -> str:
    if type(value) is not str:
        raise TypeError("Stable catalogue IDs must be exact text values.")
    if _ID_RE.fullmatch(value) is None:
        raise ValueError("Invalid stable catalogue ID.")
    return value


def _exact_tuple(value: object, minimum: int, maximum: int, name: str) -> tuple[object, ...]:
    if type(value) is not tuple or not minimum <= len(value) <= maximum:
        raise ValueError("Invalid bounded catalogue tuple.")
    return value


def _fraction_tuple(value: object, minimum: int, maximum: int) -> tuple[Fraction, ...]:
    items = _exact_tuple(value, minimum, maximum, "rational vector")
    if any(type(item) is not Fraction for item in items):
        raise TypeError("Catalogue rational vectors require exact Fraction values.")
    for item in items:
        check_rational_complexity(item)
        encode_rational(item)
    return items  # type: ignore[return-value]


def _validated_rows(value: object) -> tuple[tuple[str, ...], ...]:
    rows = _exact_tuple(value, 1, 20, "augmented rows")
    frozen: list[tuple[str, ...]] = []
    width: int | None = None
    for row in rows:
        cells = _exact_tuple(row, 2, 21, "augmented row")
        if width is None:
            width = len(cells)
        elif len(cells) != width:
            raise ValueError("Augmented rows must have one fixed width.")
        parsed: list[str] = []
        for cell in cells:
            raw = _text(cell, 256)
            try:
                parse_exact(raw)
            except (TypeError, ValueError, ArithmeticError):
                raise ValueError("Invalid exact matrix cell.") from None
            parsed.append(raw)
        frozen.append(tuple(parsed))
    return tuple(frozen)


def _matrix_signature(rows: tuple[tuple[str, ...], ...]) -> tuple[tuple[Fraction, ...], ...]:
    return tuple(tuple(parse_exact(cell) for cell in row) for row in rows)


@dataclass(frozen=True, slots=True)
class EvidenceReference:
    """A static reference to one closed, existing API fact."""

    record: str
    value: str

    def __post_init__(self) -> None:
        if type(self.record) is not str or self.record not in _EVIDENCE_VALUES:
            raise ValueError("Unsupported catalogue evidence record.")
        if type(self.value) is not str or self.value not in _EVIDENCE_VALUES[self.record]:
            raise ValueError("Unsupported catalogue evidence value.")


@dataclass(frozen=True, slots=True)
class LessonObjective:
    id: str
    evidence: EvidenceReference | None

    def __post_init__(self) -> None:
        _stable_id(self.id)
        if self.evidence is not None and type(self.evidence) is not EvidenceReference:
            raise TypeError("Objective evidence must use an exact EvidenceReference or None.")
        if self.evidence is not None:
            object.__setattr__(
                self,
                "evidence",
                EvidenceReference(record=self.evidence.record, value=self.evidence.value),
            )


@dataclass(frozen=True, slots=True)
class ExpectedOutcome:
    """Canonical exact expected answer, separated from learner prompt data."""

    kind: str
    solution: tuple[Fraction, ...] | None = None
    particular: tuple[Fraction, ...] | None = None
    free_columns: tuple[int, ...] | None = None
    basis_vectors: tuple[tuple[Fraction, ...], ...] | None = None
    contradiction_row: tuple[Fraction, ...] | None = None

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in OUTCOME_KINDS:
            raise ValueError("Unsupported exact expected outcome kind.")
        if self.kind == "unique":
            if self.solution is None or any(
                value is not None
                for value in (self.particular, self.free_columns, self.basis_vectors, self.contradiction_row)
            ):
                raise ValueError("Unique outcomes require only a solution vector.")
            object.__setattr__(self, "solution", _fraction_tuple(self.solution, 1, 20))
            return
        if self.kind == "infinite":
            if self.solution is not None or self.contradiction_row is not None:
                raise ValueError("Infinite outcomes cannot contain unique or contradiction fields.")
            if self.particular is None or self.free_columns is None or self.basis_vectors is None:
                raise ValueError("Infinite outcomes require a particular and a complete basis.")
            particular = _fraction_tuple(self.particular, 1, 20)
            free_columns = _exact_tuple(self.free_columns, 1, 20, "free columns")
            if any(type(column) is not int for column in free_columns):
                raise TypeError("Free columns must be exact integers, not booleans.")
            if tuple(sorted(set(free_columns))) != free_columns or any(
                column < 0 or column >= len(particular) for column in free_columns
            ):
                raise ValueError("Free columns must be ascending, unique coefficient indexes.")
            basis = _exact_tuple(self.basis_vectors, len(free_columns), len(free_columns), "basis vectors")
            frozen_basis = tuple(_fraction_tuple(vector, len(particular), len(particular)) for vector in basis)
            for free, vector in zip(free_columns, frozen_basis):
                if vector[free] != 1 or any(
                    vector[other] != 0 for other in free_columns if other != free
                ):
                    raise ValueError("Each basis vector must use its canonical unit free coordinate.")
            object.__setattr__(self, "particular", particular)
            object.__setattr__(self, "free_columns", free_columns)
            object.__setattr__(self, "basis_vectors", frozen_basis)
            return
        if any(
            value is not None
            for value in (self.solution, self.particular, self.free_columns, self.basis_vectors)
        ) or self.contradiction_row is None:
            raise ValueError("No-solution outcomes require only a contradiction row.")
        row = _fraction_tuple(self.contradiction_row, 2, 21)
        if any(value != 0 for value in row[:-1]) or row[-1] != 1:
            raise ValueError("Contradiction references must be normalized to 0 = 1.")
        object.__setattr__(self, "contradiction_row", row)


@dataclass(frozen=True, slots=True)
class LessonEntry:
    id: str
    title: str
    activity: str
    prompt: str
    augmented_rows: tuple[tuple[str, ...], ...]
    objective_ids: tuple[str, ...]
    expected: ExpectedOutcome

    def __post_init__(self) -> None:
        _stable_id(self.id)
        _text(self.title, MAX_TITLE_CHARS)
        if type(self.activity) is not str or self.activity not in ACTIVITIES:
            raise ValueError("Unsupported lesson activity.")
        _text(self.prompt, MAX_PROMPT_CHARS)
        rows = _validated_rows(self.augmented_rows)
        refs = _exact_tuple(self.objective_ids, 1, MAX_OBJECTIVE_REFS_PER_ENTRY, "objective references")
        if any(type(ref) is not str for ref in refs):
            raise TypeError("Objective references must be text IDs.")
        frozen_refs = tuple(_stable_id(ref) for ref in refs)
        if len(set(frozen_refs)) != len(frozen_refs):
            raise ValueError("An entry cannot repeat an objective reference.")
        if type(self.expected) is not ExpectedOutcome:
            raise TypeError("An entry requires an exact ExpectedOutcome record.")
        expected = ExpectedOutcome(
            kind=self.expected.kind,
            solution=self.expected.solution,
            particular=self.expected.particular,
            free_columns=self.expected.free_columns,
            basis_vectors=self.expected.basis_vectors,
            contradiction_row=self.expected.contradiction_row,
        )
        variable_count = len(rows[0]) - 1
        expected_width = (
            len(expected.solution) if expected.kind == "unique" else
            len(expected.particular) if expected.kind == "infinite" else
            len(expected.contradiction_row) - 1
        )
        if expected_width != variable_count:
            raise ValueError("Expected answer width must match matrix coefficient columns.")
        object.__setattr__(self, "augmented_rows", rows)
        object.__setattr__(self, "objective_ids", frozen_refs)
        object.__setattr__(self, "expected", expected)


@dataclass(frozen=True, slots=True)
class Lesson:
    id: str
    order: int
    title: str
    concept_text: str
    objectives: tuple[LessonObjective, ...]
    entries: tuple[LessonEntry, ...]

    def __post_init__(self) -> None:
        _stable_id(self.id)
        if self.id not in LESSON_IDS:
            raise ValueError("Unknown required lesson ID.")
        if type(self.order) is not int or self.order != LESSON_IDS.index(self.id) + 1:
            raise ValueError("Lesson order must match the declared semantic sequence.")
        _text(self.title, MAX_TITLE_CHARS)
        _text(self.concept_text, MAX_CONCEPT_CHARS)
        raw_objectives = _exact_tuple(self.objectives, 1, MAX_OBJECTIVES_PER_LESSON, "lesson objectives")
        if any(type(item) is not LessonObjective for item in raw_objectives):
            raise TypeError("Lessons require exact LessonObjective records.")
        objectives = tuple(_clone_objective(item) for item in raw_objectives)
        objective_ids = tuple(item.id for item in objectives)
        if len(set(objective_ids)) != len(objective_ids):
            raise ValueError("Objective IDs must be unique within a lesson.")
        raw_entries = _exact_tuple(self.entries, 3, MAX_ENTRIES_PER_LESSON, "lesson entries")
        if any(type(item) is not LessonEntry for item in raw_entries):
            raise TypeError("Lessons require exact LessonEntry records.")
        entries = tuple(_clone_entry(item) for item in raw_entries)
        if set(item.activity for item in entries) != set(ACTIVITIES):
            raise ValueError("Every lesson must include each required activity type.")
        entry_ids: set[str] = set()
        matrices: set[tuple[tuple[Fraction, ...], ...]] = set()
        for entry in entries:
            if not set(entry.objective_ids) <= set(objective_ids):
                raise ValueError("An entry references an objective outside its lesson.")
            if entry.id in entry_ids:
                raise ValueError("Entry IDs must be unique within a lesson.")
            entry_ids.add(entry.id)
            signature = _matrix_signature(entry.augmented_rows)
            if signature in matrices:
                raise ValueError("Exact duplicate starting matrices are not allowed within a lesson.")
            matrices.add(signature)
        object.__setattr__(self, "objectives", objectives)
        object.__setattr__(self, "entries", entries)


@dataclass(frozen=True, slots=True)
class LessonCatalog:
    schema_version: int
    lessons: tuple[Lesson, ...]

    def __post_init__(self) -> None:
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError("Unsupported lesson catalogue version.")
        raw_lessons = _exact_tuple(self.lessons, MAX_LESSONS, MAX_LESSONS, "lessons")
        if any(type(item) is not Lesson for item in raw_lessons):
            raise TypeError("Catalogues require exact Lesson records.")
        lessons = tuple(_clone_lesson(item) for item in raw_lessons)
        if tuple(item.id for item in lessons) != LESSON_IDS:
            raise ValueError("Catalogue lessons must follow the required semantic order.")
        entry_ids: set[str] = set()
        matrices: set[tuple[tuple[Fraction, ...], ...]] = set()
        entry_count = 0
        for lesson in lessons:
            for entry in lesson.entries:
                entry_count += 1
                if entry.id in entry_ids:
                    raise ValueError("Entry IDs must be globally unique.")
                entry_ids.add(entry.id)
                signature = _matrix_signature(entry.augmented_rows)
                if signature in matrices:
                    raise ValueError("Exact duplicate starting matrices are not allowed.")
                matrices.add(signature)
        if entry_count > MAX_CATALOG_ENTRIES:
            raise ValueError("Catalogue entry count exceeds its fixed bound.")
        object.__setattr__(self, "lessons", lessons)


@dataclass(frozen=True, slots=True)
class LessonEntryPrompt:
    """Answer-free static projection for a future learner-facing host."""

    lesson_id: str
    lesson_title: str
    concept_text: str
    entry_id: str
    entry_title: str
    activity: str
    prompt: str
    augmented_rows: tuple[tuple[str, ...], ...]
    objective_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _stable_id(self.lesson_id)
        _text(self.lesson_title, MAX_TITLE_CHARS)
        _text(self.concept_text, MAX_CONCEPT_CHARS)
        _stable_id(self.entry_id)
        _text(self.entry_title, MAX_TITLE_CHARS)
        if type(self.activity) is not str or self.activity not in ACTIVITIES:
            raise ValueError("Unsupported lesson activity.")
        _text(self.prompt, MAX_PROMPT_CHARS)
        rows = _validated_rows(self.augmented_rows)
        refs = _exact_tuple(self.objective_ids, 1, MAX_OBJECTIVE_REFS_PER_ENTRY, "objective references")
        if any(type(ref) is not str for ref in refs):
            raise TypeError("Objective references must be text IDs.")
        frozen_refs = tuple(_stable_id(ref) for ref in refs)
        if len(set(frozen_refs)) != len(frozen_refs):
            raise ValueError("A prompt cannot repeat an objective reference.")
        object.__setattr__(self, "augmented_rows", rows)
        object.__setattr__(self, "objective_ids", frozen_refs)


@dataclass(frozen=True, slots=True)
class EntryIntegrityResult:
    lesson_id: str
    entry_id: str
    verified: bool
    issue_code: str | None

    def __post_init__(self) -> None:
        _stable_id(self.lesson_id)
        _stable_id(self.entry_id)
        if type(self.verified) is not bool:
            raise TypeError("Integrity status must be an exact boolean.")
        if self.issue_code is not None:
            if type(self.issue_code) is not str:
                raise TypeError("Integrity issue code must be exact text or None.")
            if self.issue_code not in {"outcome_mismatch", "solver_unverified"}:
                raise ValueError("Unsupported bounded integrity issue code.")
        if self.verified != (self.issue_code is None):
            raise ValueError("Integrity status and issue code must agree.")


@dataclass(frozen=True, slots=True)
class CatalogVerification:
    entries: tuple[EntryIntegrityResult, ...]

    def __post_init__(self) -> None:
        results = _exact_tuple(self.entries, 1, MAX_CATALOG_ENTRIES, "integrity entries")
        if any(type(result) is not EntryIntegrityResult for result in results):
            raise TypeError("Verification requires exact entry integrity records.")
        validated = tuple(
            EntryIntegrityResult(
                lesson_id=result.lesson_id,
                entry_id=result.entry_id,
                verified=result.verified,
                issue_code=result.issue_code,
            )
            for result in results
        )
        identities = tuple((result.lesson_id, result.entry_id) for result in validated)
        if len(set(identities)) != len(identities):
            raise ValueError("Integrity results cannot repeat an entry identity.")
        object.__setattr__(self, "entries", validated)

    @property
    def verified(self) -> bool:
        return all(result.verified for result in self.entries)


def _clone_objective(value: object) -> LessonObjective:
    if type(value) is not LessonObjective:
        raise TypeError("Expected an exact LessonObjective record.")
    evidence = value.evidence
    if evidence is not None:
        if type(evidence) is not EvidenceReference:
            raise TypeError("Expected an exact EvidenceReference record.")
        evidence = EvidenceReference(record=evidence.record, value=evidence.value)
    return LessonObjective(id=value.id, evidence=evidence)


def _clone_outcome(value: object) -> ExpectedOutcome:
    if type(value) is not ExpectedOutcome:
        raise TypeError("Expected an exact ExpectedOutcome record.")
    return ExpectedOutcome(
        kind=value.kind,
        solution=value.solution,
        particular=value.particular,
        free_columns=value.free_columns,
        basis_vectors=value.basis_vectors,
        contradiction_row=value.contradiction_row,
    )


def _clone_entry(value: object) -> LessonEntry:
    if type(value) is not LessonEntry:
        raise TypeError("Expected an exact LessonEntry record.")
    return LessonEntry(
        id=value.id,
        title=value.title,
        activity=value.activity,
        prompt=value.prompt,
        augmented_rows=value.augmented_rows,
        objective_ids=value.objective_ids,
        expected=_clone_outcome(value.expected),
    )


def _clone_lesson(value: object) -> Lesson:
    if type(value) is not Lesson:
        raise TypeError("Expected an exact Lesson record.")
    objectives = _exact_tuple(value.objectives, 1, MAX_OBJECTIVES_PER_LESSON, "lesson objectives")
    entries = _exact_tuple(value.entries, 3, MAX_ENTRIES_PER_LESSON, "lesson entries")
    return Lesson(
        id=value.id,
        order=value.order,
        title=value.title,
        concept_text=value.concept_text,
        objectives=tuple(_clone_objective(item) for item in objectives),
        entries=tuple(_clone_entry(item) for item in entries),
    )


def _validated_catalog(value: object) -> LessonCatalog:
    if type(value) is not LessonCatalog:
        raise TypeError("Expected an exact LessonCatalog record.")
    lessons = _exact_tuple(value.lessons, MAX_LESSONS, MAX_LESSONS, "lessons")
    return LessonCatalog(
        schema_version=value.schema_version,
        lessons=tuple(_clone_lesson(item) for item in lessons),
    )


def _validated_lesson(value: object) -> Lesson:
    return _clone_lesson(value)


def _pairs_without_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise LessonCatalogError("Duplicate JSON object key.")
        result[key] = value
    return result


def _reject_json_number(_value: str) -> object:
    raise LessonCatalogError("JSON floating-point numbers are not accepted.")


def _preflight_json(text: str) -> None:
    depth = 0
    nodes = 0
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t\r\n,:":
            index += 1
            continue
        if char == '"':
            nodes += 1
            index += 1
            while index < length:
                char = text[index]
                if char == "\\":
                    index += 2
                    continue
                if char == '"':
                    index += 1
                    break
                index += 1
        elif char in "[{":
            nodes += 1
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise LessonCatalogError("JSON nesting exceeds the catalogue limit.")
            index += 1
        elif char in "]}":
            depth -= 1
            index += 1
        elif char == "-" or char.isdigit():
            nodes += 1
            index += 1
            while index < length and text[index] in _NUMBER_TOKEN_CHARS:
                index += 1
        elif char in "tfn":
            nodes += 1
            while index < length and text[index].isalpha():
                index += 1
        else:
            index += 1
        if nodes > MAX_JSON_NODES:
            raise LessonCatalogError("JSON node count exceeds the catalogue limit.")


def _object(value: object, required: frozenset[str]) -> dict[str, object]:
    if type(value) is not dict or set(value) != required:
        raise LessonCatalogError("Catalogue object has missing or unknown fields.")
    return value  # type: ignore[return-value]


def _array(value: object, minimum: int, maximum: int) -> list[object]:
    if type(value) is not list or not minimum <= len(value) <= maximum:
        raise LessonCatalogError("Catalogue array is outside its fixed bound.")
    return value


def _wire_vector(value: object, width_min: int, width_max: int) -> tuple[Fraction, ...]:
    raw = _array(value, width_min, width_max)
    try:
        values = tuple(decode_rational(item) for item in raw)
        if any(encode_rational(decoded) != encoded for decoded, encoded in zip(values, raw)):
            raise LessonCatalogError("Expected rational is not in canonical wire form.")
        return values
    except (TypeError, ValueError, ArithmeticError):
        raise LessonCatalogError("Invalid canonical rational in expected answer.") from None


def _parse_expected(value: object) -> ExpectedOutcome:
    if type(value) is not dict:
        raise LessonCatalogError("Expected outcome must be an object.")
    kind = value.get("kind")
    if type(kind) is not str or kind not in OUTCOME_KINDS:
        raise LessonCatalogError("Unsupported expected outcome kind.")
    try:
        if kind == "unique":
            data = _object(value, frozenset({"kind", "solution"}))
            return ExpectedOutcome(kind=kind, solution=_wire_vector(data["solution"], 1, 20))
        if kind == "infinite":
            data = _object(value, frozenset({"kind", "particular", "free_columns", "basis_vectors"}))
            particular = _wire_vector(data["particular"], 1, 20)
            raw_columns = _array(data["free_columns"], 1, 20)
            raw_basis = _array(data["basis_vectors"], 1, 20)
            if any(type(column) is not int for column in raw_columns):
                raise LessonCatalogError("Free columns must be exact integer indexes.")
            free_columns = tuple(raw_columns)
            basis = tuple(_wire_vector(vector, len(particular), len(particular)) for vector in raw_basis)
            return ExpectedOutcome(
                kind=kind,
                particular=particular,
                free_columns=free_columns,
                basis_vectors=basis,
            )
        data = _object(value, frozenset({"kind", "contradiction_row"}))
        return ExpectedOutcome(
            kind=kind,
            contradiction_row=_wire_vector(data["contradiction_row"], 2, 21),
        )
    except LessonCatalogError:
        raise
    except (TypeError, ValueError, ArithmeticError):
        raise LessonCatalogError("Invalid expected outcome shape or rational.") from None


def _parse_lesson(value: object) -> Lesson:
    data = _object(
        value,
        frozenset({"id", "order", "title", "concept_text", "objectives", "entries"}),
    )
    if type(data["order"]) is not int:
        raise LessonCatalogError("Lesson order must be an exact integer.")
    objectives_data = _array(data["objectives"], 1, MAX_OBJECTIVES_PER_LESSON)
    objectives: list[LessonObjective] = []
    for item in objectives_data:
        objective = _object(item, frozenset({"id", "evidence"}))
        evidence_value = objective["evidence"]
        evidence: EvidenceReference | None
        if evidence_value is None:
            evidence = None
        else:
            ref = _object(evidence_value, frozenset({"record", "value"}))
            evidence = EvidenceReference(record=ref["record"], value=ref["value"])  # type: ignore[arg-type]
        objectives.append(LessonObjective(id=objective["id"], evidence=evidence))  # type: ignore[arg-type]
    entries_data = _array(data["entries"], 3, MAX_ENTRIES_PER_LESSON)
    entries: list[LessonEntry] = []
    for item in entries_data:
        entry = _object(
            item,
            frozenset({"id", "title", "activity", "prompt", "augmented_rows", "objective_ids", "expected"}),
        )
        raw_rows = _array(entry["augmented_rows"], 1, 20)
        rows: list[tuple[str, ...]] = []
        for row_value in raw_rows:
            row = _array(row_value, 2, 21)
            if any(type(cell) is not str for cell in row):
                raise LessonCatalogError("Matrix cells must preserve their exact text spelling.")
            rows.append(tuple(row))  # type: ignore[arg-type]
        raw_refs = _array(entry["objective_ids"], 1, MAX_OBJECTIVE_REFS_PER_ENTRY)
        if any(type(ref) is not str for ref in raw_refs):
            raise LessonCatalogError("Objective references must be text IDs.")
        entries.append(
            LessonEntry(
                id=entry["id"],  # type: ignore[arg-type]
                title=entry["title"],  # type: ignore[arg-type]
                activity=entry["activity"],  # type: ignore[arg-type]
                prompt=entry["prompt"],  # type: ignore[arg-type]
                augmented_rows=tuple(rows),
                objective_ids=tuple(raw_refs),  # type: ignore[arg-type]
                expected=_parse_expected(entry["expected"]),
            )
        )
    try:
        return Lesson(
            id=data["id"],  # type: ignore[arg-type]
            order=data["order"],  # type: ignore[arg-type]
            title=data["title"],  # type: ignore[arg-type]
            concept_text=data["concept_text"],  # type: ignore[arg-type]
            objectives=tuple(objectives),
            entries=tuple(entries),
        )
    except (TypeError, ValueError):
        raise LessonCatalogError("Invalid lesson record or unresolved objective reference.") from None


def parse_lesson_catalog(data: bytes | str) -> LessonCatalog:
    """Parse bounded UTF-8 JSON directly into validated immutable records."""

    if type(data) is bytes:
        if len(data) > MAX_CATALOG_BYTES:
            raise LessonCatalogError("Catalogue exceeds the byte limit.")
        try:
            text = data.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise LessonCatalogError("Catalogue must be valid UTF-8.") from None
    elif type(data) is str:
        if len(data) > MAX_CATALOG_BYTES:
            raise LessonCatalogError("Catalogue exceeds the byte limit.")
        try:
            encoded = data.encode("utf-8", errors="strict")
        except UnicodeEncodeError:
            raise LessonCatalogError("Catalogue text contains invalid Unicode.") from None
        if len(encoded) > MAX_CATALOG_BYTES:
            raise LessonCatalogError("Catalogue exceeds the byte limit.")
        text = data
    else:
        raise TypeError("Catalogue input must be exact bytes or text.")
    _preflight_json(text)
    try:
        raw = json.loads(
            text,
            object_pairs_hook=_pairs_without_duplicates,
            parse_float=_reject_json_number,
            parse_constant=_reject_json_number,
        )
    except LessonCatalogError:
        raise
    except (json.JSONDecodeError, ValueError, TypeError, OverflowError, RecursionError):
        raise LessonCatalogError("Catalogue JSON is malformed or contains a rejected scalar.") from None
    root = _object(raw, frozenset({"schema_version", "lessons"}))
    if type(root["schema_version"]) is not int or root["schema_version"] != 1:
        raise LessonCatalogError("Unsupported catalogue schema version.")
    lessons_data = _array(root["lessons"], MAX_LESSONS, MAX_LESSONS)
    try:
        lessons = tuple(_parse_lesson(item) for item in lessons_data)
        return LessonCatalog(schema_version=1, lessons=lessons)
    except LessonCatalogError:
        raise
    except (TypeError, ValueError, ArithmeticError):
        raise LessonCatalogError("Invalid catalogue records or duplicate exact matrices.") from None


def find_lesson(catalog: LessonCatalog, lesson_id: str) -> Lesson:
    """Find a lesson after revalidating the complete public catalogue value."""

    validated = _validated_catalog(catalog)
    key = _stable_id(lesson_id)
    for lesson in validated.lessons:
        if lesson.id == key:
            return lesson
    raise LessonCatalogError("Lesson ID was not found.")


def find_entry(lesson: Lesson, entry_id: str) -> LessonEntry:
    """Find an entry after validating all public lesson fields and crossrefs."""

    validated = _validated_lesson(lesson)
    key = _stable_id(entry_id)
    for entry in validated.entries:
        if entry.id == key:
            return entry
    raise LessonCatalogError("Entry ID was not found.")


def lesson_entry_prompt(lesson: Lesson, entry_id: str) -> LessonEntryPrompt:
    """Project static learner-facing fields, with all answer data omitted."""

    validated = _validated_lesson(lesson)
    entry = find_entry(validated, entry_id)
    return LessonEntryPrompt(
        lesson_id=validated.id,
        lesson_title=validated.title,
        concept_text=validated.concept_text,
        entry_id=entry.id,
        entry_title=entry.title,
        activity=entry.activity,
        prompt=entry.prompt,
        augmented_rows=entry.augmented_rows,
        objective_ids=entry.objective_ids,
    )


def _entry_matches_solver(entry: LessonEntry, result: object) -> str | None:
    if getattr(result, "verification", None) is None or not result.verification.verified:
        return "solver_unverified"
    if result.kind != entry.expected.kind:
        return "outcome_mismatch"
    expected = entry.expected
    if expected.kind == "unique":
        return None if result.solution == expected.solution and result.family is None else "outcome_mismatch"
    if expected.kind == "infinite":
        family = result.family
        if family is None or result.solution is not None:
            return "outcome_mismatch"
        if (
            family.particular != expected.particular
            or family.free_columns != expected.free_columns
            or family.basis_vectors != expected.basis_vectors
        ):
            return "outcome_mismatch"
        return None
    proof = result.verification.contradiction
    if proof is None or result.solution is not None or result.family is not None:
        return "solver_unverified"
    row = proof.echelon_row
    if len(row) != len(expected.contradiction_row) or row[-1] == 0 or any(value != 0 for value in row[:-1]):
        return "solver_unverified"
    normalized = tuple(value / row[-1] for value in row)
    return None if normalized == expected.contradiction_row else "outcome_mismatch"


def verify_lesson_catalog(
    catalog: LessonCatalog,
    *,
    cancellation: CancellationToken | None = None,
) -> CatalogVerification:
    """Run explicit exact integrity checks; this grants no learner progress."""

    if cancellation is not None and type(cancellation) is not CancellationToken:
        raise TypeError("Cancellation must be an exact CancellationToken or None.")
    if cancellation is not None:
        cancellation.check()
    validated = _validated_catalog(catalog)
    results: list[EntryIntegrityResult] = []
    for lesson in validated.lessons:
        for entry in lesson.entries:
            if cancellation is not None:
                cancellation.check()
            solved = solve_exact(entry.augmented_rows, cancellation=cancellation)
            issue = _entry_matches_solver(entry, solved)
            results.append(EntryIntegrityResult(
                lesson_id=lesson.id,
                entry_id=entry.id,
                verified=issue is None,
                issue_code=issue,
            ))
    return CatalogVerification(entries=tuple(results))


__all__ = [
    "CatalogVerification",
    "EntryIntegrityResult",
    "EvidenceReference",
    "ExpectedOutcome",
    "LESSON_IDS",
    "Lesson",
    "LessonCatalog",
    "LessonCatalogError",
    "LessonEntry",
    "LessonEntryPrompt",
    "LessonObjective",
    "find_entry",
    "find_lesson",
    "lesson_entry_prompt",
    "parse_lesson_catalog",
    "verify_lesson_catalog",
]
