// Driver of tests/test_chat_templates.py: the steps chosen in the drawing that can be kept as a template, the name of a
// template from its label and what a form still misses, with the page's own module (docpipe/editor/ui/src/flow/
// templates.ts, as it stands, its types stripped by node) for the jobs it reads from stdin (a JSON list) and writes the
// answers as a JSON list. `broken` names a deliberate defect the test uses to show that its checks can fail.
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const SRC = join(here, '..', 'docpipe', 'editor', 'ui', 'src');
const T = await import(pathToFileURL(join(SRC, 'flow', 'templates.ts')).href);

function run(job) {
  if (job.broken === 'holes') {
    // the steps from the first chosen to the last chosen, a hole or not
    const got = T.chosenRun(job.tree, job.ids);
    if (got) return got;
    const ids = new Set(job.ids);
    for (const list of lists(job.tree)) {
      const at = list.map((n, i) => (ids.has(n.id) ? i : -1)).filter(i => i >= 0);
      if (at.length === ids.size) return list.slice(Math.min(...at), Math.max(...at) + 1);
    }
    return null;
  }
  if (job.broken === 'chosen_order') {
    const got = T.chosenRun(job.tree, job.ids);
    return got ? job.ids.map(id => got.find(n => n.id === id)) : null;
  }
  return T.chosenRun(job.tree, job.ids);
}

function lists(tree) {
  const out = [tree];
  for (const n of tree) {
    if (Array.isArray(n.steps)) out.push(...lists(n.steps));
    for (const w of n.if || []) out.push(...lists(w.steps || []));
    if (Array.isArray(n.else)) out.push(...lists(n.else));
  }
  return out;
}

function one(job) {
  if (job.what === 'run') return run(job);
  if (job.what === 'copy') {
    const got = T.chosenRun(job.tree, job.ids);
    const original = lists(job.tree).flat().find(n => n.id === job.ids[0]);
    return { same: got[0] === original, equal: JSON.stringify(got[0]) === JSON.stringify(original) };
  }
  if (job.what === 'name') return T.templateName(job.label);
  if (job.what === 'form') return T.formProblem(job.form);
  throw new Error('no job ' + job.what);
}

const jobs = JSON.parse(await new Promise(resolve => {
  let data = '';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', chunk => { data += chunk; });
  process.stdin.on('end', () => resolve(data));
}));
process.stdout.write(JSON.stringify(jobs.map(one)));
