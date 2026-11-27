import {useEffect,useState} from 'react';
import {request} from '../api';

export function ActiveLesson({lessonId}:{lessonId:string|null}){
  const [lesson,setLesson]=useState<{title:string;prompt:string;concept:string}|null>(null);
  useEffect(()=>{setLesson(null);if(!lessonId)return;const controller=new AbortController();request<{lessons:({id:string;title:string;prompt:string;concept:string})[]}>('/api/lessons',{signal:controller.signal}).then(data=>{if(!controller.signal.aborted)setLesson(data.lessons.find(l=>l.id===lessonId)??null);}).catch(()=>{});return()=>controller.abort();},[lessonId]);
  if(!lesson)return null;
  return <aside className="active-lesson"><h2>{lesson.title}</h2><p>{lesson.prompt}</p><details><summary>Why this lesson matters</summary><p>{lesson.concept}</p><p>The original equations use [A | B]. To find the inverse, apply operations across [A | I].</p></details></aside>;
}
