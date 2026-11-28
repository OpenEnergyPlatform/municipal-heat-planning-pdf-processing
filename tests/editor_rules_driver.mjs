// Driver of tests/test_editor_rules_model.py: what the rules drawer decides without drawing (docpipe/editor/ui/src/rules/
// model.ts, as it stands, its types stripped by node) for the jobs it reads from stdin (a JSON list), the answers as a JSON
// list. `broken` names a deliberate defect the test uses to show that its checks can fail.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const SRC = join(here, '..', 'docpipe', 'editor', 'ui', 'src');
const M = await import(pathToFileURL(join(SRC, 'rules', 'model.ts')).href);

/* a series of edits, undos and redos on one history: the state each step returns and where the history ends */
function history(job) {
  const h = new M.History();
  h.reset(job.start);
  const seen = [];
  for (const step of job.steps) {
    if (step.do === 'edit') {
      // broken 'ungrouped': every edit is a step of its own, whatever rule it is of and how soon it follows
      const redo = h.redo.slice();
      h.remember(step.state, job.broken === 'ungrouped' ? undefined : step.key, step.at);
      if (job.broken === 'keeps_redo') h.redo = redo;        // an edit that leaves the redo steps standing
    } else if (step.do === 'back') seen.push(h.back());
    else if (step.do === 'forward') seen.push(h.forward());
    else if (step.do === 'dropped') {
      if (job.broken === 'forgets') h.snap = step.state; else h.dropped(step.state);   // discard with no step back
    }
  }
  return { seen, undo: h.undo, redo: h.redo, snap: h.snap };
}

function run(job) {
  const curOf = name => job.cur[name];
  switch (job.op) {
    case 'history': return history(job);
    case 'passes': {
      const names = job.rules.filter(r => M.passes(job.filter, r, curOf(r.name))).map(r => r.name);
      return job.broken === 'shows_all' ? job.rules.map(r => r.name) : names;
    }
    case 'groups': {
      const out = M.editedPerGroup(job.rules, curOf);
      if (job.broken === 'counts_all') for (const r of job.rules) out[r.group] = (out[r.group] || 0) + 1;
      return out;
    }
    case 'edited': return M.editedRules(job.rules, curOf).map(r => r.name);
    case 'saved': {
      const s = M.savedList(job.answer);
      return job.broken === 'any_answer' && !s ? { file: '', writes: '', changed: [] } : s;
    }
    case 'numbers': return M.numbersFor(job.rules, curOf);
    default: throw new Error('no such job: ' + job.op);
  }
}

const jobs = JSON.parse(readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(jobs.map(run)));
