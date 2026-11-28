/* The Spec tab of `docpipe edit`. On the left what the spec has: its fields, the dimensions several fields share, the order
   of the questions, the fields of the whole document, the value types. In the middle the one chosen: a field as a drawing
   of where its lists come from in the ontology, what it asks of each value and the entries the model chooses from; a
   shared dimension as a dictionary of its entries with the words of the plans. On the right the settings of what is
   selected. Above them the toolbar and what the last check says. The parts are in ../spec. */
import { useEffect, useState } from 'react';
import { ReactFlowProvider } from '@xyflow/react';
import { ActionIcon, Alert, Badge, Box, Button, Center, Code, Group, Loader, Text, Tooltip } from '@mantine/core';
import { IconArrowBackUp, IconArrowForwardUp, IconArrowsShuffle, IconCheck, IconDeviceFloppy, IconFocusCentered, IconLayoutSidebar, IconLayoutSidebarRight, IconX } from '@tabler/icons-react';
import { ElsewhereBar, LoadError } from '../components/LoadError';
import { isNetworkError } from '../lib/api';
import { showError } from '../lib/dialogs';
import { t } from '../lib/i18n';
import { dirtyStore, stateStore, tabStore, useRevisionSync, useStore, useTabActions, useRequests } from '../lib/nav';
import { discard, doCheck, doSave, H, loadAll, meta, redo, reveal, S, sync as ownSync, takeData, touch, undo, view } from '../spec/state';
import { FieldCanvas, untangleField } from '../spec/Canvas';
import { Dictionary } from '../spec/Dictionary';
import { readFolds, writeFolds, type Folds } from '../spec/folds';
import { loadStats } from '../spec/StatsBox';
import { Nav, OrderPage, PlanPage, SpecPage, TypesPage } from '../spec/Pages';
import { ListModal, Main } from '../spec/Main';
import { ResultPanel } from '../spec/Panel';
import '../spec/spec.css';

/* a profile with only a draft of its spec: what it still lacks, said above the drawing */
function DraftNote() {
  useStore(meta);
  if (!S.draft) return null;
  return (
    <Alert color="yellow" mx="md" mt="xs" title={t('A draft of the spec')}>
      {t('This profile has a draft of its spec and no spec yet. Saving keeps the draft; once it lacks nothing, saving also writes the spec.')}
      {S.missing.length ? (
        <Box component="ul" my={4}>{S.missing.map((m, i) => <li key={i}>{m}</li>)}</Box>
      ) : <Box mt={4}>{t('It lacks nothing: save to write the spec.')}</Box>}
    </Alert>
  );
}

function Toolbar({ folds, fold }: { folds: Folds; fold: (which: keyof Folds) => void }) {
  useStore(meta);
  const page = useStore(stateStore);
  const field = S.view.t === 'field' ? S.view.uri : null;
  return (
    <Group px="md" py={8} gap="sm" justify="space-between" className="gr-bar" wrap="nowrap">
      <Group gap="sm" wrap="nowrap" style={{ minWidth: 0 }}>
        <Tooltip label={folds.nav ? t('Show the list of fields') : t('Hide the list of fields')}>
          <ActionIcon variant={folds.nav ? 'default' : 'light'} size="lg" onClick={() => fold('nav')} aria-pressed={!folds.nav}
            aria-label={folds.nav ? t('Show the list of fields') : t('Hide the list of fields')}><IconLayoutSidebar size={18} /></ActionIcon>
        </Tooltip>
        <Tooltip label={folds.panel ? t('Show the settings') : t('Hide the settings')}>
          <ActionIcon variant={folds.panel ? 'default' : 'light'} size="lg" onClick={() => fold('panel')} aria-pressed={!folds.panel}
            aria-label={folds.panel ? t('Show the settings') : t('Hide the settings')}><IconLayoutSidebarRight size={18} /></ActionIcon>
        </Tooltip>
        {page ? <Code>{page.spec}</Code> : null}
        {S.dirty ? <Badge color="yellow" variant="light" tt="none">{t('edited, not saved')}</Badge> : null}
      </Group>
      <Group gap={6} wrap="nowrap">
        <Tooltip label={t('Undo (Ctrl+Z)')}><ActionIcon variant="default" size="lg" disabled={!H.undo.length || S.busy} onClick={undo} aria-label={t('Undo')}><IconArrowBackUp size={18} /></ActionIcon></Tooltip>
        <Tooltip label={t('Redo (Ctrl+Y)')}><ActionIcon variant="default" size="lg" disabled={!H.redo.length || S.busy} onClick={redo} aria-label={t('Redo')}><IconArrowForwardUp size={18} /></ActionIcon></Tooltip>
        {field ? (
          <>
            <Tooltip label={t('Show the whole drawing')}><ActionIcon variant="default" size="lg" onClick={() => { S.fit++; touch(); }} aria-label={t('Show the whole drawing')}><IconFocusCentered size={18} /></ActionIcon></Tooltip>
            <Tooltip label={t('Order the lists of the ontology so that as few arrows cross as possible')} multiline w={260}>
              <Button variant="default" leftSection={<IconArrowsShuffle size={16} />} onClick={() => untangleField(field)}>{t('Untangle arrows')}</Button>
            </Tooltip>
          </>
        ) : null}
        <Button variant="default" leftSection={<IconCheck size={16} />} loading={S.busy} title={t('Ctrl+Enter')} onClick={() => doCheck()}>{t('Check')}</Button>
        <Button leftSection={<IconDeviceFloppy size={16} />} disabled={S.busy || !S.dirty} title={t('Ctrl+S')} onClick={() => doSave(false)}>{t('Save')}</Button>
        <Button variant="default" leftSection={<IconX size={16} />} disabled={S.busy || !S.dirty} onClick={() => void discard()}>{t('Discard')}</Button>
      </Group>
    </Group>
  );
}

/* Ctrl+Z and Ctrl+Y while the Spec tab is open and no text is being typed */
function useUndoKeys() {
  useEffect(() => {
    const keys = (ev: KeyboardEvent) => {
      const cur = tabStore.get();
      if (cur.tab !== 'spec' || cur.rules || !(ev.ctrlKey || ev.metaKey)) return;
      const el = ev.target as HTMLElement | null;
      if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable)) return;
      const k = ev.key.toLowerCase();
      if (k === 'z' && !ev.shiftKey) { ev.preventDefault(); undo(); }
      else if (k === 'y' || (k === 'z' && ev.shiftKey)) { ev.preventDefault(); redo(); }
    };
    window.addEventListener('keydown', keys);
    return () => window.removeEventListener('keydown', keys);
  }, []);
}

/* what the middle shows */
function Center_() {
  useStore(view);
  const v = S.view;
  if (v.t === 'field') return <ReactFlowProvider><FieldCanvas uri={v.uri} /></ReactFlowProvider>;
  if (v.t === 'shared') return <Dictionary key={v.name} name={v.name} />;
  if (v.t === 'order') return <OrderPage />;
  if (v.t === 'plan') return <PlanPage />;
  if (v.t === 'types') return <TypesPage />;
  return <SpecPage />;
}

export function SpecTab() {
  const [phase, setPhase] = useState<'loading' | 'ready' | string>(S.loaded ? 'ready' : 'loading');
  const [folds, setFolds] = useState<Folds>(() => readFolds(() => localStorage));
  const fold = (which: keyof Folds) => {
    const next = { ...folds, [which]: !folds[which] };
    setFolds(next);
    writeFolds(() => localStorage, next);
  };
  // the newest statistics of the harvest, read again each time the tab opens
  useEffect(() => { void loadStats(); }, []);
  const [net, setNet] = useState(false);
  /* the server's current spec; a failed first load is no dead end, a failed later one keeps what is shown */
  const load = async () => {
    try { await loadAll(); setNet(false); setPhase('ready'); }
    catch (e) {
      if (S.loaded) showError(e); else { setNet(isNetworkError(e)); setPhase(e instanceof Error ? e.message : String(e)); }
    }
  };
  /* a save in another tab or a file put back from the head: loaded anew where nothing here is unsaved, else the bar asks */
  const unsaved = !!useStore(dirtyStore).spec;
  const sync = useRevisionSync(load, unsaved);
  ownSync.loaded = sync.loaded;
  useEffect(() => {
    if (S.loaded) return;
    setPhase('loading'); void load();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useTabActions('spec', { check: () => { void doCheck(); }, save: () => { void doSave(false); } });
  useRequests('spec', phase === 'ready', (p: { node?: any; flag?: any; taken?: any }) => {
    if (p.taken) takeData(p.taken);
    else if (p.node) reveal(p.node, p.flag);
  });
  useUndoKeys();
  if (phase === 'loading') return <Center style={{ flex: 1 }}><Loader /></Center>;
  if (phase !== 'ready') return <LoadError message={phase} network={net} onRetry={() => { setPhase('loading'); void load(); }} />;
  return (
    <Box style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}>
      <Toolbar folds={folds} fold={fold} />
      <ElsewhereBar show={sync.bar} onReload={sync.reload} />
      <DraftNote />
      <ResultPanel />
      <Box className={'sp-body' + (folds.nav ? ' nav-off' : '') + (folds.panel ? ' panel-off' : '')}>
        <Nav />
        <Box className="sp-center"><Center_ /></Box>
        <Box className="sp-panel"><Main /></Box>
      </Box>
      <ListModal />
      <Text size="xs" c="dimmed" px="md" py={4} className="sp-hint">{t('Choose a field on the left to see where its lists come from and what it asks of each value. Click a box for its settings on the right.')}</Text>
    </Box>
  );
}
