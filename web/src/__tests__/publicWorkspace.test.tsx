import {describe,it,expect} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {defaults,parseSession} from '../persistence';
import {gridDraft} from '../inputDraft';
import {emptyStudyRecord} from '../notebook';
import {retainedInput} from '../retainedInputs';
import {StageRail} from '../components/StageRail';
import {WhyInverse} from '../components/WhyInverse';
import {editableShare} from '../sharedSession';
import type {SharedSnapshot} from '../components/ShareWorkspace';

const problem={a:[['2','1'],['1','3']],b:['5','7'],labels:['x','y']};
function session(){return {format:'matrix-inverse-web',version:6,task:'inverse',problem,preferences:defaults,position:{stage:1,cursor:0},exploration:{operations:[]},lessonId:null,input:gridDraft(problem),study:emptyStudyRecord()};}
describe('public workspace contracts',()=>{
  it('imports only allowlisted task inputs from a shared snapshot',()=>{const snapshot={task:'inverse',problem:{a:problem.a,labels:problem.labels,generation:8},result:null,operation:null,cursor:0} as unknown as SharedSnapshot;const copy=editableShare(snapshot);expect(copy.task).toBe('inverse');expect(copy.problem.b).toEqual(['','']);expect(copy.problem).not.toHaveProperty('generation');expect(copy.study?.notes).toBe('');});
  it('round trips an inverse session without confusing its retained B draft with its task',()=>{const parsed=parseSession(JSON.stringify(session()));expect(parsed.task).toBe('inverse');expect(parsed.problem.b).toEqual(['5','7']);});
  it('keeps older system sessions readable',()=>{const old=session();delete (old as Partial<typeof old>).task;old.version=5;expect(parseSession(JSON.stringify(old)).problem).toEqual(problem);});
  it('rejects unknown tasks and future session versions',()=>{expect(()=>parseSession(JSON.stringify({...session(),task:'other'}))).toThrow();expect(()=>parseSession(JSON.stringify({...session(),version:8}))).toThrow();});
  it('preserves an invalid matrix while opening and editing a separate equation draft',()=>{const invalid={...problem,a:[['1/0','1'],['1','3']]};const equations=retainedInput('equations',gridDraft(problem),invalid);const grid=retainedInput('grid',{...equations.input,source:'2*x+y=9\nx+3*y=7'},problem);expect(grid.problem.a[0][0]).toBe('1/0');expect(grid.input.equationBackup?.source).toContain('=9');const parsed=parseSession(JSON.stringify({...session(),problem:grid.problem,input:grid.input}));expect(parsed.input?.gridBackup?.a[0][0]).toBe('1/0');});
  it('rejects malformed retained inputs',()=>{expect(()=>parseSession(JSON.stringify({...session(),input:{...gridDraft(problem),gridBackup:{a:[]}}}))).toThrow();});
  it('labels inverse stages correctly and makes no completion claim from navigation',()=>{const html=renderToStaticMarkup(<StageRail stage={3} onChange={()=>{}} hasResult canSolve inverseOnly/>);expect(html).toContain('Enter matrix');expect(html).toContain('Inverse &amp; check');expect(html).not.toContain('aria-label="complete"');});
  it('offers reversible-operation reasoning without a generated explanation service',()=>{const html=renderToStaticMarkup(<WhyInverse/>);expect(html).toContain('Multiplying by zero loses information');expect(html).toContain('different input vectors');expect(html).toContain('Why does this work?');});
});
