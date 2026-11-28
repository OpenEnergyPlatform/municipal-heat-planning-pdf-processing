/* The section "Run" of the Flow tab (collapsed): what holds for the whole run and no step reads, with its value and where
   it comes from, set as in the rules drawer (the rules file of the profile); and the values of this machine, written
   only into the project file docpipe.toml that git does not track. A key is never shown and never written here. What is
   edited here is kept while the section is folded (runstate.ts) and counts as an edit of the Flow tab. */
import { useEffect, useState } from 'react';
import { Accordion, Alert, Button, Group, Loader, Paper, Stack, Text } from '@mantine/core';
import { rich, t, tr, useLang } from '../lib/i18n';
import { clone } from '../lib/util';
import { GroupedRules, RuleInput } from '../rules/RuleInputs';
import { Help, Named } from '../components/Bits';
import type { Panel } from './Settings';
import { changedMachine, changedRules } from './runedits';
import { discardMachine, discardRules, loadRun, RUN, saveMachine, saveRules, touchRun, useRun } from './runstate';

/* where a value in effect comes from, in words (the rules file, a setting of the start, the environment) */
const fromWords = (origin: string) => origin
  ? (/^(rules|flow)\.json of /.test(origin) ? t('standard in {file}', { file: tr(origin) }) : t('from the start: {origin}', { origin: tr(origin) }))
  : '';

export function RunSection({ P }: { P: Panel }) {
  useLang();
  useRun();
  const [opened, setOpened] = useState<string | null>(null);
  const edited = (!!RUN.data && Object.keys(changedRules(RUN.data.rules, RUN.cur)).length > 0)
    || Object.keys(changedMachine(P.data.run.machine, RUN.mcur)).length > 0;
  return (
    <Accordion variant="contained" value={opened} onChange={setOpened}>
      <Accordion.Item value="run">
        <Accordion.Control>{edited ? t('Run (edited, not saved)') : t('Run')}</Accordion.Control>
        <Accordion.Panel>{opened === 'run' ? <RunBody P={P} /> : null}</Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}

function RunBody({ P }: { P: Panel }) {
  useRun();
  useEffect(() => { if (!RUN.data) loadRun(); }, []);
  const run = RUN.data;
  const dirty = !!run && Object.keys(changedRules(run.rules, RUN.cur)).length > 0;
  return (
    <Stack gap="md">
      <Text size="sm" c="dimmed">{t('What holds for the whole run: no step reads it, so it is set here and not at a step.')}</Text>
      {RUN.error && <Alert color="red">{RUN.error}</Alert>}
      {!run && !RUN.error && <Group justify="center"><Loader size="sm" /></Group>}
      {run && (
        <>
          {run.rules.length
            ? <GroupedRules rules={run.rules} epoch={RUN.epoch} curOf={n => RUN.cur[n]}
                extra={r => <Text size="xs" c="dimmed">{t('In effect: {value} ({from})', { value: JSON.stringify(r.in_effect), from: fromWords(r.origin) || r.origin })}</Text>}
                onChange={(n, v, reset) => { RUN.cur[n] = v; RUN.report = null; if (reset) RUN.epoch++; touchRun(); }} />
            : <Text size="sm" c="dimmed">{t('Every rule of the Flow tab is read by a step.')}</Text>}
          {RUN.report && !RUN.report.saved && <Alert color="red">{rich(tr(RUN.report.message || ''))}</Alert>}
          {run.rules.length > 0 && (
            <Group gap="xs">
              <Button size="xs" disabled={RUN.busy || !dirty} loading={RUN.busy} onClick={() => saveRules(P.reload)}>{t('Save')}</Button>
              <Button size="xs" variant="subtle" disabled={!dirty} onClick={discardRules}>{t('Discard')}</Button>
              <Text size="xs" c="dimmed">{t('Saved in {file}', { file: run.file })}</Text>
            </Group>
          )}
        </>
      )}
      <Machine P={P} />
    </Stack>
  );
}

/* the values of this machine: written into the project file only, and only where git does not track it */
function Machine({ P }: { P: Panel }) {
  useRun();
  const rows = P.data.run.machine;
  const project = P.data.run.project;
  const curOf = (n: string, v: any) => (Object.prototype.hasOwnProperty.call(RUN.mcur, n) ? RUN.mcur[n] : v);
  const dirty = Object.keys(changedMachine(rows, RUN.mcur)).length > 0;
  return (
    <Stack gap="xs">
      <Text size="sm" fw={600}>{t('Values of this machine')}</Text>
      <Text size="xs" c="dimmed">{t('A value of this machine (an address, a folder) is written only into the project file, which git does not track, never into a file of the repository. A key is never shown and never written here: set it in .env or in the environment.')}</Text>
      {project && <Text size="xs" c="dimmed">{t('Project file: {file}', { file: project.file })}{project.exists ? '' : ' ' + t('(not written yet)')}</Text>}
      {project && project.refused && <Alert color="red" p="xs"><Text size="sm">{rich(tr(project.refused))}</Text></Alert>}
      {!rows.length && <Text size="sm" c="dimmed">{t('No rule of this profile is a value of the machine.')}</Text>}
      {rows.map(r => (
        <Paper key={r.name} withBorder radius="md" p="sm" data-machine={r.name}>
          <Stack gap={6}>
            <Named title={r.title} k={r.name} />
            <Help text={tr(r.help)} size="xs" />
            <RuleInput r={{ ...r, value: r.in_effect }} cur={curOf(r.name, r.in_effect)} epoch={RUN.mepoch}
              onChange={v => { RUN.mcur[r.name] = clone(v); RUN.mreport = null; touchRun(); }} />
            <Text size="xs" c="dimmed">{t('In effect: {value} ({from})', { value: JSON.stringify(r.in_effect), from: fromWords(r.origin) || r.origin })}{r.key ? ' · ' + t('key in the project file: {key}', { key: r.key }) : ''}</Text>
          </Stack>
        </Paper>
      ))}
      {RUN.mreport && !RUN.mreport.saved && <Alert color="red"><Text size="sm">{rich(tr(RUN.mreport.message || ''))}</Text></Alert>}
      {rows.length > 0 && (
        <Group gap="xs">
          <Button size="xs" disabled={RUN.mbusy || !dirty || !!(project && project.refused)} loading={RUN.mbusy} onClick={() => saveMachine(rows, P.reload)}>{t('Save in the project file')}</Button>
          <Button size="xs" variant="subtle" disabled={!dirty} onClick={discardMachine}>{t('Discard')}</Button>
        </Group>
      )}
    </Stack>
  );
}
