import { describe, expect, it } from 'vitest';
import type { Classification } from '../contracts';
import { solutionFamily } from '../solutionFamily';

const family = (particular: string[], basis: string[][], freeColumns: number[]): Classification => ({
  kind:'infinite',coefficientRank:particular.length-freeColumns.length,augmentedRank:particular.length-freeColumns.length,
  particular,basis,freeColumns,contradiction:null,
});

describe('exact solution family presentation',()=>{
  it('combines a particular solution and basis without rounding fractions',()=>{
    expect(solutionFamily(family(['5/2','0'],[['-1/2','1']],[1]),['x','y'])).toEqual({
      parameters:['t'],equations:[{label:'x',expression:'5/2 − (1/2)t'},{label:'y',expression:'t'}],
    });
  });
  it('handles independent parameters, zero terms, signs and fixed variables',()=>{
    const result=solutionFamily(family(['-3/7','0','0','9'],[['1','1','0','0'],['-2/3','0','1','0']],[1,2]),['a','b','c','d']);
    expect(result.parameters).toEqual(['t1','t2']);
    expect(result.equations.map(e=>e.expression)).toEqual(['-3/7 + t1 − (2/3)t2','t1','t2','9']);
  });
  it('keeps very large exact coefficients intact and avoids parameter/variable name collisions',()=>{
    const exact='123456789012345678901234567890/7';
    const result=solutionFamily(family(['0','0'],[[exact,'1']],[1]),['t','parameter_t']);
    expect(result.parameters).toEqual(['parameter_parameter_t']);
    expect(result.equations[0].expression).toBe(`(${exact})parameter_parameter_t`);
  });
  it('represents an all-zero unconstrained system with one parameter per variable',()=>{
    const result=solutionFamily(family(['0','0'],[['1','0'],['0','1']],[0,1]),['x','y']);
    expect(result.equations.map(e=>e.expression)).toEqual(['t1','t2']);
  });
});
