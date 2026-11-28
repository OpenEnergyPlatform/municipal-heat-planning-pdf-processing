/* The choice of a document of the corpus database for a dry run (the Flow tab's and the chat's): a field that is typed
   into, the server searches all documents by the start of their number and by words of their title (GET
   /api/flow/documents?q=), so none is out of reach. The choice stays in the list while another is searched for. */
import { useEffect, useRef, useState } from 'react';
import { Select } from '@mantine/core';
import { api } from '../lib/api';
import { t, useLang } from '../lib/i18n';

/* the entry for no document of the database: the plan made up from the spec's examples */
const MADE_UP = 'made-up';
interface Doc { id: number | string; title: string }

export function DocPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  useLang();
  const [found, setFound] = useState<Doc[]>([]);
  const [seen, setSeen] = useState<Record<string, string>>({});
  const [failed, setFailed] = useState(false);
  const stamp = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  /* the documents a search finds; an answer that arrives after a newer search was made is not shown */
  const search = (q: string) => {
    const mine = ++stamp.current;
    api('GET', '/api/flow/documents?q=' + encodeURIComponent(q))
      .then(r => {
        if (mine !== stamp.current) return;
        const docs: Doc[] = r.documents || [];
        setFound(docs); setFailed(false);
        setSeen(s => { const n = { ...s }; for (const d of docs) n[String(d.id)] = d.title; return n; });
      })
      .catch(() => { if (mine === stamp.current) { setFound([]); setFailed(true); } });
  };
  useEffect(() => { search(''); return () => { if (timer.current) clearTimeout(timer.current); }; }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const typed = (q: string) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => search(q), 250);
  };
  const label = (d: Doc) => d.id + ' ' + d.title;
  const options = [{ value: MADE_UP, label: t("the document made up from the spec's examples") },
    ...found.map(d => ({ value: String(d.id), label: label(d) }))];
  /* the document chosen stays among the options whatever the search finds, or its name would be lost */
  const chosen = value || MADE_UP;
  if (!options.some(o => o.value === chosen)) options.push({ value: chosen, label: chosen + ' ' + (seen[chosen] || '') });
  return (
    <Select label={t('document')} searchable allowDeselect={false} value={chosen} data={options}
      onSearchChange={typed} filter={({ options: all }) => all}
      placeholder={t('type a number or words of the title')}
      nothingFoundMessage={failed ? t('The documents could not be searched.') : t('No document found.')}
      description={t('The search goes through all documents of the corpus database.')}
      onChange={v => onChange(!v || v === MADE_UP ? '' : v)} />
  );
}
