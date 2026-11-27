import { useEffect, useMemo, useState } from 'react';
import { RequestError } from '../api';
import { explorationApi } from '../explorationApi';
import type { EligibleLesson } from '../explorationApi';
import './LessonLibrary.css';

interface Props {
  onStart: (lesson: EligibleLesson) => void;
  onResume?: (lesson: EligibleLesson) => void;
  disabled?: boolean;
  resumeLessonIds?: string[];
  /** @deprecated Use resumeLessonIds when more than one lesson can be resumed. */
  resumeLessonId?: string | null;
}

type Activity = EligibleLesson['activity'] | 'all';
const activityName: Record<EligibleLesson['activity'], string> = {
  worked_example: 'Worked example',
  guided: 'Guided',
  independent_challenge: 'Independent challenge',
};

export function LessonLibrary({ onStart, onResume, disabled = false, resumeLessonIds = [], resumeLessonId = null }: Props) {
  const [lessons, setLessons] = useState<EligibleLesson[]>([]);
  const [search, setSearch] = useState('');
  const [activity, setActivity] = useState<Activity>('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError('');
    explorationApi.lessons(controller.signal).then(data => setLessons(data)).catch(cause => {
      if (controller.signal.aborted) return;
      setError(cause instanceof RequestError ? cause.detail.message : 'The lesson library could not be loaded.');
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload]);

  const filtered = useMemo(() => {
    const needle = search.trim().toLocaleLowerCase();
    return lessons.filter(lesson => {
      if (activity !== 'all' && lesson.activity !== activity) return false;
      if (!needle) return true;
      return [lesson.lessonTitle, lesson.title, lesson.concept, lesson.prompt, activityName[lesson.activity]]
        .some(value => value.toLocaleLowerCase().includes(needle));
    });
  }, [lessons, search, activity]);

  const grouped = useMemo(() => {
    const groups = new Map<string, EligibleLesson[]>();
    filtered.forEach(lesson => groups.set(lesson.lessonId, [...(groups.get(lesson.lessonId) ?? []), lesson]));
    return [...groups.entries()].map(([id, entries]) => [id, entries] as const);
  }, [filtered]);

  return <section className="lesson-library" aria-labelledby="lesson-library-heading">
    <header className="lesson-library-heading">
      <div><p className="eyebrow">Curated practice</p><h2 id="lesson-library-heading">Lesson library</h2><p>Choose an exact matrix prompt that fits this inverse workspace.</p></div>
      <span className="lesson-library-count">{lessons.length} eligible prompts</span>
    </header>

    <div className="lesson-library-filters">
      <label>Search lessons<input type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Search a topic or prompt"/></label>
      <label>Activity<select value={activity} onChange={event => setActivity(event.target.value as Activity)}>
        <option value="all">All activities</option><option value="worked_example">Worked example</option><option value="guided">Guided</option><option value="independent_challenge">Independent challenge</option>
      </select></label>
    </div>

    <details className="lesson-library-disclosure"><summary>About lesson progress and checking</summary><p>These prompts include worked examples, guided activities, and independent challenges. The workspace records a started lesson for resuming; it does not grade answers or mark lessons as mastered.</p></details>

    {loading && <p className="lesson-library-status" role="status">Loading eligible lessons…</p>}
    {error && <p className="lesson-library-error" role="alert">{error} <button type="button" className="nav-action" onClick={() => setReload(value => value + 1)}>Try again</button></p>}
    {!loading && !error && filtered.length === 0 && <p className="lesson-library-empty">No eligible lessons match those filters. Try another topic or activity.</p>}
    {!loading && !error && grouped.length > 0 && <div className="lesson-library-groups">{grouped.map(([id, entries]) => <section className="lesson-topic" key={id}>
      <div className="lesson-topic-heading"><h3>{entries[0].lessonTitle}</h3><p>{entries[0].concept}</p></div>
      <ul>{entries.map(lesson => {
        const canResume = Boolean(onResume && (resumeLessonIds.includes(lesson.id) || resumeLessonIds.includes(lesson.lessonId) || resumeLessonId === lesson.id || resumeLessonId === lesson.lessonId));
        return <li key={lesson.id} className="lesson-entry">
          <div className="lesson-entry-copy"><div className="lesson-entry-meta"><span>{activityName[lesson.activity]}</span><h4>{lesson.title}</h4></div><p className="lesson-prompt">{lesson.prompt}</p></div>
          <div className="lesson-entry-actions">{canResume && <button type="button" className="button button-secondary" onClick={() => onResume?.(lesson)} disabled={disabled}>Resume</button>}<button type="button" className="button button-primary" onClick={() => onStart(lesson)} disabled={disabled}>{lesson.activity === 'worked_example' ? 'Open example' : 'Start lesson'}</button></div>
        </li>;
      })}</ul>
    </section>)}</div>}
  </section>;
}
