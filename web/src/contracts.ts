export type Matrix = string[][];
export type WorkspaceTask = 'inverse' | 'system' | 'reduction';
export type Display = 'fraction' | 'decimal';
export interface Problem { a: Matrix; b: string[]; labels: string[]; }
export interface SolveRequest extends Problem { generation: number; }
export interface ApiError { code: string; message: string; row?: number; column?: number; field?: 'a'|'b'|'labels'; }
export interface JobStatus { id: string; generation: number; state: 'queued'|'running'|'cancelling'|'succeeded'|'failed'|'cancelled'; phase: string; error: ApiError|null; }
export interface Operation { id:string; index:number; kind:'swap'|'scale'|'replace'; target:number; source:number|null; factor:string|null; description:string; explanation:string; before:Matrix; after:Matrix; affectedRows:number[]; affectedCells:[number,number][]; pivotRow:number|null; pivotCol:number|null; arithmetic?:{row:number;column:number;before:string;source:string|null;factor:string|null;after:string}[]; }
export interface InverseResult { task?:WorkspaceTask; jobId:string; generation:number; status:'invertible'|'singular'; size:number; labels:string[]; a:Matrix; b:string[]; initial:Matrix; final:Matrix; inverse:Matrix|null; solution:string[]|null; product:string[]|null; aInverse:Matrix|null; inverseA:Matrix|null; boundaries:{phase:'ref'|'rref'|'verified'|'singular';index:number}[]; traceCount:number; failureReason:string|null; failedPivotColumn:number|null; }
export interface TracePage { start:number; next:number; total:number; operations:Operation[]; }
export interface SubstitutionDerivation {freeAssignments:{column:number;value:string}[];steps:{variableIndex:number;rowIndex:number;pivot:string;constant:string;knownTerms:{variableIndex:number;coefficient:string;value:string;product:string}[];remainingNumerator:string;answer:string}[];}
export interface Classification { kind:'unique'|'infinite'|'no_solution'; coefficientRank:number; augmentedRank:number; particular:string[]|null; basis:Matrix; freeColumns:number[]; contradiction:string|null; jobId?:string; parentJobId?:string; traceCount?:number; initial?:Matrix; final?:Matrix; pivotColumns?:number[]; labels?:string[];derivation?:{particular:SubstitutionDerivation|null;basis:SubstitutionDerivation[]}; }
export interface Preferences { display:Display; precision:number; speed:number; readingPause:number; theme:'light'|'dark'; mathZoom?:number; motionMode?:'system'|'reduced'|'full'; playbackMode?:'continuous'|'single'; teachingMode?:boolean; }
export interface LearnerOperation {kind:'swap'|'scale'|'replace';target:number;source:number|null;factor:string|null;}
export interface InputDraft {gridBackup?:Problem;equationBackup?:{source:string;variables:string[];labels:string[]};mode:'grid'|'equations';source:string;variables:string[];labels?:string[];recipe:Record<string,unknown>|null;}
export interface WebSession { format:'matrix-inverse-web'; version:1|2|3|4|5|6|7|8; investigations?:import('./investigations').InvestigationRecipe[]; task?:WorkspaceTask; problem:Problem; preferences:Preferences; position:{stage:1|2|3;cursor:number}; exploration?:{operations:LearnerOperation[]}; lessonId?:string|null; input?:InputDraft; study?:import('./notebook').StudyRecord; }
export interface OperationSummary {id:string;index:number;kind:Operation['kind'];description:string;pivotRow:number|null;pivotCol:number|null;}
export interface SummaryPage {start:number;next:number;total:number;operations:OperationSummary[];}

export interface GeneralResult {display?:Display;pivotSteps?:{column:number;step:number}[];jobId:string;task:'system'|'reduction';generation:number;rows:number;columns:number;a:Matrix;b:string[]|null;labels:string[];initial:Matrix;final:Matrix;rank:number;augmentedRank:number;pivotColumns:number[];freeColumns:number[];basis:Matrix;particular:string[]|null;kind:'unique'|'infinite'|'no_solution';contradiction:string|null;traceCount:number;}
