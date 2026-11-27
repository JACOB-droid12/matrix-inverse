"""Sanitized, monotonic learner disclosures for exact Task20 goal plans."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Literal, TypeAlias

from core.exact_operations import RowOperation
from core.learning_goals import (
    ArithmeticEvidence,
    GoalPlan,
    StaleGoalContextError,
    _digest_id,
    _stable_id,
    _validate_generation,
)


HintLevel: TypeAlias = Literal["goal", "operation", "arithmetic"]
_HINT_LEVELS: tuple[HintLevel, ...] = ("goal", "operation", "arithmetic")


def _level(value: object, label: str) -> HintLevel:
    if type(value) is not str:
        raise TypeError(f"{label} must be goal, operation, or arithmetic.")
    if value not in _HINT_LEVELS:
        raise ValueError(f"{label} must be goal, operation, or arithmetic.")
    return value  # type: ignore[return-value]


def _bounded_tuple(value: object, label: str, maximum: int) -> tuple[object, ...]:
    if isinstance(value, (str, bytes, bytearray)):
        raise TypeError(f"{label} must be a bounded tuple.")
    try:
        iterator: Iterator[object] = iter(value)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a bounded tuple.") from None
    result: list[object] = []
    for index in range(maximum + 1):
        try:
            item = next(iterator)
        except StopIteration:
            break
        if index >= maximum:
            raise ValueError(f"{label} exceeds its disclosure bound.")
        result.append(item)
    return tuple(result)


@dataclass(frozen=True, slots=True)
class HintProgress:
    """Saved highest disclosure for one durable context and goal."""

    context_id: str
    goal_id: str
    highest_level: HintLevel

    def __post_init__(self) -> None:
        object.__setattr__(self, "context_id", _digest_id(self.context_id, "ctx:", "context_id"))
        object.__setattr__(self, "goal_id", _digest_id(self.goal_id, "goal:", "goal_id"))
        object.__setattr__(self, "highest_level", _level(self.highest_level, "highest_level"))


@dataclass(frozen=True, slots=True)
class GoalDisclosure:
    """The purpose-only learner projection."""

    purpose: str

    def __post_init__(self) -> None:
        if type(self.purpose) is not str:
            raise TypeError("goal purpose must be text.")
        if not self.purpose or len(self.purpose) > 512:
            raise ValueError("goal purpose must contain 1–512 characters.")


@dataclass(frozen=True, slots=True)
class OperationDisclosure:
    """The exact operation and semantic targets, without arithmetic operands."""

    operation: RowOperation
    target_row_id: str
    source_row_id: str | None
    column_id: str | None

    def __post_init__(self) -> None:
        if type(self.operation) is not RowOperation:
            raise TypeError("operation disclosure needs a RowOperation.")
        checked = RowOperation(
            self.operation.kind,
            self.operation.target,
            self.operation.source,
            self.operation.factor,
        )
        target_id = _stable_id(self.target_row_id, "target_row_id")
        source_id = None if self.source_row_id is None else _stable_id(
            self.source_row_id, "source_row_id"
        )
        column_id = None if self.column_id is None else _stable_id(
            self.column_id, "column_id"
        )
        if checked.kind in {"swap", "replace"} and source_id is None:
            raise ValueError("this operation disclosure needs a source row identity.")
        if checked.kind == "scale" and source_id is not None:
            raise ValueError("a scale disclosure cannot name a source row.")
        object.__setattr__(self, "operation", checked)
        object.__setattr__(self, "target_row_id", target_id)
        object.__setattr__(self, "source_row_id", source_id)
        object.__setattr__(self, "column_id", column_id)


@dataclass(frozen=True, slots=True)
class ArithmeticDisclosure:
    """The explicit exact whole-augmented-row arithmetic layer."""

    evidence: ArithmeticEvidence

    def __post_init__(self) -> None:
        if type(self.evidence) is not ArithmeticEvidence:
            raise TypeError("arithmetic disclosure needs ArithmeticEvidence.")


@dataclass(frozen=True, slots=True)
class HintView:
    """Only the requested disclosure records, ordered from purpose to arithmetic."""

    context_id: str
    goal_id: str
    requested_level: HintLevel
    highest_level: HintLevel
    disclosures: tuple[GoalDisclosure | OperationDisclosure | ArithmeticDisclosure, ...]

    def __post_init__(self) -> None:
        context_id = _digest_id(self.context_id, "ctx:", "context_id")
        goal_id = _digest_id(self.goal_id, "goal:", "goal_id")
        requested = _level(self.requested_level, "requested_level")
        highest = _level(self.highest_level, "highest_level")
        requested_index = _HINT_LEVELS.index(requested)
        highest_index = _HINT_LEVELS.index(highest)
        if highest_index < requested_index:
            raise ValueError("highest_level cannot be below requested_level.")
        disclosures = _bounded_tuple(self.disclosures, "disclosures", 3)
        expected_types = (GoalDisclosure, OperationDisclosure, ArithmeticDisclosure)
        if len(disclosures) != highest_index + 1:
            raise ValueError("disclosures must include every layer through highest_level.")
        if any(type(item) is not expected_types[index] for index, item in enumerate(disclosures)):
            raise ValueError("disclosures must be ordered goal, operation, arithmetic.")
        object.__setattr__(self, "context_id", context_id)
        object.__setattr__(self, "goal_id", goal_id)
        object.__setattr__(self, "requested_level", requested)
        object.__setattr__(self, "highest_level", highest)
        object.__setattr__(self, "disclosures", disclosures)


def _require_plan(value: object) -> GoalPlan:
    if type(value) is not GoalPlan:
        raise TypeError("plan must be a GoalPlan.")
    # Re-run the public record checks before projecting it. This also rejects
    # records whose frozen fields were forcibly altered by nonstandard callers.
    value.__post_init__()
    return value


def initial_hint_progress(plan: GoalPlan) -> HintProgress:
    """Start at the purpose layer for this deterministic goal."""

    accepted = _require_plan(plan)
    return HintProgress(accepted.context_id, accepted.goal_id, "goal")


def reveal_hint(
    plan: GoalPlan,
    progress: HintProgress,
    level: HintLevel,
    *,
    active_context_id: str,
    active_result_id: str,
    active_generation_id: int,
) -> tuple[HintProgress, HintView]:
    """Reveal through the highest stored/requested layer after freshness checks."""

    accepted = _require_plan(plan)
    if type(progress) is not HintProgress:
        raise TypeError("progress must be a HintProgress record.")
    requested = _level(level, "level")
    active_context = _digest_id(active_context_id, "ctx:", "active_context_id")
    active_result = _stable_id(active_result_id, "active_result_id")
    active_generation = _validate_generation(active_generation_id)

    if (
        accepted.context_id != active_context
        or accepted.result_id != active_result
        or accepted.generation_id != active_generation
    ):
        raise StaleGoalContextError("Hint plan does not match the active accepted snapshot.")
    if progress.context_id != accepted.context_id or progress.goal_id != accepted.goal_id:
        raise StaleGoalContextError("Hint progress belongs to another durable context or goal.")

    highest = max(
        (_HINT_LEVELS.index(progress.highest_level), _HINT_LEVELS.index(requested))
    )
    if accepted.suggested_operation is None or accepted.arithmetic is None:
        if highest > 0:
            raise ValueError("completed goals have no operation or arithmetic hint.")
    highest_level = _HINT_LEVELS[highest]

    disclosures: list[GoalDisclosure | OperationDisclosure | ArithmeticDisclosure] = [
        GoalDisclosure(accepted.purpose)
    ]
    if highest >= 1:
        assert accepted.suggested_operation is not None
        disclosures.append(
            OperationDisclosure(
                accepted.suggested_operation,
                accepted.target_row_id,
                accepted.source_row_id,
                accepted.column_id,
            )
        )
    if highest >= 2:
        assert accepted.arithmetic is not None
        disclosures.append(ArithmeticDisclosure(accepted.arithmetic))

    next_progress = HintProgress(accepted.context_id, accepted.goal_id, highest_level)
    view = HintView(
        context_id=accepted.context_id,
        goal_id=accepted.goal_id,
        requested_level=requested,
        highest_level=highest_level,
        disclosures=tuple(disclosures),
    )
    return next_progress, view


__all__ = [
    "ArithmeticDisclosure",
    "GoalDisclosure",
    "HintLevel",
    "HintProgress",
    "HintView",
    "OperationDisclosure",
    "initial_hint_progress",
    "reveal_hint",
]

