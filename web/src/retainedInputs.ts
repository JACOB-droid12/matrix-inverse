import type {InputDraft,Problem} from './contracts';
import {equationSource,variablesFor} from './inputDraft';
export function retainedInput(mode:'grid'|'equations',input:InputDraft,problem:Problem):{input:InputDraft;problem:Problem}{
  if(mode==='equations'){
    const backup=input.equationBackup;
    return {problem,input:{...input,gridBackup:structuredClone(problem),mode,source:backup?.source??input.source,variables:backup?.variables??input.variables,labels:backup?.labels??input.labels}};
  }
  return {problem:structuredClone(input.gridBackup??problem),input:{...input,mode,equationBackup:{source:input.source,variables:[...input.variables],labels:[...(input.labels??input.variables)]}}};
}
export function convertedInput(mode:'grid'|'equations',input:InputDraft,problem:Problem):InputDraft{
  if((mode==='grid'&&input.gridBackup)||(mode==='equations'&&input.equationBackup))return retainedInput(mode,input,problem).input;
  return {...input,mode,variables:variablesFor(problem),labels:[...problem.labels],source:mode==='equations'?equationSource(problem):input.source};
}
