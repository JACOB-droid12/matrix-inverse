"""Worker-side immutable presentation of one validated session cursor."""

from __future__ import annotations

from dataclasses import replace
import uuid
from typing import Literal, TypeAlias

from core.exact_solution import ExactSolutionFamily, ExactVerificationEvidence
from core.exact_verification import ExactRootVerification
from core.job_control import CancellationToken
from core.numerical_policy import DEFAULT_NUMERICAL_POLICY
from core.parametric_solution import AffineExpression, ParametricSolutionResult
from core.session_document import SessionDocument, SessionHistory, SessionPosition
from core.session_replay import (
    ApproximateRootVerification,
    DerivedActiveSolution,
    ExactContradictionRootProof,
    SessionReplayProjection,
    ValidatedSessionReplay,
    derive_active_solution,
    project_validated_replay,
)
from core.solution_verifier import VerificationResult, verify_parametric_solution, verify_solution
from core.solution_view import (
    ApproximateFamilyView,
    ApproximateVerificationView,
    SolutionStepView,
    SolutionView,
    freeze_approximate_verification,
)


MAX_GENERATION_COUNTER = (1 << 63) - 1
MAX_COMPOSED_STEPS = 2000

VerificationStatus = Literal["verified_current", "historical", "unverified"]
CompositionStatus = Literal["ready", "display_limit", "unavailable"]
CommittedRootVerification: TypeAlias = (
    ExactRootVerification | ExactContradictionRootProof | ApproximateRootVerification
)

_PRESENTATION_SEAL = object()


class SessionPresentation:
    """A sealed, deeply immutable projection prepared away from the GUI thread."""

    __slots__ = (
        "validated_replay",
        "source_document",
        "projection",
        "session_id",
        "active_position",
        "mode",
        "learning_document_revision",
        "learning_generation_id",
        "solver_generation_id",
        "root_spelling",
        "root_matrix",
        "active_matrix",
        "accepted_steps",
        "accepted_positions",
        "fresh_steps",
        "endpoint_view",
        "committed_root_verification",
        "committed_root_residual",
        "composed_view",
        "verification_status",
        "composition_status",
        "unavailable_reason",
        "_seal_marker",
    )

    def __init__(
        self,
        *,
        validated_replay: ValidatedSessionReplay,
        source_document: SessionDocument,
        projection: SessionReplayProjection,
        session_id: str,
        active_position: SessionPosition,
        mode: Literal["exact", "approximate"],
        learning_document_revision: int,
        learning_generation_id: int,
        solver_generation_id: int,
        root_spelling: tuple[tuple[str, ...], ...],
        root_matrix: tuple[tuple[object, ...], ...],
        active_matrix: tuple[tuple[object, ...], ...],
        accepted_steps: tuple[SolutionStepView, ...],
        accepted_positions: tuple[SessionPosition, ...],
        fresh_steps: tuple[SolutionStepView, ...],
        endpoint_view: SolutionView,
        committed_root_verification: CommittedRootVerification,
        committed_root_residual: ApproximateVerificationView | None,
        composed_view: SolutionView | None,
        verification_status: VerificationStatus,
        composition_status: CompositionStatus,
        unavailable_reason: str | None,
        _cancellation: CancellationToken | None = None,
        _seal: object = None,
    ) -> None:
        if _seal is not _PRESENTATION_SEAL:
            raise TypeError("SessionPresentation values are created by prepare_session_presentation().")
        if type(validated_replay) is not ValidatedSessionReplay:
            raise TypeError("Presentation requires a validated replay candidate.")
        if type(source_document) is not SessionDocument or validated_replay.document is not source_document:
            raise TypeError("Presentation must retain the exact document owned by its validated replay.")
        if type(projection) is not SessionReplayProjection:
            raise TypeError("Presentation requires its validated active-cursor projection.")
        if type(session_id) is not str or session_id != source_document.session_id:
            raise ValueError("Presentation session identity must match its source document.")
        if not isinstance(active_position, SessionPosition) or active_position != projection.position:
            raise ValueError("Presentation cursor must match the validated projection.")
        if mode not in {"exact", "approximate"} or mode != projection.mode:
            raise ValueError("Presentation arithmetic mode must match the validated projection.")
        if source_document.active_position != active_position:
            raise ValueError("Presentation cursor must match the source document's captured cursor.")
        _counter("Learning document revision", learning_document_revision)
        _counter("Learning generation ID", learning_generation_id)
        _counter("Solver generation ID", solver_generation_id)
        if verification_status not in {"verified_current", "historical", "unverified"}:
            raise ValueError("Presentation verification status is unsupported.")
        if composition_status not in {"ready", "display_limit", "unavailable"}:
            raise ValueError("Presentation composition status is unsupported.")
        if composition_status == "ready" and composed_view is None:
            raise ValueError("A ready presentation needs its complete composed view.")
        if composition_status != "ready" and composed_view is not None:
            raise ValueError("An unavailable presentation cannot expose a partial composed view.")
        if composition_status != "ready" and not unavailable_reason:
            raise ValueError("A presentation without a complete composed view needs an explanatory reason.")
        if unavailable_reason is not None and type(unavailable_reason) is not str:
            raise TypeError("Presentation reason must be text or None.")

        _check(_cancellation)
        frozen_steps = tuple(accepted_steps)
        frozen_positions = tuple(accepted_positions)
        frozen_fresh = tuple(fresh_steps)
        frozen_spelling = root_spelling
        frozen_root = root_matrix
        frozen_active = active_matrix
        if frozen_root != projection.root_matrix or frozen_active != projection.active_matrix:
            raise ValueError("Presentation matrices must retain the validated root and active snapshots.")
        if frozen_spelling != projection.committed_root.input.cells:
            raise ValueError("Presentation spelling must come from the committed root input.")
        if len(frozen_positions) != len(frozen_steps) + 1:
            raise ValueError("Accepted positions must contain the root start and one owner per accepted step.")
        if frozen_positions[0] != SessionPosition(
            active_position.history_id, projection.committed_root.branch_id, None
        ):
            raise ValueError("Accepted positions must begin at the committed root branch start.")
        for step, position in zip(frozen_steps, frozen_positions[1:]):
            _check(_cancellation)
            if position.history_id != active_position.history_id or position.step_id != step.id:
                raise ValueError("Each accepted position must directly own its corresponding operation ID.")
        for item in frozen_steps + frozen_fresh:
            _check(_cancellation)
            if not isinstance(item, SolutionStepView):
                raise TypeError("Presentation paths may contain only immutable solution step views.")
        for item in frozen_positions:
            _check(_cancellation)
            if not isinstance(item, SessionPosition):
                raise TypeError("Accepted step owners must be validated session positions.")
        if not isinstance(endpoint_view, SolutionView) or endpoint_view.generation_id != solver_generation_id:
            raise ValueError("Endpoint view must be bound to the supplied solver generation.")
        if endpoint_view.mode != mode or endpoint_view.original_matrix != frozen_active:
            raise ValueError("Endpoint view must retain the validated active matrix and mode.")
        if frozen_steps != projection.history_steps or frozen_fresh != endpoint_view.steps:
            raise ValueError("Presentation step groups must match their validated and derived sources.")
        if type(committed_root_verification) not in {
            ExactRootVerification,
            ExactContradictionRootProof,
            ApproximateRootVerification,
        }:
            raise TypeError("Presentation must retain typed committed-root verification facts.")
        if (mode == "exact") != (type(committed_root_verification) in {
            ExactRootVerification, ExactContradictionRootProof
        }):
            raise TypeError("Committed-root verification type must match the presentation arithmetic mode.")
        if committed_root_residual is not None and not isinstance(
            committed_root_residual, ApproximateVerificationView
        ):
            raise TypeError("Committed-root residuals must use deeply frozen approximate evidence.")
        if mode == "exact" and committed_root_residual is not None:
            raise TypeError("Exact presentations cannot contain approximate root residuals.")
        if composed_view is not None and not isinstance(composed_view, SolutionView):
            raise TypeError("Composed presentation must use a SolutionView.")
        if composed_view is not None and (
            composed_view.mode != mode
            or composed_view.original_matrix != frozen_root
            or composed_view.steps != frozen_steps + frozen_fresh
        ):
            raise ValueError("Composed view must contain the full validated root-to-endpoint path.")
        if composed_view is not None and mode == "approximate":
            if composed_view.classification.kind == "no_solution":
                if committed_root_residual is not None:
                    raise ValueError("An approximate contradiction cannot carry a solution residual record.")
            elif committed_root_residual is None or composed_view.verification != committed_root_residual:
                raise ValueError("An approximate composed answer needs its committed-root residual record.")
        _check(_cancellation)

        values = {
            "validated_replay": validated_replay,
            "source_document": source_document,
            "projection": projection,
            "session_id": session_id,
            "active_position": active_position,
            "mode": mode,
            "learning_document_revision": learning_document_revision,
            "learning_generation_id": learning_generation_id,
            "solver_generation_id": solver_generation_id,
            "root_spelling": frozen_spelling,
            "root_matrix": frozen_root,
            "active_matrix": frozen_active,
            "accepted_steps": frozen_steps,
            "accepted_positions": frozen_positions,
            "fresh_steps": frozen_fresh,
            "endpoint_view": endpoint_view,
            "committed_root_verification": committed_root_verification,
            "committed_root_residual": committed_root_residual,
            "composed_view": composed_view,
            "verification_status": verification_status,
            "composition_status": composition_status,
            "unavailable_reason": unavailable_reason,
            "_seal_marker": _PRESENTATION_SEAL,
        }
        for name, value in values.items():
            object.__setattr__(self, name, value)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("SessionPresentation values are immutable.")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("SessionPresentation values are immutable.")

    @property
    def accepted_index(self) -> int:
        """Number of accepted steps represented by this presentation."""

        return len(self.accepted_steps)

    def display_index_for(self, position: SessionPosition) -> int | None:
        """Resolve an accepted owner or an active-lineage branch start to a frame.

        Branch starts alias their validated parent anchors for display only;
        callers retain the original SessionPosition as the learning cursor.
        Positions outside this captured accepted path have no display index.
        """

        if type(position) is not SessionPosition or position.history_id != self.active_position.history_id:
            return None
        indices = {owner: index for index, owner in enumerate(self.accepted_positions)}
        direct_index = indices.get(position)
        if direct_index is not None:
            return direct_index
        if position.step_id is not None:
            return None

        history = _selected_history(self.source_document, self.active_position)
        branches = {branch.branch_id: branch for branch in history.branches}
        lineage: set[str] = set()
        branch_id = self.active_position.branch_id
        # The validated document bounds the branch graph and forbids cycles.
        for _ in range(len(branches)):
            branch = branches.get(branch_id)
            if branch is None or branch_id in lineage:
                return None
            lineage.add(branch_id)
            if branch.anchor is None:
                break
            branch_id = branch.anchor.branch_id
        if position.branch_id not in lineage:
            return None

        anchor_position = position
        for _ in range(len(branches)):
            index = indices.get(anchor_position)
            if index is not None:
                return index
            branch = branches.get(anchor_position.branch_id)
            if anchor_position.step_id is not None or branch is None or branch.anchor is None:
                return None
            anchor_position = SessionPosition(
                position.history_id, branch.anchor.branch_id, branch.anchor.step_id
            )
        return None

    @property
    def current_result_available(self) -> bool:
        """Whether the composed answer belongs to the current editable draft."""

        return self.verification_status == "verified_current" and self.composition_status == "ready"


class SessionPresentationError(ValueError):
    """A validated replay could not be associated with a safe presentation."""


def _check(cancellation: CancellationToken | None) -> None:
    if cancellation is None:
        return
    if not isinstance(cancellation, CancellationToken):
        raise TypeError("Cancellation must use a CancellationToken.")
    cancellation.check()


def _counter(name: str, value: object) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an exact nonnegative integer.")
    if not 0 <= value <= MAX_GENERATION_COUNTER:
        raise ValueError(f"{name} must be between zero and {MAX_GENERATION_COUNTER}.")
    return value


def _selected_history(document: SessionDocument, position: SessionPosition) -> SessionHistory:
    for history in document.histories:
        if history.history_id == position.history_id:
            return history
    raise SessionPresentationError("The active cursor does not name a stored history.")


def _accepted_owners(
    history: SessionHistory,
    accepted_steps: tuple[SolutionStepView, ...],
    *,
    cancellation: CancellationToken | None,
) -> tuple[SessionPosition, ...]:
    owners: dict[str, SessionPosition] = {}
    for branch in history.branches:
        _check(cancellation)
        for step in branch.steps:
            _check(cancellation)
            owners[step.step_id] = SessionPosition(history.history_id, branch.branch_id, step.step_id)

    positions: list[SessionPosition] = [
        SessionPosition(history.history_id, history.root.branch_id, None)
    ]
    for step in accepted_steps:
        _check(cancellation)
        owner = owners.get(step.id)
        if owner is None:
            raise SessionPresentationError("An accepted operation has no direct owner in its source history.")
        positions.append(owner)
    return tuple(positions)


def _check_projection_association(
    validated: ValidatedSessionReplay,
    projection: SessionReplayProjection,
    history: SessionHistory,
    cancellation: CancellationToken | None,
) -> None:
    position = validated.document.active_position
    if position is None or projection.position != position:
        raise SessionPresentationError("Validated projection does not match the captured active cursor.")
    if projection.committed_root is not history.root or projection.mode != history.root.mode:
        raise SessionPresentationError("Projection root identity or arithmetic mode does not match its source history.")
    root_snapshot = validated.snapshot(history.history_id, history.root.branch_id, None)
    active_snapshot = validated.snapshot(position.history_id, position.branch_id, position.step_id)
    if projection.root_matrix != root_snapshot or projection.active_matrix != active_snapshot:
        raise SessionPresentationError("Projection matrices do not match the validated source snapshots.")

    expected = projection.root_matrix
    for step in projection.history_steps:
        _check(cancellation)
        if step.mode != projection.mode or step.matrix_before != expected:
            raise SessionPresentationError("Accepted step views do not form the validated root-to-cursor path.")
        expected = step.matrix_after
    if expected != projection.active_matrix:
        raise SessionPresentationError("Accepted path endpoint differs from the captured active matrix.")


def _check_derived_association(
    projection: SessionReplayProjection,
    derived: DerivedActiveSolution,
    accepted_steps: tuple[SolutionStepView, ...],
    cancellation: CancellationToken | None,
) -> None:
    if type(derived) is not DerivedActiveSolution:
        raise TypeError("Active derivation did not return the sealed public result type.")
    endpoint = derived.solution_view
    if derived.position != projection.position or derived.draft_matches != projection.draft_matches:
        raise SessionPresentationError("Endpoint derivation is not associated with the captured cursor and draft.")
    if endpoint.mode != projection.mode or endpoint.original_matrix != projection.active_matrix:
        raise SessionPresentationError("Endpoint solver view does not start at the captured active matrix.")
    expected = projection.active_matrix
    for step in endpoint.steps:
        _check(cancellation)
        if step.mode != projection.mode or step.matrix_before != expected:
            raise SessionPresentationError("Fresh endpoint operations do not form a continuous continuation.")
        expected = step.matrix_after
    if expected != endpoint.echelon_matrix:
        raise SessionPresentationError("Fresh endpoint operations do not reach the derived endpoint.")

    accepted_id_values: list[str] = []
    for step in accepted_steps:
        _check(cancellation)
        accepted_id_values.append(step.id)
    fresh_id_values: list[str] = []
    for step in endpoint.steps:
        _check(cancellation)
        fresh_id_values.append(step.id)
    accepted_ids = tuple(accepted_id_values)
    fresh_ids = tuple(fresh_id_values)
    if len(set(accepted_ids + fresh_ids)) != len(accepted_ids) + len(fresh_ids):
        raise SessionPresentationError("Accepted and fresh operation IDs must remain distinct.")

    root_proof = derived.root_verification
    if projection.mode == "exact":
        if type(root_proof) is ExactRootVerification:
            if root_proof.root_matrix != projection.root_matrix:
                raise SessionPresentationError("Exact vector proofs are not bound to the committed root matrix.")
            if not root_proof.verified:
                return
            if endpoint.classification.kind == "unique":
                if endpoint.solution is None or len(root_proof.proofs) != 1:
                    raise SessionPresentationError("Unique root proof does not match the endpoint vector.")
                if root_proof.proofs[0].role != "unique" or root_proof.proofs[0].vector != endpoint.solution:
                    raise SessionPresentationError("Unique root proof vector differs from the endpoint answer.")
            elif endpoint.classification.kind == "infinite":
                if not isinstance(endpoint.family, ExactSolutionFamily):
                    raise SessionPresentationError("Infinite endpoint has no exact affine family.")
                expected_vectors = (endpoint.family.particular,) + endpoint.family.basis_vectors
                actual_vectors: list[tuple[object, ...]] = []
                roles: list[str] = []
                for proof in root_proof.proofs:
                    _check(cancellation)
                    actual_vectors.append(proof.vector)
                    roles.append(proof.role)
                if tuple(actual_vectors) != expected_vectors:
                    raise SessionPresentationError("Root family proofs do not match the endpoint particular and basis.")
                if tuple(roles) != ("particular", *(["basis"] * len(endpoint.family.basis_vectors))):
                    raise SessionPresentationError("Root family proof roles are not in canonical order.")
            else:
                raise SessionPresentationError("An exact contradiction needs its linked contradiction proof.")
        elif type(root_proof) is ExactContradictionRootProof:
            if endpoint.classification.kind != "no_solution":
                raise SessionPresentationError("An exact contradiction proof cannot certify a consistent endpoint.")
            if (
                root_proof.root_matrix != projection.root_matrix
                or root_proof.endpoint_matrix != endpoint.echelon_matrix
                or root_proof.contradiction != endpoint.contradiction
                or root_proof.persisted_operation_ids != accepted_ids
                or root_proof.endpoint_solver_operation_ids != fresh_ids
            ):
                raise SessionPresentationError("Exact contradiction proof is not bound to the composed operation chain.")
        else:
            raise SessionPresentationError("Exact endpoint is missing committed-root proof data.")
    else:
        if type(root_proof) is not ApproximateRootVerification:
            raise SessionPresentationError("Approximate endpoint is missing root classification corroboration.")
        if root_proof.endpoint_kind != endpoint.classification.kind:
            raise SessionPresentationError("Approximate root corroboration names another endpoint classification.")


def _approximate_root_residual(
    projection: SessionReplayProjection,
    endpoint: SolutionView,
    cancellation: CancellationToken | None,
) -> VerificationResult | None:
    _check(cancellation)
    warnings = endpoint.classification.numerical_warnings
    if endpoint.classification.kind == "unique":
        if endpoint.solution is None:
            return None
        result = verify_solution(
            projection.root_matrix,
            endpoint.solution,
            policy=DEFAULT_NUMERICAL_POLICY,
            numerical_warnings=warnings,
            cancellation=cancellation,
        )
    elif endpoint.classification.kind == "infinite":
        family = endpoint.family
        if not isinstance(family, ApproximateFamilyView):
            return None
        _check(cancellation)
        basis_vectors: list[list[object]] = []
        for vector in family.basis_vectors:
            _check(cancellation)
            basis_vectors.append(list(vector))
        expressions: list[AffineExpression] = []
        for expression in family.expressions:
            _check(cancellation)
            expressions.append(AffineExpression(expression.constant, list(expression.coefficients)))
        transient = ParametricSolutionResult(
            particular=list(family.particular),
            basis_vectors=basis_vectors,
            free_columns=list(family.free_columns),
            expressions=expressions,
            steps=[],
        )
        _check(cancellation)
        result = verify_parametric_solution(
            projection.root_matrix,
            transient,
            policy=DEFAULT_NUMERICAL_POLICY,
            numerical_warnings=warnings,
            cancellation=cancellation,
        )
    else:
        return None
    _check(cancellation)
    return result


def prepare_session_presentation(
    validated: ValidatedSessionReplay,
    *,
    learning_document_revision: int,
    learning_generation_id: int,
    solver_generation_id: int,
    cancellation: CancellationToken | None = None,
) -> SessionPresentation:
    """Prepare an immutable root/accepted/fresh presentation for one active cursor."""

    if type(validated) is not ValidatedSessionReplay:
        raise TypeError("Session presentation requires a sealed ValidatedSessionReplay.")
    document = validated.document
    position = document.active_position
    if position is None:
        raise SessionPresentationError("The source document has no active position to present.")
    revision = _counter("Learning document revision", learning_document_revision)
    learning_generation = _counter("Learning generation ID", learning_generation_id)
    solver_generation = _counter("Solver generation ID", solver_generation_id)
    _check(cancellation)

    history = _selected_history(document, position)
    projection = project_validated_replay(validated, position, cancellation=cancellation)
    _check(cancellation)
    _check_projection_association(validated, projection, history, cancellation)

    derived = derive_active_solution(projection, cancellation=cancellation)
    _check(cancellation)
    accepted_steps = projection.history_steps
    _check_derived_association(projection, derived, accepted_steps, cancellation)
    endpoint_view = replace(derived.solution_view, generation_id=solver_generation)
    _check(cancellation)
    fresh_steps = endpoint_view.steps
    accepted_positions = _accepted_owners(history, accepted_steps, cancellation=cancellation)
    persisted_ids: set[str] = set()
    for item in document.histories:
        _check(cancellation)
        for branch in item.branches:
            _check(cancellation)
            for step in branch.steps:
                _check(cancellation)
                persisted_ids.add(step.step_id)
    fresh_ids: set[str] = set()
    for step in fresh_steps:
        _check(cancellation)
        fresh_ids.add(step.id)
    if fresh_ids & persisted_ids:
        raise SessionPresentationError("A fresh solver operation ID collides with a persisted session step.")

    root_residual_raw: VerificationResult | None = None
    root_residual: ApproximateVerificationView | None = None
    root_proof = derived.root_verification
    effective_verification_status: VerificationStatus = derived.verification_status
    if projection.mode == "approximate":
        root_residual_raw = _approximate_root_residual(projection, endpoint_view, cancellation)
        _check(cancellation)
        root_residual = freeze_approximate_verification(root_residual_raw)
        _check(cancellation)
        if effective_verification_status == "verified_current":
            if (
                not isinstance(root_proof, ApproximateRootVerification)
                or not root_proof.verified
                or endpoint_view.classification.uncertain
                or endpoint_view.classification.numerical_warnings
                or (
                    root_residual_raw is not None
                    and (root_residual_raw.status != "passed" or root_residual_raw.uncertain)
                )
                or (
                    endpoint_view.classification.kind != "no_solution"
                    and root_residual_raw is None
                )
            ):
                effective_verification_status = "unverified"

    proof_ready = bool(root_proof.verified)
    if projection.mode == "approximate":
        if endpoint_view.classification.kind != "no_solution":
            proof_ready = proof_ready and (
                isinstance(root_residual_raw, VerificationResult)
                and root_residual_raw.status == "passed"
                and not root_residual_raw.uncertain
            )
        proof_ready = proof_ready and not endpoint_view.classification.uncertain
        proof_ready = proof_ready and not endpoint_view.classification.numerical_warnings

    unavailable_reason: str | None = None
    composed_view: SolutionView | None = None
    if not proof_ready:
        composition_status: CompositionStatus = "unavailable"
        if isinstance(root_proof, ApproximateRootVerification):
            if not root_proof.classification_matched:
                unavailable_reason = (
                    f"Committed-root classification {root_proof.root_kind!r} does not match "
                    f"endpoint classification {root_proof.endpoint_kind!r}."
                )
            elif root_proof.uncertain or endpoint_view.classification.uncertain:
                unavailable_reason = "Committed-root or endpoint classification is tolerance-dependent."
            elif root_residual_raw is not None and root_residual_raw.status != "passed":
                unavailable_reason = root_residual_raw.message
            elif root_proof.residual_status not in {"passed", "not_applicable"}:
                unavailable_reason = root_proof.reason or "Committed-root residual verification did not pass."
            elif endpoint_view.classification.numerical_warnings:
                unavailable_reason = "Approximate classification carries numerical warnings."
            else:
                unavailable_reason = root_proof.reason or "Committed-root verification is unavailable."
        else:
            unavailable_reason = "Committed-root verification is unavailable or did not pass."
    else:
        combined_steps = accepted_steps + fresh_steps
        if len(combined_steps) > MAX_COMPOSED_STEPS:
            composition_status = "display_limit"
            unavailable_reason = (
                f"The accepted path and fresh continuation contain {len(combined_steps)} steps; "
                f"the complete display limit is {MAX_COMPOSED_STEPS}."
            )
        else:
            if projection.mode == "exact":
                if endpoint_view.classification.kind == "no_solution":
                    evidence = ExactVerificationEvidence(
                        "contradiction_certificate",
                        contradiction=endpoint_view.contradiction,
                    )
                else:
                    assert isinstance(root_proof, ExactRootVerification)
                    assert isinstance(endpoint_view.verification, ExactVerificationEvidence)
                    evidence = ExactVerificationEvidence(
                        endpoint_view.verification.method,
                        root_proof.proofs,
                    )
            else:
                evidence = root_residual
            _check(cancellation)
            composed_view = replace(
                endpoint_view,
                result_id=uuid.uuid4().hex,
                original_spelling=projection.committed_root.input.cells,
                original_spelling_provenance="submitted",
                original_matrix=projection.root_matrix,
                steps=combined_steps,
                verification=evidence,
            )
            _check(cancellation)
            composition_status = "ready"
            unavailable_reason = None

    _check(cancellation)
    presentation = SessionPresentation(
        validated_replay=validated,
        source_document=document,
        projection=projection,
        session_id=document.session_id,
        active_position=position,
        mode=projection.mode,
        learning_document_revision=revision,
        learning_generation_id=learning_generation,
        solver_generation_id=solver_generation,
        root_spelling=projection.committed_root.input.cells,
        root_matrix=projection.root_matrix,
        active_matrix=projection.active_matrix,
        accepted_steps=accepted_steps,
        accepted_positions=accepted_positions,
        fresh_steps=fresh_steps,
        endpoint_view=endpoint_view,
        committed_root_verification=root_proof,
        committed_root_residual=root_residual,
        composed_view=composed_view,
        verification_status=effective_verification_status,
        composition_status=composition_status,
        unavailable_reason=unavailable_reason,
        _cancellation=cancellation,
        _seal=_PRESENTATION_SEAL,
    )
    _check(cancellation)
    return presentation


__all__ = [
    "MAX_COMPOSED_STEPS",
    "MAX_GENERATION_COUNTER",
    "SessionPresentation",
    "SessionPresentationError",
    "prepare_session_presentation",
]
