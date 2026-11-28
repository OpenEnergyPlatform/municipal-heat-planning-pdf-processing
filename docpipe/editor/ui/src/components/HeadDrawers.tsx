/* The two drawers the head opens (owner request 2026-11-27, point 12): the files of the profile that differ from the last
   commit, each with its diff and a way back to the committed version, and the check of the whole profile (what
   `docpipe preflight` and the before/after comparison say), which until now ran only after a prompt was saved. */
import { useCallback, useEffect, useState } from 'react';
import { Accordion, Alert, Badge, Button, Code, Drawer, Group, Loader, Stack, Text } from '@mantine/core';
import { IconArrowBackUp, IconChecklist } from '@tabler/icons-react';
import { api, apiR, isNetworkError, post } from '../lib/api';
import { askConfirm, showError, showInfo } from '../lib/dialogs';
import { Store, useStore } from '../lib/nav';
import { t, useLang } from '../lib/i18n';
import { Diff, Muted } from './Bits';
import { LoadError } from './LoadError';
import { ReviewNodes } from '../prompts/Reports';

const changesOpen = new Store(false);
export const openChanges = () => changesOpen.set(true);

interface Changed { name: string; status: string; kind: 'new' | 'deleted' | 'changed'; diff: string; cut: boolean; base: string | null; can_revert: boolean }

const KIND = (l: Changed['kind']) => (l === 'new' ? t('new file') : l === 'deleted' ? t('deleted') : t('changed'));

export function ChangesDrawer() {
  useLang();
  const open = useStore(changesOpen);
  const [files, setFiles] = useState<Changed[] | null>(null);
  const [err, setErr] = useState<{ message: string; network: boolean } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setFiles((await api<{ files: Changed[] }>('GET', '/api/changes')).files); setErr(null); }
    catch (e) { setErr({ message: (e as Error).message, network: isNetworkError(e) }); }
  }, []);
  useEffect(() => { if (open) { setFiles(null); void load(); } }, [open, load]);

  /* asks first; the server writes the committed bytes only where the file is still as this list showed it */
  const back = async (f: Changed) => {
    if (!(await askConfirm(t('Back to the committed version'),
      t('{file} is replaced by its version in the last commit. What you changed in it since then is lost.', { file: f.name }), t('Back to the committed version')))) return;
    setBusy(f.name);
    try {
      const r = await apiR('/api/changes/revert', { file: f.name, base: f.base });
      if (r.saved) showInfo(t('{file} is back at the committed version.', { file: f.name }));
      else showError(new Error(r.message || t('The file changed on disk since the list was loaded; the list is loaded again.')));
    } catch (e) { showError(e); }
    setBusy(null);
    await load();
  };

  return (
    <Drawer opened={open} onClose={() => changesOpen.set(false)} position="right" size="xl" title={<Text fw={650}>{t('Files that differ from the last commit')}</Text>}>
      <Stack gap="sm">
        <Muted>{t('Each file shows what differs from the last commit of git. Going back writes the committed version into the file; nothing is committed or deleted in git.')}</Muted>
        {err ? <LoadError m="0" message={err.message} network={err.network} onRetry={load} />
          : !files ? <Group justify="center" p="md"><Loader /></Group>
            : !files.length ? <Alert color="teal">{t('Nothing differs from the last commit.')}</Alert>
              : (
                <Accordion variant="contained" multiple>
                  {files.map(f => (
                    <Accordion.Item key={f.name} value={f.name}>
                      <Accordion.Control><Group gap="xs" wrap="nowrap"><Code>{f.name}</Code><Badge variant="light" tt="none" color={f.kind === 'changed' ? 'orange' : 'gray'}>{KIND(f.kind)}</Badge></Group></Accordion.Control>
                      <Accordion.Panel>
                        <Stack gap="xs">
                          {f.diff ? <Diff text={f.diff} /> : <Muted>{f.kind === 'new' ? t('A new file: the last commit does not have it, so there is no difference to show and no version to go back to.') : t('No text differs.')}</Muted>}
                          {f.cut && <Muted>{t('The diff is shown only in part.')}</Muted>}
                          <Group>
                            <Button size="xs" variant="default" color="red" leftSection={<IconArrowBackUp size={14} />} disabled={!f.can_revert} loading={busy === f.name} onClick={() => void back(f)}>
                              {t('Back to the committed version')}
                            </Button>
                          </Group>
                        </Stack>
                      </Accordion.Panel>
                    </Accordion.Item>
                  ))}
                </Accordion>
              )}
      </Stack>
    </Drawer>
  );
}

/* ---- the check of the whole profile ---- */
const review = new Store<{ open: boolean; rv: any }>({ open: false, rv: null });

export async function runReview() {
  const cur = review.get();
  if (cur.rv && cur.rv.running) { review.set({ ...cur, open: true }); return; }
  review.set({ open: true, rv: { running: true } });
  try { review.set({ open: true, rv: { res: await post('/api/review', {}) } }); }
  catch (e) { review.set({ open: true, rv: { err: (e as Error).message } }); }
}

export function ReviewDrawer() {
  useLang();
  const { open, rv } = useStore(review);
  return (
    <Drawer opened={open} onClose={() => review.set({ ...review.get(), open: false })} position="right" size="xl" title={<Text fw={650}>{t('Check of the whole profile')}</Text>}>
      <Stack gap="sm">
        <Muted>{t('Runs the profile check (libraries, flow, prompts) and the comparison of the prompts with the last commit, as they stand on disk. It reads the saved files, not unsaved edits, and asks no model.')}</Muted>
        {rv && <ReviewNodes rv={rv} />}
        <Group>
          <Button size="xs" variant="default" leftSection={<IconChecklist size={14} />} disabled={!!(rv && rv.running)} onClick={() => void runReview()}>{t('Run again')}</Button>
        </Group>
      </Stack>
    </Drawer>
  );
}
