/* What the newest statistics of the harvest say, at the place where the owner decides (owner request 2026-11-27, point
   6): at a field and at a dimension, the states of the coordinates, the wordings the model mapped onto an entry although no
   spelling of the list matched, each with a button that takes the wording in as a spelling of that entry (a normal edit
   of the spec: Ctrl+Z takes it back, the next confirmed save writes it), and the answers outside the list, shown only.
   It says which file it read, and shows nothing where there is none. */
import { useState } from 'react';
import { Anchor, Badge, Box, Button, Card, Code, Group, Stack, Table, Text } from '@mantine/core';
import { errText, get } from '../lib/api';
import { t, tn } from '../lib/i18n';
import { Store, useStore } from '../lib/nav';
import { isObj } from '../lib/util';
import { axisOf, fieldOf, isSharedAt } from './model';
import { nameOf } from './names';
import { S, select, view, wordAdded } from './state';
import { axesOfField, outsideRows, statesOf, wordingRows, type StatsReply } from './stats';

const ST = new Store<{ reply: StatsReply | null; error: string | null }>({ reply: null, error: null });

/* reads the newest statistics file of the harvest folder again; the Spec tab does it each time it opens */
export async function loadStats() {
  try { ST.set({ reply: await get<StatsReply>('/api/stats'), error: null }); }
  catch (e) { ST.set({ reply: null, error: errText(e) }); }
}

/* the state of a coordinate in words; a state the page has no word for shows its key */
function stateName(state: string): string {
  switch (state) {
    case 'read': return t('read');
    case 'derived': return t('decided by the spec');
    case 'unstated': return t('not said in the document');
    case 'unbacked': return t('quote does not carry it');
    case 'exhausted': return t('still open when the budget ended');
    case 'unanswered': return t('no answer');
    case 'out_of_slice': return t('excluded by another coordinate');
    default: return state;
  }
}
const SHOWN = 15;

function States({ rows }: { rows: [string, number][] }) {
  return (
    <Group gap={6}>
      {rows.map(([state, n]) => <Badge key={state} variant="light" tt="none" color={state === 'read' || state === 'derived' ? 'teal' : 'gray'}>{stateName(state)}: {n}</Badge>)}
    </Group>
  );
}

/* the list of a dimension of a field (or of the field itself) as the spec writes it, and where it stands */
function listFor(uri: string | null, axis: string) {
  if (uri === null) {
    const shared = S.data.shared_axes && S.data.shared_axes[axis];
    return { where: { uri: null, name: axis, key: 'vocabulary' }, list: isObj(shared) ? shared.vocabulary : undefined };
  }
  if (axis === 'parameter') {
    const p = fieldOf(S.data, uri);
    return { where: { uri, name: null, key: 'vocabulary' }, list: p && isObj(p.vocabulary) ? p.vocabulary : undefined };
  }
  const a = axisOf(S.data, uri, axis);
  return { where: { uri: isSharedAt(S.data, uri, axis) ? null : uri, name: axis, key: 'vocabulary' }, list: a && isObj(a.vocabulary) ? a.vocabulary : undefined };
}

function Wordings({ uri, axis }: { uri: string | null; axis: string }) {
  const [all, setAll] = useState(false);
  const reply = ST.get().reply;
  const { where, list } = listFor(uri, axis);
  /* the field's own dimension names fields: a row whose entry is another field's is not this field's */
  const rows = wordingRows(reply && reply.stats, axis, list).filter(r => !(uri !== null && axis === 'parameter' && r.entry === null));
  if (!rows.length) return null;
  const shown = all ? rows : rows.slice(0, SHOWN);
  return (
    <Box>
      <Group gap={6}><Text size="sm" fw={600}>{t('Wordings read off the list')}</Text><Text size="xs" c="dimmed">{nameOf(axis)}</Text><Code>{axis}</Code></Group>
      <Text size="xs" c="dimmed" mb={4}>{t('The model chose an entry for these wordings although no spelling of the list matches them. Counted in coordinates.')}</Text>
      <Table withRowBorders={false} verticalSpacing={3} fz="xs">
        <Table.Tbody>
          {shown.map((r, i) => (
            <Table.Tr key={i}>
              <Table.Td>{r.wording}</Table.Td>
              <Table.Td ta="right">{r.coordinates}×</Table.Td>
              <Table.Td>
                {r.entry === null ? <Text size="xs" c="dimmed">{t('No entry of this list')}</Text>
                  : <Anchor component="button" type="button" size="xs" onClick={() => select({ t: 'entry', uri: where.uri, name: where.name, key: where.key, id: r.entry as string })}>{r.label || r.entry}</Anchor>}
              </Table.Td>
              <Table.Td>
                {r.entry === null ? null : (
                  <Button size="compact-xs" variant="light" disabled={r.held}
                    onClick={() => { wordAdded(where, r.entry as string, r.wording); }}>
                    {r.held ? t('Already a spelling') : t('Take as a spelling')}
                  </Button>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {rows.length > SHOWN ? <Anchor component="button" type="button" size="xs" onClick={() => setAll(!all)}>{all ? t('Show fewer') : tn(rows.length, 'Show all {n} wording', 'Show all {n} wordings')}</Anchor> : null}
    </Box>
  );
}

function Outside({ axis }: { axis: string }) {
  const reply = ST.get().reply;
  const rows = outsideRows(reply && reply.stats, axis);
  if (!rows.length) return null;
  return (
    <Box>
      <Group gap={6}><Text size="sm" fw={600}>{t('Answers outside the list')}</Text><Text size="xs" c="dimmed">{nameOf(axis)}</Text><Code>{axis}</Code></Group>
      <Text size="xs" c="dimmed" mb={4}>{t('The model gave an answer that is no entry of the list. It is shown for you to judge; nothing here is added to the spec.')}</Text>
      <Table withRowBorders={false} verticalSpacing={3} fz="xs">
        <Table.Tbody>
          {rows.slice(0, SHOWN).map((r, i) => (
            <Table.Tr key={i}>
              <Table.Td>{r.wording}</Table.Td>
              <Table.Td><Text size="xs" c="dimmed">{t('answer given:')} {r.given}</Text></Table.Td>
              <Table.Td ta="right">{r.answers}×</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {rows.length > SHOWN ? <Text size="xs" c="dimmed">{tn(rows.length - SHOWN, '{n} more answer', '{n} more answers')}</Text> : null}
    </Box>
  );
}

/* *uri* with no *name*: a field and each of its dimensions; *name* (with *uri* for a field's own dimension, without
   it for a shared one): that dimension */
export function StatsBox({ uri, name }: { uri: string | null; name: string | null }) {
  useStore(view);
  const reply = useStore(ST).reply;
  const stats = reply && reply.stats;
  if (!reply || !reply.file || !stats) return null;
  let axes: string[];
  if (name !== null) axes = [name];
  else {
    const p = uri === null ? undefined : fieldOf(S.data, uri);
    axes = [...new Set([...axesOfField(stats, uri || '').map(x => x[0]), ...(p && isObj(p.axes) ? Object.keys(p.axes) : [])])];
  }
  const states = axes.map(a => [a, statesOf(stats, uri, a)] as [string, [string, number][]]).filter(x => x[1].length);
  const parts = axes.some(a => wordingRows(stats, a, listFor(uri, a).list).filter(r => !(uri !== null && a === 'parameter' && r.entry === null)).length || outsideRows(stats, a).length);
  if (!states.length && !parts) return null;
  return (
    <Card withBorder p="sm">
      <Stack gap="sm">
        <Box>
          <Text size="sm" fw={650}>{t('What the last run found')}</Text>
          <Text size="xs" c="dimmed">{tn(stats.documents, 'From the statistics file {file}, written {written}: {n} document, {tuples} tuples.',
            'From the statistics file {file}, written {written}: {n} documents, {tuples} tuples.', {
            file: reply.file, written: reply.written || '', tuples: stats.tuples })}</Text>
        </Box>
        {states.length ? (
          <Box>
            <Text size="sm" fw={600}>{t('Coordinates by state')}</Text>
            <Stack gap={4} mt={2}>
              {states.map(([axis, rows]) => (
                <Box key={axis}>
                  <Group gap={6}><Text size="xs">{nameOf(axis)}</Text><Code>{axis}</Code></Group>
                  <States rows={rows} />
                </Box>
              ))}
            </Stack>
          </Box>
        ) : null}
        {axes.map(a => <Wordings key={'w' + a} uri={uri} axis={a} />)}
        {axes.map(a => <Outside key={'o' + a} axis={a} />)}
      </Stack>
    </Card>
  );
}
