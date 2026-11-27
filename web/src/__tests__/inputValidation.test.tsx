import {afterEach,describe,expect,it,vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {parseEquations,previewGrid} from '../inputApi';
import {equationErrorSelection,inputFailure} from '../inputValidation';
import {equationSource} from '../inputDraft';
import {ProblemEditor} from '../components/ProblemEditor';
import {EquationEditor} from '../components/EquationEditor';

const problem={a:[['2','1'],['1','3']],b:['5','7'],labels:['x','y']};
const noop=()=>undefined;
afterEach(()=>{vi.unstubAllGlobals();vi.useRealTimers();vi.restoreAllMocks();});

describe('input validation resilience',()=>{
  it('accepts rectangular previews with one variable per column',async()=>{
    const p={a:[['1','2','3']],b:['4'],labels:['x','y','z']};
    const payload={problem:p,revision:5,variables:['x','y','z'],terms:[]};
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(payload))));
    expect(await previewGrid(p,5,new AbortController().signal)).toEqual(payload);
  });
  it('accepts term locations in the augmented constant column returned by the parser',async()=>{
    const payload={problem,revision:2,variables:['x','y'],terms:[{row:0,column:2,start:7,end:8,line:1}]};
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(payload))));
    expect(await parseEquations('2x+y=5\nx+3y=7',['x','y'],2,new AbortController().signal)).toEqual(payload);
  });
  it('converts padded signed grid values without adding an invalid second unary sign',()=>{
    const raw={a:[[' +.5 ',' -3/4 '],['1.2e-3','+2']],b:[' 9/2 ',' +7 '],labels:['x','y']};
    expect(equationSource(raw)).toBe('.5*x -3/4*y = 9/2\n1.2e-3*x +2*y = +7');
    expect(raw.a[0][0]).toBe(' +.5 ');
  });
  it('retains the exact cell location from a rejected preview without replacing raw input',async()=>{
    const bad={...problem,a:[['abc','1'],['1','3']]};
    const detail={code:'invalid_input',message:'A row 1, column 1: Expected a number.',field:'a',row:0,column:0};
    const fetchMock=vi.fn(async(_path:string,_options:RequestInit)=>new Response(JSON.stringify({error:detail}),{status:422}));
    vi.stubGlobal('fetch',fetchMock);
    await expect(previewGrid(bad,3,new AbortController().signal)).rejects.toMatchObject({detail});
    expect(JSON.parse(fetchMock.mock.calls[0][1]?.body as string)).toEqual({problem:bad,revision:3});
    expect(bad.a[0][0]).toBe('abc');
  });

  it.each([null,{}, {problem,variables:['x','y'],terms:[],revision:99}])('rejects an incomplete or wrong-revision successful response: %j',async payload=>{
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(payload))));
    await expect(previewGrid(problem,4,new AbortController().signal)).rejects.toMatchObject({detail:{code:'invalid_response'}});
  });

  it('gives a recoverable service message for a disconnected request',async()=>{
    vi.stubGlobal('fetch',vi.fn(async()=>{throw new TypeError('Failed to fetch');}));
    await expect(previewGrid(problem,1,new AbortController().signal)).rejects.toMatchObject({detail:{code:'input_unavailable',message:expect.stringContaining('retry validation')}});
  });

  it('bounds a stalled request and removes the caller abort listener',async()=>{
    vi.useFakeTimers();
    vi.stubGlobal('fetch',vi.fn((_path,options:RequestInit)=>new Promise((_resolve,reject)=>{
      options.signal?.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')),{once:true});
    })));
    const controller=new AbortController(),remove=vi.spyOn(controller.signal,'removeEventListener');
    const expectation=expect(previewGrid(problem,1,controller.signal)).rejects.toMatchObject({detail:{code:'input_timeout'}});
    await vi.advanceTimersByTimeAsync(10_000);
    await expectation;
    expect(remove).toHaveBeenCalledWith('abort',expect.any(Function));
    expect(vi.getTimerCount()).toBe(0);
  });

  it('treats editing cancellation as cancellation rather than an error',async()=>{
    vi.stubGlobal('fetch',vi.fn((_path,options:RequestInit)=>new Promise((_resolve,reject)=>{
      options.signal?.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')),{once:true});
    })));
    const controller=new AbortController(),promise=previewGrid(problem,1,controller.signal);
    controller.abort();
    await expect(promise).rejects.toMatchObject({name:'AbortError'});
  });

  it('preserves equation line/span metadata and maps code points to textarea UTF-16 positions',async()=>{
    const detail={code:'invalid_equation',message:'Unsupported term.',line:2,start:5,end:8,reason:'syntax'};
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({error:detail}),{status:422})));
    try{await parseEquations('😀=0\nxyz=1',['x','y'],2,new AbortController().signal);}catch(e){expect(inputFailure(e)).toEqual(detail);}
    expect(equationErrorSelection('😀=0\nxyz=1',detail)).toEqual([6,9]);
    expect(equationErrorSelection('x=1\r\ny=2',{code:'invalid_equation',message:'Invalid line',line:2})).toEqual([5,8]);
  });
});

describe('accessible diagnostics and recovery',()=>{
  it('bounds gutter rendering for a maximum-length draft with tens of thousands of lines',()=>{
    const html=renderToStaticMarkup(<EquationEditor source={'\n'.repeat(65_536)} variables={['x']} problem={null} pending={false} error="Enter an equation."
      onSourceChange={noop} onVariablesChange={noop} onSolve={noop}/>);
    const gutter=html.slice(html.indexOf('equation-editor-gutter'),html.indexOf('<textarea'));
    expect((gutter.match(/<span>/g)??[]).length).toBeLessThanOrEqual(120);
    expect(html).toContain('65');
  });
  it('marks only the reported coefficient and links its inline diagnostic',()=>{
    const html=renderToStaticMarkup(<ProblemEditor problem={problem} onChange={noop} onSolve={noop} busy={false} onCancel={noop} error={null}
      validationError={{code:'invalid_input',message:'A row 2, column 1: Expected a number.',field:'a',row:1,column:0}}/>);
    expect(html.match(/aria-invalid="true"/g)).toHaveLength(1);
    expect(html).toMatch(/id="entry-a-1-0"[^>]*aria-invalid="true"[^>]*aria-describedby="[^"]*input-error"/);
    expect(html).toContain('role="alert"');
  });

  it('keeps equation calculation failures retryable and offers cancellation while busy',()=>{
    const props={source:'2x+y=5\nx+3y=7',variables:['x','y'],problem,pending:false,error:'',onSourceChange:noop,onVariablesChange:noop,onSolve:noop};
    const failed=renderToStaticMarkup(<EquationEditor {...props} calculationError="Service returned 503."/>);
    expect(failed).toContain('Service returned 503.');
    expect(failed).not.toMatch(/equation-editor-solve" disabled/);
    const busy=renderToStaticMarkup(<EquationEditor {...props} disabled busy onCancel={noop}/>);
    expect(busy).toContain('Cancel calculation');
    expect(busy).not.toMatch(/equation-editor-solve" disabled/);
  });

  it('provides a deliberate error-location action without discarding the raw equation source',()=>{
    const html=renderToStaticMarkup(<EquationEditor source="x*y=1" variables={['x']} problem={null} pending={false} error="Variable products are nonlinear."
      errorDetail={{code:'invalid_equation',message:'Variable products are nonlinear.',line:1,start:0,end:3}}
      onSourceChange={noop} onVariablesChange={noop} onSolve={noop}/>);
    expect(html).toContain('Line 1:');
    expect(html).toContain('Go to error on line 1');
    expect(html).toContain('x*y=1');
  });
});
