import {describe,it,expect} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {MatrixEditor,parseMatrixBlock,resizeProblem} from '../components/MatrixEditor';
import {EditorHistory,gridDraft} from '../inputDraft';
import {defaults,parseSession} from '../persistence';
import {emptyStudyRecord} from '../notebook';
import {editableShare} from '../sharedSession';
import type {SharedSnapshot} from '../components/ShareWorkspace';

const p={a:[['1','2','3'],['4','5','6']],b:['7','8'],labels:['x','y','z']};
const session=()=>({format:'matrix-inverse-web',version:7,task:'reduction',problem:p,preferences:{...defaults,motionMode:'full'},position:{stage:1,cursor:0},exploration:{operations:[]},lessonId:null,input:gridDraft(p),study:emptyStudyRecord()});
describe('rectangular workspaces',()=>{
  it('round trips independent dimensions and full motion',()=>{const value=parseSession(JSON.stringify(session()));expect(value.problem).toEqual(p);expect(value.task).toBe('reduction');expect(value.preferences.motionMode).toBe('full');});
  it('preserves full motion with saved learner operations and retained rectangular input',()=>{const s=session();const value={...s,input:{...s.input,gridBackup:p},study:{...s.study,branches:[{id:'branch',name:'Try scaling',origin:0,operations:[{kind:'scale',target:0,source:null,factor:'2'}]}]}};const parsed=parseSession(JSON.stringify(value));expect(parsed.study?.branches).toHaveLength(1);expect(parsed.input?.gridBackup).toEqual(p);});
  it('retains strict rejection of ragged and mismatched imported dimensions',()=>{expect(()=>parseSession(JSON.stringify({...session(),problem:{...p,a:[['1','2'],['3']]}}))).toThrow();expect(()=>parseSession(JSON.stringify({...session(),problem:{...p,b:['1']}}))).toThrow();});
  it('recovers removed columns and B through undo and persisted history',()=>{const h=new EditorHistory({problem:p,input:gridDraft(p)});const small=resizeProblem(p,1,1);h.update({problem:small,input:gridDraft(small)});const restored=EditorHistory.restore(h.persistenceSnapshot(),{problem:small,input:gridDraft(small)});expect(restored.undo()?.problem).toEqual(p);expect(restored.redo()?.problem).toEqual(small);});
  it('adds dimensions without changing retained values',()=>{const next=resizeProblem(p,3,4);expect(next.a[0]).toEqual(['1','2','3','0']);expect(next.a[2]).toEqual(['0','0','0','0']);expect(next.b).toEqual(['7','8','0']);expect(next.labels).toEqual(['x','y','z','x4']);});
  it('parses spreadsheet, comma and space blocks without requiring square shape',()=>{expect(parseMatrixBlock('1\t2\t3\n4\t5\t6')).toEqual(p.a);expect(parseMatrixBlock('1/2, 3, 4')).toEqual([['1/2','3','4']]);expect(parseMatrixBlock('1 2\n3 4\n5 6')).toHaveLength(3);});
  it('rejects empty cells, ragged blocks and oversized paste',()=>{for(const text of ['', '\t1\t2','1\t2\t','1,2\t3','1,,2','1 2\n3',Array(21).fill('1').join(' ')])expect(()=>parseMatrixBlock(text)).toThrow();});
  it('offers shape guidance, independent controls and row selection',()=>{const html=renderToStaticMarkup(<MatrixEditor problem={p} onChange={()=>{}} onCommit={()=>{}} onSolve={()=>{}} onCancel={()=>{}} busy={false} locked={false} onTask={()=>{}}/>);expect(html).toContain('aria-label="Rows"');expect(html).toContain('aria-label="Columns"');expect(html).toContain('Row-reduce this matrix');expect(html).toContain('Select row 2');expect(html).toMatch(/disabled="">Find the inverse/);});
  it('imports a rectangular immutable snapshot without server metadata or private notes',()=>{const s={schema:2,task:'reduction',problem:{...p,generation:4},general:{},operation:null} as unknown as SharedSnapshot;const value=editableShare(s);expect(value.task).toBe('reduction');expect(value.problem).toEqual(p);expect(value.study?.notes).toBe('');});
});
