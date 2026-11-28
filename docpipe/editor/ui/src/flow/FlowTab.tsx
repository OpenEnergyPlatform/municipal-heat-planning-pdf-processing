/* The Flow tab: the flow of steps, loops, rounds and branchings a run does (extraction/flow.py, engine.py) on a canvas,
   its library, its numbers, checked and saved through /api/flow, run dry on one document with placeholder answers
   (/api/flow/try). The same canvas draws the flows of the follow-up passes (/api/flow/pass) and the drawing of the chat
   (/api/chat, inference/chatflow.py), which a dry run asks one question with made-up answers (/api/chat/try). The tree
   the server sent is kept and edited in place, so a key no control shows goes back as it came; every edit can be undone
   until the next save. */
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import {
  Background, Controls, MarkerType, MiniMap, ReactFlow, ReactFlowProvider, useReactFlow, type Node, type NodeChange,
} from '@xyflow/react';
import {
  Accordion, ActionIcon, Alert, Anchor, Badge, Box, Button, Center, Code, Group, List, Loader, Menu, ScrollArea,
  SegmentedControl, Select, Stack, Text, Tooltip,
} from '@mantine/core';
import {
  IconArrowBackUp, IconArrowDown, IconArrowForwardUp, IconArrowUp, IconCheck, IconCopy, IconDeviceFloppy,
  IconFocusCentered, IconFrame, IconArrowsMinimize, IconArrowsMaximize, IconPlayerPlay, IconPower, IconTrash, IconX,
} from '@tabler/icons-react';
import { api, apiR, isNetworkError } from '../lib/api';
import { rich, t, tn, tr, trCheck, useLang } from '../lib/i18n';
import { askConfirm, showError, showInfo } from '../lib/dialogs';
import { loadState, setDirty, tabStore, useRequests, useRevisionSync, useTabActions } from '../lib/nav';
import { ElsewhereBar, LoadError } from '../components/LoadError';
import { CHAT, PASS_ORDER, passWord } from './flows';
import { clone, wrote } from '../lib/util';
import { shownNodes, takeMoves, type Moved } from '../lib/moved';
import { useReadableView } from '../lib/view';
import { Diff } from '../components/Bits';
import { layout, type Decor } from './layout';
import {
  ancestors, duplicate, find, fresh, insertAt, kindOf, labelOf, listOf, moveBy, promptOf, remove, siblingsRun, stepBox,
  templateSteps,
  walk,
  wrap, type FlowData, type Step,
} from './model';
import { holdsSteps } from './removal';
import { discardRun, runDirty, saveRun, useRun } from './runstate';
import { parsePages } from './pages';
import { WrapItems } from './StepActions';
import { Ctx, DotNode, FrameNode, StepEdge, StepNode, WayNode, type FlowCtx } from './nodes';
import { LibraryModal, type Pick } from './Library';
import { NumbersPane, StepSettings, type Panel } from './Settings';
import { TryPane } from './TryPane';
import { ChatTryPane, type ChatTryState } from './ChatTry';
import { HowTo } from './HowTo';
import './flow.css';

const nodeTypes = { step: StepNode, frame: FrameNode, way: WayNode, dot: DotNode };
const edgeTypes = { step: StepEdge };
const edgeDefaults = { markerEnd: { type: MarkerType.ArrowClosed, width: 16, height: 16 } };
/* React Flow's own words (the tooltips of its buttons, the title of the overview, what a screen reader says of a step
   or an arrow), in the page's language */
const flowWords = () => ({
  'node.a11yDescription.default': t('Press Enter or Space to choose this step and Escape to cancel.'),
  'node.a11yDescription.keyboardDisabled': t('Press Enter or Space to choose this step and Escape to cancel.'),
  'edge.a11yDescription.default': t('Press Enter or Space to choose this arrow and Escape to cancel.'),
  'controls.ariaLabel': t('View of the flow'),
  'controls.zoomIn.ariaLabel': t('Zoom in'),
  'controls.zoomOut.ariaLabel': t('Zoom out'),
  'controls.fitView.ariaLabel': t('Show the whole flow'),
  'minimap.ariaLabel': t('Overview of the flow'),
  'handle.ariaLabel': t('End of an arrow'),
});
interface Report { source: 'check' | 'save'; r?: any; error?: string }

/* a flow of a follow-up pass the run can start (/api/flow/passes), and one of them as the server draws it
   (/api/flow/pass) */
interface PassRef { name: string; file: string; own: boolean; starts_from: string | null }
interface PassView {
  name: string; file: string; exists: boolean; base: string | null; tree: Step[]; inherited_tree: Step[] | null;
  library: FlowData['library']; problems: FlowData['problems']; not_started: string | null;
}
/* the drawing of the chat as the server sends it (/api/chat) */
interface ChatView {
  file: string; exists: boolean; base: string | null; starts_from: string; tree: Step[]; inherited_tree: Step[] | null;
  library: FlowData['library']; conditions: FlowData['conditions']; problems: FlowData['problems'];
  available: Record<string, string[]>; prompt_ids: string[]; routes: string[]; modes: string[]; db: string | null;
  prompts: FlowData['prompts'];
}
/* the entry of the drawing of the chat in the choice of the flow shown: no flow of a pass has this name */

interface State {
  loaded: boolean; loading: boolean; data: FlowData | null; tree: Step[]; cur: Record<string, number | string>;
  sel: string | null; multi: Set<string>; open: Set<string>; report: Report | null; busy: boolean;
  meas: any; trial: any; trying: boolean;
  tryst: { doc: string; pages: string; mode: string }; side: 'numbers' | 'try';
  undo: string[]; redo: string[]; snap: string; fit: number; epoch: number;
  /* the flow shown: '' the main flow, CHAT the drawing of the chat, else the name of a flow of a follow-up pass */
  which: string; passes: PassRef[] | null; main: FlowData | null; notStarted: string | null;
  /* the last load failed for want of the server, not of the flow (LoadError says what to do) */
  net: boolean;
  chat: ChatView | null; chatTry: ChatTryState;
  /* the steps dragged elsewhere by hand (lib/moved), until the page is reloaded or another flow is shown; never in a file */
  moved: Moved;
}

export function FlowTab() {
  return <ReactFlowProvider><FlowInner /></ReactFlowProvider>;
}

function FlowInner() {
  const lang = useLang();
  const F = useRef<State>({
    loaded: false, loading: false, data: null, tree: [], cur: {}, sel: null, multi: new Set(), open: new Set(),
    report: null, busy: false, meas: null, trial: null, trying: false,
    tryst: { doc: '', pages: '', mode: 'nothing' }, side: 'numbers', undo: [], redo: [], snap: '', fit: 0, epoch: 0,
    which: '', passes: null, main: null, notStarted: null, net: false,
    chat: null, chatTry: { question: '', route: 'auto', as_json: false, mode: 'nothing', doc: '' }, moved: new Map(),
  }).current;
  const [version, touch] = useReducer((x: number) => x + 1, 0);
  const [menu, setMenu] = useState<{ x: number; y: number; id: string } | null>(null);
  const [lib, setLib] = useState<{ list: string; at: number; after: string | null } | null>(null);
  /* the step menu opens upwards where there is no room below, never reaches past the window and scrolls inside when
     it is taller; it closes on a press anywhere outside it: React Flow keeps the presses on its canvas to itself, so the
     menu's own outside-click never heard them; listened to before anything else sees the press */
  useEffect(() => {
    if (!menu) return;
    const away = (ev: PointerEvent) => {
      if (!(ev.target instanceof Element && ev.target.closest('.fl-menu'))) setMenu(null);
    };
    document.addEventListener('pointerdown', away, true);
    return () => document.removeEventListener('pointerdown', away, true);
  }, [menu]);
  const flow = useReactFlow();
  useRun();     // the edits of the section Run draw this tab again

  const numbers = () => { const o: Record<string, number | string> = {}; for (const n of F.data!.numbers) o[n.name] = F.cur[n.name]; return o; };
  const numDirty = () => !!F.data && F.data.numbers.some(n => F.cur[n.name] !== n.value);
  const treeDirty = () => !!F.data && JSON.stringify(F.tree) !== JSON.stringify(F.data.tree);
  const flowDirty = () => numDirty() || treeDirty();
  /* what the section Run of the right column has edited counts as an edit of this tab (runstate.ts): the machine rows
     are those of the main flow, which the other flows do not show */
  const machineRows = () => ((F.main || F.data)?.run.machine) || [];
  const runEdited = () => !!F.data && runDirty(machineRows());
  const dirty = () => flowDirty() || runEdited();
  const stamp = () => JSON.stringify({ tree: F.tree, cur: F.cur });

  /* An edit lays the flow out anew, and a loop, round or branching that opens or grows pushes everything around it aside. So before
     the layout changes, the screen place of the step being worked on is noted (with its neighbours and the loops,
     rounds and branchings around it, in case it goes), and after the new layout the canvas is moved so that the first of them still drawn
     stands where it stood. */
  const placedNow = useRef<Node[]>([]);
  const anchor = useRef<{ id: string; x: number; y: number }[] | null>(null);
  const absolute = (nodes: Node[], id: string) => {
    const by = new Map(nodes.map(n => [n.id, n]));
    let n = by.get(id), x = 0, y = 0;
    if (!n) return null;
    while (n) { x += n.position.x; y += n.position.y; n = n.parentId ? by.get(n.parentId) : undefined; }
    return { x, y };
  };
  const pin = (...ids: (string | null | undefined)[]) => {
    if (anchor.current) return;
    const vp = flow.getViewport();
    const got: { id: string; x: number; y: number }[] = [];
    for (const id of ids) {
      if (!id) continue;
      const p = absolute(placedNow.current, id);
      if (p) got.push({ id, x: p.x * vp.zoom + vp.x, y: p.y * vp.zoom + vp.y });
    }
    anchor.current = got.length ? got : null;
  };
  /* a step, then the steps beside it in its column, then the loops, rounds and branchings around it */
  const around = (id: string | null): string[] => {
    if (!id) return [];
    const got = find(F.tree, id);
    if (!got) return [id];
    const i = got.steps.indexOf(got.n);
    return [id, got.steps[i - 1]?.id, got.steps[i + 1]?.id, ...ancestors(F.tree, id).reverse()].filter(Boolean) as string[];
  };

  /* every edit: what the last check or try said is gone, and the state before it can be had back */
  const remember = () => { const now = stamp(); if (now !== F.snap) { F.undo.push(F.snap); F.redo = []; F.snap = now; } };
  const edited = () => { pin(...around(F.sel)); F.report = null; F.trial = null; remember(); touch(); };
  const restore = (s: string) => {
    pin(...around(F.sel));
    const o = JSON.parse(s);
    const numbersMoved = JSON.stringify(o.cur) !== JSON.stringify(F.cur);
    F.tree = o.tree; F.cur = o.cur; F.snap = s; F.report = null; F.trial = null; F.epoch++;
    if (F.sel && !find(F.tree, F.sel)) F.sel = null;
    F.multi = new Set([...F.multi].filter(id => find(F.tree, id)));
    touch();
    if (numbersMoved) measured();
  };
  const undo = () => { if (!F.undo.length) return; F.redo.push(F.snap); restore(F.undo.pop()!); };
  const redo = () => { if (!F.redo.length) return; F.undo.push(F.snap); restore(F.redo.pop()!); };

  const measured = useCallback(async () => {
    if (!F.data || F.which) return;     // a follow-up pass has no numbers of its own
    try { F.meas = await apiR('/api/flow/measured', { numbers: numbers(), trace: null }); }
    catch { F.meas = null; }
    touch();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  /* the main flow as the server sends it, or a flow of a follow-up pass drawn on it: its own boxes and loops, no
     numbers, the conditions and words of the main flow */
  const fetchFlow = async (): Promise<FlowData> => {
    if (F.passes === null) {
      try { F.passes = (await api<{ passes: PassRef[] }>('GET', '/api/flow/passes')).passes || []; }
      catch { F.passes = []; }
    }
    if (!F.which) { F.notStarted = null; return F.main = await api<FlowData>('GET', '/api/flow'); }
    if (F.which === CHAT) {
      const c = F.chat = await api<ChatView>('GET', '/api/chat');
      F.notStarted = null;
      return {
        file: c.file, exists: c.exists, base: c.base, whole: true, starts_from: c.starts_from, drawn_by: c.starts_from,
        inherited_tree: c.inherited_tree, numbers: [], tree: c.tree, library: c.library, conditions: c.conditions,
        prompts: c.prompts || {}, never: {}, switches: {}, problems: c.problems || [], notes: [], settings: [],
        step_rules: { rules: [], kinds: {}, tabs: {} }, run: { machine: [], project: null }, shows: {},
        prompt_ids: c.prompt_ids, spec_fields: [], available: c.available,
      };
    }
    const main = F.main || (F.main = await api<FlowData>('GET', '/api/flow'));
    const p = await api<PassView>('GET', '/api/flow/pass?name=' + encodeURIComponent(F.which));
    const ref = (F.passes || []).find(x => x.name === F.which);
    F.notStarted = p.not_started;
    return {
      ...main, file: p.file, exists: p.exists, base: p.base, whole: true, starts_from: (ref && ref.starts_from) || '',
      drawn_by: (ref && ref.starts_from) || '', inherited_tree: p.inherited_tree, numbers: [], tree: p.tree,
      library: p.library, problems: p.problems || [], notes: [], switches: {},
    };
  };

  const load = async (keep: boolean) => {
    if (F.loading) return;
    F.loading = true; touch();
    try {
      const d = await fetchFlow();
      const prevCur = F.cur, prevTree = F.loaded ? F.tree : null;
      F.data = d; F.cur = {};
      for (const n of d.numbers) F.cur[n.name] = keep && Object.prototype.hasOwnProperty.call(prevCur, n.name) ? prevCur[n.name] : n.value;
      F.tree = keep && prevTree ? prevTree : clone(d.tree);
      F.report = null; F.loaded = true;
      if (!keep) { F.undo = []; F.redo = []; }
      F.snap = stamp();
      if (F.sel && !find(F.tree, F.sel)) F.sel = null;
      F.fit++; F.net = false;
      sync.loaded();
    } catch (e) {
      F.loading = false; F.net = isNetworkError(e);
      if (F.loaded) showError(e); else F.report = { source: 'check', error: (e as Error).message };
      touch();
      return;
    }
    F.loading = false; touch();
    measured();
  };
  useEffect(() => { load(true); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  /* a save in another tab (or a file put back from the head) may change what this tab shows: loaded anew where it holds
     no unsaved edit, else the bar says so (owner request 2026-11-27, point 11) */
  const sync = useRevisionSync(() => { F.main = null; return load(false); }, F.loaded && dirty());

  const check = async () => {
    if (!F.data || F.busy) return;
    F.busy = true; touch();
    try {
      F.report = { source: 'check', r: F.which === CHAT ? await apiR('/api/chat/check', { tree: F.tree })
        : F.which ? await apiR('/api/flow/pass/check', { name: F.which, tree: F.tree })
        : await apiR('/api/flow/check', { numbers: numbers(), tree: F.tree }) };
    }
    catch (e) { F.report = { source: 'check', error: (e as Error).message }; }
    F.busy = false; touch();
  };
  const save = async () => {
    if (!F.data || F.busy || !dirty()) return;
    if (flowDirty()) await saveFlow();
    // the edits of the section Run go with it, each part with its own confirmation naming its file
    if (F.data && runEdited()) await saveRun(machineRows(), () => { load(true); }, () => sync.loaded());
  };
  const saveFlow = async () => {
    F.busy = true; touch();
    let saved: any = null;
    try {
      const base = F.data!.base == null ? null : F.data!.base;
      const r = F.which === CHAT ? await apiR('/api/chat/save', { tree: F.tree, base })
        : F.which ? await apiR('/api/flow/pass/save', { name: F.which, tree: F.tree, base })
        : await apiR('/api/flow/save', { numbers: numbers(), tree: F.tree, base });
      if (r.saved) { sync.loaded(); saved = r; } else F.report = { source: 'save', r };
    } catch (e) { F.report = { source: 'save', error: (e as Error).message }; }
    F.busy = false;
    if (saved) {
      showInfo(t('Saved {file} ({writes}).', { file: saved.file || t('the flow file'), writes: wrote(saved.writes) }));
      await load(false);
      loadState().catch(() => {});
    } else touch();
  };
  const discard = async () => {
    if (!F.data || !dirty() || F.busy) return;
    const run = runEdited();
    if (!await askConfirm(t('Discard changes'), run ? t('Discard the edited flow, numbers and Run settings? Ctrl+Z brings back the flow and the numbers, not the Run settings.') : t('Discard the edited flow and numbers? Ctrl+Z brings them back.'), t('Discard'))) return;
    if (run) discardRun();
    const numbersMoved = numDirty();
    F.tree = clone(F.data.tree); for (const n of F.data.numbers) F.cur[n.name] = n.value; F.epoch++;
    edited();
    if (numbersMoved) measured();   // what the last runs measured is shown at the numbers in the fields
  };
  const reload = async () => {
    if (flowDirty() && !await askConfirm(t('Reload from disk'), t('The flow file changed on disk. Reloading drops the edits.'), t('Drop my edits and reload'))) return;
    await load(false);
  };
  /* one question asked of the drawing of the chat on the page, with made-up answers; each step that ran shows how many
     requests it asked */
  const tryChat = async () => {
    if (F.trying || !F.data) return;
    F.trying = true; touch();
    const s = F.chatTry;
    const body: Record<string, unknown> = { tree: F.tree, question: s.question, route: s.route, as_json: s.as_json, mode: s.mode };
    if (s.doc) body.document = Number(s.doc);
    try {
      const r = await apiR('/api/chat/try', body);
      const boxes: Record<string, { requests: number }> = {};
      for (const one of r.steps || []) boxes[one.id] = boxes[one.id] || { requests: 0 };
      for (const one of r.requests || []) if (one.step) (boxes[one.step] = boxes[one.step] || { requests: 0 }).requests++;
      F.trial = { ...r, boxes };
    } catch (e) { F.trial = { error: (e as Error).message }; }
    F.trying = false; touch();
  };
  const tryIt = async () => {
    if (F.trying || !F.data) return;
    if (F.tryst.doc && 'error' in parsePages(F.tryst.pages)) return;     // the pane says so beside the field
    F.trying = true; touch();
    const body: Record<string, unknown> = { tree: F.tree, numbers: numbers(), mode: F.tryst.mode };
    if (F.tryst.doc) {
      body.document = Number(F.tryst.doc);
      // the server reads the field as written (and says where it does not understand it)
      if (F.tryst.pages.trim()) body.pages = F.tryst.pages;
    }
    try { F.trial = await apiR('/api/flow/try', body); }
    catch (e) { F.trial = { error: (e as Error).message }; }
    F.trying = false; touch();
  };

  useTabActions('flow', { check, save });
  useEffect(() => { setDirty('flow', F.loaded && dirty()); });
  useEffect(() => {
    const keys = (ev: KeyboardEvent) => {
      const cur = tabStore.get();
      if (cur.tab !== 'flow' || cur.rules) return;
      const t = ev.target as HTMLElement | null;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
      if (ev.ctrlKey || ev.metaKey) {
        const k = ev.key.toLowerCase();
        if (k === 'z' && !ev.shiftKey) { ev.preventDefault(); undo(); }
        else if (k === 'y' || (k === 'z' && ev.shiftKey)) { ev.preventDefault(); redo(); }
        return;
      }
      // Delete or Backspace takes the chosen step, as in the Graph tab; not while a window or a menu is open, and only
      // where the keys are the canvas's (focus on it or on nothing), never in the panel beside it
      if ((ev.key === 'Delete' || ev.key === 'Backspace') && !ev.altKey && !ev.shiftKey && F.sel
          && (!t || t === document.body || !!t.closest('.fl-canvas')) && !document.querySelector('[role="dialog"], [role="menu"]')) {
        ev.preventDefault(); act('delete', F.sel);
      }
    };
    window.addEventListener('keydown', keys);
    return () => window.removeEventListener('keydown', keys);
  });

  /* -- what the canvas shows -- */
  const problems = useMemo(() => {
    const m = new Map<string, string[]>();
    if (!F.data) return m;
    const R = F.report && F.report.r;
    const said: { id?: string; message: string }[] = R && R.errors ? R.errors : F.data.problems || [];
    for (const p of said) if (p.id) m.set(p.id, [...(m.get(p.id) || []), p.message]);
    return m;
  }, [version]); // eslint-disable-line react-hooks/exhaustive-deps
  const placed = useMemo(() => {
    if (!F.data) return { nodes: [], edges: [] };
    const boxes = F.trial && F.trial.boxes ? F.trial.boxes as Record<string, { requests: number }> : null;
    const tried = boxes ? Object.fromEntries(Object.entries(boxes).map(([k, v]) => [k, v.requests])) : null;
    const decor: Decor = {
      open: F.open, selected: new Set([...F.multi, ...(F.sel ? [F.sel] : [])]), problems,
      measured: F.meas && F.meas.steps ? F.meas.steps : null, tried,
      triedMost: tried ? Math.max(1, ...Object.values(tried)) : 0,
    };
    return layout(F.data, F.tree, decor);
  }, [version, problems, lang]); // eslint-disable-line react-hooks/exhaustive-deps
  /* the flow as shown: a step moved by hand at its new place; while it moves, only this is done again */
  const [movedAt, movedTouch] = useReducer((x: number) => x + 1, 0);
  const shown = useMemo(() => shownNodes(placed.nodes, F.moved), [placed, movedAt]); // eslint-disable-line react-hooks/exhaustive-deps
  const onNodesChange = (changes: NodeChange[]) => { if (takeMoves(changes, shown, F.moved)) movedTouch(); };
  useEffect(() => {
    const a = anchor.current;
    anchor.current = null;
    placedNow.current = shown;
    if (!a) return;
    const vp = flow.getViewport();
    for (const p of a) {
      const now = absolute(shown, p.id);
      if (now) { flow.setViewport({ x: p.x - now.x * vp.zoom, y: p.y - now.y * vp.zoom, zoom: vp.zoom }); return; }
    }
  }, [shown]); // eslint-disable-line react-hooks/exhaustive-deps

  /* the first view: the whole flow if it can be read whole, else its top at a size that can be read, scrolled down
     with the wheel */
  const canvas = useRef<HTMLDivElement>(null);
  const onMoveStart = useReadableView(flow, canvas, () => shown.filter(n => !n.parentId), F.fit);

  /* opens every loop, round and branching around a step, chooses it and brings it to the middle */
  const reveal = (id: string) => {
    for (const a of ancestors(F.tree, id)) F.open.add(a);
    F.sel = id; F.multi = new Set([id]); touch();
    setTimeout(() => flow.fitView({ nodes: [{ id }], maxZoom: 1.1, duration: 400, padding: 0.6 }), 60);
  };
  /* a link to a step names the drawing it stands in (`which`, '' for the main flow): that drawing is shown first */
  useRequests('flow', F.loaded, p => {
    if (!p || !p.id) return;
    const go = () => { if (find(F.tree, p.id)) reveal(p.id); };
    if (typeof p.which === 'string' && p.which !== F.which) void choose(p.which).then(go); else go();
  });
  const toggle = (id: string) => { pin(...around(id)); if (F.open.has(id)) F.open.delete(id); else F.open.add(id); touch(); };
  const openAll = (open: boolean) => {
    F.open = new Set(open ? [...walk(F.tree)].filter(([n]) => kindOf(n) !== 'box').map(([n]) => n.id) : []);
    F.fit++; touch();
  };
  const focusNumber = (name: string) => {
    F.sel = null; F.side = 'numbers'; touch();
    setTimeout(() => { const el = document.querySelector<HTMLInputElement>('[data-number="' + name + '"] input'); if (el) { el.scrollIntoView({ block: 'center' }); el.focus(); } }, 50);
  };

  /* -- edits of the flow -- */
  const put = (list: string, at: number, p: Pick) => {
    const steps = listOf(F.tree, list);
    if (!steps || !F.data) return;
    if (p.kind === 'template') {
      // a template's steps all go in at once, each with an id of its own
      const tpl = (F.data.library.templates || []).find(x => x.name === p.arg);
      if (!tpl) return;
      const made = templateSteps(F.tree, tpl);
      steps.splice(at, 0, ...made);
      for (const m of made) { F.open.add(m.id); for (const a of ancestors(F.tree, m.id)) F.open.add(a); }
      F.sel = made.length ? made[0].id : null; F.multi = new Set(made.map(m => m.id));
      edited();
      return;
    }
    const n = fresh(F.tree, F.data.conditions, p.kind, 'arg' in p ? p.arg : undefined);
    insertAt(steps, at, n);
    for (const a of ancestors(F.tree, n.id)) F.open.add(a);
    F.sel = n.id; F.multi = new Set([n.id]);
    edited();
  };
  const listKeyOf = (id: string): { list: string; at: number } | null => {
    const got = find(F.tree, id);
    if (!got) return null;
    const keyOf = (steps: Step[]): string => {
      if (steps === F.tree) return 'root';
      for (const [n] of walk(F.tree)) {
        const k = kindOf(n);
        if ((k === 'each' || k === 'round' || k === 'part') && n.steps === steps) return n.id;
        if (k === 'if') {
          const i = (n.if || []).findIndex((w: { steps: Step[] }) => w.steps === steps);
          if (i >= 0) return n.id + '#' + i;
          if (n.else === steps) return n.id + '#else';
        }
        if (k === 'together') {
          const i = (n.together || []).findIndex((w: { steps: Step[] }) => w.steps === steps);
          if (i >= 0) return n.id + '#' + i;
        }
      }
      return 'root';
    };
    return { list: keyOf(got.steps), at: got.steps.indexOf(got.n) + 1 };
  };
  const removable = (n: Step) => { const b = kindOf(n) === 'box' && F.data ? stepBox(F.data.library, n) : null; return !(b && (b.fixed || !b.switch)); };
  /* what asking before a delete says of a step that holds others, by the kind of the frame */
  const holds = (kind: string, n: number): string => {
    switch (kind) {
      case 'each': return tn(n, 'Delete the loop and its {n} step? Ctrl+Z brings them back.', 'Delete the loop and its {n} steps? Ctrl+Z brings them back.');
      case 'round': return tn(n, 'Delete the round and its {n} step? Ctrl+Z brings them back.', 'Delete the round and its {n} steps? Ctrl+Z brings them back.');
      case 'if': return tn(n, 'Delete the branching and its {n} step? Ctrl+Z brings them back.', 'Delete the branching and its {n} steps? Ctrl+Z brings them back.');
      case 'together': return tn(n, 'Delete the steps side by side and their {n} step? Ctrl+Z brings them back.', 'Delete the steps side by side and their {n} steps? Ctrl+Z brings them back.');
      default: return tn(n, 'Delete the part and its {n} step? Ctrl+Z brings them back.', 'Delete the part and its {n} steps? Ctrl+Z brings them back.');
    }
  };
  /* a step goes; one that holds other steps asks first and names how many go with it */
  const deleteStep = async (id: string) => {
    const got = find(F.tree, id);
    if (!got || !F.data || !removable(got.n)) return;
    const inner = holdsSteps(got.n);
    if (inner > 0 && !await askConfirm(t('Delete {name}', { name: labelOf(F.data.library, got.n) }), holds(kindOf(got.n), inner), t('Delete'))) return;
    if (!find(F.tree, id)) return;      // the drawing changed while the question stood
    pin(...around(id));
    if (remove(F.tree, id)) { if (F.sel === id) F.sel = null; F.multi.delete(id); edited(); }
  };
  const act = (what: string, id: string, arg?: string) => {
    const got = find(F.tree, id);
    if (!got || !F.data) return;
    pin(...around(id));
    if (what === 'up' || what === 'down') { if (moveBy(F.tree, id, what === 'up' ? -1 : 1)) edited(); return; }
    if (what === 'duplicate') { const c = duplicate(F.tree, id); if (c) { F.sel = c.id; F.multi = new Set([c.id]); edited(); } return; }
    if (what === 'delete') { void deleteStep(id); return; }
    if (what === 'off') { if (got.n.off) delete got.n.off; else got.n.off = true; edited(); return; }
    if (what === 'wrap') {
      const ids = F.multi.has(id) && F.multi.size > 1 ? [...F.multi] : [id];
      if (!siblingsRun(F.tree, ids)) { showError(new Error(t('Only steps, loops, rounds and branchings that stand right after one another in the same column can be wrapped together.'))); return; }
      const [kind, each] = (arg || 'round').split(':');
      const f = wrap(F.tree, F.data.conditions, ids, kind as 'each' | 'round' | 'if' | 'together' | 'part', each);
      if (f) { F.open.add(f.id); for (const a of ancestors(F.tree, f.id)) F.open.add(a); F.sel = f.id; F.multi = new Set([f.id]); edited(); }
    }
  };

  /* a flow of a follow-up pass: steps and loops only; the chat has its rounds, branchings and ways side by side too */
  const isChat = F.which === CHAT;
  const loopsOnly = !!F.which && !isChat;
  const ctx: FlowCtx | null = F.data ? {
    lib: F.data.library, never: F.data.never || {}, toggle, loopsOnly, parts: F.which ? {} : F.data.parts || {},
    prompt: n => (F.data ? promptOf(F.data.library, F.data, n)?.id : undefined),
    add: (list, at) => setLib({ list, at, after: null }),
  } : null;

  const onNodeClick = (ev: React.MouseEvent, node: Node) => {
    if (node.type !== 'step' && node.type !== 'frame') return;
    if (ev.shiftKey || ev.ctrlKey || ev.metaKey) {
      if (F.multi.has(node.id)) F.multi.delete(node.id); else F.multi.add(node.id);
      F.sel = node.id;
    } else { F.sel = node.id; F.multi = new Set([node.id]); }
    touch();
  };
  const onNodeContextMenu = (ev: React.MouseEvent, node: Node) => {
    if (node.type !== 'step' && node.type !== 'frame') return;
    ev.preventDefault();
    if (!F.multi.has(node.id)) { F.sel = node.id; F.multi = new Set([node.id]); touch(); }
    setMenu({ x: ev.clientX, y: ev.clientY, id: node.id });
  };

  if (!F.data || !ctx) {
    return <Center h="100%">{F.report && F.report.error ? <LoadError message={F.report.error} network={F.net} onRetry={() => { F.report = null; void load(true); }} /> : <Loader />}</Center>;
  }
  const d = F.data;
  const status = isChat ? (d.exists ? t('its own drawing of the chat') : t('not written yet: the chat runs the drawing of {name}', { name: d.starts_from }))
    : F.which ? (d.exists ? t('its own flow') : t('not written yet: the flow comes from {name}', { name: d.starts_from || t('the program') }))
    : !d.exists ? t('not written yet: the flow and every number come from {name}', { name: d.starts_from })
    : d.whole ? t('the whole flow of this profile')
    : d.changes != null ? tn(d.changes, '{n} change of its own to the flow of {name}', '{n} changes of its own to the flow of {name}', { name: d.inherits_from || d.starts_from })
    : (d.drawn_by === d.starts_from ? t('numbers of its own, the flow of {name}', { name: d.drawn_by }) : t('its own flow'));
  /* another flow is shown: edits not saved are given up first, as on a reload */
  const choose = async (name: string) => {
    if (name === F.which || F.busy) return;
    if (flowDirty() && !await askConfirm(t('Show another flow'), t('The flow shown has changes that are not saved. Showing another flow drops them.'), t('Drop my edits'))) return;
    F.which = name; F.sel = null; F.multi = new Set(); F.open = new Set(); F.trial = null; F.meas = null; F.moved = new Map();
    F.side = 'numbers';
    await load(false);
  };
  const rank = (name: string) => { const i = PASS_ORDER.indexOf(name); return i < 0 ? PASS_ORDER.length : i; };
  const flows = [{ value: '', label: t('Main flow') }, { value: CHAT, label: t('Chat: how a question is answered') }, ...[...(F.passes || [])]
    .sort((a, b) => rank(a.name) - rank(b.name) || a.name.localeCompare(b.name))
    .map(p => ({ value: p.name, label: passWord(p.name) }))];
  const sel = F.sel ? find(F.tree, F.sel) : null;
  const panel: Panel = {
    data: d, tree: F.tree, epoch: F.epoch, cur: F.cur, meas: F.meas, trial: F.trial,
    problemsOf: id => (problems.get(id) || []).map(message => ({ message })),
    edited,
    numberSet: (name, v) => { F.cur[name] = v; F.report = null; remember(); touch(); measured(); },
    select: id => { F.sel = id; F.multi = new Set(id ? [id] : []); touch(); },
    focusNumber, reload: () => { load(true); }, pass: loopsOnly, chat: isChat,
    availableOf: id => (((F.report && F.report.r && F.report.r.available) || d.available || {}) as Record<string, string[]>)[id] || [],
    act, canRemove: removable, chosen: F.sel && F.multi.has(F.sel) ? F.multi.size : 1,
  };
  const isDirty = dirty();
  const menuStep = menu ? find(F.tree, menu.id) : null;
  const stepName = (id: string) => { const g = find(F.tree, id); return g ? labelOf(d.library, g.n) : id; };

  return (
    <Ctx.Provider value={ctx}>
      <Stack gap={0} h="100%">
        <Group px="md" py={8} gap="sm" justify="space-between" className="fl-bar" wrap="wrap">
          <Group gap="sm" wrap="wrap" style={{ minWidth: 0 }}>
            <Select aria-label={t('Flow shown')} data={flows} value={F.which} allowDeselect={false} w="min(280px, 100%)"
              style={{ flex: '0 0 auto' }} comboboxProps={{ withinPortal: true, width: 360 }}
              onChange={v => { if (v !== null) choose(v); }} />
            <Code>{d.file}</Code>
            <Text size="sm" c="dimmed" lineClamp={1}>{status}</Text>
          </Group>
          <Group gap={6} wrap="wrap">
            <Tooltip label={t('Undo (Ctrl+Z)')}><ActionIcon variant="default" size="lg" disabled={!F.undo.length} onClick={undo} aria-label={t('Undo')}><IconArrowBackUp size={18} /></ActionIcon></Tooltip>
            <Tooltip label={t('Redo (Ctrl+Y)')}><ActionIcon variant="default" size="lg" disabled={!F.redo.length} onClick={redo} aria-label={t('Redo')}><IconArrowForwardUp size={18} /></ActionIcon></Tooltip>
            <Tooltip label={t('Open every loop, round and branching')}><ActionIcon variant="default" size="lg" onClick={() => openAll(true)} aria-label={t('Open every loop, round and branching')}><IconArrowsMaximize size={18} /></ActionIcon></Tooltip>
            <Tooltip label={t('Close every loop, round and branching')}><ActionIcon variant="default" size="lg" onClick={() => openAll(false)} aria-label={t('Close every loop, round and branching')}><IconArrowsMinimize size={18} /></ActionIcon></Tooltip>
            <Tooltip label={t('Show the whole flow')}><ActionIcon variant="default" size="lg" onClick={() => flow.fitView({ padding: 0.08, maxZoom: 1, duration: 300 })} aria-label={t('Show the whole flow')}><IconFocusCentered size={18} /></ActionIcon></Tooltip>
            <Button variant="default" leftSection={<IconCheck size={16} />} loading={F.busy} onClick={check} title={t('Ctrl+Enter')}>{t('Check')}</Button>
            <Button leftSection={<IconDeviceFloppy size={16} />} disabled={F.busy || !isDirty} onClick={save} title={t('Ctrl+S')}>{t('Save')}</Button>
            <Button variant="default" leftSection={<IconX size={16} />} disabled={F.busy || !isDirty} onClick={discard}>{t('Discard')}</Button>
            {(!F.which || isChat) && <Button variant="light" color="orange" leftSection={<IconPlayerPlay size={16} />} loading={F.trying}
              onClick={() => { F.sel = null; F.multi = new Set(); F.side = 'try'; touch(); }}>{t('Dry run')}</Button>}
          </Group>
        </Group>
        <ElsewhereBar show={sync.bar} onReload={sync.reload} />
        <Box px="md" pb={8}><HowTo /></Box>
        <ReportStrip R={F.report} problems={d.problems} onStep={reveal} onNumber={focusNumber} onReload={reload} />
        <Group gap={0} wrap="nowrap" style={{ flex: 1, minHeight: 0 }} align="stretch">
          <Box ref={canvas} style={{ flex: 1, minWidth: 0, position: 'relative' }} className="fl-canvas">
            <ReactFlow nodes={shown} edges={placed.edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
              defaultEdgeOptions={edgeDefaults} nodesDraggable onNodesChange={onNodesChange} nodesConnectable={false} elementsSelectable
              deleteKeyCode={null} selectionKeyCode={null} multiSelectionKeyCode={null} panOnScroll zoomOnDoubleClick={false}
              minZoom={0.15} maxZoom={1.6} proOptions={{ hideAttribution: true }} ariaLabelConfig={flowWords()}
              onMoveStart={onMoveStart} onNodeClick={onNodeClick} onNodeContextMenu={onNodeContextMenu}
              onPaneClick={() => { if (F.sel || F.multi.size) { F.sel = null; F.multi = new Set(); touch(); } }}>
              <Background gap={24} size={1} />
              <MiniMap pannable zoomable nodeStrokeWidth={2} />
              <Controls showInteractive={false} />
            </ReactFlow>
          </Box>
          <ScrollArea w="min(380px, 42vw)" miw={260} className="fl-side" type="auto" style={{ flex: '0 0 auto' }}>
            <Box p="md">
              {sel ? <StepSettings key={sel.n.id} P={panel} n={sel.n} /> : isChat ? (
                <Stack gap="md">
                  <SegmentedControl fullWidth value={F.side} onChange={v => { F.side = v as 'numbers' | 'try'; touch(); }}
                    data={[{ value: 'numbers', label: t('Overview') }, { value: 'try', label: t('Dry run') }]} />
                  {F.side === 'numbers' ? (
                    <Stack gap="sm">
                      <Text fw={650}>{t('Chat: how a question is answered')}</Text>
                      <Text size="sm">{t('A turn of the chat runs these steps from the question at the top to the step that shows the answer. A branching takes the first way whose condition holds, "side by side" runs every way at the same time. To build a route of your own: put a branching on the variable "route", give its new way the steps of the route (ask the model, ask the graph, format the answer, ...) and end it with "Show the answer"; the chat page offers every route a condition names.')}</Text>
                      <Text size="sm" fw={600}>{t('Routes the chat page offers')}</Text>
                      <Group gap={6}>{(F.chat ? F.chat.routes : []).map(r => <Badge key={r} variant="light">{r}</Badge>)}</Group>
                    </Stack>
                  ) : (
                    <ChatTryPane st={F.chatTry} set={s => { Object.assign(F.chatTry, s); touch(); }} routes={F.chat ? F.chat.routes : []}
                      db={!!(F.chat && F.chat.db)} trying={F.trying} trial={F.trial} run={tryChat}
                      onStep={reveal} />
                  )}
                </Stack>
              ) : F.which ? (
                <Stack gap="sm">
                  <Text fw={650}>{passWord(F.which)}</Text>
                  <Text size="sm">{t('A follow-up pass runs on a stored harvest, its steps one after the other in the order shown. The switch of the call in brackets starts it, and so does --flow with its name. To change it: put steps in or take them out, switch them off, or choose a step to set what it does and the values it reads. Where a step needs what another one gives, the check says so.')}</Text>
                  {F.notStarted && <Alert color="gray">{rich(tr(F.notStarted))}</Alert>}
                </Stack>
              ) : (
                <Stack gap="md">
                  <SegmentedControl fullWidth value={F.side} onChange={v => { F.side = v as 'numbers' | 'try'; touch(); }}
                    data={[{ value: 'numbers', label: t('Numbers') }, { value: 'try', label: t('Dry run') }]} />
                  {F.side === 'numbers' ? <NumbersPane P={panel} /> : (
                    <TryPane st={F.tryst} set={s => { Object.assign(F.tryst, s); touch(); }}
                      trying={F.trying} trial={F.trial} run={tryIt} subjects={d.conditions} stepName={stepName} />
                  )}
                </Stack>
              )}
            </Box>
          </ScrollArea>
        </Group>
      </Stack>
      <LibraryModal lib={d.library} opened={!!lib} after={lib ? lib.after : null} onClose={() => setLib(null)} loopsOnly={loopsOnly}
        tree={F.tree} selected={new Set([...F.multi, ...(F.sel ? [F.sel] : [])])}
        onPick={p => { const l = lib; setLib(null); if (l) put(l.list, l.at, p); }} />
      <Menu opened={!!menu} onChange={o => { if (!o) setMenu(null); }} position="bottom-start" withinPortal shadow="md" width={240}
        middlewares={{ flip: true, shift: { padding: 8, crossAxis: true } }}>
        <Menu.Target><Box style={{ position: 'fixed', left: menu ? menu.x : 0, top: menu ? menu.y : 0, width: 1, height: 1 }} /></Menu.Target>
        <Menu.Dropdown className="fl-menu" style={{ maxHeight: 'calc(100vh - 16px)', overflowY: 'auto', overscrollBehavior: 'contain' }}>
          {menuStep && (<>
            <Menu.Label>{labelOf(d.library, menuStep.n)}</Menu.Label>
            <Menu.Item leftSection={<IconArrowUp size={16} />} disabled={menuStep.steps.indexOf(menuStep.n) === 0} onClick={() => act('up', menuStep.n.id)}>{t('Move up')}</Menu.Item>
            <Menu.Item leftSection={<IconArrowDown size={16} />} disabled={menuStep.steps.indexOf(menuStep.n) === menuStep.steps.length - 1} onClick={() => act('down', menuStep.n.id)}>{t('Move down')}</Menu.Item>
            <Menu.Item leftSection={<IconCopy size={16} />} onClick={() => act('duplicate', menuStep.n.id)}>{t('Duplicate')}</Menu.Item>
            <Menu.Item leftSection={<IconFrame size={16} />} onClick={() => { const at = listKeyOf(menuStep.n.id); if (at) setLib({ ...at, after: labelOf(d.library, menuStep.n) }); }}>{loopsOnly ? t('Put a step or loop after it…') : t('Put a step, loop, round or branching after it…')}</Menu.Item>
            <Menu.Divider />
            <Menu.Label>{F.multi.size > 1 && F.multi.has(menuStep.n.id) ? t('Wrap the {n} chosen in', { n: F.multi.size }) : t('Wrap it in')}</Menu.Label>
            <WrapItems lib={d.library} loopsOnly={loopsOnly} act={act} id={menuStep.n.id} />
            <Menu.Divider />
            {removable(menuStep.n) && <Menu.Item leftSection={<IconPower size={16} />} onClick={() => act('off', menuStep.n.id)}>{menuStep.n.off ? t('Switch on') : t('Switch off')}</Menu.Item>}
            {removable(menuStep.n) && <Menu.Item color="red" leftSection={<IconTrash size={16} />} onClick={() => act('delete', menuStep.n.id)}>{t('Delete')}</Menu.Item>}
          </>)}
        </Menu.Dropdown>
      </Menu>
    </Ctx.Provider>
  );
}

/* what the last check or save said, above the canvas */
function ReportStrip({ R, problems, onStep, onNumber, onReload }: {
  R: Report | null; problems: { id?: string; name?: string; message: string }[];
  onStep: (id: string) => void; onNumber: (name: string) => void; onReload: () => void;
}) {
  useLang();
  const item = (e: { id?: string; name?: string; message: string }, i: number) => (
    <List.Item key={i}>
      {e.id ? <><Anchor component="button" type="button" onClick={() => onStep(e.id!)}>{e.id}</Anchor>: </> : null}
      {e.name ? <><Anchor component="button" type="button" onClick={() => onNumber(e.name!)}>{e.name}</Anchor>: </> : null}
      {rich(trCheck(e.message))}
    </List.Item>
  );
  if (!R) {
    if (!problems || !problems.length) return null;
    return <Box px="md" pb={8}><Alert color="red" title={t('The flow on disk has problems')}><List size="sm">{problems.map(item)}</List></Alert></Box>;
  }
  if (R.error) return <Box px="md" pb={8}><Alert color="red">{rich(trCheck(R.error))}</Alert></Box>;
  const r = R.r || {};
  const errs: { id?: string; name?: string; message: string }[] = r.errors || [];
  return (
    <ScrollArea.Autosize mah="32vh" px="md" pb={8}>
      <Stack gap="xs">
        {R.source === 'save' && r.reason === 'moved' && (
          <Alert color="red"><Group justify="space-between"><Text size="sm">{rich(trCheck(r.message))}</Text><Button size="xs" color="red" variant="white" onClick={onReload}>{t('Reload from disk')}</Button></Group></Alert>
        )}
        {errs.length > 0 && <Alert color="red" title={t('The run could not do this ({n})', { n: errs.length })}><List size="sm" spacing={2}>{errs.map(item)}</List></Alert>}
        {!errs.length && r.ok && <Alert color="teal" title={t('The run can do this flow.')} />}
        {!errs.length && (r.changed || []).length > 0 && (
          <Alert color="gray" title={t('Changes')}>
            <List size="sm" spacing={2}>{r.changed.map((c: any, i: number) => <List.Item key={i}>{c.name === 'flow' ? trCheck(c.to) : <><Code>{c.name}</Code>: {String(c.from)} → {String(c.to)}</>}</List.Item>)}</List>
          </Alert>
        )}
        {(r.diff || []).length > 0 && (
          <Accordion variant="contained">
            <Accordion.Item value="diff"><Accordion.Control>{t('Diff of {file}', { file: r.file || t('the file') })}</Accordion.Control>
              <Accordion.Panel><Diff text={r.diff} /></Accordion.Panel></Accordion.Item>
          </Accordion>
        )}
        {(r.says || []).map((s: string, i: number) => <Text key={i} size="sm" c="dimmed">{rich(tr(s))}</Text>)}
        {R.source === 'save' && !r.saved && r.reason === 'invalid' && <Badge color="red">{t('Not saved')}</Badge>}
      </Stack>
    </ScrollArea.Autosize>
  );
}
