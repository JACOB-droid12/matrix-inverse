import type {SharedSnapshot} from './components/ShareWorkspace';
import {parseSession,defaults} from './persistence';
import {emptyStudyRecord} from './notebook';
export function editableShare(snapshot:SharedSnapshot){
  const problem={a:snapshot.problem.a,b:snapshot.problem.b??snapshot.problem.a.map(()=>''),labels:snapshot.problem.labels};
  return parseSession(JSON.stringify({format:'matrix-inverse-web',version:7,task:snapshot.task,problem,preferences:defaults,position:{stage:1,cursor:0},exploration:{operations:[]},lessonId:null,input:{mode:'grid',source:'',variables:problem.labels.map((_,i)=>`x${i+1}`),labels:problem.labels,recipe:null},study:emptyStudyRecord()}));
}
