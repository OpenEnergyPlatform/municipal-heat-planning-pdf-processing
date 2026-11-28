/* A failed load is never a dead end (owner request 2026-11-27, point 11): the sentence, a button that asks again, and for a
   request that did not reach the server the hint to look at the terminal docpipe edit runs in. Unsaved edits of other tabs
   stay while the person tries again, because nothing reloads the page. */
import { Alert, Button, Group, Stack, Text } from '@mantine/core';
import { IconRefresh } from '@tabler/icons-react';
import { rich, t, tr } from '../lib/i18n';
import { askConfirm } from '../lib/dialogs';

export function LoadError({ message, network, onRetry, m = 'md' }: { message: string; network?: boolean; onRetry: () => void; m?: string }) {
  return (
    <Alert color="red" m={m} title={t('The page could not be loaded')}>
      <Stack gap="xs">
        <Text size="sm">{rich(tr(message))}</Text>
        {network && (
          <Text size="sm">
            {rich(t('Is `docpipe edit` still running in its terminal?'))}
            {' '}{t('Unsaved edits of other tabs stay while you try again.')}
          </Text>
        )}
        <Group>
          <Button size="xs" variant="white" color="red" leftSection={<IconRefresh size={14} />} onClick={onRetry}>{t('Try again')}</Button>
        </Group>
      </Stack>
    </Alert>
  );
}

/* the one-line bar of a tab with unsaved edits when something was saved elsewhere */
export function ElsewhereBar({ show, onReload }: { show: boolean; onReload: () => void }) {
  if (!show) return null;
  return (
    <Alert color="yellow" py={6} px="md" radius={0}>
      <Group gap="sm" justify="space-between" wrap="nowrap">
        <Text size="sm">{t('Saved elsewhere; this tab shows the older state and keeps your edits.')}</Text>
        <Button size="compact-sm" variant="default" leftSection={<IconRefresh size={14} />} onClick={async () => { if (await askConfirm(t('Reload this tab'), t('The unsaved edits of this tab are replaced by what is saved.'), t('Reload'))) onReload(); }}>{t('Saved elsewhere, reload')}</Button>
      </Group>
    </Alert>
  );
}
