"""Pure, bounded model for saved and resolved workspace layouts.

This module deliberately depends only on the Python standard library.  It owns
the durable panel/splitter arrangement and a deterministic logical-pixel
resolver; toolkit widgets and settings stores remain outside this boundary.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
import json
import math
import re
from typing import Literal


MAX_LAYOUT_BYTES = 65_536
MAX_JSON_DEPTH = 8
MAX_WORKSPACES = 7
MAX_PANELS = 8
MAX_SPLITTERS = 8
MAX_CHILDREN = 8
MAX_IDENTIFIER_LENGTH = 64
MAX_LOGICAL_DIMENSION = 32_768
MAX_HANDLE_EXTENT = 256
MAX_BASIS_POINTS = 10_000
MAX_CONTENT_EXTENT = MAX_PANELS * MAX_LOGICAL_DIMENSION + (MAX_PANELS - 1) * MAX_HANDLE_EXTENT
_IDENTIFIER_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}\Z", re.ASCII)
_ENVELOPE_FIELDS = frozenset(("version", "workspaces"))
_WORKSPACE_FIELDS = frozenset(("panels", "splitters"))
_PANEL_FIELDS = frozenset(("expanded", "pinned"))
_SPLITTER_FIELDS = frozenset(("children", "weights"))


@dataclass(frozen=True, slots=True)
class LogicalSize:
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class PanelState:
    panel_id: str
    expanded: bool
    pinned: bool


@dataclass(frozen=True, slots=True)
class SplitterState:
    splitter_id: str
    child_ids: tuple[str, ...]
    weights: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class WorkspaceArrangement:
    workspace_id: str
    panels: tuple[PanelState, ...]
    splitters: tuple[SplitterState, ...]


@dataclass(frozen=True, slots=True)
class WorkspaceLayouts:
    version: int
    workspaces: tuple[WorkspaceArrangement, ...]


@dataclass(frozen=True, slots=True)
class PanelDefinition:
    panel_id: str
    role: Literal["core", "optional"]
    compact_priority: int | None


@dataclass(frozen=True, slots=True)
class SplitterDefinition:
    splitter_id: str
    orientation: Literal["horizontal", "vertical"]
    child_ids: tuple[str, ...]
    handle_extent: int


@dataclass(frozen=True, slots=True)
class WorkspaceSchema:
    workspace_id: str
    panels: tuple[PanelDefinition, ...]
    splitters: tuple[SplitterDefinition, ...]
    root_splitter_id: str
    defaults: WorkspaceArrangement


@dataclass(frozen=True, slots=True)
class WorkspaceRegistry:
    schemas: tuple[WorkspaceSchema, ...]


@dataclass(frozen=True, slots=True)
class PanelConstraints:
    panel_id: str
    expanded_minimum: LogicalSize
    collapsed_minimum: LogicalSize
    expanded_maximum: LogicalSize | None = None
    collapsed_maximum: LogicalSize | None = None


@dataclass(frozen=True, slots=True)
class WorkspaceConstraints:
    workspace_id: str
    panels: tuple[PanelConstraints, ...]


@dataclass(frozen=True, slots=True)
class LayoutDecodeResult:
    value: WorkspaceLayouts
    status: Literal[
        "missing_defaults",
        "loaded",
        "loaded_with_drops",
        "workspace_defaulted",
        "all_defaults",
    ]
    defaulted_workspace_ids: tuple[str, ...]
    dropped_workspace_ids: tuple[str, ...]
    dropped_panel_ids: tuple[tuple[str, str], ...]
    dropped_splitter_ids: tuple[tuple[str, str], ...]
    issue_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ResolvedPanel:
    panel_id: str
    expanded: bool
    pinned: bool
    presentation: Literal["inline_expanded", "inline_collapsed", "compact_overflow"]
    auto_compacted: bool


@dataclass(frozen=True, slots=True)
class ResolvedSplitter:
    splitter_id: str
    child_ids: tuple[str, ...]
    extent: int
    sizes: tuple[int, ...]
    unused_extent: int


@dataclass(frozen=True, slots=True)
class LayoutResolution:
    preference_value: WorkspaceArrangement
    panels: tuple[ResolvedPanel, ...]
    splitters: tuple[ResolvedSplitter, ...]
    minimum_content_size: LogicalSize
    overflow_axes: tuple[Literal["horizontal", "vertical"], ...]
    matrix_focus_fallback_available: bool
    matrix_focus_fallback_recommended: bool



def _default_schema() -> WorkspaceSchema:
    panel_definitions = (
        PanelDefinition("current_operation", "core", None),
        PanelDefinition("matrix", "core", None),
        PanelDefinition("purpose", "core", None),
        PanelDefinition("arithmetic", "optional", 200),
        PanelDefinition("history", "optional", 100),
    )
    splitter_definitions = (
        SplitterDefinition("elimination_root_v", "vertical", ("elimination_body_h", "history"), 4),
        SplitterDefinition(
            "elimination_body_h", "horizontal", ("matrix_stack_v", "explanation_stack_v"), 4
        ),
        SplitterDefinition("matrix_stack_v", "vertical", ("current_operation", "matrix"), 4),
        SplitterDefinition("explanation_stack_v", "vertical", ("purpose", "arithmetic"), 4),
    )
    arrangement = WorkspaceArrangement(
        "elimination_steps",
        (
            PanelState("current_operation", True, False),
            PanelState("matrix", True, False),
            PanelState("purpose", True, False),
            PanelState("arithmetic", False, False),
            PanelState("history", False, False),
        ),
        (
            SplitterState("elimination_root_v", ("elimination_body_h", "history"), (8000, 2000)),
            SplitterState("elimination_body_h", ("matrix_stack_v", "explanation_stack_v"), (6667, 3333)),
            SplitterState("matrix_stack_v", ("current_operation", "matrix"), (2200, 7800)),
            SplitterState("explanation_stack_v", ("purpose", "arithmetic"), (7600, 2400)),
        ),
    )
    return WorkspaceSchema(
        "elimination_steps", panel_definitions, splitter_definitions, "elimination_root_v", arrangement
    )


DEFAULT_REGISTRY = WorkspaceRegistry((_default_schema(),))


def _wrong_type(message: str) -> TypeError:
    return TypeError(message)


def _identifier(value: object, where: str) -> str:
    if type(value) is not str:
        raise _wrong_type(f"{where} must be a string identifier")
    if not value.isascii() or _IDENTIFIER_RE.fullmatch(value) is None:
        raise ValueError(f"{where} must match the bounded ASCII identifier rule")
    return value


def _tuple(value: object, where: str) -> tuple:
    if type(value) is not tuple:
        raise _wrong_type(f"{where} must be a tuple")
    return value


def _int(value: object, where: str, minimum: int, maximum: int) -> int:
    if type(value) is not int:
        raise _wrong_type(f"{where} must be an exact int")
    if value < minimum or value > maximum:
        raise ValueError(f"{where} must be between {minimum} and {maximum}")
    return value


def _bool(value: object, where: str) -> bool:
    if type(value) is not bool:
        raise _wrong_type(f"{where} must be an exact bool")
    return value


def _validate_size(value: object, where: str) -> LogicalSize:
    if type(value) is not LogicalSize:
        raise _wrong_type(f"{where} must be LogicalSize")
    _int(value.width, f"{where}.width", 1, MAX_LOGICAL_DIMENSION)
    _int(value.height, f"{where}.height", 1, MAX_LOGICAL_DIMENSION)
    return value


def _validate_schema(schema: object) -> WorkspaceSchema:
    if type(schema) is not WorkspaceSchema:
        raise _wrong_type("schema must be WorkspaceSchema")
    workspace_id = _identifier(schema.workspace_id, "schema.workspace_id")
    panel_defs = _tuple(schema.panels, "schema.panels")
    splitter_defs = _tuple(schema.splitters, "schema.splitters")
    if not 1 <= len(panel_defs) <= MAX_PANELS:
        raise ValueError("a workspace schema must define one through eight panels")
    if not 1 <= len(splitter_defs) <= MAX_SPLITTERS:
        raise ValueError("a workspace schema must define one through eight splitters")

    panels: dict[str, PanelDefinition] = {}
    splitters: dict[str, SplitterDefinition] = {}
    for definition in panel_defs:
        if type(definition) is not PanelDefinition:
            raise _wrong_type("schema.panels entries must be PanelDefinition")
        panel_id = _identifier(definition.panel_id, "panel_id")
        if panel_id in panels:
            raise ValueError(f"duplicate panel id: {panel_id}")
        if type(definition.role) is not str or definition.role not in ("core", "optional"):
            raise ValueError("panel role must be 'core' or 'optional'")
        if definition.role == "core":
            if definition.compact_priority is not None:
                raise ValueError("core panels cannot have a compaction priority")
        else:
            _int(definition.compact_priority, "optional panel compact_priority", 0, 255)
        panels[panel_id] = definition

    for definition in splitter_defs:
        if type(definition) is not SplitterDefinition:
            raise _wrong_type("schema.splitters entries must be SplitterDefinition")
        splitter_id = _identifier(definition.splitter_id, "splitter_id")
        if splitter_id in splitters or splitter_id in panels:
            raise ValueError(f"duplicate layout node id: {splitter_id}")
        if type(definition.orientation) is not str or definition.orientation not in ("horizontal", "vertical"):
            raise ValueError("splitter orientation must be horizontal or vertical")
        children = _tuple(definition.child_ids, f"{splitter_id}.child_ids")
        if not 2 <= len(children) <= MAX_CHILDREN:
            raise ValueError("splitters must have between two and eight children")
        checked_children = tuple(_identifier(child, "splitter child id") for child in children)
        if len(set(checked_children)) != len(checked_children):
            raise ValueError(f"splitter {splitter_id} contains duplicate child references")
        _int(definition.handle_extent, f"{splitter_id}.handle_extent", 0, MAX_HANDLE_EXTENT)
        splitters[splitter_id] = definition

    overlap = set(panels).intersection(splitters)
    if overlap:
        raise ValueError(f"panel and splitter ids overlap: {sorted(overlap)!r}")
    root_id = _identifier(schema.root_splitter_id, "schema.root_splitter_id")
    if root_id not in splitters:
        raise ValueError("root_splitter_id must name a registered splitter")

    nodes = set(panels) | set(splitters)
    parents: dict[str, int] = {node: 0 for node in nodes}
    for splitter in splitter_defs:
        for child in splitter.child_ids:
            if child not in nodes:
                raise ValueError(f"splitter {splitter.splitter_id} references unknown child {child!r}")
            parents[child] += 1
            if parents[child] > 1:
                raise ValueError(f"layout node {child!r} has more than one parent")
    if parents[root_id] != 0 or any(parent_count != 1 for node, parent_count in parents.items() if node != root_id):
        raise ValueError("registered splitters and panels must form one rooted tree")

    visited: set[str] = set()
    active: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in active:
            raise ValueError("workspace splitter tree contains a cycle")
        if node_id in visited:
            raise ValueError("workspace splitter tree contains a repeated node")
        visited.add(node_id)
        if node_id in splitters:
            active.add(node_id)
            for child in splitters[node_id].child_ids:
                visit(child)
            active.remove(node_id)

    visit(root_id)
    if visited != nodes:
        raise ValueError("workspace splitter tree must be connected")
    _validate_arrangement(schema.defaults, schema, validate_schema=False)
    return schema


def _validate_arrangement(
    value: object,
    schema: WorkspaceSchema,
    *,
    validate_schema: bool = True,
) -> WorkspaceArrangement:
    if validate_schema:
        _validate_schema(schema)
    if type(value) is not WorkspaceArrangement:
        raise _wrong_type("value must be WorkspaceArrangement")
    if _identifier(value.workspace_id, "arrangement.workspace_id") != schema.workspace_id:
        raise ValueError("arrangement workspace_id does not match its schema")
    panel_states = _tuple(value.panels, "arrangement.panels")
    splitter_states = _tuple(value.splitters, "arrangement.splitters")
    if len(panel_states) != len(schema.panels):
        raise ValueError("arrangement must contain every registered panel exactly once")
    if len(splitter_states) != len(schema.splitters):
        raise ValueError("arrangement must contain every registered splitter exactly once")

    definitions = {panel.panel_id: panel for panel in schema.panels}
    for expected, state in zip(schema.panels, panel_states, strict=True):
        if type(state) is not PanelState:
            raise _wrong_type("arrangement.panels entries must be PanelState")
        panel_id = _identifier(state.panel_id, "panel state panel_id")
        if panel_id != expected.panel_id:
            raise ValueError("arrangement panel states must follow registered schema order")
        expanded = _bool(state.expanded, f"{panel_id}.expanded")
        pinned = _bool(state.pinned, f"{panel_id}.pinned")
        if pinned and definitions[panel_id].role != "optional":
            raise ValueError("core panels cannot be pinned")
        if pinned and not expanded:
            raise ValueError("a pinned optional panel must be expanded")

    for expected, state in zip(schema.splitters, splitter_states, strict=True):
        if type(state) is not SplitterState:
            raise _wrong_type("arrangement.splitters entries must be SplitterState")
        splitter_id = _identifier(state.splitter_id, "splitter state splitter_id")
        if splitter_id != expected.splitter_id:
            raise ValueError("arrangement splitter states must follow registered schema order")
        child_ids = _tuple(state.child_ids, f"{splitter_id}.child_ids")
        checked_child_ids = tuple(
            _identifier(child_id, f"{splitter_id} child id") for child_id in child_ids
        )
        weights = _tuple(state.weights, f"{splitter_id}.weights")
        if checked_child_ids != expected.child_ids:
            raise ValueError(f"splitter {splitter_id} child order must match its registered tree")
        if len(weights) != len(expected.child_ids):
            raise ValueError(f"splitter {splitter_id} needs one weight per registered child")
        total = 0
        for weight in weights:
            total += _int(weight, f"{splitter_id} weight", 1, MAX_BASIS_POINTS)
        if total != MAX_BASIS_POINTS:
            raise ValueError(f"splitter {splitter_id} weights must sum to 10,000")
    return value


def _registry_index(registry: object) -> dict[str, WorkspaceSchema]:
    if type(registry) is not WorkspaceRegistry:
        raise _wrong_type("registry must be WorkspaceRegistry")
    schemas = _tuple(registry.schemas, "registry.schemas")
    if not 1 <= len(schemas) <= MAX_WORKSPACES:
        raise ValueError("registry must contain one through seven workspace schemas")
    result: dict[str, WorkspaceSchema] = {}
    for schema in schemas:
        _validate_schema(schema)
        if schema.workspace_id in result:
            raise ValueError(f"duplicate workspace id: {schema.workspace_id}")
        result[schema.workspace_id] = schema
    return result


def _validate_layouts(value: object, registry: WorkspaceRegistry) -> WorkspaceLayouts:
    schemas = _registry_index(registry)
    if type(value) is not WorkspaceLayouts:
        raise _wrong_type("value must be WorkspaceLayouts")
    if _int(value.version, "layout version", 1, 1) != 1:
        raise ValueError("unsupported layout version")
    workspaces = _tuple(value.workspaces, "layouts.workspaces")
    if len(workspaces) != len(registry.schemas):
        raise ValueError("layouts must contain every registered workspace exactly once")
    for schema, arrangement in zip(registry.schemas, workspaces, strict=True):
        _validate_arrangement(arrangement, schema, validate_schema=False)
    if set(schemas) != {workspace.workspace_id for workspace in workspaces}:
        raise ValueError("layouts must contain each registered workspace exactly once")
    return value


def default_workspace_layout(
    workspace_id: str,
    *,
    registry: WorkspaceRegistry = DEFAULT_REGISTRY,
) -> WorkspaceArrangement:
    schemas = _registry_index(registry)
    workspace_id = _identifier(workspace_id, "workspace_id")
    try:
        return schemas[workspace_id].defaults
    except KeyError as error:
        raise ValueError(f"unknown workspace_id: {workspace_id}") from error


def default_workspace_layouts(
    *,
    registry: WorkspaceRegistry = DEFAULT_REGISTRY,
) -> WorkspaceLayouts:
    _registry_index(registry)
    return WorkspaceLayouts(1, tuple(schema.defaults for schema in registry.schemas))


def set_panel_expanded(
    value: WorkspaceArrangement,
    panel_id: str,
    expanded: bool,
    *,
    schema: WorkspaceSchema,
) -> WorkspaceArrangement:
    _validate_schema(schema)
    _validate_arrangement(value, schema, validate_schema=False)
    panel_id = _identifier(panel_id, "panel_id")
    expanded = _bool(expanded, "expanded")
    definitions = {panel.panel_id for panel in schema.panels}
    if panel_id not in definitions:
        raise ValueError(f"unknown panel_id: {panel_id}")
    panels = tuple(
        dataclasses.replace(panel, expanded=expanded, pinned=False if not expanded else panel.pinned)
        if panel.panel_id == panel_id
        else panel
        for panel in value.panels
    )
    updated = dataclasses.replace(value, panels=panels)
    return _validate_arrangement(updated, schema, validate_schema=False)


def set_panel_pinned(
    value: WorkspaceArrangement,
    panel_id: str,
    pinned: bool,
    *,
    schema: WorkspaceSchema,
) -> WorkspaceArrangement:
    _validate_schema(schema)
    _validate_arrangement(value, schema, validate_schema=False)
    panel_id = _identifier(panel_id, "panel_id")
    pinned = _bool(pinned, "pinned")
    definition_by_id = {panel.panel_id: panel for panel in schema.panels}
    if panel_id not in definition_by_id:
        raise ValueError(f"unknown panel_id: {panel_id}")
    if pinned and definition_by_id[panel_id].role != "optional":
        raise ValueError("core panels cannot be pinned")
    panels = tuple(
        dataclasses.replace(
            panel,
            expanded=True if pinned else panel.expanded,
            pinned=pinned,
        )
        if panel.panel_id == panel_id
        else panel
        for panel in value.panels
    )
    updated = dataclasses.replace(value, panels=panels)
    return _validate_arrangement(updated, schema, validate_schema=False)


def reset_workspace_layout(
    value: WorkspaceLayouts,
    workspace_id: str,
    *,
    registry: WorkspaceRegistry = DEFAULT_REGISTRY,
) -> WorkspaceLayouts:
    schemas = _registry_index(registry)
    _validate_layouts(value, registry)
    workspace_id = _identifier(workspace_id, "workspace_id")
    if workspace_id not in schemas:
        raise ValueError(f"unknown workspace_id: {workspace_id}")
    updated = WorkspaceLayouts(
        1,
        tuple(
            schemas[arrangement.workspace_id].defaults if arrangement.workspace_id == workspace_id else arrangement
            for arrangement in value.workspaces
        ),
    )
    return _validate_layouts(updated, registry)


def reset_all_workspace_layouts(
    *,
    registry: WorkspaceRegistry = DEFAULT_REGISTRY,
) -> WorkspaceLayouts:
    return default_workspace_layouts(registry=registry)


def weights_from_sizes(sizes: tuple[int, ...]) -> tuple[int, ...]:
    sizes = _tuple(sizes, "sizes")
    if not 2 <= len(sizes) <= MAX_CHILDREN:
        raise ValueError("sizes must contain between two and eight children")
    for size in sizes:
        if type(size) is not int:
            raise _wrong_type("pixel size must be an exact int")
        if size <= 0:
            raise ValueError("pixel sizes must be positive")
    total = sum(sizes)
    remaining_points = MAX_BASIS_POINTS - len(sizes)
    quotients: list[int] = []
    remainders: list[int] = []
    for size in sizes:
        quotient, remainder = divmod(size * remaining_points, total)
        quotients.append(quotient)
        remainders.append(remainder)
    leftover = remaining_points - sum(quotients)
    order = sorted(range(len(sizes)), key=lambda index: (-remainders[index], index))
    for index in order[:leftover]:
        quotients[index] += 1
    result = tuple(points + 1 for points in quotients)
    if any(weight <= 0 for weight in result) or sum(result) != MAX_BASIS_POINTS:
        raise ValueError("could not convert pixel sizes into positive basis points")
    return result


class _PairsObject:
    __slots__ = ("pairs",)

    def __init__(self, pairs):
        self.pairs = pairs


class _GlobalWireError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _depth_before_schema(root: object) -> None:
    maximum = 0

    def visit(node: object, depth: int) -> None:
        nonlocal maximum
        if type(node) is _PairsObject or type(node) is list:
            maximum = max(maximum, depth)
            if maximum > MAX_JSON_DEPTH:
                raise _GlobalWireError("depth_limit")
            values = (value for _, value in node.pairs) if type(node) is _PairsObject else iter(node)
            for value in values:
                visit(value, depth + 1)

    visit(root, 1)


def _object_field(obj: _PairsObject, key: str) -> tuple[bool, object, int]:
    matches = [value for name, value in obj.pairs if name == key]
    return bool(matches), (matches[0] if matches else None), len(matches)


def _validate_wire_bounds(root: object) -> None:
    """Check global entry and identifier caps before applying registered schemas."""
    _depth_before_schema(root)

    def inspect_ids(node: object) -> None:
        if type(node) is float:
            if not math.isfinite(node):
                raise _GlobalWireError("nonfinite_number")
        elif type(node) is _PairsObject:
            for key, value in node.pairs:
                if type(key) is not str:
                    raise _GlobalWireError("invalid_identifier")
                if not key.isascii() or _IDENTIFIER_RE.fullmatch(key) is None:
                    raise _GlobalWireError("invalid_identifier")
                inspect_ids(value)
        elif type(node) is list:
            for value in node:
                inspect_ids(value)

    inspect_ids(root)
    if type(root) is not _PairsObject:
        raise _GlobalWireError("invalid_root")
    workspaces_found, workspaces_obj, _ = _object_field(root, "workspaces")
    if workspaces_found and type(workspaces_obj) is _PairsObject:
        if len(workspaces_obj.pairs) > MAX_WORKSPACES:
            raise _GlobalWireError("workspace_count_limit")
        for _, workspace_obj in workspaces_obj.pairs:
            if type(workspace_obj) is not _PairsObject:
                continue
            panels_found, panels_obj, _ = _object_field(workspace_obj, "panels")
            if panels_found and type(panels_obj) is _PairsObject and len(panels_obj.pairs) > MAX_PANELS:
                raise _GlobalWireError("panel_count_limit")
            splitters_found, splitters_obj, _ = _object_field(workspace_obj, "splitters")
            if splitters_found and type(splitters_obj) is _PairsObject:
                if len(splitters_obj.pairs) > MAX_SPLITTERS:
                    raise _GlobalWireError("splitter_count_limit")
                for _, splitter_obj in splitters_obj.pairs:
                    if type(splitter_obj) is not _PairsObject:
                        continue
                    children_found, children, _ = _object_field(splitter_obj, "children")
                    if children_found and type(children) is list:
                        if not 2 <= len(children) <= MAX_CHILDREN:
                            raise _GlobalWireError("child_count_limit")
                        for child in children:
                            if type(child) is not str or not child.isascii() or _IDENTIFIER_RE.fullmatch(child) is None:
                                raise _GlobalWireError("invalid_identifier")


def _duplicate_keys(obj: _PairsObject) -> set[str]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for key, _ in obj.pairs:
        if key in seen:
            duplicates.add(key)
        seen.add(key)
    return duplicates


def _default_decode_result(
    registry: WorkspaceRegistry,
    *,
    status: str,
    issues: tuple[str, ...],
) -> LayoutDecodeResult:
    value = default_workspace_layouts(registry=registry)
    defaulted = tuple(sorted(schema.workspace_id for schema in registry.schemas))
    return LayoutDecodeResult(value, status, defaulted, (), (), (), tuple(sorted(set(issues))))


def _decode_workspace(
    workspace_id: str,
    workspace_obj: object,
    schema: WorkspaceSchema,
) -> tuple[WorkspaceArrangement | None, bool, tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Return parsed arrangement, malformed flag, drops, and stable issue codes."""
    issues: set[str] = set()
    dropped_panels: list[str] = []
    dropped_splitters: list[str] = []
    if type(workspace_obj) is not _PairsObject:
        return None, True, (), (), ("workspace_shape",)
    if _duplicate_keys(workspace_obj):
        return None, True, (), (), ("duplicate_workspace_field",)
    workspace_fields = {key: value for key, value in workspace_obj.pairs}
    if set(workspace_fields) - _WORKSPACE_FIELDS:
        return None, True, (), (), ("workspace_fields",)
    panels_obj = workspace_fields.get("panels", _PairsObject([]))
    splitters_obj = workspace_fields.get("splitters", _PairsObject([]))
    if type(panels_obj) is not _PairsObject or type(splitters_obj) is not _PairsObject:
        return None, True, (), (), ("workspace_maps",)
    panel_defs = {panel.panel_id: panel for panel in schema.panels}
    splitter_defs = {splitter.splitter_id: splitter for splitter in schema.splitters}
    panel_entries: dict[str, object] = {}
    invalid = False
    duplicate_panels = _duplicate_keys(panels_obj)
    if any(panel_id in panel_defs for panel_id in duplicate_panels):
        invalid = True
        issues.add("duplicate_panel_id")
    for panel_id, state_obj in panels_obj.pairs:
        if panel_id not in panel_defs:
            dropped_panels.append(panel_id)
            issues.add("unknown_panel_dropped")
        elif panel_id not in panel_entries:
            panel_entries[panel_id] = state_obj
    panel_states: list[PanelState] = []
    if not invalid:
        for definition in schema.panels:
            if definition.panel_id not in panel_entries:
                panel_states.append(schema.defaults.panels[len(panel_states)])
                continue
            state_obj = panel_entries[definition.panel_id]
            if type(state_obj) is not _PairsObject:
                invalid = True
                issues.add("panel_state_shape")
                break
            if _duplicate_keys(state_obj):
                invalid = True
                issues.add("duplicate_panel_state_field")
                break
            state_fields = {key: value for key, value in state_obj.pairs}
            if set(state_fields) != _PANEL_FIELDS:
                invalid = True
                issues.add("panel_state_fields")
                break
            expanded = state_fields["expanded"]
            pinned = state_fields["pinned"]
            if type(expanded) is not bool or type(pinned) is not bool:
                invalid = True
                issues.add("panel_flag_type")
                break
            if (pinned and definition.role != "optional") or (pinned and not expanded):
                invalid = True
                issues.add("panel_pin_state")
                break
            panel_states.append(PanelState(definition.panel_id, expanded, pinned))

    splitter_entries: dict[str, object] = {}
    duplicate_splitters = _duplicate_keys(splitters_obj)
    if any(splitter_id in splitter_defs for splitter_id in duplicate_splitters):
        invalid = True
        issues.add("duplicate_splitter_id")
    for splitter_id, state_obj in splitters_obj.pairs:
        if splitter_id not in splitter_defs:
            dropped_splitters.append(splitter_id)
            issues.add("unknown_splitter_dropped")
        elif splitter_id not in splitter_entries:
            splitter_entries[splitter_id] = state_obj
    splitter_states: list[SplitterState] = []
    if not invalid:
        for definition in schema.splitters:
            if definition.splitter_id not in splitter_entries:
                splitter_states.append(schema.defaults.splitters[len(splitter_states)])
                continue
            state_obj = splitter_entries[definition.splitter_id]
            if type(state_obj) is not _PairsObject:
                invalid = True
                issues.add("splitter_state_shape")
                break
            if _duplicate_keys(state_obj):
                invalid = True
                issues.add("duplicate_splitter_state_field")
                break
            state_fields = {key: value for key, value in state_obj.pairs}
            if set(state_fields) != _SPLITTER_FIELDS:
                invalid = True
                issues.add("splitter_state_fields")
                break
            children = state_fields["children"]
            weights = state_fields["weights"]
            if type(children) is not list or type(weights) is not list:
                invalid = True
                issues.add("splitter_sequence_shape")
                break
            if tuple(children) != definition.child_ids or len(set(children)) != len(children):
                invalid = True
                issues.add("splitter_child_order")
                break
            if len(weights) != len(children):
                invalid = True
                issues.add("splitter_weight_count")
                break
            if any(type(weight) is not int or not 1 <= weight <= MAX_BASIS_POINTS for weight in weights):
                invalid = True
                issues.add("splitter_weight_value")
                break
            if sum(weights) != MAX_BASIS_POINTS:
                invalid = True
                issues.add("splitter_weight_total")
                break
            splitter_states.append(SplitterState(definition.splitter_id, tuple(children), tuple(weights)))

    if invalid:
        return None, True, tuple(sorted(set(dropped_panels))), tuple(sorted(set(dropped_splitters))), tuple(sorted(issues))
    arrangement = WorkspaceArrangement(workspace_id, tuple(panel_states), tuple(splitter_states))
    try:
        _validate_arrangement(arrangement, schema, validate_schema=False)
    except (TypeError, ValueError):
        return None, True, tuple(sorted(set(dropped_panels))), tuple(sorted(set(dropped_splitters))), tuple(sorted(issues | {"workspace_invalid"}))
    return (
        arrangement,
        False,
        tuple(sorted(set(dropped_panels))),
        tuple(sorted(set(dropped_splitters))),
        tuple(sorted(issues)),
    )


def decode_workspace_layout(
    raw: str | bytes | None,
    *,
    registry: WorkspaceRegistry = DEFAULT_REGISTRY,
) -> LayoutDecodeResult:
    active_registry = registry
    _registry_index(active_registry)
    if raw is None:
        return _default_decode_result(active_registry, status="missing_defaults", issues=("missing_value",))
    if type(raw) is str:
        try:
            encoded = raw.encode("utf-8", "strict")
        except UnicodeEncodeError:
            return _default_decode_result(active_registry, status="all_defaults", issues=("invalid_utf8",))
        text = raw
    elif type(raw) is bytes:
        encoded = raw
        try:
            text = raw.decode("utf-8", "strict")
        except UnicodeDecodeError:
            return _default_decode_result(active_registry, status="all_defaults", issues=("invalid_utf8",))
    else:
        return _default_decode_result(active_registry, status="all_defaults", issues=("invalid_input_type",))
    if len(encoded) > MAX_LAYOUT_BYTES:
        return _default_decode_result(active_registry, status="all_defaults", issues=("byte_limit",))
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_PairsObject,
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"invalid constant {value}")),
        )
        _validate_wire_bounds(parsed)
    except (_GlobalWireError, json.JSONDecodeError, UnicodeError, ValueError, RecursionError, OverflowError) as error:
        code = error.code if isinstance(error, _GlobalWireError) else "invalid_json"
        return _default_decode_result(active_registry, status="all_defaults", issues=(code,))

    if type(parsed) is not _PairsObject:
        return _default_decode_result(active_registry, status="all_defaults", issues=("invalid_root",))
    if _duplicate_keys(parsed):
        return _default_decode_result(active_registry, status="all_defaults", issues=("duplicate_envelope_field",))
    envelope = {key: value for key, value in parsed.pairs}
    if set(envelope) != _ENVELOPE_FIELDS:
        return _default_decode_result(active_registry, status="all_defaults", issues=("invalid_envelope_fields",))
    if type(envelope["version"]) is not int or envelope["version"] != 1:
        return _default_decode_result(active_registry, status="all_defaults", issues=("unsupported_version",))
    workspaces_obj = envelope["workspaces"]
    if type(workspaces_obj) is not _PairsObject:
        return _default_decode_result(active_registry, status="all_defaults", issues=("invalid_workspaces_map",))

    schemas = {schema.workspace_id: schema for schema in active_registry.schemas}
    workspace_occurrences: dict[str, list[object]] = {}
    unknown_workspace_ids: set[str] = set()
    for workspace_id, workspace_obj in workspaces_obj.pairs:
        workspace_occurrences.setdefault(workspace_id, []).append(workspace_obj)
        if workspace_id not in schemas:
            unknown_workspace_ids.add(workspace_id)
    current = {schema.workspace_id: schema.defaults for schema in active_registry.schemas}
    defaulted: set[str] = set()
    malformed: set[str] = set()
    dropped_panels: set[tuple[str, str]] = set()
    dropped_splitters: set[tuple[str, str]] = set()
    issues: set[str] = set()
    for workspace_id in sorted(schemas):
        occurrences = workspace_occurrences.get(workspace_id, [])
        if not occurrences:
            defaulted.add(workspace_id)
            continue
        if len(occurrences) > 1:
            malformed.add(workspace_id)
            defaulted.add(workspace_id)
            issues.add("duplicate_workspace_id")
            continue
        arrangement, invalid, panels, splitters, workspace_issues = _decode_workspace(
            workspace_id, occurrences[0], schemas[workspace_id]
        )
        dropped_panels.update((workspace_id, panel_id) for panel_id in panels)
        dropped_splitters.update((workspace_id, splitter_id) for splitter_id in splitters)
        issues.update(workspace_issues)
        if invalid:
            malformed.add(workspace_id)
            defaulted.add(workspace_id)
        elif arrangement is not None:
            current[workspace_id] = arrangement

    for workspace_id in unknown_workspace_ids:
        issues.add("unknown_workspace_dropped")
    value = WorkspaceLayouts(1, tuple(current[schema.workspace_id] for schema in active_registry.schemas))
    dropped_workspace_ids = tuple(sorted(unknown_workspace_ids))
    defaulted_ids = tuple(sorted(defaulted))
    if malformed:
        status = "workspace_defaulted"
    elif dropped_workspace_ids or dropped_panels or dropped_splitters:
        status = "loaded_with_drops"
    else:
        status = "loaded"
    return LayoutDecodeResult(
        value,
        status,
        defaulted_ids,
        dropped_workspace_ids,
        tuple(sorted(dropped_panels)),
        tuple(sorted(dropped_splitters)),
        tuple(sorted(issues)),
    )


def encode_workspace_layout(
    value: WorkspaceLayouts,
    *,
    registry: WorkspaceRegistry = DEFAULT_REGISTRY,
) -> str:
    active_registry = registry
    _validate_layouts(value, active_registry)
    workspaces: dict[str, object] = {}
    for arrangement in value.workspaces:
        workspaces[arrangement.workspace_id] = {
            "panels": {
                panel.panel_id: {"expanded": panel.expanded, "pinned": panel.pinned}
                for panel in arrangement.panels
            },
            "splitters": {
                splitter.splitter_id: {
                    "children": list(splitter.child_ids),
                    "weights": list(splitter.weights),
                }
                for splitter in arrangement.splitters
            },
        }
    encoded = json.dumps(
        {"version": 1, "workspaces": workspaces},
        ensure_ascii=True,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    if len(encoded.encode("utf-8")) > MAX_LAYOUT_BYTES:
        raise ValueError("encoded workspace layout exceeds 65,536 bytes")
    return encoded


def _validate_constraints(
    schema: WorkspaceSchema,
    constraints: object,
) -> tuple[dict[str, PanelConstraints], dict[str, PanelDefinition]]:
    _validate_schema(schema)
    if type(constraints) is not WorkspaceConstraints:
        raise _wrong_type("constraints must be WorkspaceConstraints")
    if _identifier(constraints.workspace_id, "constraints.workspace_id") != schema.workspace_id:
        raise ValueError("constraints workspace_id does not match schema")
    panels = _tuple(constraints.panels, "constraints.panels")
    if len(panels) != len(schema.panels):
        raise ValueError("constraints must define every panel exactly once")
    by_id: dict[str, PanelConstraints] = {}
    registered_ids = {definition.panel_id for definition in schema.panels}
    for item in panels:
        if type(item) is not PanelConstraints:
            raise _wrong_type("constraints.panels entries must be PanelConstraints")
        panel_id = _identifier(item.panel_id, "constraints panel_id")
        if panel_id not in registered_ids or panel_id in by_id:
            raise ValueError("constraints must name each registered panel exactly once")
        expanded_minimum = _validate_size(item.expanded_minimum, f"{panel_id}.expanded_minimum")
        collapsed_minimum = _validate_size(item.collapsed_minimum, f"{panel_id}.collapsed_minimum")
        for label, minimum, maximum in (
            ("expanded", expanded_minimum, item.expanded_maximum),
            ("collapsed", collapsed_minimum, item.collapsed_maximum),
        ):
            if maximum is not None:
                _validate_size(maximum, f"{panel_id}.{label}_maximum")
                if maximum.width < minimum.width or maximum.height < minimum.height:
                    raise ValueError(f"{panel_id} {label} maximum cannot be below its minimum")
        by_id[panel_id] = item
    if set(by_id) != registered_ids:
        raise ValueError("constraints must name each registered panel exactly once")
    return by_id, {definition.panel_id: definition for definition in schema.panels}


def _node_bounds(
    node_id: str,
    schema: WorkspaceSchema,
    panel_constraints: dict[str, PanelConstraints],
    panel_states: dict[str, PanelState],
    compacted: set[str],
    splitter_by_id: dict[str, SplitterDefinition],
) -> tuple[tuple[int, int], tuple[int | None, int | None]]:
    if node_id not in splitter_by_id:
        if node_id in compacted:
            raise ValueError("compacted panel does not have inline bounds")
        state = panel_states[node_id]
        constraints = panel_constraints[node_id]
        minimum = constraints.expanded_minimum if state.expanded else constraints.collapsed_minimum
        maximum = constraints.expanded_maximum if state.expanded else constraints.collapsed_maximum
        return (
            (minimum.width, minimum.height),
            (None, None) if maximum is None else (maximum.width, maximum.height),
        )
    splitter = splitter_by_id[node_id]
    child_bounds = [
        _node_bounds(child, schema, panel_constraints, panel_states, compacted, splitter_by_id)
        for child in splitter.child_ids
        if _node_is_active(child, compacted, splitter_by_id)
    ]
    if not child_bounds:
        return (0, 0), (0, 0)
    minima = [minimum for minimum, _ in child_bounds]
    maxima = [maximum for _, maximum in child_bounds]
    gap = splitter.handle_extent * (len(child_bounds) - 1)
    if splitter.orientation == "horizontal":
        minimum_size = (sum(item[0] for item in minima) + gap, max(item[1] for item in minima))
        maximum_width = None if any(item[0] is None for item in maxima) else sum(item[0] for item in maxima) + gap
        maximum_height = None if any(item[1] is None for item in maxima) else max(item[1] for item in maxima)
    else:
        minimum_size = (max(item[0] for item in minima), sum(item[1] for item in minima) + gap)
        maximum_width = None if any(item[0] is None for item in maxima) else max(item[0] for item in maxima)
        maximum_height = None if any(item[1] is None for item in maxima) else sum(item[1] for item in maxima) + gap
    if any(dimension > MAX_CONTENT_EXTENT for dimension in minimum_size):
        raise ValueError("computed minimum content extent exceeds the registered tree bound")
    return minimum_size, (maximum_width, maximum_height)


def _node_is_active(
    node_id: str,
    compacted: set[str],
    splitter_by_id: dict[str, SplitterDefinition],
) -> bool:
    if node_id not in splitter_by_id:
        return node_id not in compacted
    return any(
        _node_is_active(child_id, compacted, splitter_by_id)
        for child_id in splitter_by_id[node_id].child_ids
    )


def _allocate_highest_averages(
    extent: int,
    child_ids: tuple[str, ...],
    weights: tuple[int, ...],
    minima: tuple[int, ...],
    maxima: tuple[int | None, ...],
) -> tuple[tuple[int, ...], int]:
    sizes = [0] * len(child_ids)
    active_indices = [index for index, child_id in enumerate(child_ids) if child_id is not None]
    for index in active_indices:
        sizes[index] = minima[index]
    used = sum(sizes)
    if used > extent:
        raise ValueError("splitter extent is below active child minima")
    while used < extent:
        best: int | None = None
        for index in active_indices:
            maximum = maxima[index]
            if maximum is not None and sizes[index] >= maximum:
                continue
            if best is None:
                best = index
                continue
            left = weights[index] * (sizes[best] - minima[best] + 1)
            right = weights[best] * (sizes[index] - minima[index] + 1)
            if left > right:
                best = index
        if best is None:
            break
        sizes[best] += 1
        used += 1
    return tuple(sizes), extent - used


def resolve_workspace_layout(
    value: WorkspaceArrangement,
    schema: WorkspaceSchema,
    constraints: WorkspaceConstraints,
    viewport: LogicalSize,
) -> LayoutResolution:
    _validate_schema(schema)
    _validate_arrangement(value, schema, validate_schema=False)
    panel_constraints, _ = _validate_constraints(schema, constraints)
    _validate_size(viewport, "viewport")
    panel_states = {panel.panel_id: panel for panel in value.panels}
    splitter_by_id = {splitter.splitter_id: splitter for splitter in schema.splitters}
    state_by_splitter = {splitter.splitter_id: splitter for splitter in value.splitters}
    optional_expanded = sorted(
        (
            definition
            for definition in schema.panels
            if definition.role == "optional"
            and panel_states[definition.panel_id].expanded
            and not panel_states[definition.panel_id].pinned
        ),
        key=lambda definition: (-definition.compact_priority, definition.panel_id),
    )
    optional_collapsed = sorted(
        (
            definition
            for definition in schema.panels
            if definition.role == "optional"
            and not panel_states[definition.panel_id].expanded
            and not panel_states[definition.panel_id].pinned
        ),
        key=lambda definition: (-definition.compact_priority, definition.panel_id),
    )
    compacted: set[str] = set()

    def root_minimum() -> tuple[int, int]:
        return _node_bounds(
            schema.root_splitter_id,
            schema,
            panel_constraints,
            panel_states,
            compacted,
            splitter_by_id,
        )[0]

    def fits() -> bool:
        width, height = root_minimum()
        return width <= viewport.width and height <= viewport.height

    for definition in optional_expanded:
        if fits():
            break
        compacted.add(definition.panel_id)
    if not fits():
        for definition in optional_collapsed:
            if fits():
                break
            compacted.add(definition.panel_id)

    minimum_tuple, _ = _node_bounds(
        schema.root_splitter_id,
        schema,
        panel_constraints,
        panel_states,
        compacted,
        splitter_by_id,
    )
    minimum_content_size = LogicalSize(*minimum_tuple)
    overflow_axes: tuple[Literal["horizontal", "vertical"], ...] = tuple(
        axis
        for axis, minimum, available in (
            ("horizontal", minimum_content_size.width, viewport.width),
            ("vertical", minimum_content_size.height, viewport.height),
        )
        if minimum > available
    )
    canvas_width = max(viewport.width, minimum_content_size.width)
    canvas_height = max(viewport.height, minimum_content_size.height)
    resolved_by_id: dict[str, ResolvedSplitter] = {}

    def allocate_tree(splitter_id: str, width: int, height: int) -> None:
        splitter = splitter_by_id[splitter_id]
        saved = state_by_splitter[splitter_id]
        visible_children = tuple(
            child for child in splitter.child_ids if _node_is_active(child, compacted, splitter_by_id)
        )
        if not visible_children:
            resolved_by_id[splitter_id] = ResolvedSplitter(
                splitter_id,
                splitter.child_ids,
                0,
                tuple(0 for _ in splitter.child_ids),
                0,
            )
            return
        gap_total = splitter.handle_extent * max(0, len(visible_children) - 1)
        parent_extent = width if splitter.orientation == "horizontal" else height
        extent = parent_extent - gap_total
        if extent < 0:
            raise ValueError("splitter handles exceed the allocated extent")
        minima: list[int] = []
        maxima: list[int | None] = []
        for child in splitter.child_ids:
            if not _node_is_active(child, compacted, splitter_by_id):
                minima.append(0)
                maxima.append(0)
                continue
            minimum, maximum = _node_bounds(
                child,
                schema,
                panel_constraints,
                panel_states,
                compacted,
                splitter_by_id,
            )
            child_maximum = maximum
            axis = 0 if splitter.orientation == "horizontal" else 1
            minima.append(minimum[axis])
            maxima.append(child_maximum[axis])
        sizes, unused = _allocate_highest_averages(
            extent,
            splitter.child_ids,
            saved.weights,
            tuple(minima),
            tuple(maxima),
        )
        resolved_by_id[splitter_id] = ResolvedSplitter(
            splitter_id,
            splitter.child_ids,
            extent,
            sizes,
            unused,
        )
        for index, child in enumerate(splitter.child_ids):
            if not _node_is_active(child, compacted, splitter_by_id) or child not in splitter_by_id:
                continue
            if splitter.orientation == "horizontal":
                allocate_tree(child, sizes[index], height)
            else:
                allocate_tree(child, width, sizes[index])

    allocate_tree(schema.root_splitter_id, canvas_width, canvas_height)
    for splitter in schema.splitters:
        if splitter.splitter_id not in resolved_by_id:
            resolved_by_id[splitter.splitter_id] = ResolvedSplitter(
                splitter.splitter_id,
                splitter.child_ids,
                0,
                tuple(0 for _ in splitter.child_ids),
                0,
            )
    resolved_panels: list[ResolvedPanel] = []
    for definition in schema.panels:
        state = panel_states[definition.panel_id]
        auto_compacted = definition.panel_id in compacted
        if auto_compacted:
            resolved_panels.append(
                ResolvedPanel(definition.panel_id, False, state.pinned, "compact_overflow", True)
            )
        else:
            presentation = "inline_expanded" if state.expanded else "inline_collapsed"
            resolved_panels.append(
                ResolvedPanel(definition.panel_id, state.expanded, state.pinned, presentation, False)
            )
    splitter_results = tuple(resolved_by_id[splitter.splitter_id] for splitter in schema.splitters)
    has_matrix = any(panel.panel_id == "matrix" for panel in schema.panels)
    fallback_available = has_matrix
    fallback_recommended = bool(overflow_axes) and has_matrix
    return LayoutResolution(
        value,
        tuple(resolved_panels),
        splitter_results,
        minimum_content_size,
        overflow_axes,
        fallback_available,
        fallback_recommended,
    )
