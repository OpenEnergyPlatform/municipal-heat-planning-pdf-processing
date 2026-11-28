/* The rules of one tab (GET /api/rules?tab=): a drawer on the right with Check, Save and Discard. Closing keeps unsaved
   edits; opening it for another tab with unsaved edits asks first. Edits can be undone and redone (Ctrl+Z, Ctrl+Y while
   it is open), Discard asks first, and after a save the rules the server wrote are listed until the next edit. */
import { useEffect, useReducer, useRef } from 'react';
import { ActionIcon, Alert, Button, Code, Drawer, Group, List, Loader, Stack, Text, Tooltip } from '@mantine/core';
import { IconArrowBackUp, IconArrowForwardUp, IconCircleCheck } from '@tabler/icons-react';
import { api, apiR } from '../lib/api';
import { askConfirm, showError, showInfo } from '../lib/dialogs';
import { closeRules, loadState, openRules, setDirty, tabLabel, useRequests, useTabActions } from '../lib/nav';
import { rich, t, tn, tr } from '../lib/i18n';
import { clone, shown, wrote } from '../lib/util';
import { Report, type Reported } from '../components/Report';
import { Named } from '../components/Bits';
import { GroupedRules } from '../rules/RuleInputs';
import { editedRules, History, numbersFor, ruleChanged, savedList, type Saved } from '../rules/model';

interface State {
  tab: string | null; data: any; cur: Record<string, any>; report: Reported | null; busy: boolean; epoch: number; loading: boolean;
  error: string | null; focus: { name: string; n: number } | null;
  hist: History; saved: Saved | null;
  /* what the request logs of the harvest folder say about the rules that have a counter, by rule (nothing without a log) */
  says: Record<string, string[]>; seq: number; timer: number | null;
}

/* the rules a save wrote, from the save's answer */
function SavedRules({ s }: { s: Saved }) {
  return (
    <Alert color="teal" icon={<IconCircleCheck />} title={t('Saved {file} ({writes}).', { file: s.file, writes: wrote(s.writes) })}>
      {s.changed.length
        ? <Stack gap={4}>
            <Text size="sm">{tn(s.changed.length, 'This save changed {n} rule:', 'This save changed {n} rules:')}</Text>
            <List size="sm" spacing={2}>
              {s.changed.map(c => <List.Item key={c.name}><Named title={c.title} k={c.name} />: {shown(c.from)} → {shown(c.to)}</List.Item>)}
            </List>
            <Text size="xs" c="dimmed">{t('This list stays until the next edit.')}</Text>
          </Stack>
        : <Text size="sm">{t('This save changed no rule.')}</Text>}
    </Alert>
  );
}

export function RulesDrawer({ tab }: { tab: string | null }) {
  const ref = useRef<State>({ tab: null, data: null, cur: {}, report: null, busy: false, epoch: 0, loading: false, error: null,
    focus: null, hist: new History(), saved: null, says: {}, seq: 0, timer: null });
  const [, touch] = useReducer((x: number) => x + 1, 0);
  const RU = ref.current;
  const dirty = () => !!RU.data && RU.data.rules.some((r: any) => ruleChanged(r, RU.cur[r.name]));
  const stamp = () => JSON.stringify(RU.cur);

  /* what the request logs say about the rules with a counter, at the values now in the drawer */
  async function measure() {
    const d = RU.data;
    const seq = ++RU.seq;
    if (!d || !d.rules.some((r: any) => r.counted)) { RU.says = {}; touch(); return; }
    let says: Record<string, string[]> = {};
    try {
      const m = await api('POST', '/api/rules/measured', { numbers: numbersFor(d.rules, n => RU.cur[n]) });
      says = (m && m.says) || {};
    } catch { says = {}; }
    if (seq === RU.seq) { RU.says = says; touch(); }
  }
  const measureSoon = () => {
    if (RU.timer != null) window.clearTimeout(RU.timer);
    RU.timer = window.setTimeout(() => { RU.timer = null; void measure(); }, 500);
  };

  async function load(t: string) {
    RU.tab = t; RU.report = null; RU.saved = null; RU.data = null; RU.loading = true; RU.error = null; RU.says = {}; touch();
    try {
      const data = await api('GET', '/api/rules?tab=' + encodeURIComponent(t));
      RU.cur = {};
      for (const r of data.rules) RU.cur[r.name] = clone(r.value);
      RU.data = data; RU.epoch++; RU.hist.reset(stamp());
    } catch (e) { RU.error = (e as Error).message; }
    RU.loading = false; touch();
    if (RU.data) void measure();
  }

  useEffect(() => {
    if (tab == null) return;
    (async () => {
      if (RU.data && dirty()) {
        if (RU.tab === tab) return;                       // reopened: the edits are still there
        if (!await askConfirm(t('Rules'), t('The rules of the {tab} tab have unsaved edits. Drop them?', { tab: tabLabel(RU.tab!) }), t('Drop'))) {
          openRules(RU.tab!); return;
        }
      }
      await load(tab);
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  const isDirty = dirty();
  useEffect(() => { setDirty('rules', isDirty); });

  async function send(what: 'check' | 'save') {
    if (RU.busy || !RU.data) return;
    if (what === 'save' && !dirty()) return;
    const values: Record<string, any> = {};
    for (const r of RU.data.rules) if (ruleChanged(r, RU.cur[r.name])) values[r.name] = RU.cur[r.name];
    RU.busy = true; touch();
    try {
      const r = await apiR('/api/rules/' + what, what === 'save' ? { values, base: RU.data.base } : { values });
      if (what === 'save' && r.saved) {
        showInfo(t('Saved {file} ({writes}).', { file: r.file, writes: wrote(r.writes) }));
        RU.busy = false;
        loadState().catch(showError);
        await load(RU.tab!);
        RU.saved = savedList(r); touch();
        return;
      }
      RU.report = { source: what, r };
    } catch (e) { RU.report = { source: what, error: (e as Error).message }; }
    RU.busy = false; touch();
  }
  useTabActions('rules', { check: () => send('check'), save: () => send('save') });

  /* one edit of one rule: the steps back group the edits of a rule that follow each other */
  const edit = (name: string, v: any, reset?: boolean) => {
    RU.cur[name] = v; RU.report = null; RU.saved = null;
    if (reset) RU.epoch++;
    RU.hist.remember(stamp(), name, Date.now());
    touch();
    const one = RU.data && RU.data.rules.find((r: any) => r.name === name);
    if (one && one.counted_against) measureSoon();
  };
  const restore = (s: string) => {
    // a field being typed in keeps its own text while it has the focus: let go of it, so that it shows the value put back
    (document.activeElement as HTMLElement | null)?.blur?.();
    RU.cur = JSON.parse(s); RU.report = null; RU.saved = null; RU.epoch++; touch(); measureSoon();
  };
  const undo = () => { const s = RU.hist.back(); if (s != null) restore(s); };
  const redo = () => { const s = RU.hist.forward(); if (s != null) restore(s); };
  useEffect(() => {
    if (tab == null) return;
    const keys = (ev: KeyboardEvent) => {
      if (!(ev.ctrlKey || ev.metaKey)) return;
      const k = ev.key.toLowerCase();
      if (k === 'z' && !ev.shiftKey) { ev.preventDefault(); undo(); }
      else if (k === 'y' || (k === 'z' && ev.shiftKey)) { ev.preventDefault(); redo(); }
    };
    window.addEventListener('keydown', keys);
    return () => window.removeEventListener('keydown', keys);
  });

  const discard = async () => {
    if (!RU.data || !dirty()) return;
    const n = editedRules(RU.data.rules, name => RU.cur[name]).length;
    if (!await askConfirm(t('Discard changes'),
      tn(n, 'Discard the edit of {n} rule? Ctrl+Z brings it back.', 'Discard the edits of {n} rules? Ctrl+Z brings them back.'),
      t('Discard'))) return;
    for (const r of RU.data.rules) RU.cur[r.name] = clone(r.value);
    RU.hist.dropped(stamp());
    RU.report = null; RU.saved = null; RU.epoch++; touch(); measureSoon();
  };
  /* a rule a reason names: its group opens and it is shown (GroupedRules) */
  const onName = (name: string) => { RU.focus = { name, n: (RU.focus ? RU.focus.n : 0) + 1 }; touch(); };
  /* a rule another tab asks to show (the Stages tab, the first rule of a stage's group) */
  useRequests('rules', !!RU.data && !RU.loading, (payload: any) => { if (payload && payload.name) onName(payload.name); });

  /* what the request logs of the harvest folder say about a rule, in the row's extra slot; nothing where they say nothing */
  const extra = (r: any) => {
    const said: string[] = RU.says[r.name] || [];
    if (!said.length) return null;
    return (
      <Stack gap={2}>
        <Text size="xs" fw={600} c="dimmed">{t('The request logs of the harvest folder say:')}</Text>
        {said.map((s, i) => <Text key={i} size="xs" c="dimmed">{rich(tr(s))}</Text>)}
      </Stack>
    );
  };

  const d = RU.data;
  return (
    <Drawer opened={tab != null} onClose={closeRules} position="right" size={720} padding="md"
      title={<Text fw={700} size="lg">{t('Rules of the {tab} tab', { tab: tabLabel((RU.tab ?? tab) as string) })}</Text>}>
      {RU.loading && <Group justify="center" p="xl"><Loader /></Group>}
      {RU.error && <Text c="red">{RU.error}</Text>}
      {d && (
        <Stack gap="md">
          <Group justify="space-between" wrap="nowrap" align="flex-start">
            <Stack gap={2}>
              <Code>{d.file}</Code>
              {!d.exists && <Text size="sm" c="dimmed">{t('No file is written yet, so every rule has its default value. Saving a changed rule writes the file.')}</Text>}
            </Stack>
            <Group gap="xs" wrap="nowrap">
              <Tooltip label={t('Undo (Ctrl+Z)')}><ActionIcon variant="default" size="lg" disabled={!RU.hist.undo.length} onClick={undo} aria-label={t('Undo')}><IconArrowBackUp size={18} /></ActionIcon></Tooltip>
              <Tooltip label={t('Redo (Ctrl+Y)')}><ActionIcon variant="default" size="lg" disabled={!RU.hist.redo.length} onClick={redo} aria-label={t('Redo')}><IconArrowForwardUp size={18} /></ActionIcon></Tooltip>
              <Button variant="default" disabled={RU.busy} loading={RU.busy} onClick={() => send('check')}>{t('Check')}</Button>
              <Button disabled={RU.busy || !isDirty} onClick={() => send('save')}>{t('Save')}</Button>
              <Button variant="subtle" disabled={!isDirty} onClick={discard}>{t('Discard')}</Button>
            </Group>
          </Group>
          {d.cost && <Text size="sm" c="dimmed">{rich(tr(d.cost))}</Text>}
          {RU.saved && <SavedRules s={RU.saved} />}
          <Report R={RU.report} onName={onName} onReload={() => load(RU.tab!)} />
          {d.rules.length
            ? <GroupedRules rules={d.rules} epoch={RU.epoch} curOf={n => RU.cur[n]} focus={RU.focus} extra={extra}
                onChange={edit} />
            : <Text c="dimmed">{t('This profile has no rule for this tab, so there is nothing to set here.')}</Text>}
        </Stack>
      )}
    </Drawer>
  );
}
