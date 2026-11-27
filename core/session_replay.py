"""Topological replay and endpoint derivation for immutable session documents."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math
import uuid
from typing import Literal, TypeAlias

from core.back_substitution import back_substitute
from core.exact_matrix_model import parse_exact_matrix
from core.exact_operations import (
    RationalMatrix,
    RowOperation,
    apply_operation,
    freeze_rational_matrix,
)
from core.exact_solution import ExactContradictionEvidence, ExactSolutionResult
from core.exact_solver import solve_exact
from core.exact_verification import ExactRootVerification, verify_exact_vectors_against_matrix
from core.gaussian_solver import EliminationResult, gaussian_elimination
from core.job_control import CancellationToken, JobCancelledError
from core.learning_records import ApproximateStepMetadata, RecordedOperation
from core.matrix_model import MatrixValueError, cell_label, parse_matrix, parse_number
from core.numerical_policy import DEFAULT_NUMERICAL_POLICY
from core.parametric_solution import ParametricSolutionResult, solve_parametric
from core.problem_document import ProblemDocument
from core.session_document import (
    LegacySolverOrigin,
    SessionBranch,
    SessionDocument,
    SessionDocumentError,
    SessionHistory,
    SessionOperation,
    SessionPosition,
    SessionRoot,
    SessionStep,
    validate_session_document,
)
from core.solution_classifier import ClassificationResult, classify_solution
from core.solution_verifier import (
    VerificationResult,
    verify_parametric_solution,
    verify_solution,
)
from core.solution_view import SolutionStepView, SolutionView
from core.step_recorder import divide_row, replace_row, scale_row, swap_rows


Matrix: TypeAlias = RationalMatrix | tuple[tuple[float, ...], ...]
_SEAL = object()


class _ImmutableValue:
    """Allow construction-time assignment once, then keep sealed values fixed."""

    __slots__ = ()

    def __setattr__(self, name: str, value: object) -> None:
        try:
            object.__getattribute__(self, name)
        except AttributeError:
            object.__setattr__(self, name, value)
            return
        raise AttributeError(f"{type(self).__name__} values are immutable.")

    def __delattr__(self, name: str) -> None:
        raise AttributeError(f"{type(self).__name__} values are immutable.")


def _check(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _parse_root_matrix(
    document: ProblemDocument,
    mode: Literal["exact", "approximate"],
    cancellation: CancellationToken | None,
) -> Matrix:
    """Parse already shape-bounded raw cells while checking each actual cell."""

    if mode == "exact":
        rows: list[tuple[Fraction, ...]] = []
        for row in document.cells:
            values: list[Fraction] = []
            for cell in row:
                _check(cancellation)
                from core.exact_numbers import parse_exact

                values.append(parse_exact(cell))
                _check(cancellation)
            rows.append(tuple(values))
        _check(cancellation)
        return freeze_rational_matrix(rows, cancellation=cancellation)

    rows_float: list[tuple[float, ...]] = []
    for row_index, row in enumerate(document.cells):
        values = []
        for column_index, cell in enumerate(row):
            _check(cancellation)
            values.append(parse_number(cell, cell_label(row_index, column_index, document.variable_count)))
            _check(cancellation)
        rows_float.append(tuple(values))
    _check(cancellation)
    return tuple(rows_float)


def _validate_row_and_column_bounds(
    step: SessionStep,
    root: SessionRoot,
) -> None:
    height = root.input.equation_count
    width = root.input.variable_count + 1
    if step.operation.target >= height or (
        step.operation.source is not None and step.operation.source >= height
    ):
        raise SessionDocumentError("Stored operation row index is outside its committed root.")
    if step.pivot is not None and (step.pivot.row >= height or step.pivot.column >= width):
        raise SessionDocumentError("Stored pivot is outside its committed root.")
    if step.forced_zero_column is not None and step.forced_zero_column >= width:
        raise SessionDocumentError("Stored forced-zero column is outside its committed root.")
    if any(column >= width for column in step.certified_zero_columns):
        raise SessionDocumentError("Stored certified-zero column is outside its committed root.")


def _validate_solver_origin_layout(history: SessionHistory) -> tuple[SessionStep, ...]:
    branches = {branch.branch_id: branch for branch in history.branches}
    root = branches.get(history.root.branch_id)
    if root is None or root.anchor is not None:
        raise SessionDocumentError("Trusted solver history needs its single defined root branch.")
    prefix: list[SessionStep] = []
    manual_seen = False
    for step in root.steps:
        if isinstance(step.origin, LegacySolverOrigin):
            if manual_seen:
                raise SessionDocumentError("Legacy solver-origin steps must be one contiguous root prefix.")
            prefix.append(step)
        else:
            manual_seen = True
    for branch in history.branches:
        if branch.branch_id != history.root.branch_id and any(
            isinstance(step.origin, LegacySolverOrigin) for step in branch.steps
        ):
            raise SessionDocumentError("Only the committed root branch may contain trusted solver-origin steps.")
    if prefix:
        semantics = {step.origin.input_semantics for step in prefix if isinstance(step.origin, LegacySolverOrigin)}
        if len(semantics) != 1:
            raise SessionDocumentError("A regenerated solver prefix must use one declared input-semantics path.")
    return tuple(prefix)


@dataclass(frozen=True, slots=True)
class _ReplayStepRecord:
    view: SolutionStepView
    exact_record: RecordedOperation | None

    def __post_init__(self) -> None:
        if not isinstance(self.view, SolutionStepView):
            raise TypeError("A replay step needs a validated public SolutionStepView.")
        if self.exact_record is not None and not isinstance(self.exact_record, RecordedOperation):
            raise TypeError("An exact replay step needs a validated RecordedOperation.")


@dataclass(frozen=True, slots=True)
class _SnapshotEntry:
    history_id: str
    branch_id: str
    step_id: str | None
    matrix: Matrix
    path: tuple[_ReplayStepRecord, ...]


class ValidatedSessionReplay(_ImmutableValue):
    """Immutable candidate snapshots produced by a full topological validation."""

    __slots__ = ("document", "_entries", "_steps", "inverse_result", "_seal_marker")

    def __init__(self, document: SessionDocument, entries: tuple[_SnapshotEntry, ...], *, inverse_result: object = None, _seal: object = None):
        if _seal is not _SEAL:
            raise TypeError("ValidatedSessionReplay values are created by validate_all_session_replays().")
        if not isinstance(document, SessionDocument):
            raise TypeError("Validated replay requires a SessionDocument.")
        if any(not isinstance(entry, _SnapshotEntry) for entry in entries):
            raise TypeError("Validated replay entries must be internal bounded snapshot records.")
        self.document = document
        self._entries = entries
        self._steps = sum(len(entry.path) for entry in entries if entry.step_id is not None)
        self.inverse_result = inverse_result
        self._seal_marker = _SEAL

    @property
    def step_count(self) -> int:
        """Number of accepted steps represented by the full candidate."""

        return sum(len(history.steps) for item in self.document.histories for history in item.branches)

    @property
    def steps(self) -> tuple[SolutionStepView, ...]:
        """Every stored step in deterministic history/branch traversal order."""

        values: list[SolutionStepView] = []
        seen: set[str] = set()
        for entry in self._entries:
            for record in entry.path:
                if record.view.id not in seen:
                    seen.add(record.view.id)
                    values.append(record.view)
        return tuple(values)

    def snapshot(self, history_id: str, branch_id: str, step_id: str | None) -> Matrix:
        for entry in self._entries:
            if (entry.history_id, entry.branch_id, entry.step_id) == (history_id, branch_id, step_id):
                return entry.matrix
        raise KeyError((history_id, branch_id, step_id))

    def _entry(self, history_id: str, branch_id: str, step_id: str | None) -> _SnapshotEntry:
        for entry in self._entries:
            if (entry.history_id, entry.branch_id, entry.step_id) == (history_id, branch_id, step_id):
                return entry
        raise KeyError((history_id, branch_id, step_id))


class ReplayRequest(_ImmutableValue):
    """A selected bounded session position ready for cancellable replay."""

    __slots__ = ("document", "position", "history", "root", "_path")

    def __init__(
        self,
        document: SessionDocument,
        position: SessionPosition,
        history: SessionHistory,
        root: SessionRoot,
        path: tuple[tuple[SessionBranch, tuple[SessionStep, ...]], ...],
        *,
        _seal: object = None,
    ):
        if _seal is not _SEAL:
            raise TypeError("ReplayRequest values are created by prepare_replay().")
        self.document = document
        self.position = position
        self.history = history
        self.root = root
        self._path = path


class SessionReplayProjection(_ImmutableValue):
    """Validated accepted history at one durable `(history, branch, step)` cursor."""

    __slots__ = (
        "position", "mode", "committed_root", "root_matrix", "active_matrix",
        "history_steps", "path_operations", "draft_matches", "_seal_marker",
    )

    def __init__(
        self,
        *,
        position: SessionPosition,
        mode: Literal["exact", "approximate"],
        committed_root: SessionRoot,
        root_matrix: Matrix,
        active_matrix: Matrix,
        history_steps: tuple[SolutionStepView, ...],
        path_operations: tuple[RecordedOperation, ...],
        draft_matches: bool,
        cancellation: CancellationToken | None = None,
        _seal: object = None,
    ):
        if _seal is not _SEAL:
            raise TypeError("SessionReplayProjection values are created by validated replay projection APIs.")
        if not isinstance(position, SessionPosition) or not isinstance(committed_root, SessionRoot):
            raise TypeError("Projection identity and root must use validated session records.")
        if mode not in {"exact", "approximate"} or mode != committed_root.mode:
            raise ValueError("Projection arithmetic mode must match its committed root.")
        steps = tuple(history_steps)
        operations = tuple(path_operations)
        if any(not isinstance(step, SolutionStepView) for step in steps):
            raise TypeError("Projection history must contain validated public step views.")
        if any(not isinstance(operation, RecordedOperation) for operation in operations):
            raise TypeError("Projection exact chain must contain validated exact operations.")
        if mode == "exact":
            root = freeze_rational_matrix(root_matrix, cancellation=cancellation)
            active = freeze_rational_matrix(active_matrix, cancellation=cancellation)
        else:
            root = _freeze_approximate_matrix(root_matrix, cancellation)
            active = _freeze_approximate_matrix(active_matrix, cancellation)
        self.position = position
        self.mode = mode
        self.committed_root = committed_root
        self.root_matrix = root
        self.active_matrix = active
        self.history_steps = steps
        self.path_operations = operations
        self.draft_matches = bool(draft_matches)
        self._seal_marker = _SEAL

    @property
    def is_historical(self) -> bool:
        return not self.draft_matches

    @property
    def active_position(self) -> SessionPosition:
        """Public name for the durable cursor represented by this projection."""

        return self.position


@dataclass(frozen=True, slots=True)
class ApproximateRootVerification:
    """Separate root classification and residual corroboration for approximate results."""

    root_kind: str | None
    endpoint_kind: str
    classification_matched: bool
    residual_status: Literal["passed", "warning", "unavailable", "not_applicable"]
    uncertain: bool
    reason: str = ""

    def __post_init__(self) -> None:
        if self.root_kind not in {None, "unique", "infinite", "no_solution"}:
            raise ValueError("Approximate root kind is unsupported.")
        if self.endpoint_kind not in {"unique", "infinite", "no_solution"}:
            raise ValueError("Approximate endpoint kind is unsupported.")
        if type(self.classification_matched) is not bool or type(self.uncertain) is not bool:
            raise TypeError("Approximate root verification flags must be booleans.")
        if self.residual_status not in {"passed", "warning", "unavailable", "not_applicable"}:
            raise ValueError("Approximate residual status is unsupported.")
        if type(self.reason) is not str:
            raise TypeError("Approximate verification reason must be text.")

    @property
    def verified(self) -> bool:
        if not self.classification_matched or self.uncertain:
            return False
        if self.endpoint_kind == "no_solution":
            return self.residual_status == "not_applicable"
        return self.residual_status == "passed"


class ExactContradictionRootProof(_ImmutableValue):
    """Endpoint contradiction connected to the root by validated invertible records."""

    __slots__ = (
        "root_matrix", "endpoint_matrix", "contradiction",
        "persisted_operation_ids", "endpoint_solver_operation_ids", "verified",
    )

    def __init__(
        self,
        root_matrix: RationalMatrix,
        endpoint_matrix: RationalMatrix,
        contradiction: ExactContradictionEvidence,
        persisted_operations: tuple[RecordedOperation, ...],
        endpoint_solver_operations: tuple[RecordedOperation, ...] = (),
        *,
        _seal: object = None,
    ):
        if _seal is not _SEAL:
            raise TypeError("Endpoint contradiction proofs require a validated replay projection.")
        root = freeze_rational_matrix(root_matrix)
        endpoint = freeze_rational_matrix(endpoint_matrix)
        if not isinstance(contradiction, ExactContradictionEvidence):
            raise TypeError("An exact no-solution proof needs typed endpoint contradiction evidence.")
        if contradiction.echelon_row_index >= len(endpoint) or endpoint[contradiction.echelon_row_index] != contradiction.echelon_row:
            raise ValueError("Endpoint contradiction evidence must identify an actual endpoint row.")
        accepted = tuple(persisted_operations)
        generated = tuple(endpoint_solver_operations)
        if any(not isinstance(item, RecordedOperation) for item in accepted + generated):
            raise TypeError("An exact root proof needs validated invertible operation records.")
        chain = accepted + generated
        if chain:
            if chain[0].matrix_before != root or chain[-1].matrix_after != endpoint:
                raise ValueError("Exact operation records must connect the committed root to the endpoint.")
            if any(left.matrix_after != right.matrix_before for left, right in zip(chain, chain[1:])):
                raise ValueError("Exact operation records must form one continuous root path.")
        elif root != endpoint:
            raise ValueError("A changed endpoint needs its validated exact operation chain.")
        all_ids = tuple(item.operation_id for item in chain)
        if len(set(all_ids)) != len(all_ids):
            raise ValueError("Persisted and fresh endpoint operation IDs must remain distinct.")
        self.root_matrix = root
        self.endpoint_matrix = endpoint
        self.contradiction = contradiction
        self.persisted_operation_ids = tuple(item.operation_id for item in accepted)
        self.endpoint_solver_operation_ids = tuple(item.operation_id for item in generated)
        self.verified = True

    @property
    def operation_ids(self) -> tuple[str, ...]:
        """All proof-chain IDs, with stored and fresh groups exposed separately."""

        return self.persisted_operation_ids + self.endpoint_solver_operation_ids


class DerivedActiveSolution(_ImmutableValue):
    """Fresh endpoint solver view plus a distinct committed-root proof status."""

    __slots__ = ("position", "solution_view", "root_verification", "draft_matches", "verification_status", "_seal_marker")

    def __init__(
        self,
        *,
        position: SessionPosition,
        solution_view: SolutionView,
        root_verification: ExactRootVerification | ExactContradictionRootProof | ApproximateRootVerification,
        draft_matches: bool,
        _seal: object = None,
    ):
        if _seal is not _SEAL:
            raise TypeError("DerivedActiveSolution values are created by derive_active_solution().")
        if not isinstance(position, SessionPosition) or not isinstance(solution_view, SolutionView):
            raise TypeError("A derived result needs a validated position and public SolutionView.")
        if solution_view.mode == "exact" and not isinstance(root_verification, (ExactRootVerification, ExactContradictionRootProof)):
            raise TypeError("Exact results need exact committed-root evidence.")
        if solution_view.mode == "approximate" and not isinstance(root_verification, ApproximateRootVerification):
            raise TypeError("Approximate results need approximate committed-root corroboration.")
        self.position = position
        self.solution_view = solution_view
        self.root_verification = root_verification
        self.draft_matches = bool(draft_matches)
        verified = root_verification.verified
        self.verification_status = (
            "verified_current" if verified and self.draft_matches
            else "historical" if self.draft_matches is False
            else "unverified"
        )
        self._seal_marker = _SEAL

    @property
    def verified_current(self) -> bool:
        return self.verification_status == "verified_current"


class _ReplayBuilder:
    def __init__(self, cancellation: CancellationToken | None):
        self.cancellation = cancellation
        self.entries: list[_SnapshotEntry] = []
        self.snapshots: dict[tuple[str, str, str | None], Matrix] = {}
        self.paths: dict[tuple[str, str, str | None], tuple[_ReplayStepRecord, ...]] = {}

    def check(self) -> None:
        _check(self.cancellation)

    def put(
        self,
        history_id: str,
        branch_id: str,
        step_id: str | None,
        matrix: Matrix,
        path: tuple[_ReplayStepRecord, ...],
    ) -> None:
        self.check()
        key = (history_id, branch_id, step_id)
        self.snapshots[key] = matrix
        self.paths[key] = path
        self.entries.append(_SnapshotEntry(history_id, branch_id, step_id, matrix, path))


def _freeze_approximate_matrix(
    matrix: object,
    cancellation: CancellationToken | None,
) -> tuple[tuple[float, ...], ...]:
    rows: list[tuple[float, ...]] = []
    width: int | None = None
    if isinstance(matrix, (str, bytes, bytearray)):
        raise TypeError("Approximate matrix must be a bounded rectangular matrix.")
    for raw_row in matrix:  # type: ignore[union-attr]
        _check(cancellation)
        row: list[float] = []
        for value in raw_row:
            _check(cancellation)
            if type(value) not in {int, float}:
                raise TypeError("Approximate matrix cells must remain integer or binary64 values.")
            converted = float(value)
            if not math.isfinite(converted):
                raise ValueError("Approximate matrix cells must remain finite.")
            row.append(converted)
        if not row or (width is not None and len(row) != width):
            raise ValueError("Approximate matrix must remain nonempty and rectangular.")
        width = len(row)
        rows.append(tuple(row))
    if not rows or len(rows) > 20 or width is None or not 2 <= width <= 21:
        raise ValueError("Approximate matrices must fit the 20 by 21 augmented-matrix bound.")
    _check(cancellation)
    return tuple(rows)


def _topological_branches(history: SessionHistory) -> tuple[SessionBranch, ...]:
    branches = {branch.branch_id: branch for branch in history.branches}
    ordered: list[SessionBranch] = []
    seen: set[str] = set()

    def visit(branch: SessionBranch) -> None:
        if branch.branch_id in seen:
            return
        if branch.anchor is not None:
            parent = branches.get(branch.anchor.branch_id)
            if parent is None:
                raise SessionDocumentError("A branch anchor names a missing parent branch.")
            visit(parent)
        seen.add(branch.branch_id)
        ordered.append(branch)

    visit(branches[history.root.branch_id])
    for branch in history.branches:
        visit(branch)
    return tuple(ordered)


def _exact_operation(operation: SessionOperation) -> RowOperation:
    if operation.kind == "swap":
        assert operation.source is not None
        return RowOperation("swap", operation.target, source=operation.source)
    if operation.kind == "scale":
        assert type(operation.factor) is Fraction
        return RowOperation("scale", operation.target, factor=operation.factor)
    if operation.kind == "replace":
        assert operation.source is not None and type(operation.factor) is Fraction
        return RowOperation("replace", operation.target, source=operation.source, factor=operation.factor)
    raise SessionDocumentError("Exact histories cannot replay legacy divide operations.")


def _changed_cells(before: Matrix, after: Matrix, cancellation: CancellationToken | None) -> tuple[tuple[int, int], ...]:
    changed: list[tuple[int, int]] = []
    for row_index, (old_row, new_row) in enumerate(zip(before, after)):
        _check(cancellation)
        for column_index, (old_value, new_value) in enumerate(zip(old_row, new_row)):
            _check(cancellation)
            if old_value != new_value:
                changed.append((row_index, column_index))
    return tuple(changed)


def _exact_step(
    history_id: str,
    root: SessionRoot,
    step: SessionStep,
    matrix: RationalMatrix,
    cancellation: CancellationToken | None,
) -> tuple[_ReplayStepRecord, RationalMatrix]:
    operation = _exact_operation(step.operation)
    after = apply_operation(matrix, operation, cancellation=cancellation)
    _check(cancellation)
    record = RecordedOperation(
        operation_id=step.step_id,
        operation=operation,
        matrix_before=matrix,
        matrix_after=after,
        pivot_row=None if step.pivot is None else step.pivot.row,
        pivot_col=None if step.pivot is None else step.pivot.column,
        cancellation=cancellation,
    )
    view = SolutionStepView(
        id=record.operation_id,
        mode="exact",
        kind=operation.kind,
        description="Accepted exact row operation.",
        matrix_before=record.matrix_before,
        matrix_after=record.matrix_after,
        pivot_row=record.pivot_row,
        pivot_col=record.pivot_col,
        source_row=operation.source,
        target_row=operation.target,
        factor=operation.factor,
        factor_semantics="multiplier" if operation.kind in {"scale", "replace"} else "none",
        affected_rows=record.affected_rows,
        affected_cells=record.affected_cells,
        certified_zero_columns=(),
        exact_operation=operation,
    )
    _check(cancellation)
    return _ReplayStepRecord(view, record), record.matrix_after


def _approximate_step(
    step: SessionStep,
    matrix: tuple[tuple[float, ...], ...],
    cancellation: CancellationToken | None,
) -> tuple[_ReplayStepRecord, tuple[tuple[float, ...], ...]]:
    """Replay one manual approximate operation through public row helpers."""

    before = _freeze_approximate_matrix(matrix, cancellation)
    candidate = [list(row) for row in before]
    operation = step.operation
    _check(cancellation)
    if operation.kind == "swap":
        assert operation.source is not None
        swap_rows(candidate, operation.source, operation.target)
    elif operation.kind == "scale":
        assert type(operation.factor) is float
        scale_row(candidate, operation.target, operation.factor)
    elif operation.kind == "divide":
        assert type(operation.factor) is float
        divide_row(candidate, operation.target, operation.factor)
    elif operation.kind == "replace":
        assert operation.source is not None and type(operation.factor) is float
        # Manual replay never forwards imported zero-forcing or certification claims.
        replace_row(candidate, operation.target, operation.source, operation.factor)
    else:
        raise SessionDocumentError("Unsupported approximate manual operation.")
    _check(cancellation)
    after = _freeze_approximate_matrix(candidate, cancellation)
    cells = _changed_cells(before, after, cancellation)
    rows = tuple(dict.fromkeys(row for row, _column in cells))
    view = SolutionStepView(
        id=step.step_id,
        mode="approximate",
        kind=operation.kind,
        description="Accepted manual approximate row operation.",
        matrix_before=before,
        matrix_after=after,
        pivot_row=None if step.pivot is None else step.pivot.row,
        pivot_col=None if step.pivot is None else step.pivot.column,
        source_row=operation.source,
        target_row=operation.target,
        factor=operation.factor,
        factor_semantics=("divisor" if operation.kind == "divide" else "multiplier" if operation.kind in {"scale", "replace"} else "none"),
        affected_rows=rows,
        affected_cells=cells,
        certified_zero_columns=(),
    )
    _check(cancellation)
    return _ReplayStepRecord(view, None), after


def _solver_operation_matches(stored: SessionStep, generated: object) -> bool:
    operation = stored.operation
    kind = getattr(generated, "operation_type")
    target = getattr(generated, "target_row")
    source = getattr(generated, "source_row")
    factor = getattr(generated, "factor")
    if (operation.kind, operation.target, operation.source, operation.factor) != (kind, target, source, factor):
        return False
    pivot_row = getattr(generated, "pivot_row")
    pivot_col = getattr(generated, "pivot_col")
    expected_pivot = None if pivot_row is None and pivot_col is None else (pivot_row, pivot_col)
    stored_pivot = None if stored.pivot is None else (stored.pivot.row, stored.pivot.column)
    if stored_pivot != expected_pivot:
        return False
    forced = pivot_col if kind == "replace" else None
    return (
        stored.forced_zero_column == forced
        and stored.certified_zero_columns == tuple(getattr(generated, "certified_zero_columns"))
    )


def _solver_prefix(
    history: SessionHistory,
    stored_prefix: tuple[SessionStep, ...],
    root_matrix: tuple[tuple[float, ...], ...],
    cancellation: CancellationToken | None,
) -> tuple[object, ...]:
    if not stored_prefix:
        return ()
    semantics = stored_prefix[0].origin.input_semantics  # type: ignore[union-attr]
    submitted: object = history.root.input.cells
    if semantics == "binary_float_or_mixed":
        submitted = root_matrix
    generated = gaussian_elimination(submitted, cancellation=cancellation)
    if len(stored_prefix) > len(generated.steps):
        raise SessionDocumentError("Stored solver-origin prefix is longer than the regenerated solver history.")
    for stored, actual in zip(stored_prefix, generated.steps):
        _check(cancellation)
        if not _solver_operation_matches(stored, actual):
            raise SessionDocumentError(f"Solver-origin step {stored.step_id!r} does not match the regenerated solver prefix.")
    _check(cancellation)
    return tuple(generated.steps[:len(stored_prefix)])


def _solver_step_record(
    stored: SessionStep,
    generated: object,
    cancellation: CancellationToken | None,
) -> _ReplayStepRecord:
    before = _freeze_approximate_matrix(getattr(generated, "matrix_before"), cancellation)
    after = _freeze_approximate_matrix(getattr(generated, "matrix_after"), cancellation)
    cells = _changed_cells(before, after, cancellation)
    rows = tuple(dict.fromkeys(row for row, _column in cells))
    view = SolutionStepView(
        id=stored.step_id,
        mode="approximate",
        kind=getattr(generated, "operation_type"),
        description=getattr(generated, "description"),
        matrix_before=before,
        matrix_after=after,
        pivot_row=getattr(generated, "pivot_row"),
        pivot_col=getattr(generated, "pivot_col"),
        source_row=getattr(generated, "source_row"),
        target_row=getattr(generated, "target_row"),
        factor=getattr(generated, "factor"),
        factor_semantics="divisor" if getattr(generated, "operation_type") == "divide" else "multiplier" if getattr(generated, "operation_type") in {"scale", "replace"} else "none",
        affected_rows=rows,
        affected_cells=cells,
        certified_zero_columns=tuple(getattr(generated, "certified_zero_columns")),
    )
    _check(cancellation)
    return _ReplayStepRecord(view, None)


def _branch_start(
    history: SessionHistory,
    branch: SessionBranch,
    builder: _ReplayBuilder,
    root_matrix: Matrix,
) -> tuple[Matrix, tuple[_ReplayStepRecord, ...]]:
    if branch.anchor is None:
        return root_matrix, ()
    key = (history.history_id, branch.anchor.branch_id, branch.anchor.step_id)
    try:
        return builder.snapshots[key], builder.paths[key]
    except KeyError:
        raise SessionDocumentError("A branch anchor was not validated before its child.") from None


def _validate_one_history(
    history: SessionHistory,
    builder: _ReplayBuilder,
) -> None:
    builder.check()
    root_matrix = _parse_root_matrix(history.root.input, history.root.mode, builder.cancellation)
    solver_prefix = _validate_solver_origin_layout(history)
    generated_prefix: tuple[object, ...] = ()
    if solver_prefix:
        assert history.root.mode == "approximate"
        approximate_root = _freeze_approximate_matrix(root_matrix, builder.cancellation)
        generated_prefix = _solver_prefix(history, solver_prefix, approximate_root, builder.cancellation)
    prefix_by_id = {step.step_id: (step, generated) for step, generated in zip(solver_prefix, generated_prefix)}
    for branch in _topological_branches(history):
        builder.check()
        current, inherited_path = _branch_start(history, branch, builder, root_matrix)
        builder.put(history.history_id, branch.branch_id, None, current, inherited_path)
        path = inherited_path
        for step in branch.steps:
            builder.check()
            _validate_row_and_column_bounds(step, history.root)
            if history.root.mode == "exact":
                assert isinstance(current, tuple)
                record, after = _exact_step(history.history_id, history.root, step, current, builder.cancellation)  # type: ignore[arg-type]
            elif isinstance(step.origin, LegacySolverOrigin):
                if branch.branch_id != history.root.branch_id or step.step_id not in prefix_by_id:
                    raise SessionDocumentError("Solver-origin records are limited to the regenerated root prefix.")
                _stored, generated = prefix_by_id[step.step_id]
                record = _solver_step_record(step, generated, builder.cancellation)
                generated_before = record.view.matrix_before
                if current != generated_before:
                    raise SessionDocumentError("Regenerated solver snapshots do not continue from the prior stored step.")
                after = record.view.matrix_after
            else:
                assert isinstance(current, tuple)
                record, after = _approximate_step(step, current, builder.cancellation)  # type: ignore[arg-type]
            builder.check()
            current = after
            path = path + (record,)
            builder.put(history.history_id, branch.branch_id, step.step_id, current, path)


def validate_all_session_replays(
    document: SessionDocument,
    cancellation: CancellationToken | None = None,
    *,
    reuse: ValidatedSessionReplay | None = None,
) -> ValidatedSessionReplay:
    """Validate every history and branch once, sharing immutable ancestor snapshots."""

    if not isinstance(document, SessionDocument):
        raise TypeError("Full session validation requires a SessionDocument.")
    _check(cancellation)
    validate_session_document(document)
    inverse_result = None
    if document.method == "matrix_inverse":
        state = document.inverse_state
        assert state is not None
        if state.calculation_requested:
            if (type(reuse) is ValidatedSessionReplay and reuse.document.method == "matrix_inverse"
                    and reuse.document.draft == document.draft and reuse.document.inverse_state is not None
                    and reuse.document.inverse_state.calculation_requested and reuse.inverse_result is not None):
                inverse_result = reuse.inverse_result
            else:
                from core.inverse_solver import solve_inverse_system
                raw = document.draft.input
                if raw.equation_count != raw.variable_count:
                    raise SessionDocumentError("The matrix-inverse method requires a square coefficient matrix.")
                n = raw.variable_count
                matrix = tuple(tuple(row[:n]) for row in raw.cells)
                rhs = tuple(row[n] for row in raw.cells)
                _check(cancellation)
                inverse_result = solve_inverse_system(matrix, rhs, cancellation=cancellation)
            if state.operation_index > len(inverse_result.operations):
                raise SessionDocumentError("Inverse operation index exceeds the reconstructed trace.")
            if state.stage == 1 and state.operation_index != 0:
                raise SessionDocumentError("The AX=B output must remain at operation index 0.")
            if state.stage == 2 and state.operation_index > len(inverse_result.operations):
                raise SessionDocumentError("Inverse trace position exceeds the reconstructed operations.")
            if state.stage == 3 and (inverse_result.status != "invertible" or state.operation_index != len(inverse_result.operations)):
                raise SessionDocumentError("The X output requires an invertible completed trace.")
    builder = _ReplayBuilder(cancellation)
    for history in document.histories:
        _check(cancellation)
        _validate_one_history(history, builder)
    _check(cancellation)
    return ValidatedSessionReplay(document, tuple(builder.entries), inverse_result=inverse_result, _seal=_SEAL)


def _resolve_request_path(
    history: SessionHistory,
    position: SessionPosition,
) -> tuple[tuple[SessionBranch, tuple[SessionStep, ...]], ...]:
    branches = {branch.branch_id: branch for branch in history.branches}
    selected = branches[position.branch_id]
    cut = 0
    if position.step_id is not None:
        cut = next(index + 1 for index, step in enumerate(selected.steps) if step.step_id == position.step_id)
    lineage: list[SessionBranch] = [selected]
    while lineage[-1].anchor is not None:
        lineage.append(branches[lineage[-1].anchor.branch_id])
    lineage.reverse()
    path: list[tuple[SessionBranch, tuple[SessionStep, ...]]] = []
    for index, branch in enumerate(lineage):
        if index == len(lineage) - 1:
            count = cut
        elif lineage[index + 1].anchor is not None and lineage[index + 1].anchor.branch_id == branch.branch_id:
            anchor_step_id = lineage[index + 1].anchor.step_id
            count = 0 if anchor_step_id is None else next(
                step_index + 1 for step_index, step in enumerate(branch.steps)
                if step.step_id == anchor_step_id
            )
        else:
            raise SessionDocumentError("Resolved branch lineage has an inconsistent direct anchor.")
        path.append((branch, branch.steps[:count]))
    return tuple(path)


def prepare_replay(document: SessionDocument, position: SessionPosition | dict[str, object]) -> ReplayRequest:
    """Resolve a durable branch cursor into a bounded cancellable replay request."""

    if not isinstance(document, SessionDocument):
        raise TypeError("Replay preparation requires a SessionDocument.")
    if not isinstance(position, SessionPosition):
        if type(position) is dict and set(position) == {"history_id", "branch_id", "step_id"}:
            try:
                position = SessionPosition(position["history_id"], position["branch_id"], position["step_id"])
            except (TypeError, ValueError) as error:
                raise SessionDocumentError(f"Replay position is invalid: {error}") from None
        else:
            raise TypeError("Replay position must be a validated SessionPosition or its exact mapping.")
    validate_session_document(document)
    history = next((item for item in document.histories if item.history_id == position.history_id), None)
    if history is None:
        raise SessionDocumentError("Replay position names an unknown history.")
    selected = next((branch for branch in history.branches if branch.branch_id == position.branch_id), None)
    if selected is None:
        raise SessionDocumentError("Replay position names an unknown branch.")
    if position.step_id is not None and not any(step.step_id == position.step_id for step in selected.steps):
        raise SessionDocumentError("Replay position must name a step directly stored on its selected branch.")
    _validate_solver_origin_layout(history)
    path = _resolve_request_path(history, position)
    return ReplayRequest(document, position, history, history.root, path, _seal=_SEAL)


def replay_session(
    request: ReplayRequest,
    *,
    cancellation: CancellationToken | None = None,
) -> SessionReplayProjection:
    """Validate every stored path, then publish one selected immutable projection."""

    if not isinstance(request, ReplayRequest) or request.__class__ is not ReplayRequest:
        raise TypeError("replay_session accepts only a ReplayRequest from prepare_replay().")
    _check(cancellation)
    validated = validate_all_session_replays(request.document, cancellation=cancellation)
    _check(cancellation)
    return _project_from_validated_replay(validated, request, cancellation)


def _project_from_validated_replay(
    validated: ValidatedSessionReplay,
    request: ReplayRequest,
    cancellation: CancellationToken | None,
) -> SessionReplayProjection:
    """Construct one projection from immutable snapshots already validated here."""

    _check(cancellation)
    endpoint = validated._entry(request.position.history_id, request.position.branch_id, request.position.step_id)
    root_entry = validated._entry(request.position.history_id, request.root.branch_id, None)
    _check(cancellation)
    views: list[SolutionStepView] = []
    exact_chain: list[RecordedOperation] = []
    for record in endpoint.path:
        _check(cancellation)
        views.append(record.view)
        if record.exact_record is not None:
            exact_chain.append(record.exact_record)
    draft_matches = (
        request.document.draft.mode == request.root.mode
        and request.document.draft.input == request.root.input
    )
    _check(cancellation)
    projection = SessionReplayProjection(
        position=request.position,
        mode=request.root.mode,
        committed_root=request.root,
        root_matrix=root_entry.matrix,
        active_matrix=endpoint.matrix,
        history_steps=tuple(views),
        path_operations=tuple(exact_chain),
        draft_matches=draft_matches,
        cancellation=cancellation,
        _seal=_SEAL,
    )
    _check(cancellation)
    return projection


def project_validated_replay(
    validated: ValidatedSessionReplay,
    position: SessionPosition | dict[str, object],
    *,
    cancellation: CancellationToken | None = None,
) -> SessionReplayProjection:
    """Project one cursor from a sealed full-session validation candidate.

    Cursor and document structure are checked again through ``prepare_replay``;
    all arithmetic snapshots and accepted step records are reused from the
    supplied candidate without replaying row operations or running a solver.
    Structural resolution is bounded by the session-document limits, but is not
    constant-time.
    """

    if type(validated) is not ValidatedSessionReplay or getattr(validated, "_seal_marker", None) is not _SEAL:
        raise TypeError("Projection requires a sealed ValidatedSessionReplay from validate_all_session_replays().")
    _check(cancellation)
    request = prepare_replay(validated.document, position)
    _check(cancellation)
    return _project_from_validated_replay(validated, request, cancellation)


def _approximate_solution_view(
    matrix: tuple[tuple[float, ...], ...],
    cancellation: CancellationToken | None,
) -> tuple[SolutionView, EliminationResult, ClassificationResult, ParametricSolutionResult | None, VerificationResult | None]:
    elimination = gaussian_elimination(matrix, cancellation=cancellation)
    classification = classify_solution(elimination, cancellation=cancellation)
    result_id = str(uuid.uuid4())
    family: ParametricSolutionResult | None = None
    verification: VerificationResult | None = None
    unique_solution = None
    if classification.kind == "unique":
        unique_solution = back_substitute(elimination, cancellation=cancellation)
        verification = verify_solution(
            elimination.original_matrix,
            unique_solution.solution,
            policy=elimination.policy,
            numerical_warnings=classification.numerical_warnings,
            cancellation=cancellation,
        )
    elif classification.kind == "infinite":
        family = solve_parametric(elimination, cancellation=cancellation)
        verification = verify_parametric_solution(
            elimination.original_matrix,
            family,
            policy=elimination.policy,
            numerical_warnings=classification.numerical_warnings,
            cancellation=cancellation,
        )
    view = SolutionView.from_approximate(
        elimination,
        classification,
        result_id=result_id,
        solution=unique_solution,
        family=family,
        verification=verification,
    )
    return view, elimination, classification, family, verification


def _exact_root_verification(
    projection: SessionReplayProjection,
    result: ExactSolutionResult,
    cancellation: CancellationToken | None,
) -> ExactRootVerification | ExactContradictionRootProof:
    root = freeze_rational_matrix(projection.root_matrix, cancellation=cancellation)
    if result.kind == "unique":
        assert result.solution is not None
        return verify_exact_vectors_against_matrix(root, solution=result.solution, cancellation=cancellation)
    if result.kind == "infinite":
        assert result.family is not None
        return verify_exact_vectors_against_matrix(
            root,
            particular=result.family.particular,
            basis_vectors=result.family.basis_vectors,
            basis_columns=result.family.free_columns,
            cancellation=cancellation,
        )
    contradiction = result.contradiction
    assert contradiction is not None
    return ExactContradictionRootProof(
        root,
        result.echelon_matrix,
        contradiction,
        projection.path_operations,
        result.steps,
        _seal=_SEAL,
    )


def _approximate_root_verification(
    projection: SessionReplayProjection,
    endpoint_view: SolutionView,
    endpoint_classification: ClassificationResult,
    endpoint_family: ParametricSolutionResult | None,
    cancellation: CancellationToken | None,
) -> ApproximateRootVerification:
    try:
        root_input = projection.committed_root.input.cells
        root_elimination = gaussian_elimination(root_input, cancellation=cancellation)
        root_classification = classify_solution(root_elimination, cancellation=cancellation)
        matched = root_classification.kind == endpoint_classification.kind
        uncertain = root_classification.uncertain or endpoint_classification.uncertain
        if endpoint_classification.kind == "no_solution":
            residual_status: Literal["passed", "warning", "unavailable", "not_applicable"] = "not_applicable"
            reason = "Root classification was rerun from the committed input."
        elif endpoint_classification.kind == "unique":
            if endpoint_view.solution is None:
                return ApproximateRootVerification(root_classification.kind, endpoint_classification.kind,
                    matched, "unavailable", uncertain, "Endpoint solver did not return a unique vector.")
            residual = verify_solution(
                root_elimination.original_matrix,
                endpoint_view.solution,
                policy=root_elimination.policy,
                numerical_warnings=root_classification.numerical_warnings,
                cancellation=cancellation,
            )
            residual_status = residual.status
            reason = residual.message
        else:
            if endpoint_family is None:
                return ApproximateRootVerification(root_classification.kind, endpoint_classification.kind,
                    matched, "unavailable", uncertain, "Endpoint solver did not return a family.")
            residual = verify_parametric_solution(
                root_elimination.original_matrix,
                endpoint_family,
                policy=root_elimination.policy,
                numerical_warnings=root_classification.numerical_warnings,
                cancellation=cancellation,
            )
            residual_status = residual.status
            reason = residual.message
        return ApproximateRootVerification(root_classification.kind, endpoint_classification.kind,
            matched, residual_status, uncertain, reason)
    except JobCancelledError:
        raise
    except (ArithmeticError, TypeError, ValueError, OverflowError) as error:
        return ApproximateRootVerification(None, endpoint_classification.kind, False,
            "unavailable", True, f"Committed-root corroboration is unavailable: {error}")


def derive_active_solution(
    projection: SessionReplayProjection,
    *,
    cancellation: CancellationToken | None = None,
) -> DerivedActiveSolution:
    """Recompute the selected endpoint and independently check committed-root evidence."""

    if not isinstance(projection, SessionReplayProjection) or projection._seal_marker is not _SEAL:
        raise TypeError("derive_active_solution accepts only a validated replay projection.")
    _check(cancellation)
    if projection.mode == "exact":
        result = solve_exact(projection.active_matrix, cancellation=cancellation)  # type: ignore[arg-type]
        solution_view = SolutionView.from_exact(result, result_id=str(uuid.uuid4()))
        root_verification = _exact_root_verification(projection, result, cancellation)
    else:
        view, _endpoint, classification, family, _endpoint_verification = _approximate_solution_view(
            projection.active_matrix, cancellation  # type: ignore[arg-type]
        )
        solution_view = view
        root_verification = _approximate_root_verification(
            projection, solution_view, classification, family, cancellation
        )
    _check(cancellation)
    return DerivedActiveSolution(
        position=projection.position,
        solution_view=solution_view,
        root_verification=root_verification,
        draft_matches=projection.draft_matches,
        _seal=_SEAL,
    )


__all__ = [
    "ApproximateRootVerification", "DerivedActiveSolution", "ExactContradictionRootProof",
    "ReplayRequest", "SessionReplayProjection", "ValidatedSessionReplay",
    "derive_active_solution", "prepare_replay", "replay_session",
    "project_validated_replay", "validate_all_session_replays",
]
