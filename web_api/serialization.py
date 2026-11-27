"""Exact string DTOs, with decimal formatting confined to presentation."""
import json
from core.inverse_report import exact_inverse_value
from core.number_presentation import present_number
from core.exact_numbers import MAX_WIRE_INTEGER_DIGITS, ExactNumberLimitError

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_RESULT_WIRE_BYTES = 32 * 1024 * 1024

def exact(value):
    # Check before str(int) to respect Python's own conversion limit as well.
    if abs(value.numerator) >= 10**MAX_WIRE_INTEGER_DIGITS or value.denominator >= 10**MAX_WIRE_INTEGER_DIGITS:
        raise ExactNumberLimitError("This exact value exceeds the web representation limit. Try smaller coefficients.", budget="web")
    return exact_inverse_value(value)

def shown(value, display="fraction", precision=6):
    return exact(value) if display == "fraction" else present_number(value, mode="exact", display="decimal", significant_digits=precision).text

def matrix(values, display="fraction", precision=6):
    return None if values is None else [[shown(v, display, precision) for v in row] for row in values]

def vector(values, display="fraction", precision=6):
    return None if values is None else [shown(v, display, precision) for v in values]

def operation_text(record):
    op = record.operation
    target = f"R{op.target + 1}"
    source = f"R{op.source + 1}" if op.source is not None else ""
    if op.kind == "swap":
        return f"{target} ↔ {source}", f"Exchange {target} and {source} to bring a nonzero coefficient into the pivot position."
    factor = exact(op.factor)
    if op.kind == "scale":
        return f"{target} ← ({factor}) {target}", f"Multiply every entry of {target}, on both sides of the divider, by {factor}. The pivot becomes 1."
    return f"{target} ← {target} + ({factor}) {source}", f"Add {factor} times {source} to {target} across the whole augmented matrix. This clears the target entry without changing the row equivalence."

def operation_dto(record, index, display="fraction", precision=6):
    op = record.operation
    description, explanation = operation_text(record)
    return {"id": record.operation_id, "index": index, "kind": op.kind, "target": op.target, "source": op.source,
            "factor": exact(op.factor) if op.factor is not None else None, "description": description, "explanation": explanation,
            "before": matrix(record.matrix_before, display, precision), "after": matrix(record.matrix_after, display, precision),
            "affectedRows": list(record.affected_rows), "affectedCells": [list(c) for c in record.affected_cells],
            "pivotRow": record.pivot_row, "pivotCol": record.pivot_col,
            "arithmetic": [{"row": r, "column": c, "before": exact(record.matrix_before[r][c]),
                "source": exact(record.matrix_before[op.source][c]) if op.source is not None else None,
                "factor": exact(op.factor) if op.factor is not None else None, "after": exact(record.matrix_after[r][c])}
                for r,c in record.affected_cells]}

def result_dto(job, display="fraction", precision=6):
    r = job.result
    return {"task": job.problem.get("task", "system"), "jobId": job.id, "generation": job.problem["generation"], "status": r.status, "size": r.variable_count,
            "labels": job.problem["labels"], "a": matrix(r.original_matrix, display, precision), "b": vector(r.right_hand_side, display, precision),
            "initial": matrix(r.initial_augmented_matrix, display, precision), "final": matrix(r.final_transformed_matrix, display, precision),
            "inverse": matrix(r.inverse, display, precision), "solution": vector(r.solution, display, precision),
            "product": vector(r.original_product, display, precision), "aInverse": matrix(r.coefficient_identity_product, display, precision),
            "inverseA": matrix(r.reverse_identity_product, display, precision), "boundaries": [{"phase": b.phase, "index": b.operation_index} for b in r.phase_boundaries],
            "traceCount": len(r.operations), "failureReason": r.failure_reason, "failedPivotColumn": r.failed_pivot_column}

def classification_dto(result):
    family = result.family
    contradiction = result.verification.contradiction
    def substitution(trace):
        return {"freeAssignments": [{"column": column, "value": exact(value)} for column, value in trace.free_assignments],
            "steps": [{"variableIndex": step.variable_index, "rowIndex": step.row_index,
                "pivot": exact(step.pivot), "constant": exact(step.constant),
                "knownTerms": [{"variableIndex": term.variable_index, "coefficient": exact(term.coefficient),
                    "value": exact(term.value), "product": exact(term.product)} for term in step.known_terms],
                "remainingNumerator": exact(step.remaining_numerator), "answer": exact(step.answer)} for step in trace.steps]}
    return {"kind": result.kind, "coefficientRank": result.coefficient_rank, "augmentedRank": result.augmented_rank,
            "particular": vector(family.particular if family else result.solution), "basis": matrix(family.basis_vectors) if family else [],
            "freeColumns": list(result.free_columns), "contradiction": f"0 = {exact(contradiction.right_hand_side)}" if contradiction else None,
            "derivation": {"particular": substitution(family.particular_trace) if family else None,
                "basis": [substitution(trace) for trace in family.basis_traces] if family else []}}

def validate_classification_budget(result, cancellation):
    """Bound exact snapshots and derivation values before sending a result over IPC."""
    used = 0
    def count(value):
        nonlocal used
        used += len(exact(value)) + 4
        if used > MAX_RESULT_WIRE_BYTES:
            raise ExactNumberLimitError("The classification trace exceeds the web memory limit. Try simpler coefficients.", budget="web")
    matrices = [result.original_matrix, result.echelon_matrix]
    matrices.extend(record.matrix_before for record in result.steps)
    matrices.extend(record.matrix_after for record in result.steps)
    for snapshot in matrices:
        cancellation.check()
        for row in snapshot:
            for value in row:
                count(value)
    for record in result.steps:
        if record.operation.factor is not None:
            count(record.operation.factor)
    for value in (result.solution or ()):
        count(value)
    if result.family:
        for value in result.family.particular:
            count(value)
        for row in result.family.basis_vectors:
            for value in row:
                count(value)
        for expression in result.family.expressions:
            count(expression.constant)
            for _column, coefficient in expression.free_coefficients:
                count(coefficient)
        traces = (result.family.particular_trace, *result.family.basis_traces)
        for trace in traces:
            for _column, value in trace.free_assignments:
                count(value)
            for step in trace.steps:
                for value in (step.pivot, step.constant, step.remaining_numerator, step.answer):
                    count(value)
                for term in step.known_terms:
                    for value in (term.coefficient, term.value, term.product):
                        count(value)
    for proof in result.verification.proofs:
        for value in proof.vector:
            count(value)
        for equation in proof.equations:
            for value in equation.coefficients:
                count(value)
            for value in (equation.left_hand_side, equation.right_hand_side):
                count(value)
    if result.verification.contradiction:
        for value in result.verification.contradiction.echelon_row:
            count(value)

def validate_wire_budget(result, cancellation):
    used = 0
    snapshots = [result.initial_augmented_matrix, *(op.matrix_after for op in result.operations)]
    for snapshot in snapshots:
        cancellation.check()
        for row in snapshot:
            for value in row:
                used += len(exact(value)) + 4
                if used > MAX_RESULT_WIRE_BYTES:
                    raise ExactNumberLimitError("The trace exceeds the web memory limit. Try a smaller system or simpler coefficients.", budget="web")
    for values in (result.inverse, result.coefficient_identity_product, result.reverse_identity_product):
        if values:
            for row in values:
                for value in row:
                    exact(value)
    for values in (result.solution, result.original_product):
        if values:
            for value in values:
                exact(value)

def json_size(data):
    return len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
