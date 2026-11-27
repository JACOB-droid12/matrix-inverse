export interface OwnedLink {
  id:string;
  revokeToken:string;
  expiresAt:number;
  url:string;
}

const legacyKey='matrix-owned-links';
const linkPrefix='matrix-owned-link:';

export function isOwnedLinkStorageKey(key:string|null):boolean {
  return key===null||key===legacyKey||key.startsWith(linkPrefix);
}

function readJson(key:string):unknown {
  try {return JSON.parse(localStorage.getItem(key)??'null');}
  catch {return null;}
}

function validLink(value:unknown):value is OwnedLink {
  if(typeof value!=='object'||value===null||Array.isArray(value)) return false;
  const link=value as Record<string,unknown>;
  if(typeof link.id!=='string'||!link.id||link.id.length>128||typeof link.revokeToken!=='string'||!link.revokeToken||link.revokeToken.length>128||typeof link.expiresAt!=='number'||!Number.isFinite(link.expiresAt)||typeof link.url!=='string') return false;
  try {
    const url=new URL(link.url);
    return url.origin===location.origin&&url.pathname==='/s/'+link.id&&!url.search&&!url.hash;
  } catch {return false;}
}

export function loadOwnedLinks():OwnedLink[] {
  try {
    const links=new Map<string,OwnedLink>();
    const legacy=readJson(legacyKey);
    if(Array.isArray(legacy)){
      for(const link of legacy){
        if(validLink(link)) links.set(link.id,link);
      }
    }
    for(const key of Object.keys(localStorage)){
      if(!key.startsWith(linkPrefix)) continue;
      const record=readJson(key) as {link?:OwnedLink;revoked?:true}|null;
      const id=key.slice(linkPrefix.length);
      if(record?.revoked) links.delete(id);
      else if(validLink(record?.link)&&record.link.id===id) links.set(id,record.link);
    }
    const now=Date.now()/1000;
    return [...links.values()].filter(link=>link.expiresAt>now).sort((a,b)=>b.expiresAt-a.expiresAt);
  } catch {return [];}
}

export function rememberOwnedLink(link:OwnedLink):void {
  localStorage.setItem(linkPrefix+link.id,JSON.stringify({link}));
}

export function forgetOwnedLink(link:OwnedLink):void {
  // A tombstone also hides the link from the older aggregate storage format.
  localStorage.setItem(linkPrefix+link.id,JSON.stringify({revoked:true,expiresAt:link.expiresAt}));
}
