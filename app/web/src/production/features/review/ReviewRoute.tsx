import { useEffect, useRef, useState, type SetStateAction } from 'react';
import { useAction } from '../../../shared/hooks/useAction';
import { useLoad } from '../../../shared/hooks/useLoad';
import { useBoard } from '../../hooks/useBoard';
import type { ProductionApi } from '../../lib/api';
import { lastSegment } from '../../lib/board';
import { plansWorkerCopies } from '../../lib/presets';
import type { Range } from '../../lib/trims';
import type { ActionName, BatchCard, ExportRecord, Pass } from '../../lib/types';
import { ClipSegments } from './ClipSegments';
import { PassConsole } from './PassConsole';
import { PassFlow } from './PassFlow';
import { RenderTimeline } from './RenderTimeline';
import { ReplaceConfirm } from './ReplaceConfirm';
import { ReviewPage } from './ReviewPage';
import { StageSettingsModal } from './StageSettingsModal';
import { usePassLive } from './usePassLive';

/** The cuts being edited, by clip name. */
type Cuts = Record<string, Range[]>;
/** How many edits undo can step back through. */
const HISTORY_LIMIT = 100;

export interface ReviewRouteProps {
  api: Pick<ProductionApi, 'exportRecord' | 'queuedExport' | 'cuts' | 'cards' | 'approve' | 'rerunFrom' |'chooseCutVersion' | 'resendCuts' | 'runAgain' | 'runCard' | 'resolve' | 'outputUrl' | 'pipelines' | 'batchDetail' | 'passLog' | 'cardActions' | 'saveTrims' | 'resetTrims' | 'clipUrl' | 'stageSettings' | 'saveStageSettings' | 'resetStageSettings'> & Partial<Pick<ProductionApi, 'openTimeline' | 'defaults'>>;
  /** The card whose review page this is. */
  cardId: number;
  /** Goes back to the batch's board; null when the card is no longer there. */
  onBack: (batchId: number | null) => void;
  /** Opens one pipeline on the Pipeline tab, from the pipeline name in the card's stage panel. */
  onOpenPipeline?: (pipelineId: number) => void;
}


// JSON with the keys sorted, so two cuts with the same values compare equal whatever order their keys came in
function canonical(value: unknown): string {
  return JSON.stringify(value, (_, item) => (item && typeof item === 'object' && !Array.isArray(item)
    ? Object.fromEntries(Object.entries(item).sort(([a], [b]) => a.localeCompare(b)))
    : item));
}

// Whether the card's trims and source video are the ones its queued record was sent with. A record with no cut saved never matches.
function sameCut(overrides: Pass['overrides'], record: ExportRecord): boolean {
  if (record.trims == null || record.source == null) return false;
  const trims = (overrides.apply_trims as { trims?: unknown } | undefined)?.trims ?? {};
  const source = (overrides.scan_folder as { source?: string } | undefined)?.source ?? '';
  return canonical(trims) === canonical(record.trims) && source === record.source;
}

// the server's refusal of a run or an approval that would replace the video on queued Postiz posts names this
const REPLACES = 'replaces the video on';

/** Whether a stage of the card can be a start point, and why not, for the modal's Run from here. */
function startFor(card: BatchCard, key: string, onRun: () => void) {
  const index = card.pipelineKeys.indexOf(key);
  if (index < 0) return undefined;
  return { allowed: card.canResumeFrom[index] ?? false, reason: card.startReasons[index] ?? null, onRun };
}

/** The review page of one card: finds it on the board, keeps it fresh and runs its actions. */
export function ReviewRoute({ api, cardId, onBack, onOpenPipeline }: ReviewRouteProps) {
  const board = useBoard(api);
  const action = useAction();
  const cards = board.state.status === 'ready' ? board.state.data : [];
  const card = cards.find((c) => c.passId === cardId) ?? null;
  // the card's newest Postiz record; async, so an api without it shows no record rather than failing the page
  const exported = useLoad(async () => api.exportRecord(cardId), [cardId, card?.status]);
  // the newest record that queued posts: the cut a repost is compared against
  const queued = useLoad(async () => api.queuedExport(cardId), [cardId, card?.status]);
  // the cuts the card keeps, for the repost panel's list: the one in use and the earlier ones to roll back to
  const cuts = useLoad(async () => api.cuts(cardId), [cardId, card?.status]);
  // the batch gives the middle crumb, and the pass gives the stages, the timeline and the clips
  const live = usePassLive(api, card);
  // the workers there are, which says whether Any worker or Fallback order can copy anywhere
  const defaults = useLoad(async () => api.defaults?.(), []);
  const workers = defaults.state.status === 'ready' ? (defaults.state.data?.workers ?? []) : [];
  // the stage whose settings modal is open on this card
  const [settingsFor, setSettingsFor] = useState<{ key: string; title: string } | null>(null);
  // a run or an approval the server refused until the user confirms the replace in Postiz
  const [replace, setReplace] = useState<{ message: string; retry: (confirm: boolean) => Promise<unknown> } | null>(null);
  // the cuts being edited, by clip: the timeline's edges and the segment list both edit these
  // the cuts being edited, with the earlier and later states for undo and redo. A drag is one step: `grouping` holds while it lasts.
  const [history, setHistory] = useState<{ drafts: Cuts; past: Cuts[]; future: Cuts[]; grouping: boolean }>({ drafts: {}, past: [], future: [], grouping: false });
  const drafts = history.drafts;
  const setDrafts = (action: SetStateAction<Cuts>, group = false) => setHistory((state) => {
    const next = typeof action === 'function' ? action(state.drafts) : action;
    if (next === state.drafts) return state;
    return {
      drafts: next,
      past: group && state.grouping ? state.past : [...state.past, state.drafts].slice(-HISTORY_LIMIT),
      future: [],
      grouping: group,
    };
  });
  const endGroup = () => setHistory((state) => (state.grouping ? { ...state, grouping: false } : state));
  const undoCuts = () => setHistory((state) => (state.past.length === 0 ? state : {
    drafts: state.past[state.past.length - 1], past: state.past.slice(0, -1), future: [state.drafts, ...state.future], grouping: false,
  }));
  const redoCuts = () => setHistory((state) => (state.future.length === 0 ? state : {
    drafts: state.future[0], past: [...state.past, state.drafts], future: state.future.slice(1), grouping: false,
  }));
  // the clip and time of the point being changed: the top panel shows that part of the clip instead of the output
  const [pointAt, setPointAt] = useState<{ name: string; at: number; key: number } | null>(null);
  const showPoint = (name: string, at: number) => setPointAt((prev) => ({ name, at, key: (prev?.key ?? 0) + 1 }));
  // the output video and where it is playing, for the timeline's playhead and seeking
  const outputVideo = useRef<HTMLVideoElement>(null);
  const [outputTime, setOutputTime] = useState(0);
  const stages = live.pass?.stages ?? [];
  const scanned = stages.find((stage) => stage.key === 'scan_folder')?.details;
  const clipCount = scanned?.kind === 'clips' ? scanned.clips.length : undefined;
  // a sent card has an export record
  const sent = exported.state.status === 'ready' && exported.state.data !== null;

  // An error about an earlier state of the pass does not belong to its new state.
  useEffect(() => {
    action.clear();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [card?.passId, card?.status]);

  // opening the timeline asks the worker to make the clips' proxies and frame strips; trims are saved on their own, so a failure here is ignored
  useEffect(() => {
    if (card) void api.openTimeline?.(card.passId).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [card?.passId]);

  // unsaved cuts belong to the card they were made on
  useEffect(() => {
    setHistory({ drafts: {}, past: [], future: [], grouping: false });
    setPointAt(null);
  }, [card?.passId]);

  // Cmd or Ctrl+Z steps back through the cut edits, and Shift+Cmd or Shift+Ctrl+Z steps forward. Text fields keep their own undo.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'z') return;
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) return;
      event.preventDefault();
      if (event.shiftKey) redoCuts();
      else undoCuts();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const act = async (fn: () => Promise<unknown>) => {
    if (await action.run(fn)) board.reload();
  };

  // Runs the action. When it would replace the video in Postiz, the server refuses it and the replace is asked for first.
  const maybeReplace = async (first: () => Promise<unknown>, retry: (confirm: boolean) => Promise<unknown>) => {
    let refused = null as string | null;
    const ran = await action.run(async () => {
      try {
        await first();
      } catch (failure) {
        if (failure instanceof Error && failure.message.includes(REPLACES)) {
          refused = failure.message;
          return;
        }
        throw failure;
      }
    });
    if (refused) setReplace({ message: refused, retry });
    else if (ran) board.reload();
  };

  const confirmReplace = async () => {
    const pending = replace;
    if (!pending) return;
    const ran = await action.run(() => pending.retry(true));
    setReplace(null);
    if (ran) board.reload();
  };

  const runFrom = async (index: number) => {
    if (!card) return;
    await maybeReplace(
      () => api.rerunFrom(card.passId, index),
      (confirm) => api.rerunFrom(card.passId, index, confirm),
    );
  };

  // A sent card reposts from Apply my trims: the same run-from path, enabled once the trims changed since the last run.
  const trimsIndex = card ? card.pipelineKeys.indexOf('apply_trims') : -1;
  // undefined until the queued record is read; null when the card has none, which counts as changed
  const baseline = queued.state.status === 'ready' ? queued.state.data : undefined;
  const cutChanged = baseline !== undefined && live.pass ? baseline === null || !sameCut(live.pass.overrides, baseline) : false;
  // Roll back reposts the chosen earlier cut from Apply my trims, through the same confirmation and result path as a repost.
  const rollBack = async (cutId: number) => {
    if (!card) return;
    await maybeReplace(
      () => api.rerunFrom(card.passId, trimsIndex, false, undefined, cutId),
      (confirm) => api.rerunFrom(card.passId, trimsIndex, confirm, undefined, cutId),
    );
  };
  const repost = sent && card && trimsIndex >= 0
    ? {
      changed: cutChanged,
      onRepost: () => void runFrom(trimsIndex),
      cuts: cuts.state.status === 'ready' ? cuts.state.data : [],
      onRollBack: (cutId: number) => void rollBack(cutId),
    }
    : undefined;
  // the open clip's parts and selection, held here so its player (top panel) and its settings (right column) can sit apart

  if (!card) {
    return (
      <main aria-label="Review" className="flex flex-col items-start gap-4 px-2">
        <button type="button" onClick={() => onBack(null)} className="rounded-full px-2 py-1 text-small font-medium text-text-2 hover:bg-fill-2">Back to Production</button>
        {board.state.status === 'ready' ? <p className="text-body text-text-3">This batch is no longer on the board.</p> : null}
        {board.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading the batch…</p> : null}
        {board.state.status === 'error' ? <p role="alert" className="text-small text-bad">{board.state.message}</p> : null}
      </main>
    );
  }

  // Pause, resume, stop, run this card again or delete it. Deleting leaves the card, so the batch's board is next.
  const onCardAction = async (name: ActionName) => {
    const done = await action.run(async () => {
      const result = (await api.cardActions([card.passId], name)).results[0];
      if (!result?.ok) throw new Error(result?.message ?? 'Could not do that');
    });
    if (!done) return;
    if (name === 'delete') onBack(card.batchId);
    else board.reload();
  };

  return (
    <ReviewPage
      card={card}
      onCardAction={onCardAction}
      outputUrl={api.outputUrl(card.passId)}
      busy={action.busy}
      error={action.error}
      exportRecord={exported.state.status === 'ready' ? exported.state.data : null}
      onApprove={() => maybeReplace(() => api.approve(card.passId), (confirm) => api.approve(card.passId, confirm))}
      onRunCard={async () => {
        // only this card runs again, on its own pipeline; the batch and its other cards are left as they are
        if (await action.run(() => api.runCard(card.passId))) board.reload();
      }}
      onResolve={(choice, picks, caption) => act(() => (caption !== undefined ? api.resolve(card.passId, choice, picks, caption) : picks ? api.resolve(card.passId, choice, picks) : api.resolve(card.passId, choice)))}
      onBack={() => onBack(card.batchId)}
      crumbs={[
        { label: 'Production', onOpen: () => onBack(null) },
        { label: live.batchName ?? 'Batch', onOpen: () => onBack(card.batchId) },
        { label: lastSegment(card.folder) },
      ]}
      clipCount={clipCount}
      flow={(
        <>
          <PassFlow card={card} pass={live.pass} now={live.now} copyCards={live.batch !== undefined && plansWorkerCopies(live.batch, workers)} busy={action.busy} onPlayFrom={runFrom} onChooseCut={(clip, version, confirm) => act(() => api.chooseCutVersion(card.passId, clip, version, confirm))} onResendCuts={(clip, confirm) => act(() => api.resendCuts(card.passId, clip, confirm))} onOpenPipeline={onOpenPipeline} onOpenStage={(key, title) => setSettingsFor({ key, title })} />
          {settingsFor ? (
            <StageSettingsModal
              api={api}
              passId={card.passId}
              stageKey={settingsFor.key}
              stageTitle={settingsFor.title}
              onChanged={live.reload}
              onClose={() => setSettingsFor(null)}
              runFrom={startFor(card, settingsFor.key, () => { setSettingsFor(null); void runFrom(card.pipelineKeys.indexOf(settingsFor.key)); })}
            />
          ) : null}
          {replace ? <ReplaceConfirm message={replace.message} busy={action.busy} onConfirm={() => void confirmReplace()} onCancel={() => setReplace(null)} /> : null}
        </>
      )}
      timeline={(
        <RenderTimeline
          passId={card.passId}
          stages={stages}
          overrides={live.pass?.overrides ?? {}}
          drafts={drafts}
          onDraft={(name, parts, group) => setDrafts((current) => ({ ...current, [name]: parts }), group)}
          onDraftDone={endGroup}
          onPoint={showPoint}
          disabled={card.status === 'running' || trimsIndex < 0}
          playhead={outputTime}
          onSeek={(at) => { if (outputVideo.current) outputVideo.current.currentTime = at; }}
        />
      )}
      outputVideo={outputVideo}
      onOutputTime={setOutputTime}
      clips={(
        <div className="flex min-w-0 flex-col gap-4">
          <ClipSegments api={api} passId={card.passId} stages={stages} overrides={live.pass?.overrides ?? {}} drafts={drafts} setDrafts={setDrafts} onPoint={showPoint} running={card.status === 'running'} editable={trimsIndex >= 0} onSaved={live.reload} onRender={trimsIndex >= 0 ? () => void runFrom(trimsIndex) : undefined} />
        </div>
      )}
      repost={repost}
      source={pointAt ? { src: api.clipUrl(card.passId, pointAt.name), name: pointAt.name, at: pointAt.at, key: pointAt.key } : null}
      onLeaveSource={() => setPointAt(null)}
      console={<PassConsole api={api} card={card} now={live.now} />}
    />
  );
}
