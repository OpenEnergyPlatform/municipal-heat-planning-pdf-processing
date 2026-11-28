// Driver of tests/test_editor_sources_package.py: the pure modules of the Sources tab (docpipe/editor/ui/src/tabs/jsonSyntax.ts,
// saveLine.ts, sourcesEdit.ts, as they stand, their types stripped by node) for the jobs it reads from stdin (a JSON list),
// answered as a JSON list. `broken` names a deliberate defect the test uses to show that its checks can fail.
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

// the page's sources import each other without an extension, as the bundler takes them
registerHooks({
  resolve(specifier, context, next) {
    if (/^\.\.?\//.test(specifier) && !/\.[cm]?[jt]sx?$/.test(specifier)) {
      try { return next(specifier + '.ts', context); } catch { /* not a TypeScript file */ }
    }
    return next(specifier, context);
  },
});

const here = dirname(fileURLToPath(import.meta.url));
const TABS = join(here, '..', 'docpipe', 'editor', 'ui', 'src', 'tabs');
const J = await import(pathToFileURL(join(TABS, 'jsonSyntax.ts')).href);
const L = await import(pathToFileURL(join(TABS, 'saveLine.ts')).href);
const E = await import(pathToFileURL(join(TABS, 'sourcesEdit.ts')).href);

/* where each text stops being JSON */
function syntax(job) {
  return job.texts.map(text => {
    const at = J.jsonSyntax(text);
    if (job.broken === 'zero_based' && at) return { line: at.line - 1, column: at.column - 1 };   // counted from 0
    if (job.broken === 'accept' ) return null;                                                     // every text is JSON
    return at;
  });
}

/* the line under the Save button for each answer of the server's check */
function lines(job) {
  return job.reports.map(r => {
    const out = job.of === 'sources' ? L.lineOfSources(r, job.before, job.after) : L.lineOfData(r);
    if (job.broken === 'always_writes' && out.kind === 'nothing') return { kind: 'writes', added: 0, edited: 0, removed: 0 };
    if (job.broken === 'ignore_problems' && out.kind === 'blocked') return { kind: 'nothing' };
    return out;
  });
}

/* a run of edits on the entries of the Sources tab: what each said and the entries after it */
function edits(job) {
  const cur = JSON.parse(JSON.stringify(job.cur));
  const said = job.steps.map(step => {
    if (step.op === 'addSource') return E.addSource(cur, step.name);
    if (step.op === 'addList') return E.addList(cur, step.name);
    if (step.op === 'addDimension') return E.addDimension(cur, step.name);
    if (step.op === 'removeList') {
      const gone = E.removeList(cur, step.name);
      if (job.broken === 'keep_dimensions') cur.axis_lists = job.cur.axis_lists;                  // the rows of the list stay
      return gone;
    }
    if (step.op === 'dimensionsOfList') return E.dimensionsOfList(cur, step.name);
    throw new Error('no step ' + step.op);
  });
  let choices = E.dimensionChoices(cur, job.spec || []);
  if (job.broken === 'all_choices') choices = job.spec || [];
  return { said, cur, choices };
}

/* what a Save of the tab writes */
function plans(job) {
  return job.cases.map(([sources, files]) => {
    const plan = E.savePlan(sources, files);
    if (job.broken === 'sources_only' && plan) return { sources: plan.sources, files: [] };       // a data file is left out
    return plan;
  });
}

const jobs = JSON.parse(readFileSync(0, 'utf8'));
const answers = jobs.map(job => {
  if (job.op === 'syntax') return syntax(job);
  if (job.op === 'lines') return lines(job);
  if (job.op === 'counts') return L.countChanges(job.before, job.after);
  if (job.op === 'edits') return edits(job);
  if (job.op === 'plans') return plans(job);
  throw new Error('no op ' + job.op);
});
process.stdout.write(JSON.stringify(answers));
