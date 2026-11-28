// Driver of tests/test_editor_prompts_page.py: runs the page's own modules of the Prompts tab (docpipe/editor/ui/src/prompts/
// pure.ts and names.ts, as they stand, their types stripped by node) for the jobs it reads from stdin (a JSON list) and writes
// the answers as a JSON list. `broken` names a deliberate defect the test uses to show that its checks can fail.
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
const SRC = join(here, '..', 'docpipe', 'editor', 'ui', 'src', 'prompts');
const P = await import(pathToFileURL(join(SRC, 'pure.ts')).href);
const N = await import(pathToFileURL(join(SRC, 'names.ts')).href);

/* a browser's storage that keeps what it is given, or refuses as a private window does */
function storage(job) {
  const kept = { ...(job.kept || {}) };
  const refuse = job.refuse || [];
  return () => {
    if (refuse.includes('storage')) throw new Error('refused');
    return {
      getItem: k => { if (refuse.includes('get')) throw new Error('refused'); return k in kept ? kept[k] : null; },
      setItem: (k, v) => { if (refuse.includes('set')) throw new Error('refused'); kept[k] = v; },
      kept,
    };
  };
}

function fold(job) {
  const store = storage(job);
  const steps = [];
  for (const step of job.steps) {
    if (step.op === 'write') P.writeFold(store, step.key, step.folded);
    else {
      let got = P.readFold(store, step.key);
      if (job.broken === 'inverted') got = !got;                                 // a column folded where the browser says it is not
      steps.push(got);
    }
  }
  return { reads: steps };
}

function pick(job) {
  let picked = [];
  const seen = [];
  for (const index of job.clicks) {
    picked = job.broken === 'nolimit' ? (picked.includes(index) ? picked.filter(i => i !== index) : [...picked, index])
      : P.pickedAfter(picked, index, job.limit);
    seen.push([...picked]);
  }
  return { seen };
}

function options(job) {
  const say = s => '<' + s + '>';
  let steps = P.stepOptions(job.steps, say);
  if (job.broken === 'no_kinds') steps = steps.map(o => ({ ...o, code: '' }));   // the kinds left out
  let fields = P.fieldOptions(job.fields, job.names);
  if (job.broken === 'raw') fields = fields.map(o => ({ value: o.value, label: o.value, code: '' }));   // the address shown as the name
  return { steps, fields };
}

function head(job) {
  const coord = k => '#' + k;
  return job.requests.map(r => {
    const h = P.requestHead(r, job.steps, job.fields, coord);
    return job.broken === 'kind_first' ? { name: r.kind, code: '' } : h;     // the kind shown instead of the step
  });
}

function changes(job) {
  const got = P.tableChanges(job.orig, job.table);
  if (job.broken === 'no_removed') got.removed = [];
  return got;
}

/* what the names tables hold */
function names() {
  return { prompts: N.PROMPT_NAMES, stages: N.STAGE_NAMES, modules: N.MODULE_NAMES, blocks: N.BLOCK_NAMES,
    one: [N.promptName('extraction/find'), N.promptName('no/such'), N.blockName('extraction', 'cut_off'), N.blockName('extraction', 'no_such'), N.stageName('visuals'), N.moduleName('chat')] };
}

const jobs = JSON.parse(readFileSync(0, 'utf8'));
const answers = jobs.map(job => {
  if (job.op === 'fold') return fold(job);
  if (job.op === 'pick') return pick(job);
  if (job.op === 'options') return options(job);
  if (job.op === 'head') return head(job);
  if (job.op === 'changes') return changes(job);
  if (job.op === 'names') return names();
  throw new Error('no op ' + job.op);
});
process.stdout.write(JSON.stringify(answers));
