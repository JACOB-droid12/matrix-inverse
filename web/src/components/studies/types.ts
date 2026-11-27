import type {Matrix} from '../../contracts';
export type Study='comparison'|'composition'|'invertibility'|'method'|'sensitivity';
export interface Analysis {a:Matrix;rows:number;columns:number;square:boolean;rank:number;determinant:string|null;inverse:Matrix|null;rref:Matrix;pivotColumns:number[];freeColumns:number[];nullspace:Matrix;fullRowRank:boolean;fullColumnRank:boolean;normInfinity:string;conditionInfinity:string|null;initial?:Matrix;traceCount?:number;}
interface EvidenceFields {jobId:string;a:Matrix;left:Analysis;}

export type Evidence = EvidenceFields & (
  | {task:'comparison';right:Analysis;sameShape:boolean;difference:Matrix|null}
  | {task:'composition';right:Analysis;ba:Matrix;ab:Matrix;commute:boolean;chainAB:string[][];chainBA:string[][];undo:string[][]|null;inverseProduct:Matrix|null}
  | {task:'invertibility'}
  | {task:'method';ad:string;bc:string;determinant:string;adjugate:Matrix;direct:Matrix|null;traceCount:number}
  | {task:'sensitivity';right:Analysis;row:number;column:number;delta:string;rhs:string[];originalSolution:string[]|null;changedSolution:string[]|null;matrixRelativeChange:string|null;absoluteSolutionChange:string|null;relativeSolutionChange:string|null;relativeBound:string|null;singularDelta:string|null;singularValue:string|null;alwaysSingular:boolean}
);
