import { describe, expect, it } from 'vitest';
import { escapeTexText, exactValueToTex, literalMathText } from '../mathFormatting';

describe('exact mathematical string formatting', () => {
  it('formats signed rational values without floating-point conversion', () => {
    expect(exactValueToTex('-900719925474099312345/7')).toBe('-\\frac{900719925474099312345}{7}');
    expect(exactValueToTex('2/-3')).toBe('-\\frac{2}{3}');
    expect(exactValueToTex('-2/-3')).toBe('\\frac{2}{3}');
  });

  it('preserves decimal spelling and formats scientific notation structurally', () => {
    expect(exactValueToTex('-.500')).toBe('-.500');
    expect(exactValueToTex('6.02e+23')).toBe('6.02\\times 10^{23}');
    expect(exactValueToTex('1e-8')).toBe('1\\times 10^{-8}');
  });

  it('rejects zero denominators and malformed values for inert fallback', () => {
    expect(exactValueToTex('1/0')).toBeNull();
    expect(exactValueToTex('2x')).toBeNull();
    expect(literalMathText('<script>&_x</script>')).toBe('\\text{<script>\\&\\_x</script>}');
  });

  it('escapes TeX syntax in custom labels', () => {
    expect(escapeTexText('a_b%{c}')).toBe('a\\_b\\%\\{c\\}');
  });
});
