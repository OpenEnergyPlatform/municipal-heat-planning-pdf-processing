/* "How to use this tab" for every tab but the Flow tab, which keeps its own HowTo (owner request 2026-11-27, point 15): what
   the tab is for, in what order one works and what Check and Save do there, each with an example of the open profile. It
   explains and nothing else. Closed until it is opened once; then it stays as it was left, per tab, in the browser. */
import { Accordion, List, ScrollArea, Text } from '@mantine/core';
import { IconHelp } from '@tabler/icons-react';
import { rich, t, useLang } from '../lib/i18n';
import { stateStore, useStore, type PageState } from '../lib/nav';

const key = (tab: string) => 'docpipe-edit-help-' + tab;

/* what was left open in this browser: '' for closed (the page works without the storage) */
function wasOpen(tab: string): string | null {
  try { return localStorage.getItem(key(tab)) || null; } catch { return null; }
}

/* the steps of a tab, in the page's language, with the profile's own name and file in the examples */
function stepsOf(tab: string, st: PageState): string[] {
  const profile = st.profile;
  const file = (st.files && st.files[tab]) || st.spec || t('its file');
  switch (tab) {
    case 'spec': return [
      t('The Spec tab is the list of questions of the harvest: which values the run reads from a plan (the fields), which dimensions each value has (year, region, scenario, ...) and which lists of entries a dimension answers from. Every document of {profile} is read with it.', { profile }),
      t('Work from the canvas to the panel: click a field to see its question, its dimensions and its lists in the panel and to change them there. A dialog "Add entry" puts a term of the ontology into a list. Nothing is written while you edit.'),
      t('**Check** asks the server whether the spec still loads and shows what your edit changes and which harvested documents it makes out of date. **Save** writes {file}. The Spec tab names the affected documents itself; a list that only grew can be applied to the stored harvest without asking the model again.', { file }),
      t('Example: add a term to a list of {profile}, press Check, read which documents it affects, then Save. The documents named there are read again by the next run, all others keep their reading.', { profile }),
    ];
    case 'prompts': return [
      t('The Prompts tab shows every request text the run sends to the model. Choose a prompt, change its text, and read the preview: it shows the request as the run would send it, made from a real request of an earlier run where {profile} has a request log.', { profile }),
      t('**Check** tests the text against the rules of the profile. **Save** writes it into the prompt files of the profile ({file}) and then runs the check of the whole profile with the comparison against the last commit, so you see what the change does to every request.', { file }),
      t('**Try** sends the request you selected to the model to show its answer; it sends only what you press it for, and the button says how many requests.'),
      t('Example: change the sentence of a field question in {profile}, press Check, look at the preview of a recorded request, then Save and read the comparison. Documents that are already harvested keep their reading; documents read from now on use the new text.', { profile }),
    ];
    case 'sources': return [
      t('The Sources tab says where the lists of {profile} come from (ontology, shapes, graph, data files) and which list each dimension of the spec answers from. The order is: edit the sources, Check, Save, Fetch, Apply.', { profile }),
      t('**Check** tells whether the sources file {file} loads; **Save** writes it. Save first, because a fetch reads the saved file and not your edits.', { file }),
      t('**Fetch** downloads every source into a folder of the temp directory and shows what changed against the lists of the profile. Nothing is written to the profile yet. **Apply** then writes the lists of the fetch into the profile; the Spec stays as it is.'),
      t('"Take into the spec" hands the rows you choose to the Spec tab, where they are checked and saved. Example: change the address of the ontology of {profile}, Save, Fetch, read which definitions are new, Apply.', { profile }),
    ];
    case 'graph': return [
      t('The Graph tab draws how the harvest of {profile} becomes the graph: on the left the fields of the harvest, on the right a box for each class of the shapes with its properties. An arrow from a field to a property says where a value goes.', { profile }),
      t('Click a box, an arrow or the document to see and change its settings. Draw an arrow from the end of a field to a property; "Untangle arrows" orders the drawing. Nothing is written while you edit, and Ctrl+Z undoes an edit.'),
      t('**Check** asks the server whether the drawing writes a valid graph file; **Save** writes {file}. A saved drawing needs no model: it takes effect the next time the graph is written from the stored harvest.', { file }),
      t('**Test write** writes the graph of the harvest twice, with the saved file and with your edits, and compares them. It shows how long it runs, can be cancelled, and remembers the path of the database for this profile. Example: draw an arrow to a required property that has none, press Test write and read how the violations of its constraint change.'),
    ];
    case 'stages': return [
      t('The Stages tab shows the six stages from the PDF to the corpus that come before the harvest of {profile}, in order, with what each does and the command that runs it.', { profile }),
      t('Each stage lists its rules (the button with their number opens the rules drawer at its group), the prompts it asks with and, for stages 4 and 5, the request logs it left; "Count what the logs say" reads them.'),
      t('This tab has no Check and Save of its own: a rule is changed in the rules drawer, which has both. A saved rule of a stage takes effect from the next rebuild of that stage; what the stage wrote before stays.'),
      t('Example: open the rules of stage 4, change the highest number of attempts per request (`refine_max_attempts`), Check and Save. The page then says that the change applies from the next rebuild of stage 4.'),
    ];
    default: return [];
  }
}

export function TabHelp({ tab }: { tab: string }) {
  useLang();
  const st = useStore(stateStore);
  if (!st) return null;
  const steps = stepsOf(tab, st);
  if (!steps.length) return null;
  return (
    <Accordion variant="contained" defaultValue={wasOpen(tab)} chevronPosition="left"
      onChange={v => { try { localStorage.setItem(key(tab), v || ''); } catch { /* the page works without it */ } }}>
      <Accordion.Item value="how">
        <Accordion.Control icon={<IconHelp size={18} />}><Text fw={600}>{t('How to work with this tab')}</Text></Accordion.Control>
        <Accordion.Panel>
          <ScrollArea.Autosize mah="26vh" type="auto">
            <List type="ordered" spacing={6} size="sm">
              {steps.map((s, i) => <List.Item key={i}>{rich(s)}</List.Item>)}
            </List>
          </ScrollArea.Autosize>
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
