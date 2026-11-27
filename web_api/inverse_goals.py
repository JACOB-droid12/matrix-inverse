"""Bounded exact inverse-work suggestions for the web learning interface."""
from __future__ import annotations

from fractions import Fraction
from typing import Any

from core.exact_operations import (
    INVERSE_MATRIX_POLICY,
    RowOperation,
    apply_operation,
    freeze_rational_matrix,
)
from core.exact_solver import solve_exact
from core.exact_numbers import parse_exact
from web_api.serialization import exact


class InverseGoalError(ValueError):
    """Invalid or unsupported inverse-work matrix input."""
    def __init__(self, message: str) -> None:
        super().__init__(message[:512])
        self.detail = {"code": "invalid_inverse_goal", "message": str(self)[:512]}


def _matrix(value: Any) -> tuple[tuple[Fraction, ...], ...]:
    if not isinstance(value, list) or not 1 <= len(value) <= 20:
        raise InverseGoalError("Provide a 1×2 through 20×40 inverse augmented matrix.")
    rows: list[list[Fraction]] = []
    for row_index, row in enumerate(value):
        if not isinstance(row, list) or len(row) != 2 * len(value):
            raise InverseGoalError("An inverse matrix must have n rows and exactly 2n columns.")
        parsed: list[Fraction] = []
        for column_index, raw in enumerate(row):
            if type(raw) is not str or len(raw) > 256:
                raise InverseGoalError(f"Matrix cell ({row_index + 1}, {column_index + 1}) must be a bounded exact string.")
            try:
                parsed.append(parse_exact(raw))
            except (TypeError, ValueError, ArithmeticError) as exc:
                raise InverseGoalError(f"Matrix cell ({row_index + 1}, {column_index + 1}) is invalid: {exc}") from exc
        rows.append(parsed)
    try:
        return freeze_rational_matrix(rows, policy=INVERSE_MATRIX_POLICY)
    except (TypeError, ValueError, ArithmeticError) as exc:
        raise InverseGoalError(str(exc)) from exc


def _wire(operation: RowOperation | None) -> dict[str, Any] | None:
    if operation is None:
        return None
    try:
        factor = exact(operation.factor) if operation.factor is not None else None
    except (TypeError, ValueError, ArithmeticError) as exc:
        raise InverseGoalError(f"The suggested operation factor exceeds the web wire bound: {exc}") from exc
    if factor is not None and len(factor) > 256:
        raise InverseGoalError("The suggested operation factor exceeds the 256-character cell bound.")
    return {"kind": operation.kind, "target": operation.target,
            "source": operation.source, "factor": factor}


def _reduce_to_identity(matrix: tuple[tuple[Fraction, ...], ...], n: int) -> tuple[RowOperation, ...]:
    """Compute a bounded Gauss-Jordan operation plan over the complete [A|I]."""
    state = matrix
    operations: list[RowOperation] = []
    for column in range(n):
        pivot = next((row for row in range(column, n) if state[row][column]), None)
        if pivot is None:
            raise ArithmeticError("A coefficient pivot is missing after the exact unique-rank check.")
        if pivot != column:
            operation = RowOperation("swap", target=column, source=pivot)
            state = apply_operation(state, operation, policy=INVERSE_MATRIX_POLICY)
            operations.append(operation)
        pivot_value = state[column][column]
        if pivot_value != 1:
            operation = RowOperation("scale", target=column, factor=Fraction(1, 1) / pivot_value)
            state = apply_operation(state, operation, policy=INVERSE_MATRIX_POLICY)
            operations.append(operation)
        for target in range(n):
            if target == column:
                continue
            entry = state[target][column]
            if entry:
                operation = RowOperation("replace", target=target, source=column, factor=-entry)
                state = apply_operation(state, operation, policy=INVERSE_MATRIX_POLICY)
                operations.append(operation)
    if any(state[row][column] != Fraction(row == column)
           for row in range(n) for column in range(n)):
        raise ArithmeticError("The exact inverse goal plan did not reach the identity block.")
    return tuple(operations)


def suggest_goal(matrix: list[list[str]]) -> dict[str, Any]:
    """Suggest one exact operation toward I for an ``n × 2n`` current ``[A|I]``.

    Identity on the left is reported as ``identity_reached``. This service sees
    no original matrix, so only the branch owner can verify the inverse product
    and mark the overall learner branch complete.
    """
    current = _matrix(matrix)
    n = len(current)
    coefficient = [list(row[:n]) + [Fraction(0)] for row in current]
    try:
        classification = solve_exact(coefficient)
    except (TypeError, ValueError, ArithmeticError) as exc:
        raise InverseGoalError(f"The coefficient rank could not be checked exactly: {exc}") from exc
    if not classification.verification.verified:
        raise InverseGoalError("The coefficient rank check did not pass exact verification.")
    if classification.kind != "unique":
        return {"status": "singular",
                "text": "This coefficient block is singular, so row operations cannot turn it into the identity.",
                "suggestion": None}
    if all(current[row][column] == Fraction(row == column)
           for row in range(n) for column in range(n)):
        return {"status": "identity_reached",
                "text": "The coefficient block is the identity. The original matrix is still needed to verify the inverse product.",
                "suggestion": None}
    try:
        operations = _reduce_to_identity(current, n)
    except (TypeError, ValueError, ArithmeticError) as exc:
        raise InverseGoalError(f"A legal exact operation could not be prepared: {exc}") from exc
    if not operations:
        raise InverseGoalError("No identity-progress operation was found for this matrix.")
    operation = operations[0]
    # Validate the returned learner operation against all 2n columns.
    apply_operation(current, operation, policy=INVERSE_MATRIX_POLICY)
    if operation.kind == "swap":
        goal_text = f"Bring a nonzero pivot into row R{operation.target + 1}, column {operation.target + 1}."
    elif operation.kind == "scale":
        goal_text = f"Make the pivot in row R{operation.target + 1}, column {operation.target + 1} equal to 1."
    else:
        goal_text = f"Make the entry in row R{operation.target + 1}, column {operation.source + 1} equal to 0 using row R{operation.source + 1}."
    return {"status": "working", "text": goal_text,
            "suggestion": _wire(operation)}


__all__ = ["InverseGoalError", "suggest_goal"]
