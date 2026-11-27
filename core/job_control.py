"""Typed, dependency-free contracts for cooperative background jobs."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from threading import Event, Lock
import weakref


@dataclass(frozen=True, order=True)
class JobId:
    """A unique identifier assigned to one submitted calculation."""

    value: int

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or not isinstance(self.value, int) or self.value < 1:
            raise ValueError("A job ID must be a positive integer.")


@dataclass(frozen=True, order=True)
class GenerationId:
    """The input generation to which a job's result belongs."""

    value: int

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or not isinstance(self.value, int) or self.value < 0:
            raise ValueError("A generation ID must be a nonnegative integer.")


class JobStage(str, Enum):
    QUEUED = "queued"
    FILE_READ = "file_read"
    SESSION_PREPARATION = "session_preparation"
    FILE_SAVE = "file_save"
    ELIMINATION = "elimination"
    CLASSIFICATION = "classification"
    BACK_SUBSTITUTION = "back_substitution"
    PARAMETRIC_SOLUTION = "parametric_solution"
    VERIFICATION = "verification"
    RECOVERY = "recovery"

    @property
    def label(self) -> str:
        return {
            JobStage.QUEUED: "Waiting to calculate",
            JobStage.FILE_READ: "Reading learning file",
            JobStage.SESSION_PREPARATION: "Preparing learning session",
            JobStage.FILE_SAVE: "Saving learning session",
            JobStage.ELIMINATION: "Eliminating rows",
            JobStage.CLASSIFICATION: "Classifying the system",
            JobStage.BACK_SUBSTITUTION: "Solving for the variables",
            JobStage.PARAMETRIC_SOLUTION: "Building the solution family",
            JobStage.VERIFICATION: "Checking the result",
            JobStage.RECOVERY: "Recovering learning session",
        }[self]


class JobState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    CANCELLING = "cancelling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}

    @property
    def is_cancellable(self) -> bool:
        return self in {JobState.PENDING, JobState.RUNNING}


class JobCancelledError(Exception):
    """Raised at a cooperative checkpoint after a job is cancelled."""


class CancellationToken:
    """Thread-safe cancellation flag shared by a worker and its requester."""

    def __init__(self) -> None:
        self._event = Event()
        self._lock = Lock()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> bool:
        """Request cancellation, returning whether this was the first request."""

        with self._lock:
            if self._event.is_set():
                return False
            self._event.set()
            return True

    def check(self) -> None:
        """Raise at the next bounded work checkpoint when cancellation was requested."""

        if self._event.is_set():
            raise JobCancelledError("Calculation cancelled.")


@dataclass(frozen=True)
class JobStatus:
    job_id: JobId
    generation_id: GenerationId
    stage: JobStage
    state: JobState
    error: str | None = None
    summary: str | None = None

    @property
    def cancellable(self) -> bool:
        return self.state.is_cancellable


@dataclass(frozen=True)
class _JobOutcomeAttestation:
    """Private weak issuance proof for one outcome and its controller."""

    issuer_ref: weakref.ReferenceType[object]
    outcome_ref: weakref.ReferenceType[object]


@dataclass(frozen=True)
class JobOutcome:
    status: JobStatus
    result: object | None = None
    error: str | None = None
    late_cancel_requested: bool = False
    post_commit_diagnostic: str | None = None
    has_committed_result: bool = False
    _issuance_attestation: _JobOutcomeAttestation | None = field(
        default=None, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if type(self.has_committed_result) is not bool:
            raise TypeError("has_committed_result must be a boolean.")
        if type(self.late_cancel_requested) is not bool:
            raise TypeError("late_cancel_requested must be a boolean.")
        diagnostic = self.post_commit_diagnostic
        if diagnostic is not None and type(diagnostic) is not str:
            raise TypeError("post_commit_diagnostic must be text or None.")
        if diagnostic is not None and len(diagnostic) > 512:
            raise ValueError("post_commit_diagnostic cannot exceed 512 characters.")


__all__ = [
    "CancellationToken",
    "GenerationId",
    "JobCancelledError",
    "JobId",
    "JobOutcome",
    "JobStage",
    "JobState",
    "JobStatus",
]
