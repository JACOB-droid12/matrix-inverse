"""Pure, bounded geometry metadata for trusted two-variable solution views.

This module clips equation rows for drawing only. It never computes a system
classification or derives one from line intersections, pixels, or tolerances.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
import itertools
import math
from typing import Literal, TypeAlias

from core.exact_numbers import ExactNumberLimitError, check_rational_complexity
from core.number_presentation import present_number
from core.solution_view import ClassificationView, SolutionView


ArithmeticMode: TypeAlias = Literal["exact", "approximate"]
Value: TypeAlias = int | Fraction | float
Provenance: TypeAlias = Literal["exact_solver", "legacy_approximate_solver"]


class RowLayer(str, Enum):
    """The snapshot from which an equation row was taken."""

    ORIGINAL = "original"
    CURRENT = "current"


class SnapshotKind(str, Enum):
    ORIGINAL = "original"
    ECHELON = "echelon"
    STEP = "step"


class GeometryStatus(str, Enum):
    """Rendering state for a single equation row."""

    SEGMENT = "segment"
    TOUCH_POINT = "touch_point"
    IDENTITY = "identity"
    CONTRADICTION = "contradiction"
    NO_VISIBLE_SEGMENT = "no_visible_segment"
    RENDERING_LIMITATION = "rendering_limitation"


class SceneStatus(str, Enum):
    READY = "ready"
    UNSUPPORTED = "unsupported"
    STALE = "stale"


class PointVisibility(str, Enum):
    VISIBLE = "visible"
    OFFSCREEN = "offscreen"
    UNAVAILABLE = "unavailable"
    RENDERING_LIMITATION = "rendering_limitation"


@dataclass(frozen=True, slots=True)
class SnapshotReference:
    """The trusted SolutionView snapshot selected for current-row drawing."""

    kind: SnapshotKind
    step_id: str | None = None

    def __post_init__(self) -> None:
        try:
            kind = SnapshotKind(self.kind)
        except (TypeError, ValueError):
            raise ValueError("A graph snapshot must be original, echelon, or a recorded step.") from None
        object.__setattr__(self, "kind", kind)
        if kind is SnapshotKind.STEP:
            if type(self.step_id) is not str or not self.step_id or len(self.step_id) > 128:
                raise ValueError("A recorded graph snapshot needs its nonempty step ID.")
        elif self.step_id is not None:
            raise ValueError("Only a recorded graph step snapshot may carry a step ID.")


@dataclass(frozen=True, slots=True)
class RowIdentity:
    """Stable identity for one row in one immutable result snapshot.

    The layer distinguishes an original row from a current transformed row.
    It does not imply that an original row survives as an individual current
    row after elementary operations.
    """

    result_id: str
    generation_id: int | None
    layer: RowLayer
    row_index: int
    snapshot_kind: SnapshotKind = SnapshotKind.ORIGINAL
    step_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.result_id) is not str or not self.result_id or len(self.result_id) > 128:
            raise ValueError("A graph row identity needs a nonempty result ID of at most 128 characters.")
        if self.generation_id is not None and (
            isinstance(self.generation_id, bool)
            or not isinstance(self.generation_id, int)
            or self.generation_id < 0
        ):
            raise ValueError("A graph row generation ID must be a nonnegative integer or None.")
        try:
            layer = RowLayer(self.layer)
        except (TypeError, ValueError):
            raise ValueError("A graph row layer must be original or current.") from None
        try:
            snapshot_kind = SnapshotKind(self.snapshot_kind)
        except (TypeError, ValueError):
            raise ValueError("A graph row snapshot must be original, echelon, or a recorded step.") from None
        if snapshot_kind is SnapshotKind.STEP:
            if type(self.step_id) is not str or not self.step_id or len(self.step_id) > 128:
                raise ValueError("A recorded graph row needs its nonempty step ID.")
        elif self.step_id is not None:
            raise ValueError("Only a recorded graph row may carry a step ID.")
        if layer is RowLayer.ORIGINAL and snapshot_kind is not SnapshotKind.ORIGINAL:
            raise ValueError("Original overlay rows must retain the original snapshot identity.")
        if isinstance(self.row_index, bool) or not isinstance(self.row_index, int):
            raise TypeError("A graph row index must be a nonnegative integer.")
        if self.row_index < 0:
            raise ValueError("A graph row index must be a nonnegative integer.")
        object.__setattr__(self, "layer", layer)
        object.__setattr__(self, "snapshot_kind", snapshot_kind)

    @property
    def label(self) -> str:
        label = f"{self.layer.value.title()} row {self.row_index + 1}"
        if self.layer is RowLayer.CURRENT:
            if self.snapshot_kind is SnapshotKind.ORIGINAL:
                return f"{label} from original snapshot"
            if self.snapshot_kind is SnapshotKind.ECHELON:
                return f"{label} from echelon snapshot"
            return f"{label} after the selected step"
        return label


@dataclass(frozen=True, slots=True)
class GraphViewport:
    """Finite, nondegenerate world-coordinate bounds for graph clipping."""

    x_min: float
    x_max: float
    y_min: float
    y_max: float

    def __post_init__(self) -> None:
        for name in ("x_min", "x_max", "y_min", "y_max"):
            value = getattr(self, name)
            if isinstance(value, bool) or type(value) not in (int, float):
                raise TypeError("Viewport bounds must be finite integers or floats, not booleans.")
            try:
                converted = float(value)
            except (OverflowError, ValueError):
                raise ValueError("Viewport bounds must be finite drawing coordinates.") from None
            if not math.isfinite(converted):
                raise ValueError("Viewport bounds must be finite drawing coordinates.")
            object.__setattr__(self, name, converted)
        if self.x_min >= self.x_max or self.y_min >= self.y_max:
            raise ValueError("Viewport minimum bounds must be less than their maximum bounds.")
        if not math.isfinite(self.x_max - self.x_min) or not math.isfinite(self.y_max - self.y_min):
            raise ValueError("Viewport spans must remain finite drawing extents.")

    def contains(self, point: DrawPoint) -> bool:
        return self.x_min <= point.x <= self.x_max and self.y_min <= point.y <= self.y_max


@dataclass(frozen=True, slots=True)
class DrawPoint:
    """Finite drawing-only coordinates; never used as algebraic values."""

    x: float
    y: float

    def __post_init__(self) -> None:
        if type(self.x) is not float or type(self.y) is not float:
            raise TypeError("Drawing point coordinates must be floats.")
        if not math.isfinite(self.x) or not math.isfinite(self.y):
            raise ValueError("Drawing point coordinates must be finite.")


@dataclass(frozen=True, slots=True)
class DrawSegment:
    start: DrawPoint
    end: DrawPoint

    def __post_init__(self) -> None:
        if not isinstance(self.start, DrawPoint) or not isinstance(self.end, DrawPoint):
            raise TypeError("A drawing segment needs two finite DrawPoint values.")
        if self.start == self.end:
            raise ValueError("A visible segment must have distinct drawing endpoints.")


@dataclass(frozen=True, slots=True)
class Equation2D:
    """One immutable a*x1 + b*x2 = c row with source provenance."""

    identity: RowIdentity
    a: Value
    b: Value
    c: Value
    mode: ArithmeticMode
    provenance: Provenance

    def __post_init__(self) -> None:
        if not isinstance(self.identity, RowIdentity):
            raise TypeError("An equation row needs a stable RowIdentity.")
        if self.mode not in {"exact", "approximate"}:
            raise ValueError("Equation mode must be exact or approximate.")
        expected_provenance = "exact_solver" if self.mode == "exact" else "legacy_approximate_solver"
        if self.provenance != expected_provenance:
            raise ValueError("Equation mode and solver provenance must agree.")
        for name in ("a", "b", "c"):
            value = getattr(self, name)
            if self.mode == "exact":
                if type(value) is Fraction:
                    check_rational_complexity(value)
                elif type(value) is int:
                    check_rational_complexity(Fraction(value))
                else:
                    raise TypeError("Exact graph coefficients must be bounded Fractions or integers.")
            elif type(value) is int:
                continue
            elif type(value) is float and math.isfinite(value):
                continue
            elif type(value) is float:
                raise ValueError("Approximate graph coefficients must be finite.")
            else:
                raise TypeError("Approximate graph coefficients must remain integers or finite floats.")

    @property
    def equation_text(self) -> str:
        if self.a == 0 and self.b == 0:
            return f"0 = {_full_text(self.c, self.mode)}"
        return (
            f"{_full_text(self.a, self.mode)}·x1 + "
            f"{_full_text(self.b, self.mode)}·x2 = {_full_text(self.c, self.mode)}"
        )


@dataclass(frozen=True, slots=True)
class RowGeometry:
    equation: Equation2D
    status: GeometryStatus
    segment: DrawSegment | None = None
    touch_point: DrawPoint | None = None
    message: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.equation, Equation2D):
            raise TypeError("Row geometry must retain its source equation.")
        try:
            status = GeometryStatus(self.status)
        except (TypeError, ValueError):
            raise ValueError("Unsupported graph row geometry status.") from None
        object.__setattr__(self, "status", status)
        if type(self.message) is not str:
            raise TypeError("Graph row messages must be text.")
        if status is GeometryStatus.SEGMENT:
            if not isinstance(self.segment, DrawSegment) or self.touch_point is not None:
                raise ValueError("A visible line row needs exactly one drawing segment.")
        elif status is GeometryStatus.TOUCH_POINT:
            if not isinstance(self.touch_point, DrawPoint) or self.segment is not None:
                raise ValueError("A corner-touch row needs exactly one drawing point.")
        elif self.segment is not None or self.touch_point is not None:
            raise ValueError("A non-line row state cannot carry line coordinates.")

    @property
    def identity(self) -> RowIdentity:
        return self.equation.identity

    @property
    def equation_text(self) -> str:
        return self.equation.equation_text

    @property
    def mode(self) -> ArithmeticMode:
        return self.equation.mode


@dataclass(frozen=True, slots=True)
class TrustedPoint:
    visibility: PointVisibility
    point: DrawPoint | None = None
    exact_coordinates: tuple[Fraction, Fraction] | None = None
    message: str = ""

    def __post_init__(self) -> None:
        try:
            visibility = PointVisibility(self.visibility)
        except (TypeError, ValueError):
            raise ValueError("Unsupported trusted point visibility state.") from None
        object.__setattr__(self, "visibility", visibility)
        if type(self.message) is not str:
            raise TypeError("Trusted point messages must be text.")
        if visibility is PointVisibility.VISIBLE:
            if not isinstance(self.point, DrawPoint):
                raise ValueError("A visible trusted point needs drawing coordinates.")
        elif self.point is not None:
            raise ValueError("An unavailable or offscreen trusted point has no drawing coordinates.")
        if self.exact_coordinates is not None:
            if (
                not isinstance(self.exact_coordinates, tuple)
                or len(self.exact_coordinates) != 2
                or any(type(value) is not Fraction for value in self.exact_coordinates)
            ):
                raise TypeError("Exact trusted point coordinates must remain a pair of Fractions.")
            for value in self.exact_coordinates:
                check_rational_complexity(value)


@dataclass(frozen=True, slots=True)
class GraphScene:
    """Immutable scene metadata and text for a later native drawing widget."""

    result_id: str
    generation_id: int | None
    mode: ArithmeticMode
    provenance: Provenance
    variable_count: int
    equation_count: int
    viewport: GraphViewport
    selected_snapshot: SnapshotReference
    status: SceneStatus
    rows: tuple[RowGeometry, ...]
    classification: ClassificationView | None
    unique_point: TrustedPoint | None
    selected_row: RowIdentity | None
    unavailable_reason: str | None
    accessible_text: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.result_id) is not str or not self.result_id or len(self.result_id) > 128:
            raise ValueError("A graph scene needs a nonempty result ID of at most 128 characters.")
        if self.generation_id is not None and (
            isinstance(self.generation_id, bool)
            or not isinstance(self.generation_id, int)
            or self.generation_id < 0
        ):
            raise ValueError("A graph scene generation ID must be nonnegative or None.")
        if self.mode not in {"exact", "approximate"}:
            raise ValueError("A graph scene mode must be exact or approximate.")
        expected_provenance = "exact_solver" if self.mode == "exact" else "legacy_approximate_solver"
        if self.provenance != expected_provenance:
            raise ValueError("A graph scene provenance must match its arithmetic mode.")
        for name in ("variable_count", "equation_count"):
            count = getattr(self, name)
            if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 20:
                raise ValueError(f"A graph scene {name.replace('_', ' ')} must be between 1 and 20.")
        if not isinstance(self.viewport, GraphViewport):
            raise TypeError("A graph scene needs a validated GraphViewport.")
        if not isinstance(self.selected_snapshot, SnapshotReference):
            raise TypeError("A graph scene needs a trusted snapshot reference.")
        try:
            status = SceneStatus(self.status)
        except (TypeError, ValueError):
            raise ValueError("Unsupported graph scene status.") from None
        object.__setattr__(self, "status", status)
        rows = tuple(self.rows)
        if any(not isinstance(row, RowGeometry) for row in rows):
            raise TypeError("Graph scene rows must be immutable RowGeometry records.")
        if len(rows) > 40 or len({row.identity for row in rows}) != len(rows):
            raise ValueError("Graph scene rows must have unique identities and remain bounded.")
        if self.classification is not None and not isinstance(self.classification, ClassificationView):
            raise TypeError("Graph classification must come directly from a trusted SolutionView.")
        if self.classification is not None and self.classification.mode != self.mode:
            raise ValueError("Graph and trusted classification arithmetic modes must agree.")
        if self.unique_point is not None and not isinstance(self.unique_point, TrustedPoint):
            raise TypeError("Graph unique-point metadata must be a TrustedPoint record.")
        if self.selected_row is not None and self.selected_row not in {row.identity for row in rows}:
            raise ValueError("The selected graph row must be present in this scene.")
        if status is SceneStatus.STALE:
            if rows or self.classification is not None or self.unique_point is None:
                raise ValueError("A stale scene must expose no old graph rows or classification.")
            if self.unique_point.visibility is not PointVisibility.UNAVAILABLE:
                raise ValueError("A stale scene's trusted point must be unavailable.")
        if status is SceneStatus.READY and (
            self.variable_count != 2 or self.classification is None or self.unavailable_reason is not None
        ):
            raise ValueError("A ready graph scene must be supported and carry trusted classification.")
        if status is SceneStatus.UNSUPPORTED and (
            self.variable_count == 2 or rows or self.unavailable_reason is None
        ):
            raise ValueError("An unsupported scene needs a reason and no projected rows.")
        if self.unavailable_reason is not None and type(self.unavailable_reason) is not str:
            raise TypeError("Graph unavailability reasons must be text or None.")
        text = tuple(self.accessible_text)
        if any(type(line) is not str for line in text) or len(text) > 64:
            raise ValueError("Graph accessible descriptions must be at most 64 text lines.")
        object.__setattr__(self, "rows", rows)
        object.__setattr__(self, "accessible_text", text)


class _NotProvided:
    __slots__ = ()


_NOT_PROVIDED = _NotProvided()


def clip_equation(equation: Equation2D, viewport: GraphViewport) -> RowGeometry:
    """Clip one equation to finite bounds without deciding system solutions."""

    if not isinstance(equation, Equation2D):
        raise TypeError("clip_equation requires a validated Equation2D.")
    if not isinstance(viewport, GraphViewport):
        raise TypeError("clip_equation requires a validated GraphViewport.")

    a_zero, b_zero = equation.a == 0, equation.b == 0
    if a_zero and b_zero:
        if equation.c == 0:
            return RowGeometry(
                equation,
                GeometryStatus.IDENTITY,
                message="Identity equation 0 = 0; no ordinary line is drawn.",
            )
        return RowGeometry(
            equation,
            GeometryStatus.CONTRADICTION,
            message="Contradiction equation 0 = c with nonzero c; no ordinary line is drawn.",
        )

    try:
        points = _clip_exact(equation, viewport) if equation.mode == "exact" else _clip_approximate(equation, viewport)
    except ExactNumberLimitError:
        return RowGeometry(
            equation,
            GeometryStatus.RENDERING_LIMITATION,
            message="The exact clipping calculation reached the supported rational arithmetic limit.",
        )
    except _DrawingLimit as exc:
        return RowGeometry(equation, GeometryStatus.RENDERING_LIMITATION, message=str(exc))

    unique_points = _deduplicate(points)
    if not unique_points:
        return RowGeometry(
            equation,
            GeometryStatus.NO_VISIBLE_SEGMENT,
            message=(
                "This line has no visible segment in the current viewport; "
                "that says nothing about its intersection with other equations."
            ),
        )
    if len(unique_points) == 1:
        try:
            touch = _to_draw_point(unique_points[0])
        except _DrawingLimit as exc:
            return RowGeometry(equation, GeometryStatus.RENDERING_LIMITATION, message=str(exc))
        return RowGeometry(
            equation,
            GeometryStatus.TOUCH_POINT,
            touch_point=touch,
            message="The line touches the viewport at one point; no segment is visible inside it.",
        )

    if equation.mode == "exact":
        # A straight line intersects a nondegenerate rectangle in at most two
        # points. Keep this selection rational; floats begin at draw points.
        first, last = unique_points[0], unique_points[-1]
    else:
        first, last = _farthest_pair(unique_points)
    try:
        start, end = _to_draw_point(first), _to_draw_point(last)
    except _DrawingLimit as exc:
        return RowGeometry(equation, GeometryStatus.RENDERING_LIMITATION, message=str(exc))
    if start == end:
        return RowGeometry(
            equation,
            GeometryStatus.RENDERING_LIMITATION,
            message="Distinct clipping points collapse to the same bounded float drawing coordinate.",
        )
    segment = DrawSegment(start, end)
    if not viewport.contains(start) or not viewport.contains(end):
        return RowGeometry(
            equation,
            GeometryStatus.RENDERING_LIMITATION,
            message="The clipped drawing endpoints could not be kept inside the finite viewport.",
        )
    return RowGeometry(
        equation,
        GeometryStatus.SEGMENT,
        segment=segment,
        message="Line segment clipped to the current viewport.",
    )


def build_scene(
    view: SolutionView,
    viewport: GraphViewport,
    *,
    current_step_id: str | None | _NotProvided = _NOT_PROVIDED,
    active_generation_id: int | None | _NotProvided = _NOT_PROVIDED,
    active_result_id: str | None | _NotProvided = _NOT_PROVIDED,
    include_original: bool = True,
    include_current: bool = True,
    selected_row: RowIdentity | None = None,
) -> GraphScene:
    """Build immutable graph rows and text from one trusted SolutionView.

    Pass the active generation and/or result ID when integrating with a live
    session. A mismatch marks the whole scene stale and hides old rows,
    classification, and solution points. Omitting both checks trusts the view
    as an explicitly selected immutable result snapshot.

    Omit current_step_id to draw the final echelon matrix, pass None to draw
    the original matrix as current, or pass a step ID from this view to draw
    that recorded step's matrix_after snapshot.
    """

    if not isinstance(view, SolutionView):
        raise TypeError("build_scene accepts only a trusted immutable SolutionView.")
    if not isinstance(viewport, GraphViewport):
        raise TypeError("build_scene requires a validated GraphViewport.")
    for name, value in (("include_original", include_original), ("include_current", include_current)):
        if type(value) is not bool:
            raise TypeError(f"{name} must be a boolean.")
    if selected_row is not None and not isinstance(selected_row, RowIdentity):
        raise TypeError("selected_row must be a RowIdentity or None.")
    selected_snapshot, current_matrix = _select_snapshot(view, current_step_id)

    stale_reasons: list[str] = []
    if active_generation_id is not _NOT_PROVIDED:
        if active_generation_id is not None and (
            isinstance(active_generation_id, bool)
            or not isinstance(active_generation_id, int)
            or active_generation_id < 0
        ):
            raise TypeError("An active generation ID must be a nonnegative integer or None.")
        if active_generation_id != view.generation_id:
            stale_reasons.append("generation")
    if active_result_id is not _NOT_PROVIDED:
        if active_result_id is not None and (
            type(active_result_id) is not str or not active_result_id or len(active_result_id) > 128
        ):
            raise ValueError("An active result ID must be nonempty text of at most 128 characters or None.")
        if active_result_id != view.result_id:
            stale_reasons.append("result")

    if stale_reasons:
        reason = (
            "The graph is unavailable because this result belongs to a stale active "
            f"calculation ({' and '.join(stale_reasons)} mismatch)."
        )
        return GraphScene(
            view.result_id, view.generation_id, view.mode, view.provenance,
            view.variable_count, view.equation_count, viewport, selected_snapshot, SceneStatus.STALE,
            (), None, TrustedPoint(PointVisibility.UNAVAILABLE, message=reason),
            None, reason,
            (reason, "Recalculate the current problem before showing graph data."),
        )

    if view.variable_count != 2:
        reason = (
            "Graphing supports exactly two variables; this trusted result has "
            f"{view.variable_count} variables. Full algebraic results remain available."
        )
        return GraphScene(
            view.result_id, view.generation_id, view.mode, view.provenance,
            view.variable_count, view.equation_count, viewport, selected_snapshot, SceneStatus.UNSUPPORTED,
            (), view.classification, None, None, reason,
            (reason, f"Trusted solver classification: {view.classification.kind.replace('_', ' ')}."),
        )

    equations: list[Equation2D] = []
    if include_original:
        equations.extend(
            _equations_from_matrix(
                view, view.original_matrix, RowLayer.ORIGINAL,
                SnapshotReference(SnapshotKind.ORIGINAL),
            )
        )
    if include_current:
        equations.extend(
            _equations_from_matrix(view, current_matrix, RowLayer.CURRENT, selected_snapshot)
        )
    rows = tuple(clip_equation(equation, viewport) for equation in equations)
    if selected_row is not None and selected_row not in {row.identity for row in rows}:
        raise ValueError("The selected row identity is not present in the current graph overlays.")

    unique_point = _trusted_unique_point(view, viewport) if view.classification.kind == "unique" else None
    description = _scene_text(
        view, rows, unique_point, include_original, include_current
    )
    return GraphScene(
        view.result_id, view.generation_id, view.mode, view.provenance,
        view.variable_count, view.equation_count, viewport, selected_snapshot, SceneStatus.READY,
        rows, view.classification, unique_point, selected_row, None, description,
    )


class _DrawingLimit(Exception):
    pass


def _full_text(value: Value, mode: ArithmeticMode) -> str:
    return present_number(value, mode=mode).full_text


def _select_snapshot(
    view: SolutionView,
    current_step_id: str | None | _NotProvided,
) -> tuple[SnapshotReference, tuple[tuple[Value, ...], ...]]:
    if current_step_id is _NOT_PROVIDED:
        return SnapshotReference(SnapshotKind.ECHELON), view.echelon_matrix
    if current_step_id is None:
        return SnapshotReference(SnapshotKind.ORIGINAL), view.original_matrix
    if type(current_step_id) is not str:
        raise TypeError("A current step selector must be a trusted step ID, None, or omitted.")
    if not current_step_id:
        raise ValueError("A current step selector cannot be blank.")
    for step in view.steps:
        if step.id == current_step_id:
            return SnapshotReference(SnapshotKind.STEP, step.id), step.matrix_after
    raise ValueError("The selected graph step ID does not belong to this SolutionView.")


def _equations_from_matrix(
    view: SolutionView,
    matrix: tuple[tuple[Value, ...], ...],
    layer: RowLayer,
    snapshot: SnapshotReference,
) -> tuple[Equation2D, ...]:
    provenance: Provenance = "exact_solver" if view.mode == "exact" else "legacy_approximate_solver"
    return tuple(
        Equation2D(
            RowIdentity(
                view.result_id, view.generation_id, layer, row_index,
                snapshot.kind, snapshot.step_id,
            ),
            row[0], row[1], row[2], view.mode, provenance,
        )
        for row_index, row in enumerate(matrix)
    )


def _clip_exact(equation: Equation2D, viewport: GraphViewport) -> list[tuple[Fraction, Fraction]]:
    a, b, c = (_as_fraction(value) for value in (equation.a, equation.b, equation.c))
    x_min = _checked_fraction(Fraction.from_float(viewport.x_min))
    x_max = _checked_fraction(Fraction.from_float(viewport.x_max))
    y_min = _checked_fraction(Fraction.from_float(viewport.y_min))
    y_max = _checked_fraction(Fraction.from_float(viewport.y_max))
    candidates: list[tuple[Fraction, Fraction]] = []

    if b != 0:
        for x_value in (x_min, x_max):
            y_value = _checked_divide(_checked_subtract(c, _checked_multiply(a, x_value)), b)
            if y_min <= y_value <= y_max:
                candidates.append((x_value, y_value))
    if a != 0:
        for y_value in (y_min, y_max):
            x_value = _checked_divide(_checked_subtract(c, _checked_multiply(b, y_value)), a)
            if x_min <= x_value <= x_max:
                candidates.append((x_value, y_value))
    return candidates


def _clip_approximate(equation: Equation2D, viewport: GraphViewport) -> list[tuple[float, float]]:
    try:
        a_native, b_native, c_native = equation.a, equation.b, equation.c
        a, b, c = float(a_native), float(b_native), float(c_native)
    except (OverflowError, ValueError):
        raise _DrawingLimit("Approximate coefficients exceed finite drawing-coordinate conversion.") from None
    if not all(math.isfinite(value) for value in (a, b, c)):
        raise _DrawingLimit("Approximate coefficients exceed finite drawing-coordinate conversion.")

    scale = max(abs(a), abs(b), abs(c))
    if scale == 0.0:
        raise _DrawingLimit("A nonzero approximate value vanished during drawing conversion.")
    a, b, c = a / scale, b / scale, c / scale
    if (a_native != 0 and a == 0.0) or (b_native != 0 and b == 0.0):
        raise _DrawingLimit(
            "A nonzero approximate coefficient is too small to retain during bounded drawing."
        )

    candidates: list[tuple[float, float]] = []
    if b != 0.0:
        for x_value in (viewport.x_min, viewport.x_max):
            try:
                y_value = (c - a * x_value) / b
            except (OverflowError, ZeroDivisionError):
                continue
            if math.isfinite(y_value) and viewport.y_min <= y_value <= viewport.y_max:
                candidates.append((x_value, y_value))
    if a != 0.0:
        for y_value in (viewport.y_min, viewport.y_max):
            try:
                x_value = (c - b * y_value) / a
            except (OverflowError, ZeroDivisionError):
                continue
            if math.isfinite(x_value) and viewport.x_min <= x_value <= viewport.x_max:
                candidates.append((x_value, y_value))
    return candidates


def _trusted_unique_point(view: SolutionView, viewport: GraphViewport) -> TrustedPoint:
    solution = view.solution
    if solution is None or len(solution) != 2:
        return TrustedPoint(
            PointVisibility.UNAVAILABLE,
            message="The trusted unique classification has no two-coordinate solution point to draw.",
        )
    if view.mode == "exact":
        x_value, y_value = (_as_fraction(value) for value in solution)
        x_bounds = (
            _checked_fraction(Fraction.from_float(viewport.x_min)),
            _checked_fraction(Fraction.from_float(viewport.x_max)),
        )
        y_bounds = (
            _checked_fraction(Fraction.from_float(viewport.y_min)),
            _checked_fraction(Fraction.from_float(viewport.y_max)),
        )
        if not (x_bounds[0] <= x_value <= x_bounds[1] and y_bounds[0] <= y_value <= y_bounds[1]):
            return TrustedPoint(
                PointVisibility.OFFSCREEN,
                exact_coordinates=(x_value, y_value),
                message="The trusted exact unique point lies outside the current viewport.",
            )
        try:
            point = _to_draw_point((x_value, y_value))
        except _DrawingLimit as exc:
            return TrustedPoint(
                PointVisibility.RENDERING_LIMITATION,
                exact_coordinates=(x_value, y_value),
                message=str(exc),
            )
        return TrustedPoint(
            PointVisibility.VISIBLE,
            point=point,
            exact_coordinates=(x_value, y_value),
            message="Visible point from the trusted exact solver result.",
        )

    x_value, y_value = solution
    if not (
        viewport.x_min <= x_value <= viewport.x_max
        and viewport.y_min <= y_value <= viewport.y_max
    ):
        return TrustedPoint(
            PointVisibility.OFFSCREEN,
            message="The trusted approximate unique point lies outside the current viewport.",
        )
    try:
        point = DrawPoint(float(x_value), float(y_value))
    except (OverflowError, ValueError, TypeError):
        return TrustedPoint(
            PointVisibility.RENDERING_LIMITATION,
            message="The trusted approximate unique point cannot be converted to finite drawing coordinates.",
        )
    return TrustedPoint(
        PointVisibility.VISIBLE,
        point=point,
        message="Visible point from the trusted approximate solver result.",
    )


def _scene_text(
    view: SolutionView,
    rows: tuple[RowGeometry, ...],
    point: TrustedPoint | None,
    include_original: bool,
    include_current: bool,
) -> tuple[str, ...]:
    source = "exact solver" if view.mode == "exact" else "approximate solver"
    lines = [
        f"Graph of a two-variable system from the {source}.",
        f"Trusted solver classification: {view.classification.kind.replace('_', ' ')}.",
    ]
    if view.mode == "approximate" and view.classification.uncertain:
        lines.append("The approximate solver marked this classification uncertain.")
    if include_original and include_current:
        lines.append(
            "Original and current rows are separate snapshots; row operations can change individual lines "
            "while preserving the shared solution set."
        )
    for row in rows:
        text = f"{row.identity.label}: {row.equation_text}."
        if row.status is GeometryStatus.SEGMENT:
            text += " A line segment is visible in this viewport."
        elif row.status is GeometryStatus.TOUCH_POINT:
            text += " The line touches the viewport at one point without a visible segment."
        elif row.status is GeometryStatus.IDENTITY:
            text += " Identity; no ordinary line is drawn."
        elif row.status is GeometryStatus.CONTRADICTION:
            text += " Contradiction; no ordinary line is drawn."
        elif row.status is GeometryStatus.NO_VISIBLE_SEGMENT:
            text += " No segment is visible in this viewport."
        else:
            text += f" Drawing unavailable: {row.message}"
        lines.append(text)
    if point is not None:
        lines.append(point.message)
    return tuple(lines[:64])


def _as_fraction(value: int | Fraction) -> Fraction:
    if type(value) is Fraction:
        return check_rational_complexity(value)
    if type(value) is int:
        return check_rational_complexity(Fraction(value))
    raise TypeError("Only exact integers or Fractions may enter exact clipping arithmetic.")


def _checked_fraction(value: Fraction) -> Fraction:
    return check_rational_complexity(value)


def _checked_multiply(first: Fraction, second: Fraction) -> Fraction:
    return check_rational_complexity(first * second)


def _checked_subtract(first: Fraction, second: Fraction) -> Fraction:
    return check_rational_complexity(first - second)


def _checked_divide(first: Fraction, second: Fraction) -> Fraction:
    if second == 0:
        raise ZeroDivisionError("Line clipping encountered a zero coefficient.")
    return check_rational_complexity(first / second)


def _deduplicate(points):
    result = []
    seen = set()
    for point in points:
        if point not in seen:
            seen.add(point)
            result.append(point)
    return result


def _farthest_pair(points):
    """Pick extreme approximate boundary candidates without tolerance tests."""

    return max(
        itertools.combinations(points, 2),
        key=lambda pair: math.hypot(
            float(pair[0][0]) - float(pair[1][0]),
            float(pair[0][1]) - float(pair[1][1]),
        ),
    )


def _to_draw_point(point) -> DrawPoint:
    try:
        x_value, y_value = float(point[0]), float(point[1])
    except (OverflowError, ValueError):
        raise _DrawingLimit("A bounded exact coordinate cannot be represented as a finite drawing float.") from None
    if not math.isfinite(x_value) or not math.isfinite(y_value):
        raise _DrawingLimit("A bounded graph coordinate cannot be represented as a finite drawing float.")
    return DrawPoint(x_value, y_value)


def default_viewport_for_view(view: SolutionView) -> GraphViewport:
    """Compute a sensible finite drawing viewport for a SolutionView."""
    if view.variable_count == 2 and view.classification is not None:
        if view.classification.kind == "unique" and view.solution is not None and len(view.solution) == 2:
            try:
                x_val = float(view.solution[0])
                y_val = float(view.solution[1])
                if math.isfinite(x_val) and math.isfinite(y_val):
                    max_coord = max(abs(x_val), abs(y_val), 8.0)
                    bound = min(max(max_coord * 1.5, 10.0), 1000.0)
                    bound = math.ceil(bound / 2.0) * 2.0
                    return GraphViewport(-bound, bound, -bound, bound)
            except (OverflowError, ValueError, TypeError):
                pass
    return GraphViewport(-10.0, 10.0, -10.0, 10.0)


def build_geometry_scene(
    view: SolutionView,
    viewport: GraphViewport | None = None,
    *,
    current_step_id: str | None | _NotProvided = _NOT_PROVIDED,
    active_generation_id: int | None | _NotProvided = _NOT_PROVIDED,
    active_result_id: str | None | _NotProvided = _NOT_PROVIDED,
    include_original: bool = True,
    include_current: bool = True,
    selected_row: RowIdentity | None = None,
) -> GraphScene:
    """Build immutable graph rows and text with automatic or explicit viewport."""
    if viewport is None:
        viewport = default_viewport_for_view(view)
    return build_scene(
        view,
        viewport,
        current_step_id=current_step_id,
        active_generation_id=active_generation_id,
        active_result_id=active_result_id,
        include_original=include_original,
        include_current=include_current,
        selected_row=selected_row,
    )


# Type aliases matching domain terminology
GeometryScene: TypeAlias = GraphScene
BoundingBox: TypeAlias = GraphViewport
LineGeometry: TypeAlias = RowGeometry
PointGeometry: TypeAlias = DrawPoint


__all__ = [
    "BoundingBox",
    "DrawPoint",
    "DrawSegment",
    "Equation2D",
    "GeometryScene",
    "GeometryStatus",
    "GraphScene",
    "GraphViewport",
    "LineGeometry",
    "PointGeometry",
    "PointVisibility",
    "RowGeometry",
    "RowIdentity",
    "RowLayer",
    "SceneStatus",
    "TrustedPoint",
    "build_geometry_scene",
    "build_scene",
    "clip_equation",
    "default_viewport_for_view",
]
