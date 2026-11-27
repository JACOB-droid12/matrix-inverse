/** Convert literal text to a TeX text node without treating it as TeX syntax. */
export function escapeTexText(value: string): string {
  return value.replace(/[\\{}#$%&_~^]/g, character => {
    const escaped: Record<string, string> = {
      '\\': '\\textbackslash{}', '{': '\\{', '}': '\\}', '#': '\\#',
      '$': '\\$', '%': '\\%', '&': '\\&', '_': '\\_', '~': '\\textasciitilde{}', '^': '\\textasciicircum{}',
    };
    return escaped[character] ?? character;
  });
}

const integer = '\\d+';
const signedInteger = `[+-]?${integer}`;
const rationalPattern = new RegExp(`^(${signedInteger})\\s*\\/\\s*(${signedInteger})$`);
const decimalPattern = /^[+-]?(?:(?:\d+(?:\.\d*)?)|(?:\.\d+))(?:[eE][+-]?\d+)?$/;

/**
 * Format a canonical scalar token for display. This is string-only: in
 * particular, rational numerators and denominators never pass through Number.
 * Invalid draft values are returned as escaped literal text by the caller.
 */
export function exactValueToTex(value: string): string | null {
  const source = value.trim().replace(/[−–]/g, '-');
  const rational = rationalPattern.exec(source);
  if (rational) {
    const [, rawNumerator, rawDenominator] = rational;
    if (/^[+-]?0+$/.test(rawDenominator)) return null;
    const negative = rawNumerator.startsWith('-') !== rawDenominator.startsWith('-');
    const numerator = rawNumerator.replace(/^[+-]/, '');
    const denominator = rawDenominator.replace(/^[+-]/, '');
    return `${negative ? '-' : ''}\\frac{${numerator}}{${denominator}}`;
  }
  if (!decimalPattern.test(source)) return null;
  const normalized = source.replace(/^-/, '-').replace(/^\+/, '').replace(/e/i, 'e');
  const scientific = /^([+-]?(?:\d+(?:\.\d*)?|\.\d+))e([+-]?\d+)$/.exec(normalized);
  if (scientific) {
    const [, coefficient, exponent] = scientific;
    return `${coefficient}\\times 10^{${exponent.replace(/^\+/, '')}}`;
  }
  return normalized;
}

/** Display arbitrary literal text in math without allowing it to add commands. */
export function literalMathText(value: string): string {
  return `\\text{${escapeTexText(value)}}`;
}

/** Typeset only supported variable spellings as math; keep arbitrary labels literal. */
export function variableLabelToTex(value: string): string {
  if (value === 'x' || value === 'y' || value === 'z') return value;
  const canonical = /^x([1-9]|1\d|20)$/.exec(value);
  if (canonical) return `x_{${canonical[1]}}`;
  const unicode = /^x([₀₁₂₃₄₅₆₇₈₉]+)$/.exec(value);
  if (unicode) {
    const digits = unicode[1].replace(/[₀₁₂₃₄₅₆₇₈₉]/g, character => String('₀₁₂₃₄₅₆₇₈₉'.indexOf(character)));
    return `x_{${digits}}`;
  }
  return literalMathText(value);
}
