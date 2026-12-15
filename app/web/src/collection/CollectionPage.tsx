import { useEffect, useState } from 'react';
import { api } from './lib/api';
import type { PlanResult, Run } from './lib/types';
import { useLoad } from '../shared/hooks/useLoad';
import { Button } from '../shared/components/ui/Button';
import { CollectorList } from './features/collectors/CollectorList';
import { RunHistory } from './features/runs/RunHistory';
import { CollectorActions } from './features/collectors/CollectorActions';
import { NewCollectorDialog } from './features/collectors/NewCollectorDialog';
import { DeleteCollectorDialog } from './features/collectors/DeleteCollectorDialog';
import { EditCollectorScreen } from './features/editor/EditCollectorScreen';
import { PlanDialog, type PlanMode } from './features/transfer/PlanDialog';

export interface CollectionPageProps {
  /** False while another section is on screen: the page stays mounted but stops refreshing. */
  active?: boolean;
}

/** The collectors as full-width rows. A row opens its edit page, which holds the run history at the bottom. */
export function CollectionPage({ active = true }: CollectionPageProps) {
  const collectors = useLoad(() => api.listCollectors(), []);
  // the collector whose edit page is open; null on the list
  const [editingId, setEditingId] = useState<number | null>(null);
  const [dialog, setDialog] = useState<{ mode: PlanMode; opened: number } | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  // the collector just deleted, for the Undo notice on the list
  const [deleted, setDeleted] = useState<{ id: number; name: string } | null>(null);
  // a collector just created or copied: its edit page opens once the refreshed list has it
  const [openWhenListed, setOpenWhenListed] = useState<number | null>(null);

  const list = collectors.state.status === 'ready' ? collectors.state.data : [];
  const selected = list.find((c) => c.id === editingId) ?? null;

  // Until the refreshed list has the new collector, opening it would find nothing.
  useEffect(() => {
    if (openWhenListed !== null && list.some((c) => c.id === openWhenListed)) {
      setEditingId(openWhenListed);
      setOpenWhenListed(null);
    }
  }, [openWhenListed, list]);

  const runs = useLoad<Run[]>(selected ? () => api.listRuns(selected.id) : null, [selected?.id]);
  const plan = useLoad<PlanResult>(dialog && selected ? () => api.dryRun(selected.id) : null, [dialog?.opened, selected?.id]);
  const anyRunning = runs.state.status === 'ready' && runs.state.data.some((run) => run.status === 'running');

  useEffect(() => {
    if (!anyRunning || !active) return;
    const timer = setInterval(runs.reload, 1500);
    return () => clearInterval(timer);
  }, [anyRunning, active, runs.reload]);

  // an auto-collecting collector looks at its source on its own: keep "last checked" and any run it made fresh
  const watching = list.some((c) => c.active && c.schedule.mode === 'auto');
  useEffect(() => {
    if (!watching || !active) return;
    const timer = setInterval(() => {
      collectors.reload();
      runs.reload();
    }, 15000);
    return () => clearInterval(timer);
  }, [watching, active, collectors.reload, runs.reload]);

  const openDialog = (mode: PlanMode) => {
    setDialogError(null);
    setDialog({ mode, opened: Date.now() });
  };

  const confirmRun = async () => {
    if (!selected) return;
    setConfirming(true);
    setDialogError(null);
    try {
      await api.startRun(selected.id);
      setDialog(null);
      runs.reload();
    } catch (error) {
      setDialogError(error instanceof Error ? error.message : 'Could not start the run');
    } finally {
      setConfirming(false);
    }
  };

  const undoRun = async (runId: number) => {
    setActionError(null);
    try {
      await api.undoRun(runId);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Could not undo the run');
    }
    runs.reload();
  };

  const createCollector = async (name: string) => {
    setCreating(true);
    setCreateError(null);
    try {
      const created = await api.createCollector(name);
      setNewOpen(false);
      setOpenWhenListed(created.id);
      collectors.reload();
    } catch (error) {
      setCreateError(error instanceof Error ? error.message : 'Could not create the collector');
    } finally {
      setCreating(false);
    }
  };

  const deleteCollector = async () => {
    if (!selected) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await api.deleteCollector(selected.id);
      setDeleteOpen(false);
      setEditingId(null);
      setDeleted({ id: selected.id, name: selected.name });
      collectors.reload();
    } catch (error) {
      setDeleteError(error instanceof Error ? error.message : 'Could not delete the collector');
    } finally {
      setDeleting(false);
    }
  };

  const undoDelete = async () => {
    if (!deleted) return;
    setActionError(null);
    try {
      await api.restoreCollector(deleted.id);
      setDeleted(null);
      collectors.reload();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Could not undo the delete');
    }
  };

  const undoNotice = deleted ? (
    <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-accent-soft px-4 py-3 text-small text-primary">
      <span>Deleted {deleted.name}.</span>
      <Button variant="ghost" onClick={undoDelete}>Undo</Button>
    </div>
  ) : null;

  const newDialog = newOpen ? (
    <NewCollectorDialog
      busy={creating}
      error={createError}
      onCreate={createCollector}
      onClose={() => {
        setNewOpen(false);
        setCreateError(null);
      }}
    />
  ) : null;

  const duplicateCollector = async () => {
    if (!selected) return;
    setActionError(null);
    try {
      const copy = await api.duplicateCollector(selected.id);
      setOpenWhenListed(copy.id);
      collectors.reload();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Could not duplicate the collector');
    }
  };

  const toggleCollector = async (id: number, active: boolean) => {
    try {
      await api.setActive(id, active);
      collectors.reload();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Could not turn the collector on or off');
    }
  };

  const deleteDialog = deleteOpen && selected ? (
    <DeleteCollectorDialog
      collectorName={selected.name}
      busy={deleting}
      error={deleteError}
      onConfirm={deleteCollector}
      onClose={() => setDeleteOpen(false)}
    />
  ) : null;

  if (selected) {
    return (
      <>
        <EditCollectorScreen
          key={selected.id}
          collector={selected}
          onCancel={() => setEditingId(null)}
          onSaved={() => {
            setEditingId(null);
            collectors.reload();
          }}
          onDelete={() => {
            setDeleteError(null);
            setDeleteOpen(true);
          }}
          headerActions={
            <CollectorActions
              onDuplicate={duplicateCollector}
              onDryRun={() => openDialog('dry')}
              onRun={() => openDialog('run')}
              runDisabled={anyRunning || !selected.active}
            />
          }
          history={
            <div className="flex flex-col gap-3">
              {undoNotice}
              {actionError ? <p role="alert" className="rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{actionError}</p> : null}
              <RunHistory state={runs.state} onUndo={undoRun} />
              {dialog ? (
                <PlanDialog
                  mode={dialog.mode}
                  collectorName={selected.name}
                  state={plan.state}
                  confirming={confirming}
                  error={dialogError}
                  onConfirm={confirmRun}
                  onClose={() => setDialog(null)}
                />
              ) : null}
            </div>
          }
        />
        {deleteDialog}
        {newDialog}
      </>
    );
  }

  return (
    <>
      <div className="flex flex-1 flex-col gap-4">
        {undoNotice}
        {actionError ? <p role="alert" className="rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{actionError}</p> : null}
        <CollectorList
          state={collectors.state}
          onOpen={(id) => {
            setDeleted(null);
            setEditingId(id);
          }}
          onToggle={toggleCollector}
          onRetry={collectors.reload}
          onNew={() => {
            setCreateError(null);
            setNewOpen(true);
          }}
        />
      </div>
      {newDialog}
    </>
  );
}
