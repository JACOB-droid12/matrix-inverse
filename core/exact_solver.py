"""Bounded exact Gaussian elimination with immutable proof and learning records."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from fractions import Fraction
from typing import TypeAlias

from core.exact_numbers import check_rational_complexity, parse_exact
from core.exact_operations import RowOperation, freeze_rational_matrix
from core.exact_solution import (
    ExactAffineExpression,
    ExactContradictionEvidence,
    ExactEquationVerification,
    ExactSolutionFamily,
    ExactSolutionResult,
    ExactSubstitutionStep,
    ExactSubstitutionTerm,
    ExactSubstitutionTrace,
    ExactVectorVerification,
    ExactVerificationEvidence,
)
from core.job_control import CancellationToken, JobStage
from core.learning_records import OperationRecorder, RecordedOperation


ExactRows: TypeAlias = Iterable[Iterable[str | int | Fraction]]
StageCallback: TypeAlias = Callable[[JobStage], None]
_MAX_EQUATIONS = 20
_MAX_VARIABLES = 20
_MAX_OPERATION_RECORDS = 2000


def _check_cancel(cancellation: CancellationToken | None) -> None:
    if cancellation is not None:
        cancellation.check()


def _enter_stage(
    stage: JobStage,
    *,
    cancellation: CancellationToken | None,
    stage_callback: StageCallback | None,
) -> None:
    _check_cancel(cancellation)
    if stage_callback is not None:
        stage_callback(stage)
    _check_cancel(cancellation)


def _iter_input(value: object, label: str) -> Iterator[object]:
    if isinstance(value, (str, bytes, bytearray, Mapping)):
        raise TypeError(f"{label} must be a bounded iterable of exact values.")
    try:
        return iter(value)  # type: ignore[arg-type]
    except TypeError:
        raise TypeError(f"{label} must be a bounded iterable of exact values.") from None


def _parse_cell(value: object) -> Fraction:
    if type(value) is str:
        return parse_exact(value)
    if isinstance(value, bool):
        raise TypeError("Exact solver cells cannot be booleans.")
    if type(value) is int:
        return check_rational_complexity(Fraction(value))
    if type(value) is Fraction:
        return check_rational_complexity(value)
    raise TypeError("Exact solver cells must be text, integers, or Fraction values.")


def _freeze_input(
    rows: ExactRows,
    *,
    cancellation: CancellationToken | None,
) -> tuple[tuple[Fraction, ...], ...]:
    """Parse at most 20 rows by 21 augmented cells before freezing the input."""

    _check_cancel(cancellation)
    rows_iterator = _iter_input(rows, "Exact input matrix")
    parsed_rows: list[tuple[Fraction, ...]] = []
    width: int | None = None

    for row_index in range(_MAX_EQUATIONS + 1):
        _check_cancel(cancellation)
        try:
            raw_row = next(rows_iterator)
        except StopIteration:
            break
        if row_index >= _MAX_EQUATIONS:
            raise ValueError("An exact system may contain at most 20 equations.")

        cells_iterator = _iter_input(raw_row, f"Exact input row {row_index + 1}")
        parsed: list[Fraction] = []
        for column_index in range(_MAX_VARIABLES + 2):
            _check_cancel(cancellation)
            try:
                raw_value = next(cells_iterator)
            except StopIteration:
                break
            if column_index >= _MAX_VARIABLES + 1:
                raise ValueError("An exact augmented matrix may contain at most 21 columns.")
            parsed.append(_parse_cell(raw_value))

        if len(parsed) < 2:
            raise ValueError("An exact augmented row needs at least one variable and one RHS cell.")
        if width is None:
            width = len(parsed)
        elif len(parsed) != width:
            raise ValueError("Exact input rows must form a rectangular augmented matrix.")
        parsed_rows.append(tuple(parsed))

    if not parsed_rows:
        raise ValueError("An exact system must contain at least one equation.")
    assert width is not None
    variable_count = width - 1
    if not 1 <= variable_count <= _MAX_VARIABLES:
        raise ValueError("An exact system must contain between 1 and 20 variables.")
    _check_cancel(cancellation)
    return freeze_rational_matrix(parsed_rows, cancellation=cancellation)


def _check_matrix_budget(
    matrix: tuple[tuple[Fraction, ...], ...],
    cancellation: CancellationToken | None,
) -> None:
    for row in matrix:
        _check_cancel(cancellation)
        for value in row:
            _check_cancel(cancellation)
            check_rational_complexity(value)


def _commit(
    recorder: OperationRecorder,
    operation: RowOperation,
    *,
    pivot_row: int,
    pivot_col: int,
    cancellation: CancellationToken | None,
) -> RecordedOperation:
    _check_cancel(cancellation)
    record = recorder.commit(
        operation,
        pivot_row=pivot_row,
        pivot_col=pivot_col,
        cancellation=cancellation,
    )
    _check_matrix_budget(record.matrix_after, cancellation)
    if len(recorder.operations) > _MAX_OPERATION_RECORDS:
        raise ValueError("The exact solver operation history exceeded its bounded record limit.")
    return record


def _row_has_zero_coefficients(
    row: tuple[Fraction, ...],
    variable_count: int,
    cancellation: CancellationToken | None,
) -> bool:
    for column in range(variable_count):
        _check_cancel(cancellation)
        if row[column] != 0:
            return False
    return True


def _first_usable_candidate(
    matrix: tuple[tuple[Fraction, ...], ...],
    pivot_row: int,
    column: int,
    equation_count: int,
    cancellation: CancellationToken | None,
) -> int | None:
    for row_index in range(pivot_row, equation_count):
        _check_cancel(cancellation)
        if matrix[row_index][column] != 0:
            return row_index
    return None


def _eliminate(
    original: tuple[tuple[Fraction, ...], ...],
    *,
    cancellation: CancellationToken | None,
) -> tuple[OperationRecorder, tuple[tuple[int, int], ...], tuple[int, int] | None]:
    variable_count = len(original[0]) - 1
    equation_count = len(original)
    recorder = OperationRecorder(original, cancellation=cancellation)
    coefficient_pivots: list[tuple[int, int]] = []
    pivot_row = 0

    for column in range(variable_count):
        _check_cancel(cancellation)
        candidate = _first_usable_candidate(
            recorder.current_matrix,
            pivot_row,
            column,
            equation_count,
            cancellation,
        )
        if candidate is None:
            continue

        if candidate != pivot_row:
            _commit(
                recorder,
                RowOperation("swap", target=pivot_row, source=candidate),
                pivot_row=pivot_row,
                pivot_col=column,
                cancellation=cancellation,
            )

        pivot_value = recorder.current_matrix[pivot_row][column]
        if pivot_value != 1:
            factor = check_rational_complexity(Fraction(1) / pivot_value)
            _commit(
                recorder,
                RowOperation("scale", target=pivot_row, factor=factor),
                pivot_row=pivot_row,
                pivot_col=column,
                cancellation=cancellation,
            )
        if recorder.current_matrix[pivot_row][column] != 1:
            raise ArithmeticError("Exact signed-pivot normalization failed to produce +1.")

        coefficient_pivots.append((pivot_row, column))
        for target_row in range(pivot_row + 1, equation_count):
            _check_cancel(cancellation)
            entry = recorder.current_matrix[target_row][column]
            if entry == 0:
                continue
            factor = check_rational_complexity(-entry)
            _commit(
                recorder,
                RowOperation("replace", target=target_row, source=pivot_row, factor=factor),
                pivot_row=pivot_row,
                pivot_col=column,
                cancellation=cancellation,
            )
            if recorder.current_matrix[target_row][column] != 0:
                raise ArithmeticError("Exact whole-row replacement failed to clear its pivot column.")
        pivot_row += 1

    # Keep the reviewed lesson convention: stable contradiction rows precede
    # zero rows, then the first augmented pivot is normalized and cleared.
    next_row = pivot_row
    for scan_row in range(pivot_row, equation_count):
        _check_cancel(cancellation)
        row = recorder.current_matrix[scan_row]
        if _row_has_zero_coefficients(row, variable_count, cancellation) and row[variable_count] != 0:
            for current_row in range(scan_row, next_row, -1):
                _check_cancel(cancellation)
                _commit(
                    recorder,
                    RowOperation("swap", target=current_row - 1, source=current_row),
                    pivot_row=next_row,
                    pivot_col=variable_count,
                    cancellation=cancellation,
                )
            next_row += 1

    contradiction_position: tuple[int, int] | None = None
    if next_row > pivot_row:
        contradiction_position = (pivot_row, variable_count)
        rhs = recorder.current_matrix[pivot_row][variable_count]
        if rhs == 0:
            raise ArithmeticError("Contradiction row ordering lost its nonzero RHS.")
        if rhs != 1:
            factor = check_rational_complexity(Fraction(1) / rhs)
            _commit(
                recorder,
                RowOperation("scale", target=pivot_row, factor=factor),
                pivot_row=pivot_row,
                pivot_col=variable_count,
                cancellation=cancellation,
            )
        if recorder.current_matrix[pivot_row][variable_count] != 1:
            raise ArithmeticError("Exact augmented-pivot normalization failed to produce +1.")
        for target_row in range(pivot_row + 1, equation_count):
            _check_cancel(cancellation)
            entry = recorder.current_matrix[target_row][variable_count]
            if entry == 0:
                continue
            factor = check_rational_complexity(-entry)
            _commit(
                recorder,
                RowOperation("replace", target=target_row, source=pivot_row, factor=factor),
                pivot_row=pivot_row,
                pivot_col=variable_count,
                cancellation=cancellation,
            )
            if recorder.current_matrix[target_row][variable_count] != 0:
                raise ArithmeticError("Exact augmented replacement did not clear below its pivot.")

    _check_cancel(cancellation)
    return recorder, tuple(coefficient_pivots), contradiction_position


def _substitute(
    echelon: tuple[tuple[Fraction, ...], ...],
    coefficient_pivots: tuple[tuple[int, int], ...],
    free_columns: tuple[int, ...],
    *,
    purpose: str,
    basis_free_column: int | None,
    cancellation: CancellationToken | None,
) -> tuple[tuple[Fraction, ...], ExactSubstitutionTrace]:
    variable_count = len(echelon[0]) - 1
    free_values = {column: Fraction(0) for column in free_columns}
    if basis_free_column is not None:
        if basis_free_column not in free_values:
            raise ValueError("A basis substitution must identify an actual free column.")
        free_values[basis_free_column] = Fraction(1)
    assignments = tuple((column, free_values[column]) for column in free_columns)
    values = [Fraction(0) for _ in range(variable_count)]
    for column in free_columns:
        _check_cancel(cancellation)
        values[column] = check_rational_complexity(free_values[column])

    steps: list[ExactSubstitutionStep] = []
    homogeneous = purpose == "basis"
    for row_index, variable_index in reversed(coefficient_pivots):
        _check_cancel(cancellation)
        source_row = echelon[row_index]
        constant = Fraction(0) if homogeneous else source_row[variable_count]
        raw_row_values: list[Fraction] = []
        for column in range(variable_count):
            _check_cancel(cancellation)
            raw_row_values.append(source_row[column])
        raw_row_values.append(check_rational_complexity(constant))
        raw_row = tuple(raw_row_values)

        terms: list[ExactSubstitutionTerm] = []
        product_sum = Fraction(0)
        for known_column in range(variable_index + 1, variable_count):
            _check_cancel(cancellation)
            coefficient = source_row[known_column]
            if coefficient == 0:
                continue
            value = values[known_column]
            product = check_rational_complexity(coefficient * value)
            product_sum = check_rational_complexity(product_sum + product)
            terms.append(
                ExactSubstitutionTerm(
                    coefficient=coefficient,
                    variable_index=known_column,
                    value=value,
                    product=product,
                )
            )
        numerator = check_rational_complexity(constant - product_sum)
        pivot = check_rational_complexity(source_row[variable_index])
        if pivot == 0:
            raise ArithmeticError("A recorded coefficient pivot became zero during substitution.")
        answer = check_rational_complexity(numerator / pivot)
        values[variable_index] = answer
        steps.append(
            ExactSubstitutionStep(
                raw_row=raw_row,
                row_index=row_index,
                variable_index=variable_index,
                pivot=pivot,
                constant=constant,
                known_terms=tuple(terms),
                remaining_numerator=numerator,
                answer=answer,
            )
        )

    vector = tuple(check_rational_complexity(value) for value in values)
    trace = ExactSubstitutionTrace(
        purpose=purpose,  # type: ignore[arg-type]
        free_assignments=assignments,
        steps=tuple(steps),
        basis_free_column=basis_free_column,
    )
    return vector, trace


def _verify_vector(
    original: tuple[tuple[Fraction, ...], ...],
    vector: tuple[Fraction, ...],
    expected_rhs: tuple[Fraction, ...],
    *,
    role: str,
    free_column: int | None,
    cancellation: CancellationToken | None,
) -> ExactVectorVerification:
    equation_checks: list[ExactEquationVerification] = []
    for equation_index, row in enumerate(original):
        _check_cancel(cancellation)
        product_sum = Fraction(0)
        coefficients: list[Fraction] = []
        for variable_index, coefficient in enumerate(row[:-1]):
            _check_cancel(cancellation)
            product = check_rational_complexity(coefficient * vector[variable_index])
            product_sum = check_rational_complexity(product_sum + product)
            coefficients.append(coefficient)
        lhs = check_rational_complexity(product_sum)
        rhs = check_rational_complexity(expected_rhs[equation_index])
        equation_checks.append(
            ExactEquationVerification(
                equation_index=equation_index,
                coefficients=tuple(coefficients),
                vector=vector,
                left_hand_side=lhs,
                right_hand_side=rhs,
                cancellation=cancellation,
            )
        )
    return ExactVectorVerification(
        role=role,  # type: ignore[arg-type]
        vector=vector,
        equations=tuple(equation_checks),
        free_column=free_column,
    )


def _make_family(
    echelon: tuple[tuple[Fraction, ...], ...],
    coefficient_pivots: tuple[tuple[int, int], ...],
    free_columns: tuple[int, ...],
    *,
    cancellation: CancellationToken | None,
) -> tuple[ExactSolutionFamily, tuple[ExactSubstitutionTrace, ...]]:
    particular, particular_trace = _substitute(
        echelon,
        coefficient_pivots,
        free_columns,
        purpose="particular",
        basis_free_column=None,
        cancellation=cancellation,
    )
    basis_vectors: list[tuple[Fraction, ...]] = []
    basis_traces: list[ExactSubstitutionTrace] = []
    for free_column in free_columns:
        _check_cancel(cancellation)
        vector, trace = _substitute(
            echelon,
            coefficient_pivots,
            free_columns,
            purpose="basis",
            basis_free_column=free_column,
            cancellation=cancellation,
        )
        basis_vectors.append(vector)
        basis_traces.append(trace)

    expressions_list: list[ExactAffineExpression] = []
    for variable_index in range(len(particular)):
        _check_cancel(cancellation)
        free_coefficients: list[tuple[int, Fraction]] = []
        for basis_index, free_column in enumerate(free_columns):
            _check_cancel(cancellation)
            free_coefficients.append(
                (free_column, check_rational_complexity(basis_vectors[basis_index][variable_index]))
            )
        expressions_list.append(
            ExactAffineExpression(
                variable_index=variable_index,
                constant=particular[variable_index],
                free_coefficients=tuple(free_coefficients),
            )
        )
    expressions = tuple(expressions_list)
    family = ExactSolutionFamily(
        particular=particular,
        basis_vectors=tuple(basis_vectors),
        free_columns=free_columns,
        expressions=expressions,
        particular_trace=particular_trace,
        basis_traces=tuple(basis_traces),
    )
    return family, family.substitution_records


def _contradiction_evidence(
    echelon: tuple[tuple[Fraction, ...], ...],
    pivot_position: tuple[int, int],
    *,
    cancellation: CancellationToken | None,
) -> ExactContradictionEvidence:
    row_index, augmented_column = pivot_position
    row = echelon[row_index]
    all_coefficients_zero = True
    for value in row[:-1]:
        _check_cancel(cancellation)
        if value != 0:
            all_coefficients_zero = False
            break
    if augmented_column != len(row) - 1 or not all_coefficients_zero or row[-1] == 0:
        raise ArithmeticError("The exact augmented pivot is not an actual contradiction row.")
    return ExactContradictionEvidence(
        echelon_row_index=row_index,
        echelon_row=row,
        coefficient_values=row[:-1],
        right_hand_side=row[-1],
        augmented_pivot=pivot_position,
    )


def solve_exact(
    rows: ExactRows,
    *,
    cancellation: CancellationToken | None = None,
    stage_callback: StageCallback | None = None,
) -> ExactSolutionResult:
    """Solve a bounded augmented system using exact classroom-order REF.

    Strings are parsed through Task05's bounded exact parser. Integers and
    ``Fraction`` objects are checked against the same computational bit limit.
    Booleans, binary floats, Decimal values, and all other cell types are
    rejected. ``stage_callback`` observes real stage entry and cannot affect
    any numeric decision.
    """

    if stage_callback is not None and not callable(stage_callback):
        raise TypeError("stage_callback must be callable or None.")
    _check_cancel(cancellation)
    original = _freeze_input(rows, cancellation=cancellation)
    variable_count = len(original[0]) - 1
    _enter_stage(
        JobStage.ELIMINATION,
        cancellation=cancellation,
        stage_callback=stage_callback,
    )
    recorder, coefficient_pivots, contradiction_position = _eliminate(
        original,
        cancellation=cancellation,
    )
    echelon = recorder.current_matrix
    steps = recorder.operations
    _enter_stage(
        JobStage.CLASSIFICATION,
        cancellation=cancellation,
        stage_callback=stage_callback,
    )

    pivot_columns = {column for _row, column in coefficient_pivots}
    free_column_list: list[int] = []
    for column in range(variable_count):
        _check_cancel(cancellation)
        if column not in pivot_columns:
            free_column_list.append(column)
    free_columns = tuple(free_column_list)
    pivot_positions = list(coefficient_pivots)
    if contradiction_position is not None:
        pivot_positions.append(contradiction_position)
    pivot_positions_tuple = tuple(pivot_positions)
    coefficient_rank = len(coefficient_pivots)
    augmented_rank = len(pivot_positions_tuple)
    rhs_values: list[Fraction] = []
    for row in original:
        _check_cancel(cancellation)
        rhs_values.append(check_rational_complexity(row[-1]))
    rhs = tuple(rhs_values)

    if contradiction_position is not None:
        _enter_stage(
            JobStage.VERIFICATION,
            cancellation=cancellation,
            stage_callback=stage_callback,
        )
        evidence = _contradiction_evidence(
            echelon,
            contradiction_position,
            cancellation=cancellation,
        )
        verification = ExactVerificationEvidence(
            method="contradiction_certificate",
            contradiction=evidence,
        )
        _check_cancel(cancellation)
        kind = "no_solution"
        solution = None
        family = None
        substitution_records: tuple[ExactSubstitutionTrace, ...] = ()
    elif not free_columns:
        _enter_stage(
            JobStage.BACK_SUBSTITUTION,
            cancellation=cancellation,
            stage_callback=stage_callback,
        )
        solution, trace = _substitute(
            echelon,
            coefficient_pivots,
            free_columns,
            purpose="unique",
            basis_free_column=None,
            cancellation=cancellation,
        )
        _enter_stage(
            JobStage.VERIFICATION,
            cancellation=cancellation,
            stage_callback=stage_callback,
        )
        proof = _verify_vector(
            original,
            solution,
            rhs,
            role="unique",
            free_column=None,
            cancellation=cancellation,
        )
        verification = ExactVerificationEvidence(
            method="unique_substitution",
            proofs=(proof,),
        )
        if not verification.verified:
            raise ArithmeticError("Exact substitution failed direct verification against the input system.")
        kind = "unique"
        family = None
        substitution_records = (trace,)
    else:
        _enter_stage(
            JobStage.PARAMETRIC_SOLUTION,
            cancellation=cancellation,
            stage_callback=stage_callback,
        )
        family, substitution_records = _make_family(
            echelon,
            coefficient_pivots,
            free_columns,
            cancellation=cancellation,
        )
        _enter_stage(
            JobStage.VERIFICATION,
            cancellation=cancellation,
            stage_callback=stage_callback,
        )
        proof_groups: list[ExactVectorVerification] = [
            _verify_vector(
                original,
                family.particular,
                rhs,
                role="particular",
                free_column=None,
                cancellation=cancellation,
            )
        ]
        homogeneous_rhs = tuple(Fraction(0) for _ in original)
        for free_column, vector in zip(free_columns, family.basis_vectors):
            _check_cancel(cancellation)
            proof_groups.append(
                _verify_vector(
                    original,
                    vector,
                    homogeneous_rhs,
                    role="basis",
                    free_column=free_column,
                    cancellation=cancellation,
                )
            )
        verification = ExactVerificationEvidence(
            method="affine_family",
            proofs=tuple(proof_groups),
        )
        if not verification.verified:
            raise ArithmeticError("An exact family identity failed direct verification against the input system.")
        kind = "infinite"
        solution = None

    _check_cancel(cancellation)
    return ExactSolutionResult(
        kind=kind,
        original_matrix=original,
        echelon_matrix=echelon,
        steps=steps,
        pivot_positions=pivot_positions_tuple,
        coefficient_pivots=coefficient_pivots,
        free_columns=free_columns,
        coefficient_rank=coefficient_rank,
        augmented_rank=augmented_rank,
        solution=solution,
        substitution_records=substitution_records,
        family=family,
        verification=verification,
    )


__all__ = ["ExactRows", "StageCallback", "solve_exact"]
