import { describe, expect, it } from 'vitest';
import { initialPreferences, parseSession } from '../persistence';
import type { WebSession } from '../contracts';

const session = (overrides: Partial<WebSession> = {}): WebSession => ({
  format: 'matrix-inverse-web',
  version: 1,
  problem: { a: [['  ', '1/0'], ['-3.25', '']], b: ['', '  '], labels: ['', 'variable 2'] },
  preferences: { display: 'fraction', precision: 6, speed: 1, readingPause: 1, theme: 'light' },
  position: { stage: 2, cursor: 7 },
  ...overrides,
});
const json = (value: unknown) => JSON.stringify(value);
const parse = (value: unknown) => parseSession(json(value));

describe('initial theme',()=>{
  it('uses the system theme only when no saved preference exists',()=>{
    expect(initialPreferences(undefined,true).theme).toBe('dark');
    expect(initialPreferences(undefined,false).theme).toBe('light');
    expect(initialPreferences(session().preferences,true).theme).toBe('light');
    expect(initialPreferences({...session().preferences,theme:'dark'},false).theme).toBe('dark');
  });
});

describe('parseSession', () => {
  it('round-trips strict v3 operations without accepting saved matrices or completion claims',()=>{
    const migrated=parse(session());
    const current={...migrated,version:3 as const,exploration:{operations:[{kind:'scale' as const,target:0,source:null,factor:'-2/3'}]},lessonId:'row-operations.worked'};
    expect(parse(current)).toEqual(current);
    expect(()=>parse({...current,exploration:{...current.exploration,complete:true}})).toThrow();
    expect(()=>parse({...current,exploration:{operations:[{kind:'swap',target:0,source:0,factor:null}]}})).toThrow();
    expect(()=>parse({...current,exploration:{operations:Array.from({length:129},()=>current.exploration.operations[0])}})).toThrow();
    expect(()=>parse({...current,exploration:{operations:[{kind:['scale'],target:0,source:null,factor:'2'}]}})).toThrow();
  });
  it('migrates legacy preferences and round-trips strict v2 preferences',()=>{
    const legacy=parse(session());
    expect(legacy.version).toBe(2);
    expect(parse(legacy)).toEqual(legacy);
    expect(legacy.preferences).toMatchObject({mathZoom:1,motionMode:'system',playbackMode:'continuous',teachingMode:false});
    const current={...legacy,version:2 as const,preferences:{...legacy.preferences,mathZoom:1.5,motionMode:'reduced' as const,playbackMode:'single' as const,teachingMode:true}};
    expect(parse(current)).toEqual(current);
    expect(()=>parse({...current,preferences:{...current.preferences,mathZoom:2.1}})).toThrow('The saved display preferences are invalid.');
    expect(()=>parse({...current,preferences:{...current.preferences,motionMode:['system']}})).toThrow('The saved display preferences are invalid.');
  });
  it('rejects array display/theme values rather than coercing them to strings', () => {
    for (const key of ['display', 'theme']) {
      const bad = structuredClone(session()) as unknown as Record<string, any>;
      bad.preferences[key] = [bad.preferences[key]];
      expect(() => parse(bad)).toThrow('The saved display preferences are invalid.');
    }
  });
  it('preserves raw invalid and blank cell text without interpreting it as math', () => {
    const source = session();
    const parsed = parse(source);
    expect(parsed.problem).toEqual(source.problem);
    expect(parsed.problem.a).toEqual([['  ', '1/0'], ['-3.25', '']]);
    expect(parsed.problem.b).toEqual(['', '  ']);
  });

  it('rejects numeric JSON cells instead of accepting floating-point values as raw input', () => {
    const value = session();
    const bad = structuredClone(value) as unknown as Record<string, any>;
    bad.problem.a[0][0] = 2.5;
    expect(() => parse(bad)).toThrow('The saved matrix, vector, or labels are invalid.');
  });

  it('rejects invalid shapes, sizes, formats, versions, and desktop session files', () => {
    const zero = session(); (zero.problem as any).a = [];
    const tooMany = session(); (tooMany.problem as any).a = Array.from({ length: 21 }, () => ['1']);
    const ragged = session(); (ragged.problem as any).a = [['1', '2'], ['3']];
    const wrongVector = session(); (wrongVector.problem as any).b = ['1'];
    const desktop = session(); (desktop as any).format = 'matrix-inverse-desktop';
    const wrongVersion = session(); (wrongVersion as any).version = 3;
    for (const value of [zero, tooMany]) expect(() => parse(value)).toThrow('The saved matrix dimensions are invalid.');
    for (const value of [ragged, wrongVector]) expect(() => parse(value)).toThrow('The saved matrix, vector, or labels are invalid.');
    expect(() => parse(desktop)).toThrow('Desktop session files use a different format.');
    expect(() => parse(wrongVersion)).toThrow('Desktop session files use a different format.');
  });

  it('requires exact object keys at the session and nested object boundaries', () => {
    for (const where of ['root', 'problem', 'preferences', 'position'] as const) {
      const value = session() as any;
      if (where === 'root') value.unexpected = true;
      else value[where].unexpected = true;
      expect(() => parse(value)).toThrow();
    }
  });

  it('accepts prototype-looking labels as literal strings', () => {
    const value = session();
    value.problem = { a: [['1', '0', '0'], ['0', '1', '0'], ['0', '0', '1']], b: ['1', '2', '3'], labels: ['__proto__', 'constructor', 'toString'] };
    expect(parse(value).problem.labels).toEqual(['__proto__', 'constructor', 'toString']);
  });

  it('validates preference enums, integer precision, and finite bounded numeric values', () => {
    const invalid: Array<(s: WebSession) => void> = [
      s => { (s.preferences as any).display = 'percent'; },
      s => { (s.preferences as any).theme = 'system'; },
      s => { (s.preferences as any).precision = 0; },
      s => { (s.preferences as any).precision = 16; },
      s => { (s.preferences as any).precision = 2.5; },
      s => { (s.preferences as any).precision = true; },
      s => { (s.preferences as any).speed = Number.NaN; },
      s => { (s.preferences as any).speed = Number.POSITIVE_INFINITY; },
      s => { (s.preferences as any).speed = 0.34; },
      s => { (s.preferences as any).speed = 3.01; },
      s => { (s.preferences as any).readingPause = Number.NaN; },
      s => { (s.preferences as any).readingPause = -0.01; },
      s => { (s.preferences as any).readingPause = 5.01; },
    ];
    for (const mutate of invalid) {
      const value = session(); mutate(value);
      expect(() => parse(value)).toThrow('The saved display preferences are invalid.');
    }
  });

  it('requires a strictly numeric bounded stage and an integer bounded cursor', () => {
    const invalid: Array<(s: WebSession) => void> = [
      s => { (s.position as any).stage = '2'; },
      s => { (s.position as any).stage = 0; },
      s => { (s.position as any).stage = 4; },
      s => { (s.position as any).stage = true; },
      s => { (s.position as any).cursor = 1.5; },
      s => { (s.position as any).cursor = -1; },
      s => { (s.position as any).cursor = 2001; },
      s => { (s.position as any).cursor = '7'; },
      s => { (s.position as any).cursor = true; },
    ];
    for (const mutate of invalid) {
      const value = session(); mutate(value);
      expect(() => parse(value)).toThrow('The saved playback position is invalid.');
    }
    expect(parse(session({ position: { stage: 3, cursor: 2000 } })).position).toEqual({ stage: 3, cursor: 2000 });
  });

  it('measures the 512 KB file budget in UTF-8 bytes, including multibyte text', () => {
    const value = session() as any;
    value.padding = '😀'.repeat(140_000);
    const file = json(value);
    expect(file.length).toBeLessThan(512 * 1024);
    expect(new TextEncoder().encode(file).length).toBeGreaterThan(512 * 1024);
    expect(() => parseSession(file)).toThrow('This session exceeds the 512 KB limit.');
  });
});
