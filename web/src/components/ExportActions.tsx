import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import type { Preferences } from '../contracts';
import { createPortal } from 'react-dom';
import './ExportActions.css';

interface Props { jobId: string; classificationJobId?: string; classifying: boolean; preferences: Preferences; onNotice: (s: string) => void; onEdit: () => void; stage: number; learnerText?:string; targetId?:string; showAnswer?:boolean; hideAnswer?:boolean; }
type Format = 'answer' | 'worked' | 'text' | 'pdf';

function errorText(data: unknown, fallback: string) {
  if (data && typeof data === 'object') {
    const item = data as { error?: { message?: string } | string; message?: string };
    if (typeof item.error === 'string') return item.error;
    if (item.error && typeof item.error === 'object' && item.error.message) return item.error.message;
    if (item.message) return item.message;
  }
  return fallback;
}

export function ExportActions({ jobId, classificationJobId, classifying, preferences, onNotice, onEdit, stage, learnerText='', targetId, showAnswer=false, hideAnswer=false }: Props) {
  const contentHelpId=useId();
  const [target,setTarget]=useState<HTMLElement|null>(null);
  useLayoutEffect(()=>{setTarget(targetId?document.getElementById(targetId):null);},[targetId]);
  const [content,setContent]=useState<'generated'|'learner'|'both'>('generated');
  const [busy, setBusy] = useState<Format | null>(null);
  const [fallbackText, setFallbackText] = useState('');
  const [fallbackLabel, setFallbackLabel] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const generation = useRef(0);
  const latestJob = useRef(jobId);
  latestJob.current = jobId;
  const latestClassification = useRef(classificationJobId);
  latestClassification.current = classificationJobId;
  const prefsRef = useRef(preferences);
  prefsRef.current = preferences;
  const classifyingRef=useRef(classifying);
  classifyingRef.current=classifying;
  const noticeRef = useRef(onNotice);
  noticeRef.current = onNotice;

  useEffect(() => {
    generation.current++;
    controllerRef.current?.abort();
    controllerRef.current = null;
    setBusy(null); setFallbackText(''); setFallbackLabel('');
  }, [jobId, classificationJobId,preferences.display,preferences.precision,classifying,learnerText,content]);
  useEffect(() => () => controllerRef.current?.abort(), []);
  useEffect(() => {
    if (fallbackText) requestAnimationFrame(() => { textareaRef.current?.focus(); textareaRef.current?.select(); });
  }, [fallbackText]);

  const run = async (format: Format) => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    const token = ++generation.current;
    const requestedJob = jobId;
    setBusy(format); setFallbackText(''); setFallbackLabel('');
    const requestedClassification = classificationJobId;
    const requestedDisplay=preferences.display;
    const requestedPrecision=preferences.precision;
    const query = new URLSearchParams({ format: format === 'worked' ? 'text' : format, display: prefsRef.current.display, precision: String(prefsRef.current.precision) });
    if (classificationJobId) query.set('classificationJobId', classificationJobId);
    const url = `/api/inverse/jobs/${encodeURIComponent(requestedJob)}/report?${query.toString()}`;
    const current = () => token === generation.current && latestJob.current === requestedJob && latestClassification.current === requestedClassification && prefsRef.current.display===requestedDisplay&&prefsRef.current.precision===requestedPrecision&&!classifyingRef.current&&!controller.signal.aborted;
    try {
      const usesLearner=(format==='worked'||format==='text')&&content!=='generated';
      const response = content==='learner'&&usesLearner?new Response(learnerText):await fetch(url, { signal: controller.signal });
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw new Error(errorText(data, `The ${format === 'pdf' ? 'PDF' : 'report'} could not be prepared (service returned ${response.status}).`));
      }
      if (!current()) return;
      if (format === 'answer' || format === 'worked' || format === 'text') {
        const generated=await response.text();
        const value=usesLearner&&content==='both'?generated+'\n\nLEARNER WORKING — separate accepted path\n'+learnerText:generated;
        if (!current()) return;
        if (format === 'text') {
          setFallbackText(value); setFallbackLabel('Worked solution text');
          const blob = new Blob([value], { type: 'text/plain;charset=utf-8' });
          downloadBlob(blob, 'matrix-inverse-worked-solution.txt');
          noticeRef.current('Text download started. A selectable copy is shown below.');
        } else {
          try {
            if (!navigator.clipboard?.writeText) throw new Error('Clipboard access is unavailable.');
            await navigator.clipboard.writeText(value);
            if (current()) noticeRef.current(format === 'answer' ? 'Answer copied to the clipboard.' : 'Worked solution copied to the clipboard.');
          } catch {
            if (!current()) return;
            setFallbackText(value); setFallbackLabel(format === 'answer' ? 'Answer text' : 'Worked solution text');
            noticeRef.current(`Clipboard access failed. The ${format === 'answer' ? 'answer' : 'worked solution'} is selected below so you can copy it manually.`);
          }
        }
      } else {
        const blob = await response.blob();
        if (!current()) return;
        downloadBlob(blob, 'matrix-inverse-worked-solution.pdf');
        noticeRef.current('PDF download started.');
      }
    } catch (cause) {
      if (!current()) return;
      noticeRef.current(cause instanceof Error ? cause.message : 'The report could not be created.');
    } finally {
      if (token === generation.current) setBusy(null);
    }
  };
  const disabled = classifying || busy !== null;
  const editLabel = stage === 1 ? 'Continue editing' : 'Edit problem';
  const markup=<section className="export-actions" aria-label="Copy and export solution">
    <div className="export-actions-summary">
      {showAnswer&&!hideAnswer&&<button type="button" className="button button-primary" disabled={disabled} onClick={()=>void run('answer')}>{busy==='answer'?'Preparing answer…':'Copy answer'}</button>}
      <details className="export-disclosure"><summary>Export</summary><div className="export-disclosure-body">
        <label className="export-content-choice">Text export content <select aria-describedby={contentHelpId} value={content} onChange={event=>setContent(event.target.value as typeof content)}><option value="generated">Worked solution</option><option value="learner">My row operations</option><option value="both">Solution and my row operations</option></select></label>
        <p className="export-content-help" id={contentHelpId}>This choice affects Copy worked solution and Download text. {hideAnswer?'Download PDF always uses':'Copy answer and Download PDF always use'} the worked solution.</p>
        {content!=='generated'&&<details><summary>Preview my row operations for text export</summary><textarea readOnly aria-label="My row operations export preview" value={learnerText}/></details>}
        <div className="export-actions-buttons"><button type="button" className="export-edit-button" onClick={onEdit}>{editLabel}</button>
          {!showAnswer&&!hideAnswer&&<button type="button" className="button button-secondary" disabled={disabled} onClick={()=>void run('answer')}>{busy==='answer'?'Preparing answer…':'Copy answer'}</button>}
          <button type="button" className="button button-secondary" disabled={disabled} onClick={()=>void run('worked')}>{busy==='worked'?'Preparing worked solution…':'Copy worked solution'}</button>
          <button type="button" className="button button-secondary" disabled={disabled} onClick={()=>void run('text')}>{busy==='text'?'Preparing text…':'Download text'}</button>
          <button type="button" className="button button-primary" disabled={disabled} onClick={()=>void run('pdf')}>{busy==='pdf'?'Preparing PDF…':'Download PDF'}</button>
        </div>
      </div></details>
    </div>
    {classifying&&<p className="export-classification-note" role="status">Wait for the solution check to finish before exporting.</p>}
    {fallbackText&&<div className="export-text-fallback"><label htmlFor="export-fallback-text">{fallbackLabel}; select the text to copy</label><textarea id="export-fallback-text" ref={textareaRef} rows={Math.min(12,Math.max(4,fallbackText.split('\n').length))} readOnly value={fallbackText} onFocus={event=>event.currentTarget.select()}/></div>}
  </section>;
  return target?createPortal(markup,target):markup;
}

function downloadBlob(blob: Blob, filename: string) {
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl; link.download = filename; link.style.display = 'none';
  document.body.append(link); link.click(); link.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}
