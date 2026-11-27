"""Exact evidence for the later learning roadmap; executed inside bounded job workers."""
from fractions import Fraction as F
from core.exact_numbers import parse_exact, check_rational_complexity as checked
from core.inverse_solver import invert_matrix
from web_api.workspace_math import calculate_exact as reduce_matrix
from web_api.serialization import matrix, vector, exact, operation_dto, json_size, MAX_RESULT_WIRE_BYTES

def product(a,b,token):
    output=[]
    for row in a:
        values=[]
        for column in zip(*b):
            token.check();total=F(0)
            for x,y in zip(row,column):total=checked(total+checked(x*y))
            values.append(total)
        output.append(tuple(values))
    return tuple(output)

def apply(a,v,token):return tuple(row[0] for row in product(a,tuple((v,) for v in v),token))
def norm(a):return max((checked(sum((abs(v) for v in row),F(0))) for row in a),default=F(0))
def vnorm(v):return max(map(abs,v),default=F(0))
def canonical(v):
    # Only internally serialized exact values enter here, under the wire budget.
    if not isinstance(v,str) or len(v)>4100:raise ValueError('Canonical rational exceeds the wire budget.')
    return checked(F(v))

def parsed(a):return tuple(tuple(parse_exact(v) for v in row) for row in a)

def analysis(a,token,trace=False):
    labels=[f'x{i+1}' for i in range(len(a[0]))]
    reduced=reduce_matrix({'task':'reduction','a':a,'labels':labels},token)
    square=len(a)==len(a[0]);rank=reduced['rank'];det=None;inverse=None;raw=None
    if square:
        det=F(0)
        if rank==len(a):
            det=F(1)
            for op in reduced['operations']:
                if op['kind']=='swap':det=-det
                if op['kind']=='scale':det=checked(det/canonical(op['factor']))
            raw=invert_matrix(a,cancellation=token)
            inverse=raw.inverse
    result={'a':matrix(a),'rows':len(a),'columns':len(a[0]),'square':square,'rank':rank,
        'determinant':exact(det) if det is not None else None,'inverse':matrix(inverse),
        'rref':reduced['final'],'pivotColumns':reduced['pivotColumns'],'freeColumns':reduced['freeColumns'],
        'nullspace':reduced['basis'],'fullRowRank':rank==len(a),'fullColumnRank':rank==len(a[0]),
        'normInfinity':exact(norm(a)),'conditionInfinity':exact(checked(norm(a)*norm(inverse))) if inverse is not None else None}
    if trace:
        if raw is None:raw=invert_matrix(a,cancellation=token)
        result['initial']=matrix(raw.initial_augmented_matrix)
        result['operations']=[operation_dto(op,i) for i,op in enumerate(raw.operations,1)]
        result['traceCount']=len(raw.operations)
    return result

def calculate(data,token):
    task=data['task']
    if task=='trend':return trend(data,token)
    a=parsed(data['a']);left=analysis(a,token,trace=task=='method')
    result={'task':task,'a':matrix(a),'left':left,'operations':[]}
    if task=='comparison':
        b=parsed(data['other']);right=analysis(b,token)
        same=len(a)==len(b) and len(a[0])==len(b[0])
        difference=tuple(tuple(checked(y-x) for x,y in zip(r,s)) for r,s in zip(a,b)) if same else None
        result.update(right=right,sameShape=same,difference=matrix(difference))
    elif task=='composition':
        b=parsed(data['other']);right=analysis(b,token);v=tuple(parse_exact(x) for x in data['vector'])
        ba=product(b,a,token);ab=product(a,b,token);av=apply(a,v,token);bv=apply(b,v,token)
        bav=apply(b,av,token);abv=apply(a,bv,token)
        undo=None;inverse_product=None
        if left['inverse'] is not None and right['inverse'] is not None:
            ai,bi=tuple(tuple(canonical(v) for v in row) for row in left['inverse']),tuple(tuple(canonical(v) for v in row) for row in right['inverse'])
            inverse_product=product(ai,bi,token)
            undone_b=apply(bi,bav,token);undone_a=apply(ai,undone_b,token)
            if undone_b!=av or undone_a!=v:raise ArithmeticError('Composition undo verification failed.')
            identity=product(inverse_product,ba,token)
            if identity!=((F(1),F(0)),(F(0),F(1))):raise ArithmeticError('Composition identity verification failed.')
            undo=[vector(bav),vector(undone_b),vector(undone_a)]
        result.update(right=right,ba=matrix(ba),ab=matrix(ab),commute=ba==ab,
            chainAB=[vector(v),vector(av),vector(bav)],chainBA=[vector(v),vector(bv),vector(abv)],undo=undo,inverseProduct=matrix(inverse_product))
    elif task=='method':
        aa,bb=a[0];cc,dd=a[1];ad=checked(aa*dd);bc=checked(bb*cc);det=checked(ad-bc)
        adj=((dd,-bb),(-cc,aa));direct=tuple(tuple(checked(v/det) for v in row) for row in adj) if det else None
        if matrix(direct)!=left['inverse']:raise ArithmeticError('The direct formula and Gauss–Jordan disagree.')
        result.update(ad=exact(ad),bc=exact(bc),determinant=exact(det),adjugate=matrix(adj),direct=matrix(direct),agree=bool(det))
        result['operations']=left.pop('operations');result['traceCount']=len(result['operations'])
    elif task=='sensitivity':
        r,c=data['row'],data['column'];delta=parse_exact(data['delta']);changed=[list(row) for row in a];changed[r][c]=checked(changed[r][c]+delta);changed=tuple(tuple(row) for row in changed)
        right=analysis(changed,token);eta=checked(abs(delta)/norm(a)) if norm(a) else None
        probe=[list(row) for row in a];probe[r][c]=checked(probe[r][c]+1)
        # Determinant is affine in one entry. Only this probe needs elimination, not an inverse.
        probe_reduced=reduce_matrix({'task':'reduction','a':probe,'labels':[f'x{i+1}' for i in range(len(a))]},token)
        probe_det=F(0)
        if probe_reduced['rank']==len(a):
            probe_det=F(1)
            for op in probe_reduced['operations']:
                if op['kind']=='swap':probe_det=-probe_det
                if op['kind']=='scale':probe_det=checked(probe_det/canonical(op['factor']))
        determinant=canonical(left['determinant']);slope=checked(probe_det-determinant)
        singular_delta=checked(-determinant/slope) if slope else None
        rhs=tuple(parse_exact(v) for v in data['rhs']);x=apply(tuple(tuple(canonical(v) for v in row) for row in left['inverse']),rhs,token) if left['inverse'] is not None else None
        xp=apply(tuple(tuple(canonical(v) for v in row) for row in right['inverse']),rhs,token) if right['inverse'] is not None else None
        absolute=checked(vnorm(tuple(checked(y-z) for z,y in zip(x,xp)))) if x is not None and xp is not None else None
        relative=checked(absolute/vnorm(x)) if absolute is not None and vnorm(x) else None
        k=canonical(left['conditionInfinity']) if left['conditionInfinity'] else None
        ke=checked(k*eta) if k is not None and eta is not None else None
        bound=checked(ke/(1-ke)) if ke is not None and ke<1 and x is not None and vnorm(x) else None
        if bound is not None and relative is not None and relative>bound:raise ArithmeticError('Sensitivity bound verification failed.')
        result.update(right=right,row=r,column=c,delta=exact(delta),rhs=vector(rhs),originalSolution=vector(x),changedSolution=vector(xp),
            matrixRelativeChange=exact(eta) if eta is not None else None,absoluteSolutionChange=exact(absolute) if absolute is not None else None,
            relativeSolutionChange=exact(relative) if relative is not None else None,relativeBound=exact(bound) if bound is not None else None,
            singularDelta=exact(singular_delta) if singular_delta is not None else None,
            singularValue=exact(checked(a[r][c]+singular_delta)) if singular_delta is not None else None,alwaysSingular=not slope and not determinant)
    token.check()
    if json_size(result)>MAX_RESULT_WIRE_BYTES:raise ValueError('This study exceeds the result limit. Use simpler coefficients.')
    return result


def trend_point(a,rhs,token):
    """Use verified row reduction for samples; no inverse is constructed."""
    reduced=reduce_matrix({'task':'system','a':a,'b':rhs,'labels':[f'x{i+1}' for i in range(len(a))]},token)
    rank=reduced['rank'];det=F(0);solution=None
    if rank==len(a):
        det=F(1)
        for op in reduced['operations']:
            if op['kind']=='swap':det=-det
            if op['kind']=='scale':det=checked(det/canonical(op['factor']))
        solution=tuple(canonical(v) for v in reduced['particular'])
    return det,rank,solution


def trend(data,token):
    """One bounded job, exact point evidence and an analytic singular marker."""
    a=parsed(data['a']);r,c=data['row'],data['column'];lo=parse_exact(data['lower']);hi=parse_exact(data['upper'])
    if lo>=hi:raise ValueError('The lower change must be smaller than the upper change.')
    rhs=tuple(parse_exact(v) for v in data['rhs']);base_det,_,x=trend_point(a,rhs,token)
    samples=[]
    for i in range(21):
        token.check();delta=checked(lo+checked((hi-lo)*F(i,20)))
        changed=[list(row) for row in a];changed[r][c]=checked(changed[r][c]+delta)
        det,rank,xp=trend_point(changed,rhs,token)
        change=vnorm(tuple(checked(y-z) for z,y in zip(x,xp))) if x is not None and xp is not None else None
        samples.append({'delta':exact(delta),'determinant':exact(det),'rank':rank,'absoluteSolutionChange':exact(change) if change is not None else None})
    probe=[list(row) for row in a];probe[r][c]=checked(probe[r][c]+1)
    probe_det,_,_=trend_point(probe,rhs,token)
    slope=checked(probe_det-base_det)
    singular=checked(-base_det/slope) if slope else None
    result={'task':'trend','a':matrix(a),'rhs':vector(rhs),'row':r,'column':c,'lower':exact(lo),'upper':exact(hi),'samples':samples,'singularDelta':exact(singular) if singular is not None else None,'alwaysSingular':not slope and not base_det,'operations':[]}
    if json_size(result)>MAX_RESULT_WIRE_BYTES:raise ValueError('The trend exceeds the result budget.')
    return result
