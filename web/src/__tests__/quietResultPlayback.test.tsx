import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import type { InverseResult } from '../contracts';
import { ResultPanel } from '../components/ResultPanel';
import { PlaybackControls } from '../components/PlaybackControls';

const result: InverseResult = {jobId:'quiet-layout',generation:1,status:'invertible',size:1,labels:['x'],a:[['2']],b:['1'],initial:[['2','1']],final:[['1','1/2']],inverse:[['1/2']],solution:['1/2'],product:['1'],aInverse:[['1']],inverseA:[['1']],boundaries:[{phase:'verified',index:1}],traceCount:1,failureReason:null,failedPivotColumn:null};
const renderResult = (value: InverseResult) => renderToStaticMarkup(<ResultPanel result={value} classification={null} onClassify={()=>undefined} classifying={false} actions={<button>Copy answer</button>} />);

describe('quiet result and playback safety', () => {
  it('shows verification only when completed evidence exists', () => {
    expect(renderResult(result)).toContain('AX = B is verified exactly.');
    for (const value of [{...result,product:null},{...result,boundaries:[]},{...result,product:[]}]) {
      const html=renderResult(value);
      expect(html).toContain('Exact verification is unavailable for this result.');
      expect(html).not.toContain('AX = B is verified exactly.');
    }
  });
  it('keeps the actions by the answer and exact working mounted in a closed disclosure', () => {
    const html=renderResult(result);
    expect(html.indexOf('Copy answer')).toBeLessThan(html.indexOf('Show working'));
    expect(html).toContain('<details class="result-working-disclosure"><summary>Show working</summary>');
    expect(html).toContain('Inspect exact products');
    expect(html).toContain('All row calculations');
    expect(html).toContain('Proof: A⁻¹ A = I');
    expect(html).toContain('katex-mathml');
  });
  it('retains resume at the last cursor and endpoint controls inside playback options', () => {
    const noop=()=>undefined;
    const html=renderToStaticMarkup(<PlaybackControls cursor={1} total={1} playing={false} onPlay={noop} onPause={noop} onSeek={noop} speed={1} onSpeed={noop} readingPause={1} onReadingPause={noop} loading={false} canResume onReplay={noop} onEnd={noop}/>);
    expect(html).toContain('<span>Resume</span>');
    expect(html).toContain('<details class="playback-options-disclosure"><summary>Playback options</summary>');
    expect(html.indexOf('Playback options')).toBeLessThan(html.indexOf('>Back to start</button>'));
    expect(html).toContain('aria-label="Choose operation step"');
    expect(html).toContain('aria-label="Speed"');
    expect(html).toContain('aria-label="Reading pause"');
  });
});
