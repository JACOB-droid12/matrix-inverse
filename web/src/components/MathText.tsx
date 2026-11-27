import { memo } from 'react';
import katex from 'katex';
import { exactValueToTex, literalMathText } from '../mathFormatting';
import './MathText.css';

// Bounded shared cache avoids parsing the same zero, one or fraction hundreds of times.
const renderedMath=new Map<string,string>();let cachedCharacters=0;
const CACHE_CHARACTERS=512*1024;
interface MathTextProps { tex: string; display?: boolean; }

function MathTextView({ tex, display = false }: MathTextProps) {
  let html: string | null = null;
  try {
    const key=`${display?'display':'inline'}:${tex}`;
    html=renderedMath.get(key)??null;
    if(html){renderedMath.delete(key);renderedMath.set(key,html);}
    else {html = katex.renderToString(tex, {
      displayMode: display,
      output: 'htmlAndMathml',
      trust: false,
      maxExpand: 100,
      maxSize: 10,
      throwOnError: true,
      strict: 'error',
    });
      if(html.length<=65536){renderedMath.set(key,html);cachedCharacters+=html.length;while(renderedMath.size>256||cachedCharacters>CACHE_CHARACTERS){const oldest=renderedMath.keys().next().value!;cachedCharacters-=renderedMath.get(oldest)!.length;renderedMath.delete(oldest);}}
    }
  } catch {
    // Keep broken or unsupported TeX visible as inert text instead of hiding it.
  }

  return html
    ? <span className={`math-text${display ? ' math-text-display' : ''}`} dangerouslySetInnerHTML={{ __html: html }} />
    : <span className={`math-text math-text-fallback${display ? ' math-text-display' : ''}`} dir="auto">{tex}</span>;
}

export const MathText = memo(MathTextView);
MathText.displayName = 'MathText';

export const MathValue = memo(function MathValue({ value }: { value: string }) {
  const tex = exactValueToTex(value);
  return <MathText tex={tex ?? literalMathText(value)} />;
});
MathValue.displayName = 'MathValue';
