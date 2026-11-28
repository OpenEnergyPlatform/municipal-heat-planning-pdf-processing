/* The data files of the profile that no other tab edits (owner request 2026-11-19, A2): the regions of a profile with their
   spellings, the exceptions of a register, the word lists (GET /api/data). A file a person keeps is edited entry by entry,
   checked and saved on its own or with the tab (POST /api/data/check, /api/data/save); a file a fetch writes is only shown,
   since the next fetch writes it again: a schema as a tree of its classes and slots, a list of spellings with the ones
   marked that stand in a file a person keeps. An entry is edited as the JSON it is in the file. */
import { useEffect, useReducer, useRef, type MutableRefObject } from 'react';
import { Accordion, ActionIcon, Alert, Badge, Button, Code, Group, Loader, Stack, Table, Text, TextInput } from '@mantine/core';
import { IconCheck, IconDeviceFloppy, IconPlus, IconTrash } from '@tabler/icons-react';
import { api, apiR, isNetworkError } from '../lib/api';
import { LoadError } from '../components/LoadError';
import { askConfirm, showError, showInfo } from '../lib/dialogs';
import { rich, t, tn, tr, trCheck } from '../lib/i18n';
import { AreaBox, TextBox } from '../components/Inputs';
import { Muted } from '../components/Bits';
import { jsonSyntax } from './jsonSyntax';
import { lineOfData, type SaveLine } from './saveLine';

/* how many entries of a file are shown before "Show more" */
const PAGE = 50;
/* how long the page waits after an edit before it asks the server what a Save would write */
const WAIT_MS = 600;

interface Open {
  d: any; rows: [string, string][]; filter: string; shown: number; problems: string[]; busy: boolean; err: string | null;
  newKey: string; newValue: string;
  /* what a Save would write, from the last check of the edit; null where it is not asked yet */
  line: SaveLine | null;
  /* the file changed on disk since the page read it */
  moved: boolean;
}

/* what the Sources tab asks of its data files: which have edits, check or save them all, drop every edit */
export interface DataHandle {
  dirtyNames: () => string[];
  run: (what: 'check' | 'save') => Promise<{ done: string[]; failed: string[] }>;
  discard: () => Promise<void>;
  /* the list and every open file as the server has them now; edits are replaced (the caller asked before) */
  reload: () => Promise<void>;
}
type Sent = 'saved' | 'checked' | 'failed';

const textOf = (value: any) => JSON.stringify(value);
const rowsOf = (entries: Record<string, any>): [string, string][] => Object.entries(entries || {}).map(([k, v]) => [k, textOf(v)]);

/* the entries the rows stand for; null with the key and the place of the JSON mistake of the entry whose text is no JSON */
function entriesOf(rows: [string, string][]): { entries: Record<string, any> | null; bad: { key: string; line: number; column: number } | null } {
  const entries: Record<string, any> = {};
  for (const [key, text] of rows) {
    const at = jsonSyntax(text);
    if (at) return { entries: null, bad: { key, ...at } };
    entries[key] = JSON.parse(text);
  }
  return { entries, bad: null };
}

function dirtyOf(o: Open): boolean {
  const original = rowsOf(o.d.entries);
  return o.rows.length !== original.length || o.rows.some(([k, v], i) => k !== original[i][0] || v !== original[i][1]);
}

const syntaxProblem = (b: { key: string; line: number; column: number }) =>
  t('{key}: the entry is no JSON; the mistake is at line {line}, column {column}', { key: b.key, line: b.line, column: b.column });

export function DataFiles({ onDirty, handle, onSaved }: { onDirty: (names: string[]) => void; handle?: MutableRefObject<DataHandle | null>; onSaved?: () => void }) {
  const R = useRef({ list: null as any[] | null, err: null as string | null, net: false, open: new Map<string, Open>() });
  const [, touch] = useReducer((x: number) => x + 1, 0);
  const D = R.current;

  async function load() {
    try { D.list = (await api('GET', '/api/data')).files || []; D.err = null; D.net = false; }
    catch (e) { if (D.list) showError(e); else { D.err = (e as Error).message; D.net = isNetworkError(e); } }
    touch();
  }
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { onDirty([...D.open].filter(([, o]) => dirtyOf(o)).map(([name]) => name)); });

  async function openFile(name: string) {
    if (D.open.has(name)) return;
    try {
      const d = await api('GET', '/api/data/file?name=' + encodeURIComponent(name));
      D.open.set(name, { d, rows: rowsOf(d.entries), filter: '', shown: PAGE, problems: [], busy: false, err: null, newKey: '', newValue: '', line: null, moved: false });
    } catch (e) { showError(e); }
    touch();
  }

  /* Check or Save of one file; a save is checked first, so what the server refuses is said in the page's words */
  async function send(name: string, what: 'check' | 'save'): Promise<Sent> {
    const o = D.open.get(name);
    if (!o || o.busy) return 'failed';
    const { entries, bad } = entriesOf(o.rows);
    if (!entries) {
      o.problems = [syntaxProblem(bad!)]; o.line = { kind: 'syntax', ...bad! }; touch();
      return 'failed';
    }
    o.busy = true; o.err = null; o.moved = false; touch();
    let sent: Sent = 'failed';
    try {
      const c = await apiR('/api/data/check', { name, entries });
      o.problems = c.problems || [];
      o.line = lineOfData(c);
      if (!c.ok) { o.busy = false; touch(); return 'failed'; }
      if (what === 'check') {
        showInfo(c.changed
          ? t('The entries can be written: {added} added, {edited} changed, {removed} removed.', {
            added: (c.added || []).length, edited: (c.edited || []).length, removed: (c.removed || []).length })
          : t('Nothing is changed.'));
        sent = 'checked';
      } else {
        const r = await apiR('/api/data/save', { name, entries, base: o.d.sha256 });
        o.problems = r.problems || [];
        if (r.saved) {
          onSaved?.();
          showInfo(t('Saved {file}: {added} added, {edited} changed, {removed} removed.', {
            file: r.file, added: (r.added || []).length, edited: (r.edited || []).length, removed: (r.removed || []).length }));
          D.open.delete(name);
          await load();
          await openFile(name);
          return 'saved';
        }
        if (r.reason === 'moved') o.moved = true;
        else o.err = tr(r.message || '');
      }
    } catch (e) { o.err = (e as Error).message; }
    o.busy = false; touch();
    return sent;
  }

  /* the file as it is on disk now; asks first where the page holds edits of it */
  async function reload(name: string) {
    const o = D.open.get(name);
    if (o && dirtyOf(o) && !await askConfirm(t('Reload from disk'), t('{file} has edits that are not saved; they are replaced by the file as it is on disk now.', { file: name }), t('Replace my edits'))) return;
    D.open.delete(name);
    await load();
    await openFile(name);
  }

  if (handle) {
    handle.current = {
      dirtyNames: () => [...D.open].filter(([, o]) => dirtyOf(o)).map(([name]) => name),
      run: async (what) => {
        const done: string[] = [], failed: string[] = [];
        for (const [name, o] of [...D.open]) {
          if (!dirtyOf(o)) continue;
          ((await send(name, what)) === 'failed' ? failed : done).push(name);
        }
        return { done, failed };
      },
      discard: async () => {
        const names = [...D.open.keys()];
        D.open.clear();
        await load();
        for (const name of names) await openFile(name);
      },
      reload: async () => {
        const names = [...D.open.keys()];
        D.open.clear();
        await load();
        for (const name of names) await openFile(name);
      },
    };
  }

  if (D.err) return <LoadError message={D.err} network={D.net} m="0" onRetry={() => { D.err = null; touch(); void load(); }} />;
  if (!D.list) return <Group gap="xs"><Loader size="xs" /><Muted>{t('Reading the data files…')}</Muted></Group>;
  if (!D.list.length) return null;
  return (
    <Stack gap="xs">
      <Text fw={700} size="lg">{t('Data files of the profile')}</Text>
      <Muted>{t('What the profile reads besides the spec, the prompts and the rules: a file kept by hand is edited here, a file written by a fetch is only shown, because the next fetch writes it again.')}</Muted>
      <Accordion multiple variant="separated" onChange={(names: string[]) => names.forEach(openFile)}>
        {D.list.map(f => {
          const o = D.open.get(f.name);
          return (
            <Accordion.Item key={f.name} value={f.name}>
              <Accordion.Control>
                <Group gap="xs" wrap="nowrap">
                  <Code>{f.name}</Code>
                  <Badge variant="light" color={f.kept ? 'teal' : 'gray'}>{f.kept ? t('kept by hand') : t('written by a fetch')}</Badge>
                  <Text size="sm" c="dimmed">{tn(f.entries, '{n} entry', '{n} entries')}</Text>
                  {o && dirtyOf(o) && <Badge color="orange" variant="light">{t('unsaved changes')}</Badge>}
                </Group>
              </Accordion.Control>
              <Accordion.Panel>
                <Stack gap="xs">
                  <Text size="sm">{rich(tr(f.about))}</Text>
                  {!o ? <Loader size="xs" /> : <FileBody name={f.name} o={o} kept={f.kept} touch={touch} send={(what) => send(f.name, what)} reload={() => reload(f.name)} />}
                </Stack>
              </Accordion.Panel>
            </Accordion.Item>
          );
        })}
      </Accordion>
    </Stack>
  );
}

/* what a Save would write, in words */
function LineText({ line, file }: { line: SaveLine | null; file: string }) {
  if (!line) return null;
  let said: string;
  switch (line.kind) {
    case 'nothing': said = t('Saving writes nothing.'); break;
    case 'writes': said = t('Saving writes {file}: {added} added, {edited} changed, {removed} removed.', { file, added: line.added, edited: line.edited, removed: line.removed }); break;
    case 'syntax': said = t('Saving is not possible yet: the entry of {key} is no JSON (line {line}, column {column}).', { key: line.key, line: line.line, column: line.column }); break;
    default: said = tn(line.problems, 'Saving is not possible yet: {n} problem, named above.', 'Saving is not possible yet: {n} problems, named above.');
  }
  return <Text size="xs" c="dimmed">{said}</Text>;
}

function FileBody({ name, o, kept, touch, send, reload }: {
  name: string; o: Open; kept: boolean; touch: () => void; send: (what: 'check' | 'save') => void; reload: () => void;
}) {
  const needle = o.filter.trim().toLowerCase();
  const matching = o.rows.map((row, i) => ({ row, i })).filter(({ row }) => !needle
    || row[0].toLowerCase().includes(needle) || row[1].toLowerCase().includes(needle));
  const shown = matching.slice(0, o.shown);
  const dirty = dirtyOf(o);
  /* the edit as one text: what the server is asked again for when it changes */
  const edit = o.rows.map(([k, v]) => k + '\u0000' + v).join('\u0001');
  useEffect(() => {
    if (!kept) return;
    if (!dirty) { if (o.line) { o.line = null; touch(); } return; }
    let cancelled = false;
    const timer = setTimeout(async () => {
      const { entries, bad } = entriesOf(o.rows);
      if (!entries) { o.line = { kind: 'syntax', ...bad! }; touch(); return; }
      try {
        const c = await apiR('/api/data/check', { name, entries });
        if (cancelled) return;
        o.line = lineOfData(c);
        o.problems = c.problems || [];
        touch();
      } catch { /* the line stays as it was; the Check button says why */ }
    }, WAIT_MS);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [edit]); // eslint-disable-line react-hooks/exhaustive-deps
  if (o.d.view === 'schema') return <SchemaView d={o.d} />;
  const marks = o.d.marks && o.d.marks.spellings;
  return (
    <Stack gap="xs">
      <Group gap="xs">
        <TextInput placeholder={t('Search keys and entries')} value={o.filter} onChange={e => { o.filter = e.currentTarget.value; o.shown = PAGE; touch(); }} w={320} />
        <Text size="sm" c="dimmed">{t('{m} of {total} entries', { m: matching.length, total: o.rows.length })}</Text>
        {kept && <Button size="xs" variant="default" leftSection={<IconCheck size={14} />} disabled={o.busy} onClick={() => send('check')}>{t('Check')}</Button>}
        {kept && <Button size="xs" leftSection={<IconDeviceFloppy size={14} />} disabled={o.busy || !dirty} onClick={() => send('save')}>{t('Save')}</Button>}
      </Group>
      {kept && dirty && <LineText line={o.line} file={name} />}
      {o.moved && (
        <Alert color="red" title={t('The file changed on disk')}>
          <Stack gap="xs">
            <Text size="sm">{t('{file} changed on disk since the page loaded it. Nothing was written.', { file: name })}</Text>
            <Button size="xs" variant="white" color="red" onClick={reload}>{t('Reload from disk')}</Button>
          </Stack>
        </Alert>
      )}
      {o.err && <Alert color="red">{o.err}</Alert>}
      {o.problems.length > 0 && <Alert color="red">{o.problems.slice(0, 12).map((p, i) => <div key={i}>{rich(trCheck(p))}</div>)}</Alert>}
      {marks && <Muted>{t('A spelling in teal stands in {file} too; the others are what the OEKG itself calls the region.', { file: o.d.marks.file })}</Muted>}
      <Table striped withTableBorder>
        <Table.Thead><Table.Tr><Table.Th w="30%">{t('key')}</Table.Th><Table.Th>{t('entry')}</Table.Th>{kept && <Table.Th w={40} />}</Table.Tr></Table.Thead>
        <Table.Tbody>
          {shown.map(({ row, i }) => (
            <Table.Tr key={row[0]}>
              <Table.Td><Code style={{ wordBreak: 'break-all' }}>{row[0]}</Code></Table.Td>
              <Table.Td>{kept
                ? <AreaBox mono minRows={1} maxRows={8} value={row[1]} aria-label={row[0]} onText={text => { o.rows[i] = [row[0], text]; touch(); }} />
                : marks && Array.isArray(marked(row[1]))
                  ? <Group gap={4}>{marked(row[1]).map((w: string, j: number) => (
                    <Badge key={j} variant={(marks[row[0]] || []).includes(w) ? 'light' : 'outline'} color={(marks[row[0]] || []).includes(w) ? 'teal' : 'gray'}
                      title={(marks[row[0]] || []).includes(w) ? t('Stands in {file}', { file: o.d.marks.file }) : undefined} style={{ textTransform: 'none' }}>{w}</Badge>))}</Group>
                  : <Code block style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word', maxHeight: 160, overflow: 'auto' }}>{row[1]}</Code>}</Table.Td>
              {kept && <Table.Td><ActionIcon variant="subtle" color="red" aria-label={t('Remove the entry')} title={t('Remove the entry')}
                onClick={() => { o.rows.splice(i, 1); touch(); }}><IconTrash size={16} /></ActionIcon></Table.Td>}
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {matching.length > shown.length && <Button size="xs" variant="default" onClick={() => { o.shown += PAGE; touch(); }}>{t('Show {n} more', { n: Math.min(PAGE, matching.length - shown.length) })}</Button>}
      {kept && (
        <Group gap="xs" align="flex-end" wrap="nowrap">
          <TextBox mono label={t('New key')} value={o.newKey} onText={text => { o.newKey = text; touch(); }} w={260} />
          <TextBox mono label={t('Its entry, as JSON')} value={o.newValue} onText={text => { o.newValue = text; touch(); }} style={{ flex: 1 }} />
          <Button variant="default" leftSection={<IconPlus size={16} />}
            disabled={!o.newKey.trim() || !o.newValue.trim() || o.rows.some(r => r[0] === o.newKey.trim())}
            onClick={() => { o.rows.push([o.newKey.trim(), o.newValue.trim()]); o.newKey = ''; o.newValue = ''; touch(); }}>{t('Add the entry')}</Button>
        </Group>
      )}
    </Stack>
  );
}

/* an entry's JSON text as the value it is, undefined where it is no JSON */
function marked(text: string): any {
  try { return JSON.parse(text); } catch { return undefined; }
}

/* A schema file as the tree of its classes and slots, read only; what the schema says about itself is shown as the
   source writes it. */
function SchemaView({ d }: { d: any }) {
  const s = d.schema;
  if (!s) return <Muted>{t('The file is not there yet; a fetch writes it.')}</Muted>;
  return (
    <Stack gap="xs">
      <Text size="sm" fw={600}>{s.title || s.id}</Text>
      <Muted>{d.fetched_at ? t('Last fetch: {at}', { at: d.fetched_at }) : t('Never fetched; this is the file the profile came with.')}</Muted>
      {s.source && <Muted>{t('Source: {source}', { source: s.source })}</Muted>}
      <Text size="sm" fw={600}>{tn(s.classes.length, '{n} class', '{n} classes')}</Text>
      <Accordion multiple variant="contained">
        {s.classes.map((c: any) => (
          <Accordion.Item key={c.name} value={c.name}>
            <Accordion.Control><Group gap="xs"><Code>{c.name}</Code>{c.uri && <Code fz={11} c="dimmed">{c.uri}</Code>}</Group></Accordion.Control>
            <Accordion.Panel>
              <Stack gap="xs">
                {c.about && <Text size="sm">{c.about}</Text>}
                <Table withTableBorder>
                  <Table.Thead><Table.Tr><Table.Th>{t('property')}</Table.Th><Table.Th>{t('term')}</Table.Th><Table.Th>{t('kind of value')}</Table.Th></Table.Tr></Table.Thead>
                  <Table.Tbody>
                    {c.slots.map((p: any) => (
                      <Table.Tr key={p.name}><Table.Td><Code>{p.name}</Code></Table.Td><Table.Td>{p.uri ? <Code>{p.uri}</Code> : null}</Table.Td><Table.Td>{p.range}</Table.Td></Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Stack>
            </Accordion.Panel>
          </Accordion.Item>
        ))}
      </Accordion>
      <Text size="sm" fw={600}>{tn(s.slots.length, '{n} property', '{n} properties')}</Text>
      <Table withTableBorder striped>
        <Table.Thead><Table.Tr><Table.Th>{t('property')}</Table.Th><Table.Th>{t('term')}</Table.Th><Table.Th>{t('kind of value')}</Table.Th></Table.Tr></Table.Thead>
        <Table.Tbody>
          {s.slots.map((p: any) => (
            <Table.Tr key={p.name}><Table.Td><Code>{p.name}</Code>{p.required ? ' *' : ''}</Table.Td><Table.Td>{p.uri ? <Code>{p.uri}</Code> : null}</Table.Td><Table.Td>{p.range}</Table.Td></Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {s.enums.length > 0 && <Muted>{t('Lists of values: {names}', { names: s.enums.map((e: any) => e.name + ' (' + e.values + ')').join(', ') })}</Muted>}
    </Stack>
  );
}
