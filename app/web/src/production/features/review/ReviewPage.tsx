import { ArrowLeft, Film } from 'lucide-react';
import { useState, type ReactNode } from 'react';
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
import { RunAgain } from './RunAgain';
import { VideoPlayer } from './VideoPlayer';

export interface ReviewPageProps {
  card: BatchCard;
  outputUrl: string;
  busy: boolean;
  error: string | null;
  pipelines: PipelineChoice[];
  onApprove: () => void;
  onRunAgain: (pipelineId: number) => void;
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
  /** The player of the clip open in the editor. When given, it replaces the output in the top panel. */
  editor?: ReactNode;
  /** The button that closes the clip open in the editor. Top of the right-hand column. */
  editorBack?: ReactNode;
  /** The settings of the clip open in the editor, at the foot of the right-hand column. */
  editorSettings?: ReactNode;
  /** The two logs of the pass, along the bottom. */
  console?: ReactNode;
  /** Pause, resume, stop, run this card again or delete it. Hidden when the page cannot act. */
  onCardAction?: (action: ActionName) => void;
  /** The card's newest Postiz record, shown on the Output tab. */
  exportRecord?: ExportRecord | null;
}

/** The actions this card can take, as buttons. Delete asks first. */
function CardActions({ card, busy, onAct }: { card: BatchCard; busy: boolean; onAct: (action: ActionName) => void }) {
  const [confirming, setConfirming] = useState(false);
  const actions: ActionName[] = (['pause', 'resume', 'stop', 'rerun', 'clear_output'] as ActionName[]).filter((action) => cardCan(card.status, action));
  return (
    <div className="flex shrink-0 items-center gap-2.5">
      {actions.map((action) => (
        <Button key={action} disabled={busy} onClick={() => onAct(action)}>
          {action === 'rerun' ? 'Run this card again' : action === 'resume' && card.status === 'held' ? 'Start' : ACTION_LABEL[action]}
        </Button>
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

export function ReviewPage({ card, outputUrl, busy, error, pipelines, onApprove, onRunAgain, onResolve, onBack, crumbs, clipCount, flow, timeline, clips, editor, editorBack, editorSettings, console: logs, onCardAction, exportRecord }: ReviewPageProps) {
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
        {onCardAction ? <CardActions card={card} busy={busy} onAct={onCardAction} /> : null}
      </header>

      {error ? <p role="alert" className="break-words rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{error}</p> : null}
      {flow}

      {/* Wide screens: the top panel, the timeline and the clips in the left column, the right column beside them, and the clips full width under the timeline. Narrow screens: this order, top to bottom. */}
      <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1fr)_440px]">
        <section aria-label="Top panel" className="min-w-0 lg:col-start-1 lg:row-start-1">
          {editor ?? (finished && card.output ? <VideoPlayer src={outputUrl} /> : (
            <div className="flex h-[min(70vh,640px)] w-full items-center justify-center rounded-xl bg-fill-2 px-6 text-center text-body text-text-2">
              <p className="break-words">{statusText(card)}</p>
            </div>
          ))}
        </section>
        {timeline ? <div className="min-w-0 lg:col-start-1 lg:row-start-2">{timeline}</div> : null}
        <div className="min-w-0 lg:col-span-2 lg:row-start-3">{clips}</div>
        <aside aria-label="Output" className="flex min-w-0 flex-col gap-4 rounded-[20px] bg-surface px-6 py-5 lg:col-start-2 lg:row-span-2 lg:row-start-1">
          {editorBack}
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
          {card.status === 'review' ? (
            <div className="flex flex-col gap-4">
              {card.output ? <Button variant="primary" disabled={busy} onClick={onApprove}>Approve</Button> : null}
              <RunAgain currentPipelineId={card.pipelineId} pipelines={pipelines} busy={busy} onRunAgain={onRunAgain} />
            </div>
          ) : null}
          {card.status === 'failed' || card.status === 'approved' ? (
            <div>
              <RunAgain currentPipelineId={card.pipelineId} pipelines={pipelines} busy={busy} onRunAgain={onRunAgain} />
            </div>
          ) : null}
          {editorSettings}
        </aside>
      </div>

      {logs ? <div className="min-w-0">{logs}</div> : null}
    </main>
  );
}
