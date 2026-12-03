import { useEffect, useRef, useState } from 'react';
import { useAction } from '../../../shared/hooks/useAction';
import { useLoad } from '../../../shared/hooks/useLoad';
import { useBoard } from '../../hooks/useBoard';
import type { ProductionApi } from '../../lib/api';
import { lastSegment } from '../../lib/board';
import { clipRows } from '../../lib/clips';
import type { ActionName, BatchCard, ExportRecord, Pass } from '../../lib/types';
import { ClipPlayer, ClipSettings, useClipEditor } from './ClipEditor';
import { ClipLibrary } from './ClipLibrary';
import { ClipSegments } from './ClipSegments';
import { PassConsole } from './PassConsole';
import { PassFlow } from './PassFlow';
import { RenderTimeline } from './RenderTimeline';
import { ReplaceConfirm } from './ReplaceConfirm';
import { ReviewPage } from './ReviewPage';
import { StageSettingsModal } from './StageSettingsModal';
import { usePassLive } from './usePassLive';

export interface ReviewRouteProps {
  api: Pick<ProductionApi, 'exportRecord' | 'queuedExport' | 'cards' | 'approve' | 'rerunFrom' | 'sourceChoices' | 'chooseCutVersion' | 'resendCuts' | 'runAgain' | 'runCard' | 'resolve' | 'outputUrl' | 'pipelines' | 'batchDetail' | 'passLog' | 'cardActions' | 'saveTrims' | 'resetTrims' | 'clipUrl' | 'stageSettings' | 'saveStageSettings' | 'resetStageSettings'>;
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
  const pipelines = useLoad(() => api.pipelines(), []);
  const cards = board.state.status === 'ready' ? board.state.data : [];
  const card = cards.find((c) => c.passId === cardId) ?? null;
  // the card's newest Postiz record; async, so an api without it shows no record rather than failing the page
  const exported = useLoad(async () => api.exportRecord(cardId), [cardId, card?.status]);
  // the newest record that queued posts: the cut a repost is compared against
  const queued = useLoad(async () => api.queuedExport(cardId), [cardId, card?.status]);
  // the batch gives the middle crumb, and the pass gives the stages, the timeline and the clips
  const live = usePassLive(api, card);
  // the stage whose settings modal is open on this card
  const [settingsFor, setSettingsFor] = useState<{ key: string; title: string } | null>(null);
  // a run or an approval the server refused until the user confirms the replace in Postiz
  const [replace, setReplace] = useState<{ message: string; retry: (confirm: boolean) => Promise<unknown> } | null>(null);
  // the source video picked on a sent card, not yet reposted; null when the picker is untouched
  const [picked, setPicked] = useState<string | null>(null);
  // the output video and where it is playing, for the timeline's playhead and seeking
  const outputVideo = useRef<HTMLVideoElement>(null);
  const [outputTime, setOutputTime] = useState(0);
  // the clip open in the sidebar's editor, by file name
  const [openClip, setOpenClip] = useState<string | null>(null);
  // where the editor's video should start; `key` changes on every click so the same segment can be asked for twice
  const [seek, setSeek] = useState<{ at: number; key: number } | null>(null);
  const openAt = (name: string, at?: number) => {
    setOpenClip(name);
    setSeek(at === undefined ? null : { at, key: Date.now() });
  };
  const stages = live.pass?.stages ?? [];
  const scanned = stages.find((stage) => stage.key === 'scan_folder')?.details;
  const clipCount = scanned?.kind === 'clips' ? scanned.clips.length : undefined;
  // a sent card's source choices, read only once the card has been sent (its export record exists)
  const sent = exported.state.status === 'ready' && exported.state.data !== null;
  const sources = useLoad(async () => (sent && card ? api.sourceChoices(card.passId) : null), [card?.passId, card?.status, sent]);
  const editing = openClip === null || !live.pass ? null : (clipRows(stages, live.pass.overrides).find((row) => row.name === openClip) ?? null);

  // An error about an earlier state of the pass does not belong to its new state.
  useEffect(() => {
    action.clear();
    setPicked(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [card?.passId, card?.status]);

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

  // a source video is given only by a repost that picks one: the run then starts at the scan, which reads it
  const runFrom = async (index: number, source?: string) => {
    if (!card) return;
    await maybeReplace(
      () => (source === undefined ? api.rerunFrom(card.passId, index) : api.rerunFrom(card.passId, index, false, source)),
      (confirm) => (source === undefined ? api.rerunFrom(card.passId, index, confirm) : api.rerunFrom(card.passId, index, confirm, source)),
    );
  };

  // A sent card's editor reposts from Apply my trims: the same run-from path, enabled once the trims or the source video changed since the last run.
  // A picked source that differs from the card's own runs from the scan, which reads the source.
  const trimsIndex = card ? card.pipelineKeys.indexOf('apply_trims') : -1;
  const scanIndex = card ? card.pipelineKeys.indexOf('scan_folder') : -1;
  const sourceChoices = sources.state.status === 'ready' ? sources.state.data : null;
  const pickedSource = sourceChoices && picked !== null && picked !== sourceChoices.current ? picked : null;
  // undefined until the queued record is read; null when the card has none, which counts as changed
  const baseline = queued.state.status === 'ready' ? queued.state.data : undefined;
  const cutChanged = baseline !== undefined && live.pass ? baseline === null || !sameCut(live.pass.overrides, baseline) : false;
  // Roll back reposts the card's previous cut from Apply my trims, through the same confirmation and result path as a repost.
  const rollBack = async () => {
    if (!card) return;
    await maybeReplace(
      () => api.rerunFrom(card.passId, trimsIndex, false, undefined, true),
      (confirm) => api.rerunFrom(card.passId, trimsIndex, confirm, undefined, true),
    );
  };
  const repost = sent && card && trimsIndex >= 0
    ? {
      changed: cutChanged || pickedSource !== null,
      onRepost: () => void (pickedSource !== null ? runFrom(scanIndex, pickedSource) : runFrom(trimsIndex)),
      onRollBack: card.hasPreviousCut ? () => void rollBack() : undefined,
      source: sourceChoices && scanIndex >= 0 && sourceChoices.options.length > 1
        ? { current: sourceChoices.current, options: sourceChoices.options, picked, onPick: setPicked }
        : undefined,
    }
    : undefined;
  // the open clip's parts and selection, held here so its player (top panel) and its settings (right column) can sit apart
  const editor = useClipEditor({ api, passId: card?.passId ?? cardId, row: editing, running: card?.status === 'running', onSaved: live.reload, seek });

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
      pipelines={pipelines.state.status === 'ready' ? pipelines.state.data : []}
      onRunCard={async (pipelineId) => {
        // only this card runs again; the batch and its other cards are left as they are
        if (await action.run(() => api.runCard(card.passId, pipelineId))) board.reload();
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
          <PassFlow card={card} pass={live.pass} now={live.now} busy={action.busy} onPlayFrom={runFrom} onChooseCut={(clip, version, confirm) => act(() => api.chooseCutVersion(card.passId, clip, version, confirm))} onResendCuts={(clip, confirm) => act(() => api.resendCuts(card.passId, clip, confirm))} onOpenPipeline={onOpenPipeline} onOpenStage={(key, title) => setSettingsFor({ key, title })} />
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
      timeline={<RenderTimeline passId={card.passId} stages={stages} playhead={outputTime} onSeek={(at) => { if (outputVideo.current) outputVideo.current.currentTime = at; }} />}
      outputVideo={outputVideo}
      onOutputTime={setOutputTime}
      clips={(
        <div className="flex min-w-0 flex-col gap-4">
          <ClipSegments api={api} passId={card.passId} stages={stages} overrides={live.pass?.overrides ?? {}} running={card.status === 'running'} onSaved={live.reload} onRender={trimsIndex >= 0 ? () => void runFrom(trimsIndex) : undefined} />
          {/* transitional: the old clip library stays until its removal ticket */}
          <ClipLibrary passId={card.passId} stages={stages} overrides={live.pass?.overrides ?? {}} selected={openClip} onSelect={openAt} />
        </div>
      )}
      editor={editing ? <ClipPlayer api={api} passId={card.passId} row={editing} editor={editor} /> : undefined}
      editorSettings={editing ? <ClipSettings row={editing} running={card.status === 'running'} editor={editor} onClose={() => setOpenClip(null)} repost={repost} /> : undefined}
      console={<PassConsole api={api} card={card} now={live.now} />}
    />
  );
}
