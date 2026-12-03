import { ArrowLeft, Film } from 'lucide-react';
import { useState, type ReactNode, type RefObject } from 'react';
import { Button } from '../../../shared/components/ui/Button';
import { StatusChip } from '../../../shared/components/ui/StatusChip';
import { ACTION_LABEL, cardCan } from '../../lib/actions';
import { chipLabel, lastSegment, queueCaption, toneOf } from '../../lib/board';
import type { ActionName, BatchCard, ExportRecord, PipelineChoice } from '../../lib/types';
import { ConfirmDialog } from '../actions/ActionBar';
import { Breadcrumbs, type Crumb } from '../shared/Breadcrumbs';
import { BlockedChoices } from './BlockedChoices';
import { ExportMeta } from './ExportMeta';
import { OutputMeta } from './OutputMeta';
import { RepostPanel, type RepostPick } from './RepostPanel';
import { VideoPlayer } from './VideoPlayer';

export interface ReviewPageProps {
  card: BatchCard;
  outputUrl: string;
  busy: boolean;
  error: string | null;
  onApprove: () => void;
  onResolve: (choice: string, picks?: number[], caption?: string) => void;
  onBack: () => void;
  /** The path to this card: Production › batch › card. When given, it replaces the back button. */
  crumbs?: Crumb[];
  /** How many clips the card scanned, once known. */
  clipCount?: number;
  /** The pipeline of the card as stages, under the header. */
  flow?: ReactNode;
  /** The render timeline, full width under the pipeline. */
  timeline?: ReactNode;
  /** The card's clips, full width under the timeline. */
  clips?: ReactNode;
  /** The two logs of the pass, along the bottom. */
  console?: ReactNode;
  /** The switched-on pipelines, for the picker beside Run this card again. */
  pipelines?: PipelineChoice[];
  /** Runs this card again from its first stage on the picked pipeline; undefined keeps the card's own. */
  onRunCard?: (pipelineId?: number) => void;
  /** Pause, resume, stop, run this card again or delete it. Hidden when the page cannot act. */
  onCardAction?: (action: ActionName) => void;
  /** The output video's element, so the timeline can move it. */
  outputVideo?: RefObject<HTMLVideoElement | null>;
  /** The output video's time, as it plays. */
  onOutputTime?: (seconds: number) => void;
  /** The card's newest Postiz record, shown on the Output tab. */
  exportRecord?: ExportRecord | null;
  /** On a sent card: repost, roll back and the source video. */
  repost?: RepostPick;
  /** A clip and the time of a point being changed: the top panel shows that clip there instead of the output. */
  source?: { src: string; name: string; at: number; key: number } | null;
  /** Goes back to the output in the top panel. */
  onLeaveSource?: () => void;
}

/** The actions this card can take, as buttons. Delete asks first. Run this card again has a pipeline picker when the page can run it. */
function CardActions({ card, busy, onAct, pipelines, onRunCard }: { card: BatchCard; busy: boolean; onAct: (action: ActionName) => void; pipelines: PipelineChoice[]; onRunCard?: (pipelineId?: number) => void }) {
  const [confirming, setConfirming] = useState(false);
  const [choice, setChoice] = useState(card.pipelineId == null ? '' : String(card.pipelineId));
  const actions: ActionName[] = (['pause', 'resume', 'stop', 'rerun', 'clear_output'] as ActionName[]).filter((action) => cardCan(card.status, action));
  // the card's own pipeline may be switched off; it still shows so the choice is visible
  const options = card.pipelineId != null && !pipelines.some((p) => p.id === card.pipelineId) ? [{ id: card.pipelineId, name: 'Current pipeline (switched off)', stageCount: 0 }, ...pipelines] : pipelines;
  return (
    <div className="flex shrink-0 items-center gap-2.5">
      {actions.map((action) => (
        action === 'rerun' && onRunCard ? (
          <span key={action} className="flex items-center gap-2">
            <select aria-label="Pipeline for this card's run" value={choice} disabled={busy} onChange={(event) => setChoice(event.target.value)} className="select select-sm rounded-[10px] border-0 bg-fill-2 text-small font-normal text-base-content">
              {card.pipelineId == null ? <option value="">Choose a pipeline</option> : null}
              {options.map((pipeline) => <option key={pipeline.id} value={pipeline.id}>{pipeline.name}</option>)}
            </select>
            <Button disabled={busy} onClick={() => onRunCard(choice === '' ? undefined : Number(choice))}>Run this card again</Button>
          </span>
        ) : (
          <Button key={action} disabled={busy} onClick={() => onAct(action)}>
            {action === 'rerun' ? 'Run this card again' : action === 'resume' && card.status === 'held' ? 'Start' : ACTION_LABEL[action]}
          </Button>
        )
      ))}
      {cardCan(card.status, 'delete') ? <Button variant="danger" disabled={busy} onClick={() => setConfirming(true)}>{ACTION_LABEL.delete}</Button> : null}
      {confirming ? (
        <ConfirmDialog
          title="Delete this card?"
          body="The card leaves the board with its logs. Its output folder on disk is deleted too. This can’t be undone."
          confirmLabel="Delete card"
          busy={busy}
          error={null}
          onConfirm={() => {
            setConfirming(false);
            onAct('delete');
          }}
          onClose={() => setConfirming(false)}
        />
      ) : null}
    </div>
  );
}

/** The card's first clip, as a still; the film icon stays when there is no picture. */
function Thumbnail({ passId }: { passId: number }) {
  const [missing, setMissing] = useState(false);
  return (
    <div className="flex size-14 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-fill-2 text-text-3">
      {missing ? <Film size={22} aria-hidden="true" /> : <img src={`/api/production/passes/${passId}/thumbnail`} alt="" onError={() => setMissing(true)} className="h-full w-full object-cover" />}
    </div>
  );
}

function progress(card: BatchCard): string {
  if (card.status === 'queued') return queueCaption(card) || 'Waiting in the queue';
  return card.stageTitle ? `${card.stageTitle} · stage ${card.stagePosition} of ${card.stageCount}` : 'Starting';
}

/** What the top panel says while the card has no output: its progress, or why it stopped. */
function statusText(card: BatchCard): string {
  if (card.status === 'running' || card.status === 'queued') return progress(card);
  if (card.status === 'blocked') return card.blockedReason || 'Blocked';
  if (card.status === 'failed') return card.error || 'Failed';
  return 'No output yet';
}

export function ReviewPage({ card, outputUrl, busy, error, onApprove, onResolve, onBack, crumbs, clipCount, flow, timeline, clips, console: logs, onCardAction, exportRecord, outputVideo, onOutputTime, pipelines = [], onRunCard, repost, source, onLeaveSource }: ReviewPageProps) {
  const finished = card.status === 'review' || card.status === 'approved';
  const facts = [card.folder, clipCount !== undefined ? `${clipCount} ${clipCount === 1 ? 'clip' : 'clips'}` : null, `${card.pipeline.length} stages`, card.runOn, `Pass ${card.passNumber}`].filter(Boolean) as string[];
  return (
    <main aria-label="Review" className="flex min-w-0 flex-1 flex-col gap-3.5 px-2 pt-2">
      {crumbs ? (
        <Breadcrumbs crumbs={crumbs} />
      ) : (
        <button type="button" onClick={onBack} className="flex w-fit items-center gap-2 rounded-full px-2 py-1 text-small font-medium text-text-2 hover:bg-fill-2">
          <ArrowLeft size={15} aria-hidden="true" />
          Back to Production
        </button>
      )}

      <header className="flex min-w-0 flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-3.5">
          <Thumbnail passId={card.passId} />
          <div className="flex min-w-0 flex-col gap-2">
            <div className="flex min-w-0 flex-wrap items-center gap-3">
              <h1 title={card.folder} className="break-words text-h1 font-bold leading-tight tracking-[-0.6px]">{lastSegment(card.folder)}</h1>
              <StatusChip tone={toneOf(card)}>{chipLabel(card)}</StatusChip>
            </div>
            <ul aria-label="Card details" className="flex min-w-0 flex-wrap gap-1.5">
              {facts.map((fact, index) => (
                <li key={index} className={`max-w-full break-words rounded-full px-2.5 py-0.5 text-caption font-medium ${index === 0 ? 'bg-accent-soft text-primary' : 'bg-fill-2 text-text-2'}`}>
                  {fact}
                </li>
              ))}
            </ul>
          </div>
        </div>
        {onCardAction ? <CardActions card={card} busy={busy} onAct={onCardAction} pipelines={pipelines} onRunCard={onRunCard} /> : null}
      </header>

      {error ? <p role="alert" className="break-words rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{error}</p> : null}
      {flow}

      {/* Wide screens: the top panel, the timeline and the clips in the left column, the right column beside them, and the clips full width under the timeline. Narrow screens: this order, top to bottom. */}
      <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1fr)_440px]">
        <section aria-label="Top panel" className="min-w-0 lg:col-start-1 lg:row-start-1">
          {source ? (
            <div className="flex min-w-0 flex-col gap-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-caption text-text-2">
                <span className="min-w-0 truncate">Showing {source.name}, where the point is being changed</span>
                {onLeaveSource ? <Button onClick={onLeaveSource}>Back to output</Button> : null}
              </div>
              <VideoPlayer src={source.src} seekTo={{ at: source.at, key: source.key }} />
            </div>
          ) : finished && card.output ? <VideoPlayer src={outputUrl} videoRef={outputVideo} onTime={onOutputTime} /> : (
            <div className="flex h-[min(70vh,640px)] w-full items-center justify-center rounded-xl bg-fill-2 px-6 text-center text-body text-text-2">
              <p className="break-words">{statusText(card)}</p>
            </div>
          )}
        </section>
        {timeline ? <div className="min-w-0 lg:col-start-1 lg:row-start-2">{timeline}</div> : null}
        <div className="min-w-0 lg:col-span-2 lg:row-start-3">{clips}</div>
        <aside aria-label="Output" className="flex min-w-0 flex-col gap-4 rounded-[20px] bg-surface px-6 py-5 lg:col-start-2 lg:row-span-2 lg:row-start-1">
          {finished && card.output ? <OutputMeta output={card.output} /> : null}
          {exportRecord ? <ExportMeta record={exportRecord} downloadUrl={finished && card.output ? outputUrl : undefined} /> : null}
          {card.status === 'blocked' ? (
            <>
              {card.blockedChoices.length > 0 ? (
                <BlockedChoices choices={card.blockedChoices} items={card.blockedItems} busy={busy} onChoose={onResolve} />
              ) : (
                <p className="text-small text-text-3">No choices were offered for this block.</p>
              )}
            </>
          ) : null}
          {card.status === 'review' && card.output ? <Button variant="primary" disabled={busy} onClick={onApprove}>Approve</Button> : null}
          {repost ? <RepostPanel repost={repost} running={card.status === 'running'} /> : null}
        </aside>
      </div>

      {logs ? <div className="min-w-0">{logs}</div> : null}
    </main>
  );
}
