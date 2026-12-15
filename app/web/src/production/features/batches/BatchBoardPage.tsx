import { useWorkers } from '../../hooks/useWorkers';
import { WaitingBar } from '../board/WaitingBar';
import { WorkersContext } from '../board/WorkersContext';
import type { WorkersApi } from '../../../shared/lib/workersApi';
import { CheckSquare, Copy, Pencil, Play, RefreshCw } from 'lucide-react';
import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { Button } from '../../../shared/components/ui/Button';
import { useAction } from '../../../shared/hooks/useAction';
import { useLoad } from '../../../shared/hooks/useLoad';
import { cardHash, goTo } from '../../../shared/lib/route';
import { useBoard } from '../../hooks/useBoard';
import type { ProductionApi } from '../../lib/api';
import { ACTION_LABEL, batchCan } from '../../lib/actions';
import { lastSegment, subtitle } from '../../lib/board';
import { readBoardView, saveBoardView, type BoardView } from '../../lib/boardView';
import type { ActionName, ActionResult, Batch, BatchUpdate, Defaults, PipelineChoice, WatchCheckResult } from '../../lib/types';
import { Board } from '../board/Board';
import { BoardViewSwitch } from '../board/BoardViewSwitch';
import { CardGrid, CardList } from '../board/CardViews';
import { GhostCard } from '../board/GhostCard';
import { fsApi } from '../../../shared/lib/fsApi';
import type { BrowseResult } from '../../../shared/lib/types';
import { EditBatchDialog } from './EditBatchDialog';
import { ActionButtons, ChosenBar, ConfirmDialog, Outcome } from '../actions/ActionBar';

/** Where a parent has laid out the header for the batch's title and buttons, so they sit above the sidebar. */
export interface HeaderHosts {
  title: HTMLElement | null;
  actions: HTMLElement | null;
}

export interface BatchBoardPageProps {
  /** Without it the title and buttons sit at the top of the batch; with it they are placed in the parent's header. */
  header?: HeaderHosts;
  api: Pick<ProductionApi, 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'defaults' | 'pipelines' | 'batchActions' | 'cardActions' | 'checkWatch' | 'processWatchFolder'>;
  batchId: number;
  /** The Workers API, for the waiting line of a card. Defaults to the app's own. */
  workers?: Pick<WorkersApi, 'list' | 'check'>;
  /** Called once the batch has been deleted, so the page can show another one. */
  onDeleted: () => void;
  /** Called after anything that changes the batch or its cards, so the batch list beside the board can refresh. */
  onChanged?: () => void;
  /** Opens the settings of a copy of this batch. Nothing is created until they are saved. */
  onDuplicate?: (batch: Batch) => void;
  browse?: (path?: string) => Promise<BrowseResult>;
}

// Without the server's defaults the dialog still works: an empty output folder keeps the current one.
const NO_DEFAULTS: Defaults = { outputRoot: '', workers: [] };
const NO_PIPELINES: PipelineChoice[] = [];

/** Actions a batch can take from its own page. Run again and delete have their own buttons. */
const BATCH_ACTIONS: ActionName[] = ['pause', 'resume', 'stop'];

/** What a check of the folder did, in words: what was added, what is still settling, and any problem. */
function describeCheck(result: WatchCheckResult): string {
  if (result.error) return `The folder could not be checked: ${result.error}.`
  const parts = [result.created > 0 ? `Added ${result.created} ${result.created === 1 ? 'card' : 'cards'}.` : 'Nothing new to add.'];
  if (result.waiting.length > 0) parts.push(`Still settling: ${result.waiting.map(lastSegment).join(', ')}.`);
  return parts.join(' ');
}

/** One batch's board: its cards in Queued, Running, Review and Approved, with the batch's own actions and card selection. */
export function BatchBoardPage({ api, batchId, onDeleted, onChanged, onDuplicate, browse = (path) => fsApi.browse(path), workers, header }: BatchBoardPageProps) {
  const board = useBoard(api);
  const workersState = useWorkers(workers);
  const detail = useLoad(() => api.batchDetail(batchId), [batchId]);
  const run = useAction();
  const save = useAction();
  const act = useAction();
  const check = useAction();
  const [watchNote, setWatchNote] = useState<string | null>(null);
  const defaults = useLoad(() => api.defaults(), []);
  const pipelines = useLoad(() => api.pipelines(), []);
  const [editing, setEditing] = useState(false);
  const [choosing, setChoosing] = useState(false);
  const [chosen, setChosen] = useState<number[]>([]);
  const [results, setResults] = useState<ActionResult[] | null>(null);
  const [confirm, setConfirm] = useState<'batch' | 'cards' | null>(null);
  const [view, setView] = useState<BoardView>(readBoardView);

  // Moving to another batch leaves nothing of the last one open: no dialog, no chosen cards, no old message.
  useEffect(() => {
    setEditing(false);
    setChoosing(false);
    setChosen([]);
    setResults(null);
    setConfirm(null);
    run.clear();
    save.clear();
    act.clear();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [batchId]);

  const batch = detail.state.status === 'ready' ? detail.state.data.batch : null;
  // a watching batch's waiting folders change as the watch looks again, so the page looks again too
  useEffect(() => {
    if (!batch?.watching) return;
    const timer = setInterval(detail.reload, 15000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [batch?.watching, batchId]);
  const cards = (board.state.status === 'ready' ? board.state.data : []).filter((card) => card.batchId === batchId);
  const statuses = cards.map((card) => card.status);
  const busy = statuses.some((status) => status === 'queued' || status === 'running');
  const chosenSet = new Set(chosen.filter((id) => cards.some((card) => card.passId === id)));

  const startEdit = () => {
    save.clear();
    setEditing(true);
  };
  const saveEdit = async (patch: BatchUpdate) => {
    if (await save.run(() => api.updateBatch(batchId, patch))) {
      setEditing(false);
      detail.reload();
      board.reload();
      onChanged?.();
    }
  };
  const runAgain = async () => {
    if (await run.run(() => api.runAgain(batchId))) {
      board.reload();
      detail.reload();
      onChanged?.();
    }
  };
  const toggleChoosing = () => {
    setChoosing(!choosing);
    setChosen([]);
    setResults(null);
    act.clear();
  };
  const checkNow = async () => {
    setWatchNote(null);
    const sent = await check.run(async () => setWatchNote(describeCheck(await api.checkWatch(batchId))));
    if (sent) {
      board.reload();
      detail.reload();
      onChanged?.();
    }
  };
  const processFolder = async (folder: string) => {
    setWatchNote(null);
    const sent = await check.run(async () => setWatchNote(describeCheck(await api.processWatchFolder(batchId, folder))));
    if (sent) {
      board.reload();
      detail.reload();
      onChanged?.();
    }
  };
  const changeView = (next: BoardView) => {
    setView(next);
    saveBoardView(next);
  };
  const selectAllCards = () => {
    setChosen(cards.map((card) => card.passId));
    setResults(null);
  };
  const openCard = (cardPassId: number) => {
    if (choosing) {
      setChosen((ids) => (ids.includes(cardPassId) ? ids.filter((id) => id !== cardPassId) : [...ids, cardPassId]));
      return;
    }
    goTo(cardHash(cardPassId));
  };

  // A batch action applies to the batch; a card action to the chosen cards. Delete always asks first.
  const actOnBatch = async (action: ActionName) => {
    if (action === 'delete') {
      act.clear();
      setConfirm('batch');
      return;
    }
    setResults(null);
    const sent = await act.run(async () => {
      const reply = await api.batchActions([batchId], action);
      setResults(reply.results);
      if (!reply.results[0]?.ok) throw new Error(reply.results[0]?.message ?? 'Could not do that');
    });
    if (sent) {
      board.reload();
      detail.reload();
      onChanged?.();
    }
  };
  const actOnCards = async (action: ActionName) => {
    if (action === 'delete') {
      act.clear();
      setConfirm('cards');
      return;
    }
    setResults(null);
    const ids = [...chosenSet];
    const sent = await act.run(async () => setResults((await api.cardActions(ids, action)).results));
    if (sent) {
      board.reload();
      onChanged?.();
    }
  };
  const deleteBatch = async () => {
    const sent = await act.run(async () => {
      const reply = await api.batchActions([batchId], 'delete');
      if (!reply.results[0]?.ok) throw new Error(reply.results[0]?.message ?? 'Could not delete the batch');
    });
    if (sent) onDeleted();
  };
  const deleteCards = async () => {
    const ids = [...chosenSet];
    const sent = await act.run(async () => setResults((await api.cardActions(ids, 'delete')).results));
    if (sent) {
      setConfirm(null);
      setChosen([]);
      board.reload();
      onChanged?.();
    }
  };

  if (detail.state.status === 'error') {
    return (
      <section aria-label="Batch" className="flex flex-col items-start gap-4 px-2">
        <p role="alert" className="text-small text-bad">{detail.state.message}</p>
      </section>
    );
  }

  const waiting = batch?.watchWaiting ?? [];
  const ghosts = (row: boolean) => waiting.map((path) => <GhostCard key={path} path={path} row={row} busy={check.busy} onProcess={processFolder} />);
  const batchActions = BATCH_ACTIONS.filter((action) => batchCan(statuses, action));
  const title = (
    <div className="flex min-w-0 flex-col gap-1">
      <h1 className="text-h1 font-bold tracking-[-0.6px]">{batch?.name ?? 'Batch'}</h1>
      <p className="text-small text-text-2">{board.state.status === 'ready' ? subtitle(cards) : ' '}</p>
    </div>
  );
  const actions = (
    <>
      <Button icon={<CheckSquare size={15} aria-hidden="true" />} onClick={toggleChoosing} disabled={cards.length === 0}>{choosing ? 'Done' : 'Select cards'}</Button>
      {batch?.watching ? <Button icon={<RefreshCw size={15} aria-hidden="true" />} onClick={checkNow} disabled={check.busy}>{check.busy ? 'Checking…' : 'Check now'}</Button> : null}
      <Button icon={<Pencil size={15} aria-hidden="true" />} onClick={startEdit} disabled={!batch}>Edit</Button>
      {onDuplicate ? <Button icon={<Copy size={15} aria-hidden="true" />} onClick={() => batch && onDuplicate(batch)} disabled={!batch}>Duplicate</Button> : null}
      <Button variant="primary" icon={<Play size={15} aria-hidden="true" />} onClick={runAgain} disabled={run.busy || busy || cards.length === 0}>
        {run.busy ? 'Starting…' : 'Run again'}
      </Button>
      {batchActions.length > 0 ? <ActionButtons actions={batchActions} busy={act.busy} onAct={actOnBatch} /> : null}
      {cards.length > 0 ? <Button variant="danger" disabled={act.busy || busy} onClick={() => actOnBatch('delete')}>{ACTION_LABEL.delete}</Button> : null}
    </>
  );
  return (
    <WorkersContext.Provider value={workersState}>
      {header ? (
        <>
          {header.title ? createPortal(title, header.title) : null}
          {header.actions ? createPortal(actions, header.actions) : null}
        </>
      ) : null}
      <section aria-label="Batch" className="flex flex-1 flex-col gap-5 px-2">
        {header ? null : (
          <div className="flex flex-wrap items-start justify-between gap-4">
            {title}
            <div className="flex flex-wrap items-center gap-2.5">{actions}</div>
          </div>
        )}
        {run.error ? <p role="alert" className="rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{run.error}</p> : null}
        {check.error ? <p role="alert" className="rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{check.error}</p> : null}
        {watchNote ? <p role="status" className="rounded-xl bg-fill-2 px-4 py-3 text-small text-text-2">{watchNote}</p> : null}
        {!choosing && act.error ? <p role="alert" className="rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{act.error}</p> : null}
        {!choosing ? <Outcome results={results} /> : null}
        {editing && batch ? (
          <EditBatchDialog
            batch={batch}
            defaults={defaults.state.status === 'ready' ? defaults.state.data : NO_DEFAULTS}
            pipelines={pipelines.state.status === 'ready' ? pipelines.state.data : NO_PIPELINES}
            browse={browse}
            busy={save.busy}
            error={save.error}
            onSave={(patch) => void saveEdit(patch)}
            onClose={() => setEditing(false)}
          />
        ) : null}
        {choosing ? (
          <div className="flex flex-col gap-2">
            <ChosenBar label="Chosen cards" noun="cards" count={chosenSet.size} total={cards.length} busy={act.busy} onAct={actOnCards} onClear={() => { setChosen([]); setResults(null); }} onSelectAll={selectAllCards} />
            {act.error ? <p role="alert" className="rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{act.error}</p> : null}
            <Outcome results={results} />
          </div>
        ) : null}
        {board.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading the batch…</p> : null}
        {board.state.status === 'error' ? <p role="alert" className="rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{board.state.message}</p> : null}
        {board.state.status === 'ready' && cards.length === 0 && waiting.length === 0 ? <p className="text-body text-text-3">This batch has no cards.</p> : null}
        <WaitingBar cards={cards} />
        {cards.length > 0 || waiting.length > 0 ? (
          <>
            <div className="flex items-center">
              <BoardViewSwitch view={view} onChange={changeView} />
            </div>
            <div className="flex flex-1 flex-col rounded-[20px] bg-surface px-6 py-[22px]">
              {view === 'kanban' ? (
                <Board ghosts={ghosts(false)} cards={cards} selectedBatchId={null} onOpen={(card) => openCard(card.passId)} chosen={choosing ? chosenSet : undefined} />
              ) : view === 'list' ? (
                <CardList ghosts={ghosts(true)} cards={cards} onOpen={(card) => openCard(card.passId)} chosen={choosing ? chosenSet : undefined} />
              ) : (
                <CardGrid ghosts={ghosts(false)} cards={cards} onOpen={(card) => openCard(card.passId)} chosen={choosing ? chosenSet : undefined} />
              )}
            </div>
          </>
        ) : null}
        {confirm === 'batch' ? (
          <ConfirmDialog
            title={`Delete “${batch?.name ?? 'this batch'}”?`}
            body="The batch leaves the board with its cards and logs. Its output folders on disk are deleted too. This can’t be undone."
            confirmLabel="Delete batch"
            busy={act.busy}
            error={act.error}
            onConfirm={deleteBatch}
            onClose={() => { act.clear(); setConfirm(null); }}
          />
        ) : null}
        {confirm === 'cards' ? (
          <ConfirmDialog
            title={`Delete ${chosenSet.size} ${chosenSet.size === 1 ? 'card' : 'cards'}?`}
            body="They leave the board with their logs. Their output folders on disk are deleted too. This can’t be undone."
            confirmLabel={`Delete ${chosenSet.size === 1 ? 'card' : `${chosenSet.size} cards`}`}
            busy={act.busy}
            error={act.error}
            onConfirm={deleteCards}
            onClose={() => { act.clear(); setConfirm(null); }}
          />
        ) : null}
      </section>
    </WorkersContext.Provider>
  );
}
