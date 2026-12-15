import { useEffect, useMemo, useRef, useState } from 'react';
import { CheckSquare, Plus } from 'lucide-react';
import { AppShell } from '../../../shared/components/shell/AppShell';
import { Button } from '../../../shared/components/ui/Button';
import { useAction } from '../../../shared/hooks/useAction';
import { useLoad } from '../../../shared/hooks/useLoad';
import { fsApi } from '../../../shared/lib/fsApi';
import type { BrowseResult } from '../../../shared/lib/types';
import { useBatchList } from '../../hooks/useBatchList';
import type { ProductionApi } from '../../lib/api';
import { nextSelection } from '../../lib/batchList';
import { manyFormFrom, toBulkRequest } from '../../lib/presets';
import type { ActionName, ActionResult, Batch, BatchListItem, Defaults, PipelineChoice } from '../../lib/types';
import { ChosenBar, Outcome } from '../actions/ActionBar';
import { BatchBoardPage } from '../batches/BatchBoardPage';
import { BatchSidebar } from '../batches/BatchSidebar';
import { NewBatchDialog } from '../new/NewBatchDialog';
import { DeleteBatchesDialog } from './DeleteBatchesDialog';

export interface ProductionPageProps {
  api: Pick<
    ProductionApi,
    'batchList' | 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'defaults' | 'pipelines' | 'createBatches' | 'previewFolders' | 'deleteBatches' | 'batchActions' | 'cardActions' | 'checkWatch' | 'processWatchFolder'
  >;
  /** The batch the address names, or null when it names none: the first batch is shown. */
  batchId: number | null;
  /** Shows another batch, by putting it in the address. Null when none is left. */
  onSelect: (batchId: number | null) => void;
  browse?: (path?: string) => Promise<BrowseResult>;
  /** Opens the Pipeline tab from the New batch dialog. */
  onManagePipelines?: () => void;
}


// Without the server's defaults the form still works: an empty output folder means "use the server's".
const NO_DEFAULTS: Defaults = { outputRoot: '', workers: [] };
const NO_PIPELINES: PipelineChoice[] = [];

/** Production on one page: every batch in a sidebar, and the board of the batch picked there beside it. */
export function ProductionPage({ api, batchId, onSelect, browse = (path) => fsApi.browse(path), onManagePipelines }: ProductionPageProps) {
  const list = useBatchList(api);
  const create = useAction();
  const defaults = useLoad(() => api.defaults(), []);
  const pipelines = useLoad(() => api.pipelines(), []);  // reloaded each time Production opens, so a new pipeline shows up
  const [newOpen, setNewOpen] = useState(false);
  const [copying, setCopying] = useState<Batch | null>(null);  // the batch the New batch form was filled from
  // the header above the sidebar is laid out here; the open batch puts its buttons into it
  const [actionsHost, setActionsHost] = useState<HTMLElement | null>(null);
  const newButton = useRef<HTMLButtonElement>(null);
  const items: BatchListItem[] = useMemo(() => (list.state.status === 'ready' ? list.state.data : []), [list.state]);
  const remove = useAction();
  const bulk = useAction();
  const [choosing, setChoosing] = useState(false);
  const [chosen, setChosen] = useState<number[]>([]);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [results, setResults] = useState<ActionResult[] | null>(null);
  const chosenSet = useMemo(() => new Set(chosen.filter((id) => items.some((item) => item.id === id))), [chosen, items]);

  // The batch in the address, or the first one when the address names none or names one that is gone.
  const selectedId = items.find((item) => item.id === batchId)?.id ?? items[0]?.id ?? null;

  const toggleChoosing = () => {
    remove.clear();
    bulk.clear();
    setResults(null);
    setChosen([]);
    setChoosing(!choosing);
  };
  // While choosing, a click picks the batch and the main area stays where it was.
  const pick = (item: BatchListItem) => {
    if (!choosing) {
      onSelect(item.id);
      return;
    }
    setChosen((ids) => (ids.includes(item.id) ? ids.filter((id) => id !== item.id) : [...ids, item.id]));
  };
  const showAfterDelete = (removed: number[]) => onSelect(nextSelection(items, removed, selectedId));

  const actOnChosen = async (action: ActionName) => {
    if (action === 'delete') {
      remove.clear();
      setConfirmOpen(true);
      return;
    }
    const ids = [...chosenSet];
    bulk.clear();
    const sent = await bulk.run(async () => setResults((await api.batchActions(ids, action)).results));
    if (sent) list.reload();
  };
  const deleteChosen = async () => {
    const ids = [...chosenSet];
    if (await remove.run(() => api.deleteBatches(ids))) {
      setConfirmOpen(false);
      setChoosing(false);
      setChosen([]);
      showAfterDelete(ids);
      list.reload();
    }
  };
  const deleteSelected = () => {
    if (selectedId !== null) showAfterDelete([selectedId]);
    list.reload();
  };

  const dialogWasOpen = useRef(false);
  useEffect(() => {
    // when the form closes, the cursor goes back to the button that opened it
    if (!newOpen && dialogWasOpen.current) newButton.current?.focus();
    dialogWasOpen.current = newOpen;
  }, [newOpen]);

  const openNew = (source: Batch | null = null) => {
    setCopying(source);
    create.clear();
    if (defaults.state.status === 'error') defaults.reload(); // the server may have been restarting the first time
    setNewOpen(true);
  };
  const closeNew = () => {
    create.clear();
    setNewOpen(false);
  };

  const notices = (
    <>
      {list.staleError ? (
        <p role="alert" className="mx-3 rounded-xl bg-warn-soft px-3 py-2 text-small text-warn">Showing the last list. Can’t refresh right now: {list.staleError}</p>
      ) : null}
      {list.state.status === 'loading' ? <p role="status" className="px-3 text-small text-text-3">Loading batches…</p> : null}
      {list.state.status === 'error' ? (
        <div className="flex flex-col items-start gap-3 px-3">
          <p role="alert" className="rounded-xl bg-bad-soft px-3 py-2 text-small text-bad">{list.state.message}</p>
          <Button onClick={list.reload}>Retry</Button>
        </div>
      ) : null}
    </>
  );
  const footer = (
    <div className="flex flex-col gap-2 pt-1">
      <ChosenBar label="Chosen batches" noun="batches" count={chosenSet.size} busy={bulk.busy || remove.busy} onAct={actOnChosen} onClear={() => { setChosen([]); setResults(null); }} />
      {bulk.error ? <p role="alert" className="rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{bulk.error}</p> : null}
      <Outcome results={results} />
    </div>
  );

  let main;
  if (selectedId !== null) {
    main = <BatchBoardPage api={api} batchId={selectedId} onDeleted={deleteSelected} onChanged={list.reload} onDuplicate={openNew} browse={browse} actionsHost={actionsHost} />;
  } else if (list.state.status === 'ready') {
    main = (
      <div className="flex flex-col items-start gap-3 px-2">
        <p className="text-body text-text-3">No batches yet. Create one to start.</p>
        <Button variant="primary" onClick={() => openNew()}>New batch</Button>
      </div>
    );
  } else {
    main = null;
  }

  return (
    <>
      <AppShell
        sidebarLabel="Batches"
        actions={
          <>
            <div className="mr-auto flex items-center gap-1.5">
              <button type="button" aria-pressed={choosing} onClick={toggleChoosing} className={`flex items-center gap-1 rounded-full px-2.5 py-1 text-caption font-semibold ${choosing ? 'bg-accent-soft text-primary' : 'bg-fill-2 text-text hover:bg-fill-3'}`}>
                <CheckSquare size={14} aria-hidden="true" />{choosing ? 'Done' : 'Select'}
              </button>
              <button type="button" ref={newButton} onClick={() => openNew()} className="flex items-center gap-1 rounded-full bg-primary px-2.5 py-1 text-caption font-semibold text-primary-content hover:opacity-90">
                <Plus size={14} aria-hidden="true" />New batch
              </button>
            </div>
            <div ref={setActionsHost} className="flex flex-wrap items-center gap-2.5" />
          </>
        }
        sidebar={
          <BatchSidebar
            items={items}
            selectedId={selectedId}
            onSelect={pick}
            chosen={choosing ? chosenSet : undefined}
            notices={notices}
            footer={footer}
          />
        }
        main={main}
      />
      {confirmOpen ? (
        <DeleteBatchesDialog
          count={chosenSet.size}
          busy={remove.busy}
          error={remove.error}
          onConfirm={deleteChosen}
          onClose={() => {
            remove.clear();
            setConfirmOpen(false);
          }}
        />
      ) : null}
      {newOpen ? (
        <NewBatchDialog
          initial={copying ? manyFormFrom(copying, pipelines.state.status === 'ready' ? pipelines.state.data : NO_PIPELINES) : undefined}
          copyOf={copying?.name}
          defaults={defaults.state.status === 'ready' ? defaults.state.data : NO_DEFAULTS}
          pipelines={pipelines.state.status === 'ready' ? pipelines.state.data : NO_PIPELINES}
          onManagePipelines={onManagePipelines}
          busy={create.busy}
          error={create.error}
          browse={browse}
          previewFolders={(...args) => api.previewFolders(...args)}
          onClose={closeNew}
          onCreateMany={async (form) => {
            let madeId: number | undefined;
            if (await create.run(async () => { madeId = (await api.createBatches(toBulkRequest(form))).created[0]?.id; })) {
              closeNew();
              list.reload();
              if (copying && madeId !== undefined) onSelect(madeId);  // a duplicate is shown, not the batch it came from
            }
          }}
        />
      ) : null}
    </>
  );
}
