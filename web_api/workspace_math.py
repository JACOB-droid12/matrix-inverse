"""Bounded rectangular RREF and candidate verification using exact recorded operations."""
from fractions import Fraction
from core.exact_numbers import parse_exact, check_rational_complexity
from core.exact_operations import RowOperation
from core.learning_records import OperationRecorder
from web_api.serialization import matrix, vector, exact, operation_dto, json_size, MAX_RESULT_WIRE_BYTES


def calculate(problem, cancellation):
    return calculate_exact(problem, cancellation)

def calculate_exact(problem, cancellation):
    """Internal callers may supply Fractions; public routes still validate raw strings."""
    value = lambda v: check_rational_complexity(v) if isinstance(v, Fraction) else parse_exact(v)
    a = tuple(tuple(value(v) for v in row) for row in problem['a'])
    m, n = len(a), len(a[0])
    task = problem['task']
    if task == 'candidate':
        candidate = tuple(tuple(parse_exact(v) for v in row) for row in problem['candidate'])
        def product(left, right):
            output = []
            for row in left:
                cancellation.check()
                values = []
                for column in zip(*right):
                    total = Fraction(0)
                    for x, y in zip(row, column):
                        total = check_rational_complexity(total + check_rational_complexity(x*y))
                    values.append(total)
                output.append(values)
            return output
        ac, ca = product(a, candidate), product(candidate, a)
        mismatches = []
        for name, value, left, right in [('AC',ac,a,candidate),('CA',ca,candidate,a)]:
            for r in range(n):
                for c in range(n):
                    if value[r][c] != int(r == c):
                        mismatches.append({'product':name,'row':r,'column':c,'actual':exact(value[r][c]),'expected':str(int(r==c)),
                            'terms':[[exact(left[r][k]),exact(right[k][c])] for k in range(n)]})
        result = {'task':task,'a':matrix(a),'candidate':matrix(candidate),'ac':matrix(ac),'ca':matrix(ca),'correct':not mismatches,'mismatches':mismatches,'operations':[]}
        if json_size(result)>MAX_RESULT_WIRE_BYTES:raise ValueError('Candidate verification exceeds the result limit.')
        return result
    b = tuple(value(v) for v in problem['b']) if task=='system' else None
    initial = tuple(row + ((b[r],) if b is not None else ()) for r,row in enumerate(a))
    recorder = OperationRecorder(initial,cancellation=cancellation)
    pivots = []
    operations = []
    used = 0
    def commit(op, r, c):
        nonlocal used
        cancellation.check()
        if len(operations)>=2000:raise ValueError('The operation limit was reached.')
        recorder.commit(op,pivot_row=r,pivot_col=c,cancellation=cancellation)
        dto=operation_dto(recorder.operations[-1],len(operations)+1)
        used+=json_size(dto)
        if used>MAX_RESULT_WIRE_BYTES:raise ValueError('The exact trace exceeds the result limit. Try simpler values.')
        operations.append(dto)
    r=0
    for c in range(n + int(b is not None)):
        cancellation.check()
        source=next((i for i in range(r,m) if recorder.current_matrix[i][c]),None)
        if source is None:continue
        if source!=r:commit(RowOperation('swap',r,source),r,c)
        pivot=recorder.current_matrix[r][c]
        if pivot!=1:commit(RowOperation('scale',r,factor=check_rational_complexity(1/pivot)),r,c)
        for target in range(m):
            cancellation.check()
            value=recorder.current_matrix[target][c]
            if target!=r and value:commit(RowOperation('replace',target,r,check_rational_complexity(-value)),r,c)
        pivots.append((r,c));r+=1
        if r==m:break
    reduced=recorder.current_matrix
    coefficient_pivots=[(r,c) for r,c in pivots if c<n]
    free=[c for c in range(n) if c not in [c for _,c in coefficient_pivots]]
    basis=[]
    for f in free:
        v=[Fraction(0)]*n;v[f]=Fraction(1)
        for r,c in coefficient_pivots:v[c]=-reduced[r][f]
        # Never display an unverified nullspace witness.
        for row in a:
            cancellation.check()
            total=Fraction(0)
            for x,y in zip(row,v):total=check_rational_complexity(total+check_rational_complexity(x*y))
            if total!=0:raise ArithmeticError('Nullspace verification failed.')
        basis.append(v)
    inconsistent=b is not None and any(c==n for _,c in pivots)
    particular=None
    if b is not None and not inconsistent:
        particular=[Fraction(0)]*n
        for r,c in coefficient_pivots:particular[c]=reduced[r][-1]
        for row,rhs in zip(a,b):
            cancellation.check()
            total=Fraction(0)
            for x,y in zip(row,particular):total=check_rational_complexity(total+check_rational_complexity(x*y))
            if total!=rhs:raise ArithmeticError('Solution verification failed.')
    pivot_steps=[]
    seen_columns=set()
    for i,op in enumerate(operations,1):
        c=op['pivotCol']
        if c not in seen_columns:
            pivot_steps.append({'column':c,'step':i});seen_columns.add(c)
    return {'pivotSteps':pivot_steps,'task':task,'rows':m,'columns':n,'a':matrix(a),'b':vector(b),'labels':problem['labels'],
        'initial':matrix(initial),'final':matrix(reduced),'rank':len(coefficient_pivots),'augmentedRank':len(pivots),
        'pivotColumns':[c for _,c in coefficient_pivots],'freeColumns':free,'basis':matrix(basis),'particular':vector(particular),
        'kind':'no_solution' if inconsistent else 'infinite' if free else 'unique',
        'contradiction':'0 = 1' if inconsistent else None,'traceCount':len(operations),'operations':operations}
