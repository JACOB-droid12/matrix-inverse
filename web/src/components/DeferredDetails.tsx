import {createContext,useState} from 'react';
import type {ReactNode} from 'react';
export const ToolVisibility=createContext(true);
export function DeferredDetails({title,children,className}:{title:string;children:ReactNode;className?:string}){
  const [opened,setOpened]=useState(false),[visited,setVisited]=useState(false);
  return <details className={className} onToggle={e=>{setOpened(e.currentTarget.open);if(e.currentTarget.open)setVisited(true);}}><summary>{title}</summary>{visited&&<ToolVisibility.Provider value={opened}>{children}</ToolVisibility.Provider>}</details>;
}
