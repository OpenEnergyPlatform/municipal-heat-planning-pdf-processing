/* What can be done to the chosen step besides setting it: move it up or down, duplicate it, wrap it in a loop, round or
   branching, delete it. The same actions as the right-click menu of the canvas, for a person who works with the keyboard
   or never found the menu; Delete and Backspace on the chosen step do the last (FlowTab.tsx). */
import { ActionIcon, Button, Group, Menu, Tooltip } from '@mantine/core';
import { IconArrowDown, IconArrowUp, IconCopy, IconFrame, IconTrash } from '@tabler/icons-react';
import { rich, t, tr, useLang } from '../lib/i18n';
import { find, type Library, type Step } from './model';
import { frameWord } from './nodes';
import type { Panel } from './Settings';

/* the entries that wrap a step in a frame, for the menu of the canvas and the one of the step panel */
export function WrapItems({ lib, loopsOnly, act, id }: { lib: Library; loopsOnly: boolean; act: (what: string, id: string, arg?: string) => void; id: string }) {
  useLang();
  return (
    <>
      {!loopsOnly && <Menu.Item onClick={() => act('wrap', id, 'round')}>{frameWord('round')}</Menu.Item>}
      {!loopsOnly && <Menu.Item onClick={() => act('wrap', id, 'if')}>{frameWord('if')}</Menu.Item>}
      {(lib.frames || []).includes('together') && <Menu.Item onClick={() => act('wrap', id, 'together')}>{frameWord('together')}</Menu.Item>}
      {(lib.frames || []).includes('part') && <Menu.Item onClick={() => act('wrap', id, 'part')}>{frameWord('part')}</Menu.Item>}
      {Object.keys(lib.each).map(e => <Menu.Item key={e} onClick={() => act('wrap', id, 'each:' + e)}>{rich(tr((lib.each_titles || {})[e]) || t('For each {name}', { name: e }))}</Menu.Item>)}
    </>
  );
}

export function StepActions({ P, n }: { P: Panel; n: Step }) {
  useLang();
  const got = find(P.tree, n.id);
  if (!got) return null;
  const at = got.steps.indexOf(got.n);
  return (
    <Group gap={6} wrap="wrap">
      <Tooltip label={t('Move up')}><ActionIcon variant="default" size="lg" disabled={at <= 0} aria-label={t('Move up')} onClick={() => P.act('up', n.id)}><IconArrowUp size={18} /></ActionIcon></Tooltip>
      <Tooltip label={t('Move down')}><ActionIcon variant="default" size="lg" disabled={at >= got.steps.length - 1} aria-label={t('Move down')} onClick={() => P.act('down', n.id)}><IconArrowDown size={18} /></ActionIcon></Tooltip>
      <Tooltip label={t('Duplicate')}><ActionIcon variant="default" size="lg" aria-label={t('Duplicate')} onClick={() => P.act('duplicate', n.id)}><IconCopy size={18} /></ActionIcon></Tooltip>
      <Menu withinPortal position="bottom-start" shadow="md" width={240} middlewares={{ flip: true, shift: { padding: 8, crossAxis: true } }}>
        <Menu.Target><Button variant="default" leftSection={<IconFrame size={16} />}>{t('Wrap in…')}</Button></Menu.Target>
        <Menu.Dropdown style={{ maxHeight: 'calc(100vh - 16px)', overflowY: 'auto' }}>
          <Menu.Label>{P.chosen > 1 ? t('Wrap the {n} chosen in', { n: P.chosen }) : t('Wrap it in')}</Menu.Label>
          <WrapItems lib={P.data.library} loopsOnly={!!P.pass} act={P.act} id={n.id} />
        </Menu.Dropdown>
      </Menu>
      <Tooltip label={P.canRemove(n) ? t('Delete (Delete key)') : t('This step is part of every run and cannot be deleted.')}>
        <ActionIcon variant="default" color="red" size="lg" disabled={!P.canRemove(n)} aria-label={t('Delete')} onClick={() => P.act('delete', n.id)}><IconTrash size={18} /></ActionIcon>
      </Tooltip>
    </Group>
  );
}
