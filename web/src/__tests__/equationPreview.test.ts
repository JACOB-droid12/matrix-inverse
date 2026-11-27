import { describe, expect, it } from 'vitest';
import { equationRows } from '../components/EquationPreview';

describe('equationRows', () => {
  it('shows exact scalar text, signs, zero, and literal Unicode labels', () => {
    expect(equationRows({
      a: [['1', '-3/4', '0']], b: ['2/7'], labels: ['λ', 'y₂', 'third'],
    })).toEqual(['λ − (3/4)·y₂ + 0·third = 2/7']);
  });

  it('marks blank and invalid entries without normalizing their raw text', () => {
    expect(equationRows({
      a: [['', 'wat']], b: ['  nope  '], labels: ['x', '未知'],
    })).toEqual(['[blank]·x + [invalid: wat]·未知 = [invalid:   nope  ]']);
  });

  it('keeps signed first coefficients and exact decimal strings', () => {
    expect(equationRows({
      a: [['-1', '0.125']], b: ['-0.50'], labels: ['a', 'b'],
    })).toEqual(['−a + 0.125·b = −0.50']);
  });

  it('does not mistake fractional decimals for a unit coefficient', () => {
    expect(equationRows({ a: [['.1', '.01', '-.1']], b: ['0'], labels: ['x', 'y', 'z'] }))
      .toEqual(['.1·x + .01·y − .1·z = 0']);
  });
});
