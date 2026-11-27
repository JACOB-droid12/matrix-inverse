import { useCallback, useLayoutEffect, useRef, useState, useEffect } from 'react';
import { gsap } from 'gsap';
import type { Matrix, Operation } from '../contracts';
import './Reduction.css';
import { MathValue } from './MathText';
import {literal,multiply,rational} from '../inverseTeaching';

interface Props { matrix: Matrix; label: string; split?: number; columnOffset?: number; operation?: Operation | null; exactOperation?: Operation | null; animate?: boolean; speed?: number; reducedMotion?:boolean; paused?:boolean; }

function sameRow(left: string[] | undefined, right: string[] | undefined): boolean {
  return !!left && !!right && left.length === right.length && left.every((value, index) => value === right[index]);
}

function semanticRow(operation: Operation | null | undefined, matrix: Matrix, row: number, columnOffset: number): number {
  if (operation?.kind !== 'swap' || operation.source === null) return row;
  const displayed = matrix[row] ?? [];
  const after = operation.after[row]?.slice(columnOffset, columnOffset + displayed.length);
  if (!sameRow(displayed, after)) return row;
  const candidate = row === operation.target ? operation.source : row === operation.source ? operation.target : row;
  return sameRow(operation.before[candidate]?.slice(columnOffset, columnOffset + displayed.length), displayed) ? candidate : row;
}

export function MatrixView({ matrix, label, split, columnOffset = 0, operation, exactOperation, animate = true, speed = 1, reducedMotion = false, paused = false }: Props) {
  const [selectedCell,setSelectedCell]=useState<[number,number]|null>(null);
  const [selectedRow,setSelectedRow]=useState<number|null>(null);
  useEffect(()=>{setSelectedCell(null);setSelectedRow(null);},[operation?.id]);
  const arithmetic=operation?.arithmetic?.find(v=>selectedCell&&v.row===selectedCell[0]&&v.column===selectedCell[1]);
  const snapshotKey=JSON.stringify(matrix);
  const root = useRef<HTMLElement>(null);
  const timelineRef = useRef<gsap.core.Timeline | null>(null);
  const timelineOperationRef = useRef<string | null>(null);
  const affectedRows = new Set(operation?.affectedRows ?? []);
  const changedCells = new Set(operation?.affectedCells.map(([r, c]) => `${r}:${c}`) ?? []);
  const pivotInBlock = operation?.pivotCol !== null && operation?.pivotCol !== undefined &&
    operation.pivotCol >= columnOffset && operation.pivotCol < columnOffset + Math.max(0, ...matrix.map(row => row.length));

  const clearMotion = useCallback(() => {
    timelineRef.current?.kill();
    timelineRef.current = null;
    timelineOperationRef.current = null;
    const node = root.current;
    const animated = node?.querySelectorAll('[data-row], .matrix-emphasis, .matrix-operation-connector, .operation-overlay');
    if (animated?.length) gsap.set(animated, { clearProps: 'transform,opacity' });
    const transfers = node?.querySelectorAll('.source-transfer');
    if (transfers?.length) gsap.set(transfers, { clearProps: 'all' });
  }, []);

  useLayoutEffect(() => {
    const node = root.current;
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    const makeTimeline = () => {
      if (!node || !operation) return null;
      const rows = Array.from(node.querySelectorAll<HTMLElement>('tr[data-row]'));
      const emphasis = Array.from(node.querySelectorAll<HTMLElement>('.matrix-emphasis'));
      const connector = node.querySelector<HTMLElement>('.matrix-operation-connector');
      const duration = 0.82;
      const timeline = gsap.timeline({ paused: true, defaults: { overwrite: 'auto' } });
      if (operation.kind === 'swap' && operation.source !== null) {
        rows.forEach(row => {
          const destination = Number(row.dataset.row);
          const identity = Number(row.dataset.semanticRow);
          if (destination === identity) return;
          const startingRow = rows.find(candidate => Number(candidate.dataset.row) === identity);
          if (!startingRow) return;
          const travel = startingRow.getBoundingClientRect().top - row.getBoundingClientRect().top;
          if (travel) timeline.fromTo(row, { y: travel, opacity: 0.72 }, { y: 0, opacity: 1, duration, ease: 'expo.out' }, 0);
        });
      } else if (operation.kind === 'scale') {
        const target = rows.find(row => Number(row.dataset.row) === operation.target);
        if (target) timeline.fromTo(target, { scale: 0.985, opacity: 0.58, transformOrigin: 'center center' }, { scale: 1, opacity: 1, duration, ease: 'expo.out' }, 0);
      } else if (operation.kind === 'replace' && operation.source !== null) {
        const sourceRow = rows.find(row => Number(row.dataset.row) === operation.source);
        const targetRow = rows.find(row => Number(row.dataset.row) === operation.target);
        const ghost=node.querySelector<HTMLElement>('.source-transfer');
        if (sourceRow&&targetRow&&ghost) {
          const origin=node.getBoundingClientRect();
          const source=sourceRow.getBoundingClientRect(),target=targetRow.getBoundingClientRect();
          const cells=Array.from(sourceRow.querySelectorAll<HTMLElement>('td'));
          const first=cells[0]?.getBoundingClientRect();
          if(first){
            gsap.set(ghost,{left:first.left-origin.left,top:source.top-origin.top,height:source.height,maxWidth:Math.max(0,node.clientWidth-(first.left-origin.left)),overflow:'hidden'});
            ghost.querySelectorAll<HTMLElement>('.transfer-value').forEach((cell,i)=>gsap.set(cell,{width:cells[i]?.getBoundingClientRect().width??0}));
            const width=cells.reduce((sum,cell)=>sum+cell.getBoundingClientRect().width,0);
            const startX=Math.min(width+16,Math.max(0,node.clientWidth-(first.left-origin.left)-width));
            timeline.fromTo(ghost,{x:startX,y:0,autoAlpha:0},{x:startX,y:0,autoAlpha:1,duration:.12},0);
            timeline.to(ghost,{x:0,y:target.top-source.top,duration:duration*.7,ease:'power2.inOut'},.12);
            timeline.to(ghost,{autoAlpha:0,duration:.16},duration*.85);
          }
          timeline.fromTo(targetRow,{opacity:.35},{opacity:1,duration:.24},duration*.85);
        } else if(targetRow) timeline.fromTo(targetRow,{opacity:.55},{opacity:1,duration,ease:'expo.out'},0);
        if (connector) timeline.fromTo(connector, { scaleX: 0.15, opacity: 0.35, transformOrigin: 'left center' }, { scaleX: 1, opacity: 1, duration, ease: 'expo.out' }, 0.04);
      } else {
        rows.forEach(row => {
          if (affectedRows.has(Number(row.dataset.row))) timeline.fromTo(row, { y: 4, opacity: 0.72 }, { y: 0, opacity: 1, duration, ease: 'expo.out' }, 0);
        });
      }
      emphasis.forEach(cell => timeline.fromTo(cell, { opacity: 0.64 }, { opacity: 0, duration: duration * 1.5, ease: 'power1.out' }, 0));
      return timeline;
    };
    const settle = () => clearMotion();
    if (timelineOperationRef.current !== operation?.id) clearMotion();
    if (!operation || reducedMotion) clearMotion();
    else if (paused) timelineRef.current?.pause();
    else if (!animate) clearMotion();
    else {
      if (!timelineRef.current) {
        timelineRef.current = makeTimeline();
        timelineOperationRef.current = operation.id;
      }
      timelineRef.current?.timeScale(Math.max(.35,speed)).play();
    }
    const onMotionChange = () => { if (media.matches || reducedMotion) settle(); };
    const onVisibility = () => { if (document.hidden) settle(); };
    const onResize = () => settle();
    media.addEventListener('change', onMotionChange);
    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('resize', onResize);
    return () => {
      media.removeEventListener('change', onMotionChange);
      document.removeEventListener('visibilitychange', onVisibility);
      window.removeEventListener('resize', onResize);
    };
  }, [operation?.id, animate, paused, reducedMotion, speed, columnOffset, snapshotKey, clearMotion]);

  useLayoutEffect(() => () => clearMotion(), [clearMotion]);

  const evidenceOperation=exactOperation===undefined?operation:exactOperation?.id===operation?.id?exactOperation:null;
  const contributions=evidenceOperation?.kind==='replace'&&evidenceOperation.source!==null&&matrix.length<=5
    ?evidenceOperation.before[evidenceOperation.source]?.slice(columnOffset,columnOffset+(matrix[0]?.length??0)).map(value=>{try{return literal(multiply(rational(value),rational(evidenceOperation.factor??'0')));}catch{return null;}}):null;
  return <figure className={`matrix-figure matrix-trace-figure${matrix.length <= 3 ? ' is-small-system' : ' is-large-system'}`} ref={root}>
    <figcaption>{label}</figcaption>
    {operation && <div className={`matrix-operation-note operation-${operation.kind}`}>
      {operation.kind === 'swap' && operation.source !== null
        ? <>Swap R{operation.target + 1} ↔ R{operation.source + 1}</>
        : operation.kind === 'scale'
          ? <>R{operation.target + 1} ← <MathValue value={operation.factor ?? '1'} /> × R{operation.target + 1}</>
          : operation.kind === 'replace' && operation.source !== null && operation.factor !== null
            ? <><span className="matrix-operation-connector" aria-hidden="true" />R{operation.target + 1} ← R{operation.target + 1} + <MathValue value={operation.factor} /> × R{operation.source + 1}</>
            : operation.description}
    </div>}
    {contributions&&contributions.every(value=>value!==null)&&<div className="operation-overlay" aria-label="Scaled source contribution"><strong>Add to R{operation!.target+1}:</strong>{contributions.map((value,c)=><span key={c}>C{columnOffset+c+1}: <MathValue value={value!}/></span>)}</div>}
    {contributions&&contributions.every(value=>value!==null)&&<details className="replacement-equation"><summary>Target before + scaled source = target after</summary><p>R{operation!.source!+1} stays unchanged. Only R{operation!.target+1} is replaced.</p>{contributions.map((value,c)=><p key={c}>C{columnOffset+c+1}: (<MathValue value={evidenceOperation!.before[operation!.target][columnOffset+c]}/>) + (<MathValue value={value!}/>) = <MathValue value={evidenceOperation!.after[operation!.target][columnOffset+c]}/></p>)}</details>}
    {operation?.kind==='scale'&&<p className="matrix-notation">Factor <MathValue value={operation.factor??'1'}/> applies to every entry of this row, including the attached block.</p>}
    {contributions&&contributions.every(value=>value!==null)&&<div className="source-transfer" aria-hidden="true">{contributions.map((value,c)=><span className="transfer-value" key={c}><MathValue value={value!}/></span>)}</div>}
    <div className="matrix-scroll" role="region" aria-label={`${label} matrix; scroll horizontally to read the full values and columns`} tabIndex={0}>
      <table className="matrix-table" dir="ltr">
        <caption className="visually-hidden">Matrix values with indexed rows and columns. Decimal values may be rounded; calculations use exact fractions. Column indexes follow the full augmented matrix when shown separately.</caption>
        <thead><tr><th aria-hidden="true"></th>{Array.from({ length: Math.max(0, ...matrix.map(row => row.length)) }, (_, c) => <th scope="col" key={c}>C{columnOffset + c + 1}</th>)}</tr></thead>
        <tbody>{matrix.map((row, r) => {
          const identity = semanticRow(operation, matrix, r, columnOffset);
          const isTarget = !!operation && operation.target === r && (operation.kind === 'scale' || operation.kind === 'replace');
          const isSource = operation?.kind === 'replace' && operation.source === r;
          return <tr data-row={r} data-semantic-row={identity} key={operation?.kind === 'swap' ? `semantic-row-${identity}` : `row-${r}`} className={`${affectedRows.has(r) ? 'is-affected-row' : ''} ${operation?.pivotRow === r ? 'is-pivot-row' : ''} ${isTarget ? 'is-operation-target' : ''} ${isSource ? 'is-operation-source' : ''}`.trim()}>
          <th scope="row" className="matrix-row-heading"><button className="row-selector" aria-label={`Inspect row ${r+1}, R${r+1}`} aria-pressed={selectedRow===r} onClick={()=>setSelectedRow(v=>v===r?null:r)}>R{r + 1}</button>{isSource && <span className="matrix-row-role">source</span>}{isTarget && <span className="matrix-row-role">target</span>}{operation?.pivotRow === r && <span className="visually-hidden">, pivot row</span>}</th>
          {row.map((value, c) => {
            const globalColumn = columnOffset + c;
            const isChanged = changedCells.has(`${r}:${globalColumn}`);
            return <td data-cell="true" data-row={r} data-column={globalColumn} className={`${split !== undefined && c === split ? 'matrix-divider' : ''} ${isChanged ? 'is-affected-cell' : ''} ${operation?.pivotRow === r && operation.pivotCol === globalColumn ? 'is-pivot-cell' : ''}`.trim()} key={c}>
              <button className="trace-cell-button" aria-pressed={selectedCell?.[0]===r&&selectedCell?.[1]===globalColumn} onClick={()=>setSelectedCell([r,globalColumn])}><MathValue value={value}/><span className="visually-hidden">{`, inspect R${r+1} C${globalColumn+1}`}</span></button> {isChanged && <span className="matrix-emphasis" aria-hidden="true" />}{operation?.pivotRow === r && operation.pivotCol === globalColumn && <span className="visually-hidden">, pivot</span>}
            </td>;
          })}
        </tr>})}</tbody>
      </table>
    </div>
    {selectedRow!==null&&<p role="status">Row {selectedRow+1}: {matrix[selectedRow]?.join(', ')}{operation?.source===selectedRow?' — source row':operation?.target===selectedRow?' — target row':''}.</p>}
    {selectedCell&&!arithmetic&&<p className="matrix-notation" role="status">Row {selectedCell[0]+1}, column {selectedCell[1]+1} of the displayed block: <MathValue value={matrix[selectedCell[0]]?.[selectedCell[1]-columnOffset]??''}/>. {columnOffset>0?'This is an entry of the transformed right block.':'These are the current displayed values.'}</p>}
    {arithmetic&&<div className="trace-arithmetic" role="status"><strong>R{arithmetic.row+1}, C{arithmetic.column+1}: </strong>{operation?.kind==='swap'?<>Copy from the other row: <MathValue value={arithmetic.source??'0'}/></>:operation?.kind==='scale'?<>(<MathValue value={arithmetic.before}/>) × (<MathValue value={arithmetic.factor??'1'}/>)</>:<>(<MathValue value={arithmetic.before}/>) + (<MathValue value={arithmetic.factor??'1'}/>) × (<MathValue value={arithmetic.source??'0'}/>)</>} = <MathValue value={arithmetic.after}/><p>Exact arithmetic from this recorded operation.</p></div>}
    {operation && <span className="visually-hidden">{pivotInBlock ? `This block contains the pivot at row ${operation.pivotRow! + 1}, column ${operation.pivotCol! + 1}.` : 'Affected rows are marked in this block.'}</span>}
  </figure>;
}
