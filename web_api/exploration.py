"""Bounded exact learner branches for manual inverse exploration."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import json
import secrets
import threading
import time

from core.exact_numbers import parse_exact, check_rational_complexity
from core.exact_operations import INVERSE_MATRIX_POLICY, RowOperation, apply_operation, freeze_rational_matrix
from web_api.serialization import exact

MAX_BRANCHES = 100
MAX_BRANCH_OPERATIONS = 128
MAX_BRANCH_BYTES = 4 * 1024 * 1024
MAX_TOTAL_BRANCH_BYTES = 16 * 1024 * 1024
BRANCH_TTL_SECONDS = 1200


class ExplorationError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.status = code, status


def parse_operation(data: object) -> RowOperation:
    if type(data) is not dict or set(data) - {"kind", "target", "source", "factor"}:
        raise ExplorationError("invalid_operation", "Provide a row operation with kind, target, source, and factor fields.")
    kind = data.get("kind")
    target = data.get("target")
    source = data.get("source")
    raw_factor = data.get("factor")
    if type(kind) is not str or type(target) is not int or type(target) is bool:
        raise ExplorationError("invalid_operation", "Operation kind and zero-based target row are required.")
    if source is not None and (type(source) is not int or type(source) is bool):
        raise ExplorationError("invalid_operation", "The source row must be a zero-based integer.")
    if raw_factor is None:
        factor = None
    elif type(raw_factor) is str and len(raw_factor) <= 256:
        try:
            factor = parse_exact(raw_factor)
            canonical = exact(factor)
            if len(canonical) > 256 or parse_exact(canonical) != factor:
                raise ValueError("The canonical exact factor exceeds 256 characters.")
        except (TypeError, ValueError, ArithmeticError) as exc:
            raise ExplorationError("invalid_factor", f"Invalid exact operation factor: {exc}") from None
    else:
        raise ExplorationError("invalid_factor", "Operation factors must be bounded exact-number strings.")
    try:
        return RowOperation(kind=kind, target=target, source=source, factor=factor)
    except (TypeError, ValueError, ArithmeticError) as exc:
        raise ExplorationError("invalid_operation", str(exc)) from None


def _operation_wire(operation: RowOperation) -> dict:
    return {"kind": operation.kind, "target": operation.target, "source": operation.source,
            "factor": exact(operation.factor) if operation.factor is not None else None}


def _multiply(left, right):
    return tuple(tuple(check_rational_complexity(sum(
        (check_rational_complexity(left[i][k] * right[k][j]) for k in range(len(right))), Fraction(0)
    )) for j in range(len(right[0]))) for i in range(len(left)))


def _matrix_wire(matrix):
    return [[exact(value) for value in row] for row in matrix]


@dataclass
class Preview:
    token: str
    revision: int
    operation: RowOperation
    after: tuple[tuple[Fraction, ...], ...]
    mode: str = "explore"


@dataclass
class Branch:
    id: str
    job_id: str
    initial: tuple[tuple[Fraction, ...], ...]
    original: tuple[tuple[Fraction, ...], ...]
    matrix: tuple[tuple[Fraction, ...], ...]
    operations: list[RowOperation] = field(default_factory=list)
    revision: int = 0
    preview: Preview | None = None
    created: float = field(default_factory=time.monotonic)
    touched: float = field(default_factory=time.monotonic)

    def current(self):
        return self.matrix

    def complete(self):
        n = len(self.original)
        current = self.current()
        identity = tuple(tuple(Fraction(int(r == c)) for c in range(n)) for r in range(n))
        inverse = tuple(tuple(row[n:]) for row in current)
        left = tuple(tuple(row[:n]) for row in current)
        if left != identity:
            return False
        try:
            return _multiply(self.original, inverse) == identity and _multiply(inverse, self.original) == identity
        except (ArithmeticError, ValueError):
            # An exact proof that exceeds the arithmetic budget cannot establish completion.
            return False

    def serialized_size(self):
        return len(json.dumps({
            "id": self.id, "jobId": self.job_id,
            "initial": _matrix_wire(self.initial), "original": _matrix_wire(self.original),
            "matrix": _matrix_wire(self.current()),
            "operations": [_operation_wire(op) for op in self.operations],
            "preview": None if self.preview is None else {
                "token": self.preview.token, "revision": self.preview.revision,
                "operation": _operation_wire(self.preview.operation), "after": _matrix_wire(self.preview.after),
            },
        }, separators=(",", ":")))


class Explorations:
    """Process-local, bounded branch registry. Operations are the source of truth."""

    def __init__(self):
        self._lock = threading.RLock()
        self._branches: dict[str, Branch] = {}

    def _prune(self):
        now = time.monotonic()
        for key in [key for key, item in self._branches.items() if now - item.touched > BRANCH_TTL_SECONDS]:
            del self._branches[key]

    def _get(self, branch_id):
        self._prune()
        branch = self._branches.get(branch_id)
        if branch is None:
            raise ExplorationError("exploration_missing", "This exploration expired. Start a new one from a completed inverse result.", 404)
        branch.touched = time.monotonic()
        return branch

    def create(self, job, saved_operations=()):
        result = getattr(job, "result", None)
        if getattr(job, "state", None) != "succeeded" or getattr(job, "kind", None) != "inverse" or getattr(result, "status", None) not in {"invertible", "singular"}:
            raise ExplorationError("inverse_not_ready", "Manual exploration requires a completed inverse result with an authoritative initial matrix.", 409)
        try:
            initial = freeze_rational_matrix(result.initial_augmented_matrix, policy=INVERSE_MATRIX_POLICY)
            original = tuple(tuple(row[:len(row)//2]) for row in initial)
            ops = [parse_operation(item) for item in saved_operations]
            if len(ops) > MAX_BRANCH_OPERATIONS:
                raise ExplorationError("resource_limit", "The saved exploration exceeds the operation limit.", 413)
            branch = Branch(secrets.token_urlsafe(18), job.id, initial, original, initial)
            for op in ops:
                branch.matrix = apply_operation(branch.matrix, op, policy=INVERSE_MATRIX_POLICY)
                branch.operations.append(op)
            if branch.serialized_size() > MAX_BRANCH_BYTES:
                raise ExplorationError("resource_limit", "The exploration exceeds its memory limit.", 413)
        except ExplorationError:
            raise
        except (TypeError, ValueError, ArithmeticError, IndexError) as exc:
            raise ExplorationError("invalid_replay", f"Saved operations could not be replayed: {exc}") from None
        with self._lock:
            self._prune()
            if len(self._branches) >= MAX_BRANCHES:
                raise ExplorationError("resource_limit", "Too many active explorations. Wait for an existing one to expire.", 429)
            total_bytes = sum(item.serialized_size() for item in self._branches.values())
            if total_bytes + branch.serialized_size() > MAX_TOTAL_BRANCH_BYTES:
                raise ExplorationError("resource_limit", "Active explorations reached the shared memory limit. Wait for an exploration to expire.", 429)
            self._branches[branch.id] = branch
            return self.state(branch.id)

    def state(self, branch_id):
        with self._lock:
            branch = self._get(branch_id)
            matrix = branch.current()
            return {"id": branch.id, "jobId": branch.job_id, "revision": branch.revision,
                    "matrix": _matrix_wire(matrix), "operations": [_operation_wire(op) for op in branch.operations],
                    "complete": branch.complete()}

    def preview(self, branch_id, revision, operation_data):
        with self._lock:
            branch = self._get(branch_id)
            if type(revision) is not int or revision != branch.revision:
                raise ExplorationError("stale_revision", "This exploration changed. Refresh it before previewing.", 409)
            operation = parse_operation(operation_data)
            try:
                before = branch.current()
                after = apply_operation(before, operation, policy=INVERSE_MATRIX_POLICY)
                if len(branch.operations) >= MAX_BRANCH_OPERATIONS:
                    raise ExplorationError("resource_limit", "The exploration reached its operation limit.", 413)
                pending = Preview("x" * 32, revision, operation, after)
                previous_preview = branch.preview
                branch.preview = pending
                try:
                    branch_size = branch.serialized_size()
                    total_size = sum(item.serialized_size() for item in self._branches.values())
                finally:
                    branch.preview = previous_preview
                if branch_size > MAX_BRANCH_BYTES:
                    raise ExplorationError("resource_limit", "The preview exceeds the exploration memory limit.", 413)
                if total_size > MAX_TOTAL_BRANCH_BYTES:
                    raise ExplorationError("resource_limit", "Active explorations reached the shared memory limit.", 429)
            except ExplorationError:
                raise
            except (TypeError, ValueError, ArithmeticError, IndexError) as exc:
                raise ExplorationError("invalid_operation", str(exc)) from None
            token = secrets.token_urlsafe(24)
            branch.preview = Preview(token, revision, operation, after)
            description = _operation_wire(operation)
            return {"token": token, "revision": revision, "before": _matrix_wire(before), "after": _matrix_wire(after),
                    "operation": description, "description": self._description(operation), "noProgress": before == after}

    def practice_preview(self, branch_id, revision, operation_data):
        """Prepare a practice goal without returning any computed answer cells."""
        with self._lock:
            branch = self._get(branch_id)
            if type(revision) is not int or revision != branch.revision:
                raise ExplorationError("stale_revision", "This exploration changed. Refresh it before starting practice.", 409)
            operation = parse_operation(operation_data)
            try:
                after = apply_operation(branch.current(), operation, policy=INVERSE_MATRIX_POLICY)
                if len(branch.operations) >= MAX_BRANCH_OPERATIONS:
                    raise ExplorationError("resource_limit", "The exploration reached its operation limit.", 413)
                affected_rows = [operation.target]
                if operation.kind == "swap":
                    affected_rows.append(operation.source)
                pending = Preview("x" * 32, revision, operation, after, "practice")
                previous_preview = branch.preview
                branch.preview = pending
                try:
                    branch_size = branch.serialized_size()
                    total_size = sum(item.serialized_size() for item in self._branches.values())
                finally:
                    branch.preview = previous_preview
                if branch_size > MAX_BRANCH_BYTES:
                    raise ExplorationError("resource_limit", "The practice preview exceeds the exploration memory limit.", 413)
                if total_size > MAX_TOTAL_BRANCH_BYTES:
                    raise ExplorationError("resource_limit", "Active explorations reached the shared memory limit.", 429)
            except ExplorationError:
                raise
            except (TypeError, ValueError, ArithmeticError, IndexError) as exc:
                raise ExplorationError("invalid_operation", str(exc)) from None
            token = secrets.token_urlsafe(24)
            branch.preview = Preview(token, revision, operation, after, "practice")
            return {
                "token": token,
                "revision": revision,
                "operation": _operation_wire(operation),
                "description": self._description(operation),
                "affectedRows": affected_rows,
                "columnCount": len(branch.current()[0]),
                "noProgress": branch.current() == after,
            }

    def practice_submit(self, branch_id, revision, token, answers):
        """Check every affected cell; only a complete correct answer advances the branch."""
        with self._lock:
            branch = self._get(branch_id)
            preview = branch.preview
            if (type(revision) is not int or revision != branch.revision or preview is None
                    or preview.mode != "practice" or preview.revision != revision
                    or type(token) is not str or not secrets.compare_digest(token, preview.token)):
                raise ExplorationError("stale_preview", "This practice goal is stale or already used. Start the goal again.", 409)

            rows = [preview.operation.target]
            if preview.operation.kind == "swap":
                rows.append(preview.operation.source)
            diagnostics = []
            valid_shape = type(answers) is list and len(answers) == len(rows)
            if valid_shape:
                valid_shape = all(type(row) is list and len(row) == len(branch.current()[0]) for row in answers)
            if not valid_shape:
                raise ExplorationError("invalid_answers", "Enter every value in each affected row, including all identity-block entries.")

            for answer_row, row_index in zip(answers, rows):
                for column, raw in enumerate(answer_row):
                    category = None
                    try:
                        if type(raw) is not str or len(raw) > 256:
                            raise ValueError
                        value = parse_exact(raw)
                        if value != preview.after[row_index][column]:
                            # Keep diagnostics useful without echoing the expected value.
                            if column >= len(branch.current()) and value == branch.current()[row_index][column]:
                                category = "identity_block_unchanged"
                            else:
                                category = "sign" if value == -preview.after[row_index][column] else "value"
                    except (TypeError, ValueError, ArithmeticError):
                        category = "invalid_number"
                    if category:
                        diagnostics.append({"row": row_index, "column": column, "category": category})

            if diagnostics:
                return {"correct": False, "diagnostics": diagnostics}

            no_progress = branch.current() == preview.after
            branch.operations.append(preview.operation)
            previous_matrix = branch.matrix
            branch.matrix = preview.after
            branch.preview = None
            branch.revision += 1
            if branch.serialized_size() > MAX_BRANCH_BYTES:
                branch.operations.pop(); branch.matrix = previous_matrix; branch.revision -= 1
                raise ExplorationError("resource_limit", "The exploration exceeds its memory limit.", 413)
            if sum(item.serialized_size() for item in self._branches.values()) > MAX_TOTAL_BRANCH_BYTES:
                branch.operations.pop(); branch.matrix = previous_matrix; branch.revision -= 1
                raise ExplorationError("resource_limit", "Active explorations reached the shared memory limit.", 429)
            return {"correct": True, "diagnostics": [], "noProgress": no_progress, "state": self.state(branch_id)}

    def practice_hint(self, branch_id, revision, token, level):
        """Return layered hints; exact evaluated arithmetic appears only at level three."""
        with self._lock:
            branch = self._get(branch_id)
            preview = branch.preview
            if (type(revision) is not int or revision != branch.revision or preview is None
                    or preview.mode != "practice" or preview.revision != revision
                    or type(token) is not str or not secrets.compare_digest(token, preview.token)):
                raise ExplorationError("stale_preview", "This practice goal is stale. Start it again to request a hint.", 409)
            if type(level) is not int or level not in {1, 2, 3}:
                raise ExplorationError("invalid_hint_level", "Choose hint level 1, 2, or 3.")
            operation = preview.operation
            if level == 1:
                return {"level": 1, "text": "Elementary row operations preserve the solution while moving the coefficient block toward the identity."}
            if level == 2:
                if operation.kind == "swap":
                    text = f"Exchange every entry of R{operation.target + 1} with the corresponding entry of R{operation.source + 1}, including the identity block."
                elif operation.kind == "scale":
                    text = f"Multiply each of the {len(branch.current()[0])} entries in R{operation.target + 1} by {exact(operation.factor)}."
                else:
                    text = f"For each column, add {exact(operation.factor)} times R{operation.source + 1} to the current entry of R{operation.target + 1}."
                return {"level": 2, "text": text}

            before = branch.current()
            rows = [operation.target]
            arithmetic = []
            if operation.kind == "swap":
                rows.append(operation.source)
                expressions = {
                    operation.target: [f"R{operation.source + 1}, column {col + 1}: {exact(before[operation.source][col])}" for col in range(len(before[0]))],
                    operation.source: [f"R{operation.target + 1}, column {col + 1}: {exact(before[operation.target][col])}" for col in range(len(before[0]))],
                }
            elif operation.kind == "scale":
                expressions = {operation.target: [
                    f"{exact(operation.factor)} × {exact(before[operation.target][col])} = {exact(preview.after[operation.target][col])}"
                    for col in range(len(before[0]))
                ]}
            else:
                expressions = {operation.target: [
                    f"{exact(before[operation.target][col])} + ({exact(operation.factor)} × {exact(before[operation.source][col])}) = {exact(preview.after[operation.target][col])}"
                    for col in range(len(before[0]))
                ]}
            for row_index in rows:
                arithmetic.append({"row": row_index, "cells": expressions[row_index]})
            return {"level": 3, "text": "Arithmetic revealed. Use these exact calculations to check your entries.", "arithmetic": arithmetic}

    @staticmethod
    def _description(op):
        target = f"R{op.target + 1}"
        if op.kind == "swap": return f"Swap {target} and R{op.source + 1} across all columns."
        factor = exact(op.factor)
        if op.kind == "scale": return f"Multiply every entry of {target} by {factor}."
        return f"Add {factor} times R{op.source + 1} to {target} across all columns."

    def apply(self, branch_id, revision, token):
        with self._lock:
            branch = self._get(branch_id)
            preview = branch.preview
            if type(revision) is not int or revision != branch.revision or preview is None or preview.mode != "explore" or preview.revision != revision or type(token) is not str or not secrets.compare_digest(token, preview.token):
                raise ExplorationError("stale_preview", "This preview is stale or already used. Preview the operation again.", 409)
            branch.operations.append(preview.operation)
            previous_matrix = branch.matrix
            branch.matrix = preview.after
            branch.preview = None
            branch.revision += 1
            if branch.serialized_size() > MAX_BRANCH_BYTES:
                branch.operations.pop()
                branch.matrix = previous_matrix
                branch.revision -= 1
                raise ExplorationError("resource_limit", "The exploration exceeds its memory limit.", 413)
            total_bytes = sum(item.serialized_size() for item in self._branches.values())
            if total_bytes > MAX_TOTAL_BRANCH_BYTES:
                branch.operations.pop()
                branch.matrix = previous_matrix
                branch.revision -= 1
                raise ExplorationError("resource_limit", "Active explorations reached the shared memory limit.", 429)
            return self.state(branch_id)

    def undo(self, branch_id, revision):
        with self._lock:
            branch = self._get(branch_id)
            if type(revision) is not int or revision != branch.revision:
                raise ExplorationError("stale_revision", "This exploration changed. Refresh it before undoing.", 409)
            if not branch.operations:
                raise ExplorationError("nothing_to_undo", "There is no learner operation to undo.", 409)
            remaining = branch.operations[:-1]
            candidate = branch.initial
            for operation in remaining:
                candidate = apply_operation(candidate, operation, policy=INVERSE_MATRIX_POLICY)
            # Publish only after all replay work succeeds.
            branch.operations = remaining
            branch.matrix = candidate
            branch.preview = None
            branch.revision += 1
            return self.state(branch_id)

