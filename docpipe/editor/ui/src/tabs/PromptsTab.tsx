/* The Prompts tab: the list of prompts and text blocks on the left, the editor in the middle, the requests of a
   request log with the chat and Try on the right. State and requests are in ../prompts/store.ts. Each side column can be
   folded (kept in the browser) and the three stack one under the other in a narrow window. */
import { useEffect, useState, type ReactNode } from 'react';
import { ActionIcon, Alert, Badge, Group, Loader, NavLink, Stack, Text, TextInput } from '@mantine/core';
import { IconChevronLeft, IconChevronRight, IconSearch } from '@tabler/icons-react';
import { setDirty, useRequests, useRevisionSync, useStore, useTabActions } from '../lib/nav';
import { ElsewhereBar, LoadError } from '../components/LoadError';
import { rich, t, tn, tr } from '../lib/i18n';
import { Keyed, PhrasesEditor, PromptEditor, stepsOf } from '../prompts/Editors';
import { RightColumn } from '../prompts/Requests';
import { edDirty, phDirty, stageOrder } from '../prompts/logic';
import { moduleName, promptName, stageName } from '../prompts/names';
import { readFold, writeFold } from '../prompts/pure';
import { P, actCheck, actSave, bump, currentX, hasRequests, loadPrompts, logsFor, promptsDirty, selectModule, selectPrompt, sync as ownSync, tick } from '../prompts/store';
import '../prompts/prompts.css';

/* the browser's storage, which may be refused (private window, blocked site data) */
const storage = () => { try { return window.localStorage; } catch { return null; } };
const FOLD_KEY = (side: string) => 'docpipe-prompts-folded-' + side;

/* a column that can be folded: its bar with the button, and the column itself only while it is not folded */
function Column({ side, label, children }: { side: 'left' | 'right'; label: string; children: ReactNode }) {
  const [folded, setFolded] = useState(() => readFold(storage, FOLD_KEY(side)));
  const toggle = () => { const next = !folded; setFolded(next); writeFold(storage, FOLD_KEY(side), next); };
  /* the arrow points where the column goes when it is folded */
  const Fold = side === 'left' ? IconChevronLeft : IconChevronRight;
  const Unfold = side === 'left' ? IconChevronRight : IconChevronLeft;
  const word = folded ? t('Show the column: {name}', { name: label }) : t('Fold the column: {name}', { name: label });
  return (
    <div className={'pr-col pr-' + side + (folded ? ' folded' : '')}>
      <div className="pr-foldbar">
        <ActionIcon variant="subtle" color="gray" size="sm" aria-label={word} title={word} onClick={toggle}>{folded ? <Unfold size={16} /> : <Fold size={16} />}</ActionIcon>
        {folded && <Text size="xs" c="dimmed" className="pr-foldlabel">{label}</Text>}
      </div>
      {!folded && children}
    </div>
  );
}

/* under a prompt's name: the step that asks with it, as the Flow tab names it, and how many more do; whose file it is
   where it is not the profile's own */
function stepLine(p: any): string | undefined {
  const steps = stepsOf(p.id);
  const names = [...new Set(steps.map(s => tr(s.label)))];
  const asked = !names.length ? '' : names.length === 1 ? names[0] : tn(names.length - 1, '{first} and {n} more step', '{first} and {n} more steps', { first: names[0] });
  const owner = p.own ? '' : t('default from profile {name}', { name: p.owner });
  return [asked, owner].filter(Boolean).join(' · ') || undefined;
}

function ListColumn() {
  const L = P.list;
  if (P.loadErr) return <LoadError message={P.loadErr} network={P.net} m="0" onRetry={() => { void loadPrompts(); }} />;
  if (!L) return <Group gap="xs"><Loader size="xs" /><Text size="sm" c="dimmed">{t('Loading…')}</Text></Group>;
  const words = P.filter.toLowerCase().split(/\s+/).filter(Boolean);
  const match = (...parts: string[]) => { const hay = parts.join('\n').toLowerCase(); return words.every(w => hay.includes(w)); };
  /* a prompt is found by its name, its profile and the names of the steps that ask with it */
  const prompts: any[] = (L.prompts || []).filter((p: any) => match(p.id, p.owner || '', tr(promptName(p.id) || ''), ...stepsOf(p.id).map(s => tr(s.label))));
  const stages = [...new Set(prompts.map(p => p.stage as string))].sort(stageOrder);
  const sel = P.sel;
  return (
    <Stack gap={2}>
      <TextInput placeholder={t('Filter')} leftSection={<IconSearch size={16} />} spellCheck={false} value={P.filter}
        onChange={e => { P.filter = e.currentTarget.value; bump(); }} mb="xs" />
      <Text fw={700}>{t('Prompts ({n})', { n: prompts.length })}</Text>
      {!prompts.length && <Text size="sm" c="dimmed">{(L.prompts || []).length ? t('No prompt matches the filter.') : t('This profile has no prompt files.')}</Text>}
      {stages.map(st => (
        <div key={st}>
          <div className="pr-stage">{stageName(st) ? <>{rich(tr(stageName(st)!))} <small className="pr-keysmall">{st}</small></> : st}</div>
          {prompts.filter(p => p.stage === st).map(p => {
            const E = P.eds.get(p.id);
            return (
              <NavLink key={p.id} component="button" type="button" active={!!sel && sel.t === 'prompt' && sel.id === p.id}
                label={<Keyed name={promptName(p.id) || (stepsOf(p.id)[0] || {}).label} k={p.name} />} description={stepLine(p)} onClick={() => selectPrompt(p.id)}
                rightSection={
                  <Group gap={4} wrap="nowrap">
                    {/* only where a request log of its stage is there to show them */}
                    {hasRequests(p.id) && logsFor(p.id).length > 0 && <Badge size="xs" variant="light" color="teal" title={t('The requests of the request log that use this prompt can be shown')}>{t('requests')}</Badge>}
                    {E && edDirty(E) && <Badge size="xs" variant="light" color="orange">{t('unsaved')}</Badge>}
                  </Group>} />
            );
          })}
        </div>
      ))}
      <div className="pr-stage">{t('Text blocks')}</div>
      {(L.modules || []).filter((m: string) => match(m, t('text blocks'), tr(moduleName(m) || ''))).map((m: string) => {
        const X = P.phs.get(m);
        return (
          <NavLink key={m} component="button" type="button" active={!!sel && sel.t === 'phrases' && sel.module === m} label={<Keyed name={moduleName(m)} k={m} />} onClick={() => selectModule(m)}
            rightSection={X && phDirty(X) ? <Badge size="xs" variant="light" color="orange">{t('unsaved')}</Badge> : null} />
        );
      })}
    </Stack>
  );
}

function MainColumn() {
  if (!P.list) return null;
  if (!P.sel) return <Text c="dimmed">{t('Pick a prompt or the text blocks of a module on the left.')}</Text>;
  const X = currentX();
  if (!X) return P.selErr ? <Alert color="red">{P.selErr}</Alert> : <Group gap="xs"><Loader size="xs" /><Text size="sm" c="dimmed">{t('Loading…')}</Text></Group>;
  return X.kind === 'prompt' ? <PromptEditor key={X.id} E={X} /> : <PhrasesEditor key={X.module} X={X} redraw={bump} />;
}

export function PromptsTab() {
  const ticked = useStore(tick);
  const dirty = promptsDirty();
  /* a save in another tab or a file put back from the head: read again where nothing here is unsaved, else the bar asks */
  const sync = useRevisionSync(() => loadPrompts(true, () => sync.loaded()), dirty);
  ownSync.loaded = sync.loaded;
  useEffect(() => { void loadPrompts(false, () => sync.loaded()); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setDirty('prompts', dirty); }, [ticked, dirty]);
  useTabActions('prompts', { check: () => actCheck(currentX()), save: () => actSave(currentX(), false) });
  useRequests('prompts', P.loaded, ({ id }) => selectPrompt(id));
  return (
    <>
    <ElsewhereBar show={sync.bar} onReload={sync.reload} />
    <div className="pr-cols">
      <Column side="left" label={t('Prompts and text blocks')}><ListColumn /></Column>
      <div className="pr-col pr-main"><MainColumn /></div>
      <Column side="right" label={t('Requests and Try')}><RightColumn /></Column>
    </div>
    </>
  );
}
