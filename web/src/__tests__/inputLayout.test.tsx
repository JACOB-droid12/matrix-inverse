import {describe,expect,it,vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {ProblemEditor,ProblemExamples} from '../components/ProblemEditor';
import {EquationEditor} from '../components/EquationEditor';
import {InputWorkspace} from '../components/InputWorkspace';
import type {useWorkspace} from '../useWorkspace';

const problem={a:[['2','1'],['1','3']],b:['5','7'],labels:['x','y']};
const noop=()=>undefined;
const editorProps={problem,onChange:noop,onSolve:noop,busy:false,onCancel:noop,error:null};

describe('input disclosure layout',()=>{
  it('keeps matrix entry, equation preview, solve, and keyboard paste recovery outside optional examples',()=>{
    const html=renderToStaticMarkup(<ProblemEditor {...editorProps} showExamples={false}/>);
    expect(html).not.toContain('A simple pair');
    expect(html).toContain('matrix-editor');
    expect(html).toContain('Equation preview');
    expect(html).toContain('Solve the system');
    expect(html).toContain('Paste a matrix');
    expect(html.indexOf('Solve the system')).toBeLessThan(html.indexOf('Paste a matrix'));
    expect(html).toContain('Accepted number formats');
    expect(renderToStaticMarkup(<ProblemEditor {...editorProps}/>)).toContain('A simple pair');
  });

  it('preserves preset history labels and commits while cloning each selected example',()=>{
    const onChange=vi.fn(),onCommit=vi.fn(),onApplied=vi.fn();
    const element=ProblemExamples({onChange,onCommit,onApplied});
    const first=element.props.children[0];
    first.props.onClick();
    expect(onChange).toHaveBeenCalledWith(problem,{label:'Load A simple pair'});
    expect(onCommit).toHaveBeenCalledOnce();
    expect(onApplied).toHaveBeenCalledOnce();
    const selected=onChange.mock.calls[0][0];
    selected.a[0][0]='999';
    first.props.onClick();
    expect(onChange.mock.calls[1][0].a[0][0]).toBe('2');
  });

  it('puts presets and the mounted random generator inside one closed Load example disclosure',()=>{
    const workspace={validation:{state:'ready',identity:'test',preview:{problem,variables:['x','y'],terms:[],revision:0},failure:null,retry:noop},problem,inputDraft:{mode:'grid',variables:['x','y'],source:'',labels:['x','y']},busy:false,pendingRecovery:null,reducedMotion:true,error:null,changeProblem:noop,commitEdit:noop,applyGenerated:noop,cancel:noop} as unknown as ReturnType<typeof useWorkspace>;
    const html=renderToStaticMarkup(<InputWorkspace workspace={workspace}/>);
    expect(html.match(/>Load example<\/summary>/g)).toHaveLength(1);
    const examples=html.slice(html.indexOf('<details class="input-example-disclosure"'),html.indexOf('<details class="input-tools-disclosure"'));
    expect(examples).not.toMatch(/^<details[^>]* open/);
    expect(examples).toContain('A simple pair');
    expect(examples).toContain('random-system-panel');
    expect(html).toContain('Input tools');
  });

  it('keeps manual order closed for valid input and opens it for a variable mismatch without rewriting source',()=>{
    const props={source:'2x+y=',variables:['x1','x2'],problem:null,pending:false,onSourceChange:noop,onVariablesChange:noop,onSolve:noop};
    const valid=renderToStaticMarkup(<EquationEditor {...props} error=""/>);
    expect(valid).toMatch(/<details class="equation-variable-order">/);
    const mismatch=renderToStaticMarkup(<EquationEditor {...props} error="Variable x is not in the declared column order."/>);
    expect(mismatch).toMatch(/<details class="equation-variable-order" open="">/);
    expect(mismatch).toContain('Review variable order');
    expect(mismatch).toContain('2x+y=');
    expect(mismatch).toContain('Review variables from equations');
    expect(mismatch).toContain('Apply variable order');
    expect(mismatch).toContain('Variable columns:');
    expect(mismatch).toContain('2x1 + x2 = 5');
  });
});
