import type {Matrix} from './contracts';

// Bounded exact arithmetic for explaining trusted server results, never raw evaluation.
export type Rational = {n:bigint; d:bigint};
function checked(v:bigint){if(v.toString().length>25000)throw new Error('This arithmetic is too large to expand. Use the verified product or download the exact report.');return v;}
function fraction(n:bigint,d:bigint):Rational{
  if(d===0n)throw new Error('A denominator cannot be zero.');
  checked(n);checked(d);
  let a=n<0n?-n:n,b=d<0n?-d:d;
  while(b){const next=a%b;a=b;b=next;}
  const sign=d<0n?-1n:1n;
  return {n:sign*n/(a||1n),d:sign*d/(a||1n)};
}
export function rational(value:string):Rational{
  if(value.length<=256&&/^[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?$/.test(value)){
    const [mantissa,exponent='0']=value.toLowerCase().split('e');
    const power=Number(exponent)-(mantissa.split('.')[1]?.length??0);
    if(!Number.isSafeInteger(power)||Math.abs(power)>5000)throw new Error('Exponent exceeds the explanation limit.');
    const n=BigInt(mantissa.replace('.',''));
    return power<0?fraction(n,10n**BigInt(-power)):fraction(n*10n**BigInt(power),1n);
  }
  if(value.length>5000||!/^[-+]?\d+(?:\/[-+]?\d+)?$/.test(value))throw new Error('Exact fraction evidence is unavailable. Recalculate this example.');
  const [n,d='1']=value.split('/');return fraction(BigInt(n),BigInt(d));
}
export function multiply(a:Rational,b:Rational){return fraction(checked(a.n*b.n),checked(a.d*b.d));}
export function add(a:Rational,b:Rational){return fraction(checked(a.n*b.d+b.n*a.d),checked(a.d*b.d));}
export function literal(v:Rational){return v.d===1n?String(v.n):String(v.n)+'/'+String(v.d);}
export function dotEvidence(left:Matrix,right:Matrix,row:number,column:number){
  if(!left[row]||!right.length||left[row].length!==right.length||right.some(r=>column>=r.length))throw new Error('Product dimensions do not match.');
  const terms=left[row].map((a,k)=>({left:a,right:right[k][column],product:literal(multiply(rational(a),rational(right[k][column])))}));
  const sum=terms.reduce((v,t)=>add(v,rational(t.product)),fraction(0n,1n));
  return {terms,total:literal(sum),expected:row===column?'1':'0',matches:sum.n===(row===column?sum.d:0n)};
}
export function identityProgress(augmented:Matrix,size:number){
  const equals=(v:string|undefined,target:number)=>{try{const f=rational(v??'');return f.n===BigInt(target)*f.d;}catch{return false;}};
  const columns=Array.from({length:size},(_,c)=>Array.from({length:size},(_,r)=>equals(augmented[r]?.[c],Number(r===c))).every(Boolean));
  return {columns,diagonal:Array.from({length:size},(_,r)=>equals(augmented[r]?.[r],1)).every(Boolean),
    offDiagonal:Array.from({length:size},(_,r)=>Array.from({length:size},(_,c)=>r===c||equals(augmented[r]?.[c],0)).every(Boolean)).every(Boolean)};
}
export const inverseExamples=[
  {id:'starter',title:'Start with 2 × 2',purpose:'Program example: follow the full method with a small matrix.',a:[['2','1'],['1','3']],inverse:[['3/5','-1/5'],['-1/5','2/5']]},
  {id:'swap',title:'Make room for a pivot',purpose:'Program example: a zero first entry calls for a row swap.',a:[['0','1'],['2','3']],inverse:[['-3/2','1/2'],['1','0']]},
  {id:'fractions',title:'Keep the fractions exact',purpose:'Lesson 3, page 26: a 3 × 3 inverse with fractional entries.',a:[['1','2','3'],['1','3','3'],['2','4','3']],inverse:[['1','-2','1'],['-1','1','0'],['2/3','0','-1/3']]},
  {id:'singular',title:'When no inverse exists',purpose:'Lesson 3, page 25: see why reduction cannot reach I.',a:[['1','2','0'],['3','-1','2'],['-2','3','-2']],inverse:null},
] satisfies {id:string;title:string;purpose:string;a:Matrix;inverse:Matrix|null}[];

