/* Keeping steps of the drawing as a template of the library: which steps are chosen, and the template made of them.
   Pure functions on the tree, so that a test runs them without the page. */
import type { Step } from './model';

/* the lists of steps inside a step: a loop's, a round's or a part's, each branch of a branching (and its else) and each
   way side by side */
function inner(n: Step): Step[][] {
  const out: Step[][] = [];
  if (Array.isArray(n.steps)) out.push(n.steps);
  for (const w of Array.isArray(n.if) ? n.if : []) if (w && Array.isArray(w.steps)) out.push(w.steps);
  if (Array.isArray(n.else)) out.push(n.else);
  for (const w of Array.isArray(n.together) ? n.together : []) if (w && Array.isArray(w.steps)) out.push(w.steps);
  return out;
}

/* the list that holds the step with this id, or null */
function holder(steps: Step[], id: string): Step[] | null {
  for (const n of steps) {
    if (n.id === id) return steps;
    for (const list of inner(n)) { const got = holder(list, id); if (got) return got; }
  }
  return null;
}

/* The chosen steps as a copy, in the order of the drawing: only where they all stand in one list right after one
   another (a hole between two of them would take a step nobody chose), else null. Nothing chosen is null too. */
export function chosenRun(tree: Step[], ids: Iterable<string>): Step[] | null {
  const want = [...new Set(ids)];
  if (!want.length) return null;
  const list = holder(tree, want[0]);
  if (!list) return null;
  const at = want.map(id => list.findIndex(n => n.id === id));
  if (at.some(i => i < 0)) return null;
  at.sort((a, b) => a - b);
  for (let i = 1; i < at.length; i++) if (at[i] !== at[i - 1] + 1) return null;
  return JSON.parse(JSON.stringify(list.slice(at[0], at[0] + at.length)));
}

/* the name of a template from its label: letters, digits and _ only, accents taken off, never empty and never starting
   with a digit */
export function templateName(label: string): string {
  const plain = label.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/ß/g, 'ss')
    .replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '').toLowerCase();
  if (!plain) return 'template';
  return /^[0-9]/.test(plain) ? 'template_' + plain : plain;
}

export interface TemplateForm { name: string; label: string; says: string }

/* the template a library keeps: what the server's save takes */
export function templateOf(steps: Step[], form: TemplateForm) {
  return { name: form.name.trim(), label: form.label.trim(), says: form.says.trim(), group: 'own', steps };
}

/* what is missing in a form before it can be saved: "label", "says" or "name"; null where nothing is */
export function formProblem(form: TemplateForm): 'label' | 'says' | 'name' | null {
  if (!form.label.trim()) return 'label';
  if (!form.says.trim()) return 'says';
  if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(form.name.trim())) return 'name';
  return null;
}
