import './Reduction.css';

interface Props { cursor: number; renderedCursor?: number; total: number; playing: boolean; onPlay: () => void; onPause: () => void; onSeek: (cursor: number) => void; speed: number; onSpeed: (speed: number) => void; readingPause: number; onReadingPause: (seconds: number) => void; loading: boolean; onReplay?: () => void; onEnd?: () => void; canResume?:boolean; }

function TransportIcon({kind}:{kind:'previous'|'next'|'play'|'pause'}) {
  const paths={previous:'M15 5l-7 7 7 7',next:'M9 5l7 7-7 7',play:'M7 4l13 8-13 8Z',pause:'M8 5v14M16 5v14'};
  return <svg className="transport-icon" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path d={paths[kind]}/></svg>;
}

export function PlaybackControls({ cursor, renderedCursor = cursor, total, playing, onPlay, onPause, onSeek, speed, onSpeed, readingPause, onReadingPause, loading, onReplay, onEnd,canResume=false }: Props) {
  const max = Math.max(0, total);
  const shownCursor = Math.min(cursor, max);
  const committedCursor = Math.min(renderedCursor, max);
  return <section className="playback-controls reduction-playback" aria-label="Playback controls">
    <div className="transport-row"><button className="icon-button" type="button" aria-label="Previous row operation" disabled={loading || cursor <= 0} onClick={() => { onPause(); onSeek(cursor - 1); }}><TransportIcon kind="previous"/></button>
      {playing ? <button className="play-button" type="button" aria-label="Pause playback" onClick={onPause}><TransportIcon kind="pause"/><span>Pause</span></button> : <button className="play-button" type="button" aria-label={canResume?'Resume row operations':'Play row operations'} disabled={loading || (cursor >= max&&!canResume)} onClick={onPlay}><TransportIcon kind="play"/><span>{canResume?'Resume':'Play'}</span></button>}
      <button className="icon-button" type="button" aria-label="Next row operation" disabled={loading || cursor >= max} onClick={() => { onPause(); onSeek(cursor + 1); }}><TransportIcon kind="next"/></button>
      <span className="step-count">Step <output aria-live="off" aria-label="Displayed step">{committedCursor}</output> of <output aria-live="off">{max}</output></span>{loading && <span className="loading-label" role="status">Loading requested step {shownCursor}…</span>}
    </div>
    <label className="seek-label"><span className="visually-hidden">Choose operation step</span><input aria-label="Choose operation step" type="range" min="0" max={max} step="1" value={shownCursor} disabled={max === 0} onChange={e => onSeek(Number(e.target.value))} /></label>
    <details className="playback-options-disclosure"><summary>Playback options</summary>
    <div className="playback-endpoints">{onReplay && <button className="playback-endpoint" type="button" disabled={loading || cursor <= 0} onClick={() => { onPause(); onReplay(); }}>Back to start</button>}
      {onEnd && <button className="playback-endpoint" type="button" disabled={loading || (cursor >= max&&!canResume)} onClick={() => { onPause(); onEnd(); }}>Last step</button>}</div>
    <div className="playback-options"><label>Speed <select aria-label="Speed" value={speed} onChange={e => onSpeed(Number(e.target.value))}><option value="0.5">0.5×</option><option value="0.75">0.75×</option><option value="1">1×</option><option value="1.5">1.5×</option><option value="2">2×</option></select></label><label>Reading pause <select aria-label="Reading pause" value={readingPause} onChange={e => onReadingPause(Number(e.target.value))}><option value="0">Off</option><option value="0.8">0.8 sec</option><option value="1">1 sec</option><option value="1.5">1.5 sec</option><option value="2.5">2.5 sec</option></select></label><span className="checkpoint-note">Pauses at key reduction steps</span></div>
    <p className="playback-shortcuts">Space: play or pause · Left / Right arrow: previous or next operation</p>
    </details>
  </section>;
}


