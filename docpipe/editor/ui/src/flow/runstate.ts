/* The edits of the section "Run" of the Flow tab (Run.tsx), kept outside the section: folding it, or looking at
   another part of the right column, drops none of them; the Flow tab counts them as its own unsaved edits (its dot, the
   warning on a switch of the profile and on closing the page) and saves them with the flow (Ctrl+S). The rules of the run
   go to the rules file, the values of this machine to the project file. */
import { api, apiR } from '../lib/api';
import { showError, showInfo } from '../lib/dialogs';
import { t } from '../lib/i18n';
import { Store, useStore } from '../lib/nav';
import { clone, wrote } from '../lib/util';
import type { MachineRule } from './model';
import { changedMachine, changedRules } from './runedits';
import type { Rule } from '../rules/RuleInputs';

export interface RunRules { rules: Rule[]; base: string | null; file: string }
export interface RunEdits {
  data: RunRules | null; cur: Record<string, any>; epoch: number; error: string | null; busy: boolean; report: any;
  mcur: Record<string, any>; mepoch: number; mbusy: boolean; mreport: any;
}
export const RUN: RunEdits = { data: null, cur: {}, epoch: 0, error: null, busy: false, report: null, mcur: {}, mepoch: 0, mbusy: false, mreport: null };
const version = new Store<number>(0);
export const touchRun = () => version.set(version.get() + 1);
/* the page draws again where the edits changed */
export const useRun = () => useStore(version);

export const rulesDirty = () => !!RUN.data && Object.keys(changedRules(RUN.data.rules, RUN.cur)).length > 0;
export const machineDirty = (rows: MachineRule[]) => Object.keys(changedMachine(rows, RUN.mcur)).length > 0;
export const runDirty = (rows: MachineRule[]) => rulesDirty() || machineDirty(rows);

/* the rules of the run, as the server has them now; the edits made are kept unless `fresh` (after a save) */
export async function loadRun(fresh = false) {
  try {
    const d = await api('GET', '/api/rules?tab=flow');
    // the rules of the Flow tab that no step reads: the run's own
    const rules: Rule[] = d.rules.filter((r: Rule) => !(r.steps || []).length && !r.machine && !r.secret);
    const kept = RUN.cur;
    RUN.data = { rules, base: d.base, file: d.file };
    RUN.cur = {};
    for (const r of rules) RUN.cur[r.name] = !fresh && Object.prototype.hasOwnProperty.call(kept, r.name) ? kept[r.name] : clone(r.value);
    RUN.epoch++; RUN.error = null;
  } catch (e) { RUN.error = (e as Error).message; }
  touchRun();
}

export async function saveRules(reload: () => void, saved?: () => void) {
  if (!RUN.data || RUN.busy) return;
  const values = changedRules(RUN.data.rules, RUN.cur);
  if (!Object.keys(values).length) return;
  RUN.busy = true; touchRun();
  try {
    const r = await apiR('/api/rules/save', { values, base: RUN.data.base });
    if (r.saved) { saved?.(); showInfo(t('Saved {file} ({writes}).', { file: r.file, writes: wrote(r.writes) })); RUN.report = null; await loadRun(true); reload(); }
    else RUN.report = r;
  } catch (e) { showError(e); }
  RUN.busy = false; touchRun();
}

export async function saveMachine(rows: MachineRule[], reload: () => void, saved?: () => void) {
  if (RUN.mbusy) return;
  const values = changedMachine(rows, RUN.mcur);
  if (!Object.keys(values).length) return;
  RUN.mbusy = true; touchRun();
  try {
    const r = await apiR('/api/machine/save', { values });
    if (r.saved) { saved?.(); showInfo(t('Saved {file} ({writes}).', { file: r.file, writes: wrote(r.writes) })); RUN.mcur = {}; RUN.mreport = null; RUN.mepoch++; reload(); }
    else RUN.mreport = r;
  } catch (e) { showError(e); }
  RUN.mbusy = false; touchRun();
}

/* what Ctrl+S and Save of the Flow tab do for the section: both parts that were edited, each with its own confirmation,
   which names the file */
/* saved: called at once when a save went through, before anything else is awaited (the Flow tab marks its own save as
   seen, so that it does not take it for a save made elsewhere) */
export async function saveRun(rows: MachineRule[], reload: () => void, saved?: () => void) {
  await saveRules(reload, saved);
  await saveMachine(rows, reload, saved);
}

export function discardRules() {
  if (!RUN.data) return;
  for (const r of RUN.data.rules) RUN.cur[r.name] = clone(r.value);
  RUN.report = null; RUN.epoch++; touchRun();
}
export function discardMachine() { RUN.mcur = {}; RUN.mreport = null; RUN.mepoch++; touchRun(); }
export function discardRun() { discardRules(); discardMachine(); }
