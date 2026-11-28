/* What the rules drawer decides without drawing: which rules are edited, which a filter shows, how many a group has
   edited, the undo and redo of the edits, and what a save's answer lists. Plain TypeScript with no import, so a test
   runs it under node (tests/editor_rules_driver.mjs). */

export type Rule = Record<string, any>;

const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);

/* a rule is edited where its current value differs from the one in the file */
export const ruleChanged = (r: Rule, cur: unknown): boolean => !same(cur, r.value);

/* the rules this profile sets itself or declares itself */
export const isOwn = (r: Rule): boolean => !!(r.own || r.declared_here);

export type Filter = 'all' | 'edited' | 'own';

/* whether the filter shows a rule */
export function passes(filter: Filter, r: Rule, cur: unknown): boolean {
  if (filter === 'edited') return ruleChanged(r, cur);
  if (filter === 'own') return isOwn(r);
  return true;
}

export const editedRules = (rules: Rule[], curOf: (name: string) => unknown): Rule[] =>
  rules.filter(r => ruleChanged(r, curOf(r.name)));

/* {group: how many of its rules are edited}, for the groups that have any */
export function editedPerGroup(rules: Rule[], curOf: (name: string) => unknown): Record<string, number> {
  const out: Record<string, number> = {};
  for (const r of editedRules(rules, curOf)) out[r.group] = (out[r.group] || 0) + 1;
  return out;
}

/* The steps back and forth through the edits. A state is the text of all current values. Edits of one rule that follow
   each other within `GROUP_MS` are one step, an edit of another rule or a later one is a step of its own. */
export const GROUP_MS = 1500;

export class History {
  undo: string[] = [];
  redo: string[] = [];
  snap = '';
  lastKey: string | null = null;
  lastAt = 0;

  /* a new baseline (a load, a save): nothing to undo */
  reset(snap: string) { this.undo = []; this.redo = []; this.snap = snap; this.lastKey = null; this.lastAt = 0; }

  /* the state after an edit of the rule *key*, at the time *at* (ms) */
  remember(now: string, key: string | undefined, at: number) {
    if (now === this.snap) return;
    const together = !!key && key === this.lastKey && at - this.lastAt < GROUP_MS;
    if (!together) { this.undo.push(this.snap); this.redo = []; }
    this.snap = now; this.lastKey = key || null; this.lastAt = at;
  }

  /* the state to go back to, null where there is none */
  back(): string | null {
    if (!this.undo.length) return null;
    this.redo.push(this.snap);
    this.snap = this.undo.pop()!; this.lastKey = null;
    return this.snap;
  }

  forward(): string | null {
    if (!this.redo.length) return null;
    this.undo.push(this.snap);
    this.snap = this.redo.pop()!; this.lastKey = null;
    return this.snap;
  }

  /* all edits dropped at once: the state before it stays one step back */
  dropped(now: string) { this.undo.push(this.snap); this.redo = []; this.snap = now; this.lastKey = null; }
}

/* what the drawer lists after a save: the file, what was written and the rules the server says it changed; null where
   the answer is no save */
export interface Saved { file: string; writes: string; changed: { name: string; title?: string; from: unknown; to: unknown }[] }
export function savedList(answer: any): Saved | null {
  if (!answer || !answer.saved) return null;
  return { file: String(answer.file || ''), writes: String(answer.writes || ''), changed: Array.isArray(answer.changed) ? answer.changed : [] };
}

/* the values the count of a rule is made against: those of the rules that say so, a whole number as the current value
   has it */
export function numbersFor(rules: Rule[], curOf: (name: string) => unknown): Record<string, number> {
  const out: Record<string, number> = {};
  for (const r of rules) {
    const v = curOf(r.name);
    if (r.counted_against && typeof v === 'number' && Number.isInteger(v)) out[r.name] = v;
  }
  return out;
}
