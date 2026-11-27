import {describe,it,expect,vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {parseSession,defaults,initialProblem} from '../persistence';
import {gridDraft} from '../inputDraft';
import {emptyStudyRecord} from '../notebook';
import type {WebSession} from '../contracts';
import {validateRecipes,ensureEditable,compactExactInput} from '../investigations';
import type {InvestigationRecipe} from '../investigations';
import {inputIdentity} from '../useValidatedInput';
import {createMemoryRecentSessionAdapter,createRecentSessionRepository} from '../recentSessions';
import {MethodTrace} from '../components/studies/MethodTrace';
import {CompositionJourney} from '../components/studies/Geometry';
import type {Evidence} from '../components/studies/types';

const recipe=():InvestigationRecipe=>({id:'one',name:'Sensitivity experiment',task:'sensitivity',problem:structuredClone(initialProblem),other:'0 -1\n1 0',vector:['2','3'],row:1,column:1,delta:'-1/7',rhs:'8\n9'});
const session=():WebSession=>({format:'matrix-inverse-web',version:8,investigations:[recipe()],task:'system',problem:structuredClone(initialProblem),preferences:defaults,position:{stage:1,cursor:0},exploration:{operations:[]},lessonId:null,input:gridDraft(initialProblem),study:emptyStudyRecord()});

describe('versioned investigation persistence',()=>{
  it('round trips all setup parameters without any trusted result',()=>{const parsed=parseSession(JSON.stringify(session()));expect(parsed.investigations).toEqual([recipe()]);expect(JSON.stringify(parsed)).not.toContain('jobId');});
  it('compacts scientific representations without changing exact digits',()=>{expect(compactExactInput('1'+'0'.repeat(300))).toBe('1e300');expect(compactExactInput('3/1'+'0'.repeat(300))).toBe('3e-300');expect(compactExactInput('123')).toBe('123');});
  it('keeps version 7 imports compatible',()=>{const old={...session(),version:7};delete old.investigations;expect(parseSession(JSON.stringify(old)).version).toBe(7);});
  it('rejects extra results, invalid dimensions and duplicate recipe IDs',()=>{
    for(const recipes of [[{...recipe(),result:{inverse:[['99']]}}],[{...recipe(),row:20}],[recipe(),recipe()],[{...recipe(),problem:{...initialProblem,a:[['1'],['2','3']]}}]])expect(()=>validateRecipes(recipes)).toThrow();
  });
  it('bounds recipe count and total session size without truncating data',()=>{
    expect(()=>validateRecipes(Array.from({length:11},(_,i)=>({...recipe(),id:String(i)})))).toThrow('10');
    const big=session();big.investigations=Array.from({length:10},(_,i)=>({...recipe(),id:String(i),other:'0'.repeat(65536)}));expect(()=>parseSession(JSON.stringify(big))).toThrow('512 KB');
  });
  it('prevents inserting uneditable generated values while preserving exact evidence',()=>{expect(()=>ensureEditable({...initialProblem,a:[['1'.repeat(257)]]})).toThrow('256');expect(ensureEditable(initialProblem)).toEqual(initialProblem);});
});

describe('active input identity',()=>{
  it('tracks equation drafts before they commit to a matrix',()=>{
    const draft={...gridDraft(initialProblem),mode:'equations' as const,source:'x1 = 1\nx2 = 2'};
    expect(inputIdentity('system',draft,initialProblem)).not.toBe(inputIdentity('system',{...draft,source:'x1 = 3\nx2 = 4'},initialProblem));
    expect(inputIdentity('system',draft,initialProblem)).toBe(inputIdentity('system',draft,{...initialProblem,a:[['99','1'],['1','3']]}));
    expect(inputIdentity('inverse',draft,initialProblem)).not.toBe(inputIdentity('inverse',draft,{...initialProblem,a:[['99','1'],['1','3']]}));
  });
});

describe('recoverable workspace removal',()=>{
  it('persists checkpoint purpose separately from its editable name',async()=>{const repo=createRecentSessionRepository(createMemoryRecentSessionAdapter());const saved=await repo.save(session(),undefined,undefined,'checkpoint');expect(saved.kind).toBe('checkpoint');await repo.save({...session(),study:{...emptyStudyRecord(),name:'Renamed'}},saved.id,saved.revision);expect((await repo.list())[0].kind).toBe('checkpoint');});
  it('restores all versions and recipes and rejects writes through a removed identity',async()=>{
    const repo=createRecentSessionRepository(createMemoryRecentSessionAdapter());const first=await repo.save(session());
    const next=await repo.save({...session(),study:{...emptyStudyRecord(),name:'New name'}},first.id,first.revision);
    await repo.remove(first.id);expect(await repo.list()).toHaveLength(0);expect(await repo.trash()).toHaveLength(1);
    await expect(repo.get(first.id)).rejects.toThrow();await expect(repo.save(session(),first.id,next.revision)).rejects.toThrow();
    await repo.restoreRemoved(first.id);expect((await repo.get(first.id)).investigations).toEqual([recipe()]);expect((await repo.list())[0].revisions).toHaveLength(2);
  });
  it('bounds trash separately from the saved library and expires recovery',async()=>{
    const repo=createRecentSessionRepository(createMemoryRecentSessionAdapter());
    for(let i=0;i<12;i++){const saved=await repo.save(session());await repo.remove(saved.id);}
    expect(await repo.trash()).toHaveLength(10);
    vi.useFakeTimers();try{vi.setSystemTime(Date.now()+8*24*60*60*1000);expect(await repo.trash()).toHaveLength(0);}finally{vi.useRealTimers();}
  });
});

describe('truthful mathematical presentation',()=>{
  it('does not promise an inverse endpoint for a singular trace',()=>{
    const data={jobId:'x',left:{inverse:null,initial:[['1','0','1','0'],['0','0','0','1']]},traceCount:0} as Extract<Evidence,{task:'method'}>;
    const html=renderToStaticMarkup(<MethodTrace data={data} reducedMotion/>);
    expect(html).toContain('why A cannot reduce to I');expect(html).not.toContain('→ [I | A⁻¹]');
  });
  it('provides vector geometry and a static chain alongside playback',()=>{
    const a=[['1','0'],['0','1']];const data={task:'composition',jobId:'x',left:{a},right:{a},ba:a,ab:a,chainAB:[['1','1'],['1','1'],['1','1']],chainBA:[['1','1'],['1','1'],['1','1']],undo:null} as Extract<Evidence,{task:'composition'}>;
    const html=renderToStaticMarkup(<CompositionJourney data={data} reducedMotion/>);expect(html).toContain('Composition playback speed');expect(html).toContain('vector image');expect(html).toContain('Static endpoint comparison');
  });
});
