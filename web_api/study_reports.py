"""Readable learning reports from verified, immutable job evidence."""

def study_report(r, operations=()):
    names={'comparison':'Compare matrices','composition':'Compose transformations','invertibility':'Explore invertibility','method':'Compare 2 × 2 methods','sensitivity':'Change one coefficient','trend':'Sensitivity trend'}
    lines=['Matrix Inverse — '+names[r['task']], 'All numerical evidence below is exact unless a plotted approximation is explicitly identified.']
    def block(name, a):
        if a is None:return
        lines.extend(['',name]+[f"R{i}: [ "+' '.join(row)+' ]' for i,row in enumerate(a,1)])
    def facts(name, a):
        block(name,a['a'])
        lines.extend([f"Shape: {a['rows']} × {a['columns']}",f"Rank: {a['rank']}", 'Determinant: '+(a['determinant'] if a['determinant'] is not None else 'requires square A'), 'Inverse: '+('verified on both sides' if a['inverse'] else 'no standard two-sided inverse')])
        block(name+' inverse',a['inverse']);block(name+' RREF',a['rref'])
        lines.extend(['Pivot columns: '+str([c+1 for c in a['pivotColumns']]),'Free columns: '+str([c+1 for c in a['freeColumns']])])
        if a['nullspace']:block('Nullspace basis (each vector satisfies Av = 0)',a['nullspace'])
        else:lines.append('Nullspace: only the zero vector.')
    if r['task']=='trend':
        block('Original A',r['a']);lines+=['Fixed B: '+', '.join(r['rhs']),f"Coefficient: R{r['row']+1}, C{r['column']+1}", 'Analytic singular change: '+str(r['singularDelta']), 'Change | determinant | rank | absolute solution change']
        lines += [' | '.join(str(p[k]) if p[k] is not None else 'undefined' for k in ('delta','determinant','rank','absoluteSolutionChange')) for p in r['samples']]
    else:
        facts('A',r['left'])
        if r.get('right'):facts('C' if r['task']=='comparison' else 'B' if r['task']=='composition' else 'Changed A',r['right'])
        if r['task']=='comparison':
            lines+=['Conclusion: '+('matching shapes allow entry-by-entry subtraction.' if r['sameShape'] else 'shapes differ; subtraction is not defined.')];block('C − A',r['difference'])
        elif r['task']=='composition':
            lines+=['Conclusion: '+('the two transformations commute.' if r['commute'] else 'the order changes the transformation.')]
            block('BA: apply A then B',r['ba']);block('AB: apply B then A',r['ab'])
            block('v → Av → BAv (one vector per line)',r['chainAB']);block('v → Bv → ABv',r['chainBA'])
            if r['undo']:
                lines+=['Undo B first, then A: (BA)⁻¹ = A⁻¹B⁻¹.'];block('Undo vectors',r['undo']);block('Verified inverse of BA',r['inverseProduct'])
            else:lines+=['No unique undo: at least one transformation is singular.']
        elif r['task']=='method':
            lines += [f"ad = {r['ad']}; bc = {r['bc']}; determinant = {r['determinant']}",'The direct inverse formula requires det(A) ≠ 0.']
            block('Adjugate',r['adjugate']);block('Adjugate divided by determinant',r['direct'])
            lines+=['Conclusion: '+('the direct formula and Gauss–Jordan give the same verified inverse.' if r['direct'] else 'A is singular and cannot reduce to I; there is no inverse.')]
        elif r['task']=='sensitivity':
            lines += [f"Coefficient R{r['row']+1}, C{r['column']+1}; change: {r['delta']}",'Fixed B: '+', '.join(r['rhs'])]
            for label,key in [('Original solution','originalSolution'),('Changed solution','changedSolution')]:lines+=[label+': '+(', '.join(r[key]) if r[key] is not None else 'no inverse-based unique solution')]
            for label,value in [('κ∞(A)',r['left']['conditionInfinity']),('Relative matrix change η',r['matrixRelativeChange']),('Absolute solution change',r['absoluteSolutionChange']),('Relative solution change',r['relativeSolutionChange']),('Relative perturbation bound',r['relativeBound']),('Singular coefficient value',r['singularValue'])]:lines+=[label+': '+(value if value is not None else 'undefined / prerequisites not met')]
            lines+=['The infinity matrix norm is the maximum absolute row sum. The vector norm is the maximum absolute coordinate. κ∞(A) = ‖A‖∞ ‖A⁻¹‖∞. The relative bound requires a nonzero original solution and κ∞(A)η < 1. A small determinant alone does not establish ill-conditioning.']
        elif r['task']=='invertibility':
            lines+=['Conclusion: '+('A has full rank and a verified inverse.' if r['left']['inverse'] else 'A has no standard two-sided inverse.')]
    if operations:
        lines+=['','Appendix: recorded Gauss–Jordan operations']
        for op in operations:
            block(op['description'].replace('←',' gets ').replace('↔',' swaps with ')+' — after',op['after'])
    return '\n'.join(lines)+'\n'
