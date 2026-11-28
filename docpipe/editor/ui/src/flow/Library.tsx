/* The library a "+" opens: the loops, rounds, branchings, the ways side by side and the parts of the chat, every kind of
   step and the chat's templates, each with the sentence of what it does, a search over all. */
import { useMemo, useState } from 'react';
import { Badge, Box, Button, Group, Modal, ScrollArea, Stack, Text, Textarea, TextInput, UnstyledButton } from '@mantine/core';
import { IconSearch } from '@tabler/icons-react';
import { apiR } from '../lib/api';
import { showError, showInfo } from '../lib/dialogs';
import { chosenRun, formProblem, templateName, templateOf } from './templates';
import { FRAMES, GROUPS, frameWord, groupWord } from './nodes';
import { t, tr, useLang } from '../lib/i18n';
import type { LibTemplate, Library, Step } from './model';

export type Pick = { kind: 'box'; arg: string } | { kind: 'preset'; arg: string } | { kind: 'each'; arg: string }
  | { kind: 'round' } | { kind: 'if' } | { kind: 'together' } | { kind: 'part' } | { kind: 'template'; arg: string };
interface Item { label: string; says: string; pick: Pick; color: string; icon: React.ReactNode; group: string }

/* what the server adds to the library of the chat: the profile's own file of templates and what it was when the page
   loaded it */
type ChatLibrary = Library & { templates_base?: string | null; templates_file?: string };

export function LibraryModal({ lib, opened, after, onClose, onPick, loopsOnly, tree, selected }: {
  lib: Library; opened: boolean; after: string | null; onClose: () => void; onPick: (p: Pick) => void;
  /* a flow of a follow-up pass knows only its loops, no rounds and no branchings */
  loopsOnly?: boolean;
  /* the drawing and the ids of the steps chosen in it: what "Keep the chosen steps as a template" keeps (the chat's) */
  tree?: Step[]; selected?: Set<string>;
}) {
  const lang = useLang();
  const [q, setQ] = useState('');
  const [made, setMade] = useState(0);
  const items = useMemo(() => {
    const out: Item[] = [];
    const frames = t('Loops, rounds and branchings');
    for (const [what, says] of Object.entries(lib.each)) out.push({ label: tr((lib.each_titles || {})[what]) || t('For each {name}', { name: what }), says: tr(says), pick: { kind: 'each', arg: what }, color: FRAMES.each.color, icon: FRAMES.each.icon({ size: 18 }), group: frames });
    if (!loopsOnly && (lib.frames || []).includes('together')) {
      out.push({ label: frameWord('together'), says: t('Runs every way inside it at the same time and goes on when all of them are done. To change it: put steps into each way, add a way or remove one; what a way gives, the steps after it can use.'), pick: { kind: 'together' }, color: FRAMES.together.color, icon: FRAMES.together.icon({ size: 18 }), group: frames });
    }
    if (!loopsOnly && (lib.frames || []).includes('part')) {
      out.push({ label: frameWord('part'), says: tr(lib.part || ''), pick: { kind: 'part' }, color: FRAMES.part.color, icon: FRAMES.part.icon({ size: 18 }), group: frames });
    }
    if (!loopsOnly) {
      out.push({ label: frameWord('round'), says: lib.flow === 'chat'
        ? t('Runs the steps inside it again, at most N times; inside, the variable "round" says which time it is. To change it: set N under "repeats", and add a condition under "stop when" that ends the rounds early.')
        : t('Runs the steps inside it again and again. To change it: set "at most N times" or "until the search hits are used up" under "repeats", and add a condition under "stop when" that ends the rounds early.'), pick: { kind: 'round' }, color: FRAMES.round.color, icon: FRAMES.round.icon({ size: 18 }), group: frames });
      out.push({ label: frameWord('if'), says: t('Runs only the first branch whose condition is met. To change it: give each branch its condition, and the last branch, without a condition, runs when no other branch does. All branches join again below.'), pick: { kind: 'if' }, color: FRAMES.if.color, icon: FRAMES.if.icon({ size: 18 }), group: frames });
    }
    for (const b of lib.boxes) {
      const g = GROUPS[b.group] || { color: 'gray', icon: () => null };
      out.push({ label: tr(b.label), says: tr(b.says), pick: { kind: 'box', arg: b.type }, color: g.color, icon: g.icon({ size: 18 }), group: groupWord(b.group) });
    }
    // the chat's templates: steps one click puts in (inference/chat_templates.json)
    for (const tp of lib.templates || []) {
      const g = GROUPS[tp.group] || { color: 'gray', icon: () => null };
      out.push({ label: tr(tp.label), says: tr(tp.says), pick: { kind: 'template', arg: tp.name }, color: g.color, icon: g.icon({ size: 18 }), group: t('Templates') });
    }
    // every question the reading asks is "Ask the model" with a preset (extraction/presets.py)
    for (const p of lib.presets || []) {
      const g = GROUPS[p.group] || { color: 'gray', icon: () => null };
      out.push({ label: tr(p.label), says: tr(p.says), pick: { kind: 'preset', arg: p.name }, color: g.color, icon: g.icon({ size: 18 }), group: groupWord(p.group) });
    }
    return out;
  }, [lib, lang, loopsOnly, made]);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = items.filter(it => words.every(w => (it.label + ' ' + it.says + ' ' + it.group).toLowerCase().includes(w)));
  const groups = [...new Set(shown.map(it => it.group))];
  return (
    <Modal opened={opened} onClose={() => { setQ(''); onClose(); }} size="xl" title={<Text fw={650}>{loopsOnly
      ? (after ? t('Put a step or loop after {step}', { step: after }) : t('Put a step or loop here'))
      : (after ? t('Put a step, loop, round or branching after {step}', { step: after }) : t('Put a step, loop, round or branching here'))}</Text>}>
      <Stack gap="sm">
        {lib.flow === 'chat' && tree && selected && <KeepAsTemplate lib={lib as ChatLibrary} tree={tree} selected={selected} onKept={() => setMade(n => n + 1)} />}
        <TextInput leftSection={<IconSearch size={16} />} placeholder={t('Search the library')} value={q} data-autofocus
          onChange={e => setQ(e.currentTarget.value)} />
        <ScrollArea.Autosize mah="60vh">
          <Stack gap="md">
            {groups.map(g => (
              <Box key={g}>
                <Text size="xs" fw={700} tt="uppercase" c="dimmed" mb={4}>{g}</Text>
                <Stack gap={4}>
                  {shown.filter(it => it.group === g).map(it => (
                    <UnstyledButton key={it.label} className="fl-lib" onClick={() => { setQ(''); onPick(it.pick); }}
                      style={{ ['--fl-c' as string]: `var(--mantine-color-${it.color}-6)` }}>
                      <Group gap="sm" wrap="nowrap" align="flex-start">
                        <Box className="fl-icon" mt={2}>{it.icon}</Box>
                        <Box style={{ minWidth: 0 }}>
                          <Group gap={6}><Text fw={600} size="sm">{it.label}</Text>{(it.pick.kind === 'box' || it.pick.kind === 'preset' || it.pick.kind === 'template') && <Badge size="xs" variant="light" color={it.color}>{it.group}</Badge>}</Group>
                          <Text size="sm" c="dimmed">{it.says}</Text>
                        </Box>
                      </Group>
                    </UnstyledButton>
                  ))}
                </Stack>
              </Box>
            ))}
            {!shown.length && <Text c="dimmed">{t('Nothing in the library matches your search. Try fewer or other words.')}</Text>}
          </Stack>
        </ScrollArea.Autosize>
      </Stack>
    </Modal>
  );
}

type Owned = LibTemplate & { owner?: string };

/* "Keep the chosen steps as a template": the steps chosen in the drawing become a template of the profile's own library
   (/api/chat/template). The server answers with the template as it keeps it and the new state of the file; both go into
   the library the page holds, so that the template can be put in at once. */
function KeepAsTemplate({ lib, tree, selected, onKept }: { lib: ChatLibrary; tree: Step[]; selected: Set<string>; onKept: () => void }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ name: '', label: '', says: '' });
  const [named, setNamed] = useState(false);
  const [busy, setBusy] = useState(false);
  const run = chosenRun(tree, selected);
  if (!run) {
    return <Text size="sm" c="dimmed">{selected.size
      ? t('The chosen steps do not stand right after one another in one column, so they cannot be kept as a template.')
      : t('To keep steps as a template of this profile, choose them in the drawing first: click one, Ctrl+click for more. Then open the library again.')}</Text>;
  }
  const missing = formProblem(form);
  const again = ((lib.templates || []) as Owned[]).some(x => x.name === form.name.trim() && x.owner !== 'default');
  const keep = async () => {
    if (missing || busy) return;
    setBusy(true);
    try {
      const r = await apiR('/api/chat/template', { base: lib.templates_base == null ? null : lib.templates_base, template: templateOf(run, form) });
      if (!r.saved) { showError(new Error(r.message || t('The template was not saved.'))); return; }
      const kept: LibTemplate = r.template;
      const list = lib.templates || (lib.templates = []);
      const at = list.findIndex(x => x.name === kept.name);
      if (at < 0) list.push(kept); else list[at] = kept;
      lib.templates_base = r.base;
      showInfo(t('Kept the template {name} in {file}.', { name: kept.name, file: r.file }));
      setOpen(false); setForm({ name: '', label: '', says: '' }); setNamed(false); onKept();
    } catch (e) { showError(e); } finally { setBusy(false); }
  };
  if (!open) {
    return <Group><Button size="xs" variant="light" onClick={() => setOpen(true)}>{t('Keep the {n} chosen steps as a template', { n: String(run.length) })}</Button></Group>;
  }
  return (
    <Stack gap={6} p="xs" style={{ border: '1px solid var(--mantine-color-default-border)', borderRadius: 6 }}>
      <Text size="sm" c="dimmed">{t('The chosen steps become a template of this profile, with the label and the sentence below. It stands in the library next to the package\'s own and can be put into any drawing of this profile.')}</Text>
      <TextInput size="xs" label={t('Label')} value={form.label}
        onChange={e => { const label = e.currentTarget.value; setForm(f => ({ ...f, label, name: named ? f.name : templateName(label) })); }} />
      <Textarea size="xs" label={t('What it does, in one sentence')} autosize minRows={2} value={form.says}
        onChange={e => { const says = e.currentTarget.value; setForm(f => ({ ...f, says })); }} />
      <TextInput size="xs" label={t('Name (letters, digits and _)')} value={form.name}
        onChange={e => { const name = e.currentTarget.value; setNamed(true); setForm(f => ({ ...f, name })); }} />
      {again && <Text size="xs" c="dimmed">{t('A template of this profile has this name already; saving replaces it.')}</Text>}
      {missing === 'name' && <Text size="xs" c="red">{t('The name of a template has letters, digits and _, and starts with a letter or _.')}</Text>}
      <Group gap="xs">
        <Button size="xs" disabled={!!missing || busy} loading={busy} onClick={keep}>{t('Keep as template')}</Button>
        <Button size="xs" variant="subtle" onClick={() => setOpen(false)}>{t('Cancel')}</Button>
      </Group>
    </Stack>
  );
}
