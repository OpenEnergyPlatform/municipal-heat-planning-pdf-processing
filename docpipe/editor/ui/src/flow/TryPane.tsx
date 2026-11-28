/* Dry run: the flow run on one document with placeholder answers (POST /api/flow/try); nothing is sent to a model. */
import { Alert, Button, Group, List, NativeSelect, Stack, Table, Text, TextInput, Title } from '@mantine/core';
import { IconPlayerPlay } from '@tabler/icons-react';
import { rich, t, tr, trCheck, useLang } from '../lib/i18n';
import { DocPicker } from './DocPicker';
import { parsePages } from './pages';
import type { Subject } from './model';

export interface TryState { doc: string; pages: string; mode: string }

/* why a step after the reading was not tried, in words (flowtry.py: NOTHING_TO_DO, LOOKS_UP, WRITES, FAILED) */
const whyNot = (why: string, detail?: string): string => ({
  profile: t('This profile has nothing to do at this step, so a run does nothing there either.'),
  lookup: t('It looks things up on its own, which a dry run cannot hold back, so it is not run.'),
  writes: t('It writes files, which a dry run never does.'),
  failed: t('It stopped on an error: {detail}', { detail: detail || '' }),
} as Record<string, string>)[why] || why;

export function TryPane({ st, set, trying, trial, run, subjects, stepName }: {
  st: TryState; set: (s: Partial<TryState>) => void; trying: boolean; trial: any; run: () => void; subjects: Subject[];
  /* the name of a step of the drawing by its id */
  stepName: (id: string) => string;
}) {
  useLang();
  /* the words of the states of a dimension: the condition property "state" of the subject "coordinate" */
  const stateProp = (subjects.find(x => x.name === 'coordinate')?.props || []).find(p => p.name === 'state');
  const stateWord = (code: string) => tr((stateProp?.words || {})[code] || code);
  const pages = parsePages(st.pages);
  const bad = 'error' in pages && !!st.doc;
  const notTried: { id: string; why: string; detail?: string }[] = (trial && trial.ends && trial.ends.not_tried) || [];
  return (
    <Stack gap="md">
      <Title order={4}>{t('Dry run')}</Title>
      <Text size="sm" c="dimmed">{t('A dry run goes through the flow as it stands here on one document and answers every request with a placeholder. Nothing is sent to a model. Afterwards each step shows how many requests it would send. To change it: choose the document, its pages and the kind of placeholder answers below.')}</Text>
      <DocPicker value={st.doc} onChange={doc => set({ doc })} />
      <TextInput label={t('pages')} placeholder={t('e.g. 12, 3-9 or 3-5, 8')} w={220} value={st.pages} onChange={e => set({ pages: e.currentTarget.value })}
        description={t('only with a document')}
        error={bad ? t('the pages are not understood: write one page like 12, a range like 3-9, or several of them separated by commas like 3-5, 8') : undefined} />
      <NativeSelect label={t('answers')} value={st.mode} onChange={e => set({ mode: e.currentTarget.value })}
        data={[{ value: 'nothing', label: t("nothing found (a find names its chunk's first number, or first word for a field of words; every other answer is empty)") },
          { value: 'first_line', label: t('first line (every answer names the first line shown)') }]} />
      <Group><Button leftSection={<IconPlayerPlay size={16} />} loading={trying} disabled={bad} onClick={run}>{t('Dry run')}</Button></Group>
      {trial && trial.error && <Alert color="red">{rich(trCheck(trial.error))}</Alert>}
      {trial && !trial.error && (
        <Stack gap="xs">
          <Text size="sm" c="dimmed">{rich(tr(trial.said))}</Text>
          <Text size="sm">{trial.groups
            ? t('The dry run would send {requests} requests and nothing was sent. It found {values} values in {chunks} chunks, and {groups} of these chunks span several sections, tables or figures. Each step shows its own count, and a step you choose shows its first request.', { requests: trial.requests, values: trial.values, chunks: trial.pieces, groups: trial.groups })
            : t('The dry run would send {requests} requests and nothing was sent. It found {values} values in {chunks} chunks. Each step shows its own count, and a step you choose shows its first request.', { requests: trial.requests, values: trial.values, chunks: trial.pieces })}</Text>
          {trial.ends && (
            <Text size="sm">{t('The steps after a document is read (the calculation, the catalogue, the choices) were tried on the {rows} rows the dry run made up, with the same placeholder answers.', { rows: trial.ends.rows })}</Text>
          )}
          {notTried.length > 0 && (
            <Alert color="yellow" title={t('Not tried ({n})', { n: notTried.length })}>
              <List size="sm" spacing={2}>
                {notTried.map(s => <List.Item key={s.id}><b>{stepName(s.id)}</b> <span className="dp-mono">{s.id}</span>: {whyNot(s.why, s.detail)}</List.Item>)}
              </List>
            </Alert>
          )}
          {Object.keys(trial.states || {}).length > 0 && (
            <Table withTableBorder>
              <Table.Thead><Table.Tr><Table.Th>{t('dimension')}</Table.Th><Table.Th>{t('states')}</Table.Th></Table.Tr></Table.Thead>
              <Table.Tbody>
                {Object.entries(trial.states as Record<string, Record<string, number>>).map(([c, s]) => (
                  <Table.Tr key={c}><Table.Td className="dp-mono">{c}</Table.Td><Table.Td>{Object.entries(s).map(([k, v]) => stateWord(k) + ' ' + v).join(', ')}</Table.Td></Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          )}
        </Stack>
      )}
    </Stack>
  );
}
