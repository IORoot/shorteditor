import { ArrowDownUp, ChevronRight, Play, Clapperboard, Film, FolderSearch, Hand, LucideIcon, Pencil, ScanEye, Scissors, ListOrdered, Circle, Upload, Download } from 'lucide-react';
import { Fragment, useState } from 'react';
import { StatusChip } from '../../../shared/components/ui/StatusChip';
import { formatMegabytes } from '../../../shared/lib/format';
import { clock, elapsed, span, timelineRows, type TimelineRow } from '../../lib/passDetail';
import { stageSummary, stageTime } from '../../lib/stageSummary';
import type { BatchCard, Pass } from '../../lib/types';
import { StageDetailsView } from './StageDetails';
import { CONFIRM_ASK, NEEDS_CONFIRM } from './CutVersions';

const CHIP: Record<TimelineRow['status'], { tone: 'ok' | 'info' | 'bad' | 'warn'; label: string }> = {
  running: { tone: 'info', label: 'Running' },
  done: { tone: 'ok', label: 'Done' },
  failed: { tone: 'bad', label: 'Failed' },
  blocked: { tone: 'warn', label: 'Waiting for you' },
  waiting: { tone: 'warn', label: 'Waiting' },
};

/** The icon of each stage, as the design shows it. A stage without one of its own gets a plain step icon. */
const ICON: Record<string, LucideIcon> = {
  scan_folder: FolderSearch,
  order_clips: ArrowDownUp,
  detect_action: ScanEye,
  limit_length: Scissors,
  apply_trims: Pencil,
  join_pieces: ListOrdered,
  render_output: Clapperboard,
  ffmpeg: Film,
  review_by_hand: Hand,
};

const CUTS_CHANGEABLE = ['failed', 'review', 'approved', 'stopped', 'blocked'];
const LABEL = 'text-label font-semibold uppercase tracking-[0.8px] text-text-3';

export interface PassFlowProps {
  card: BatchCard;
  pass: Pass | undefined;
  now: number;
  /** Runs the card again from this stage. When given, every stage gets a play button. */
  onPlayFrom?: (stageIndex: number) => void;
  /** Detect action's cut points: choose a stored version of a clip's cuts, or send clips to the model again (no clip means every clip in the card). */
  onChooseCut?: (clip: string, version: number, confirm: boolean) => void;
  onResendCuts?: (clip: string | null, confirm: boolean) => void;
  busy?: boolean;
  /** Opens the card's pipeline on the Pipeline tab. The pipeline name is a link only when this is given. */
  onOpenPipeline?: (pipelineId: number) => void;
  /** Opens a stage's settings for this card. The stage title is a button only when this is given. */
  onOpenStage?: (stageKey: string, title: string) => void;
  /** Adds the thin cards that show where clips are copied to a worker and the video back. */
  copyCards?: boolean;
}

function Chevron() {
  return (
    <span aria-hidden="true" className="flex w-6 shrink-0 items-center justify-center self-center">
      <ChevronRight size={18} className="text-text-3" />
    </span>
  );
}

/** A thin card in the pipeline that only shows where a copy happens: it is not a stage and runs nothing. */
function CopyCard({ label, icon: Icon, chevron, time }: { label: string; icon: LucideIcon; chevron: boolean; time: string | null }) {
  return (
    <li className="flex shrink-0 items-stretch">
      <div className="flex h-44 w-16 flex-col items-center justify-center gap-2 rounded-[14px] border border-dashed border-text-3 px-1.5 text-center">
        <Icon size={15} aria-hidden="true" className="shrink-0 text-text-3" />
        <span className="text-caption font-semibold text-text-2">{label}</span>
        {time ? <span className="text-caption text-text-2 tabular-nums">{time}</span> : null}
      </div>
      {chevron ? <Chevron /> : null}
    </li>
  );
}

/** The pipeline of the card as a row of stage boxes joined by chevrons, with the failure reason above it when the pass failed. */
export function PassFlow({ card, pass, now, onPlayFrom, onChooseCut, onResendCuts, busy = false, onOpenPipeline, onOpenStage, copyCards = false }: PassFlowProps) {
  const rows = timelineRows(pass?.stages ?? [], card.pipeline);
  const failed = pass?.stages.find((stage) => stage.status === 'failed');
  const running = card.status === 'running';
  const taken = pass?.startedAt && (pass.finishedAt || running) ? elapsed(pass.startedAt, pass.finishedAt, now) : null;
  const copyTime = (way: 'to' | 'back') => {
    const copy = pass?.copyTimes?.[way];
    if (!copy || (!copy.finishedAt && !running)) return null; // a copy that was cut short has no time to show
    const time = span(elapsed(copy.startedAt, copy.finishedAt, now));
    return copy.finishedAt ? `took ${time}` : `${time} so far`;
  };
  const [openKey, setOpenKey] = useState<string | null>(null);
  const open = rows.find((row) => row.key === openKey) ?? null;
  // a stage not reached yet has no key of its own: the card's pipeline gives it, in the same order
  const stageKeys = rows.map((row, index) => (row.status === 'waiting' ? (card.pipelineKeys[index] ?? null) : row.key));
  // the clips go to the worker before the first stage that works on them, and the video comes back after the render
  const copyBefore = copyCards ? stageKeys.findIndex((key) => key !== 'scan_folder') : -1;
  const render = stageKeys.lastIndexOf('render_output');
  const copyAfter = copyCards ? (render >= 0 ? render : rows.length - 1) : -1;

  return (
    <div className="flex min-w-0 flex-col gap-3">
      {card.status === 'failed' ? (
        <div role="alert" className="flex flex-col gap-1.5 rounded-2xl bg-bad-soft px-4 py-3 text-small text-bad">
          <p className="font-semibold">{failed ? `Failed in "${failed.title}"` : 'Failed'}</p>
          <p className="break-words">{pass?.error ?? card.error}</p>
          <p className="text-caption">The console below has every step up to the failure.</p>
        </div>
      ) : null}

      <section aria-label="Pipeline" className="flex min-w-0 flex-col gap-3 rounded-[20px] bg-surface px-5 py-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className={LABEL}>Pipeline</h2>
          {pass?.startedAt ? (
            <p className="text-caption text-text-2 tabular-nums">
              Started {clock(pass.startedAt)}
              {taken === null ? '' : ` · took ${span(taken)}`}
            </p>
          ) : null}
        </div>
        <p className="text-small text-text-2">
          {card.pipelineId !== null && card.pipelineName && onOpenPipeline ? (
            <button type="button" onClick={() => onOpenPipeline(card.pipelineId as number)} className="break-words font-medium text-primary hover:underline">{card.pipelineName}</button>
          ) : (
            card.pipelineName ?? 'Own steps'
          )}
        </p>
        {rows.length === 0 ? <p className="text-small text-text-3">No stages have started yet.</p> : null}
        <ol aria-label="Stages" className="flex min-w-0 items-stretch gap-0 overflow-x-auto pb-1">
          {rows.map((row, index) => {
            const Icon = ICON[row.key] ?? Circle;
            const isOpen = open === row;
            const video = row.details?.kind === 'video' ? row.details : null;
            const stageKey = stageKeys[index];
            const rerendered = video?.attempts !== undefined && video.attempts > 1;
            // detect action has one button: it sends the clips to the model again, in place of running from that stage
            const resend = !!onResendCuts && row.key === 'detect_action' && row.status === 'done' && CUTS_CHANGEABLE.includes(card.status);
            return (
              <Fragment key={`${row.key}-${index}`}>
                {index === copyBefore ? <CopyCard label="Copying to worker" icon={Upload} chevron time={copyTime('to')} /> : null}
                <li aria-current={row.status === 'running' ? 'step' : undefined} className="flex min-w-[150px] flex-1 items-stretch">
                  <div className={`flex h-44 min-w-0 flex-1 flex-col gap-2 overflow-y-auto rounded-[14px] px-3 py-3.5 ${row.status === 'running' ? 'border-2 border-accent bg-accent-soft' : 'bg-fill-2'} ${isOpen ? 'ring-2 ring-accent' : ''}`}>
                    <div className="flex min-w-0 items-center justify-between gap-2">
                      <span className="flex min-w-0 items-center gap-2">
                        <Icon size={15} aria-hidden="true" className="shrink-0" />
                        <span className="truncate text-small font-semibold">{row.title}</span>
                      </span>
                      <span className="flex shrink-0 items-center gap-1.5">
                        <StatusChip tone={CHIP[row.status].tone}>{CHIP[row.status].label}</StatusChip>
                        {onPlayFrom && card.canResumeFrom[index] && !resend ? (
                          <button
                            type="button"
                            aria-label={`Run again from ${row.title}`}
                            title={`Run again from ${row.title}, keeping the video already made`}
                            disabled={busy}
                            onClick={() => onPlayFrom(index)}
                            className="flex h-6 w-6 items-center justify-center rounded-full bg-accent text-white disabled:bg-fill-2 disabled:text-text-3"
                          >
                            <Play size={12} aria-hidden="true" />
                          </button>
                        ) : null}
                        {resend ? (
                          <button
                            type="button"
                            aria-label="Send every clip in this card to the model again"
                            title="Send every clip in this card to the model again, as a new version"
                            disabled={busy}
                            onClick={() => { if (!NEEDS_CONFIRM.includes(card.status) || window.confirm(CONFIRM_ASK)) onResendCuts(null, NEEDS_CONFIRM.includes(card.status)); }}
                            className="flex h-6 w-6 items-center justify-center rounded-full bg-accent text-white disabled:bg-fill-2 disabled:text-text-3"
                          >
                            <Play size={12} aria-hidden="true" />
                          </button>
                        ) : null}
                      </span>
                    </div>
                    <span className="text-caption text-text-2 tabular-nums">{stageSummary(row, now)}</span>
                    {stageTime(row, now) ? <span className="text-caption text-text-2 tabular-nums">{stageTime(row, now)}</span> : null}
                    {video ? <span className="text-caption font-semibold tabular-nums">{formatMegabytes(video.sizeBytes)}</span> : null}
                    {rerendered ? <span className="text-caption font-semibold text-text-2">Re-rendered once to fit the limit</span> : null}
                    {row.details || (onOpenStage && stageKey) ? (
                      <div className="mt-auto flex items-end justify-between gap-2 pt-1">
                        {row.details ? (
                          <button
                            type="button"
                            aria-expanded={isOpen}
                            aria-controls="stage-details-panel"
                            onClick={() => setOpenKey(isOpen ? null : row.key)}
                            className="self-start text-caption font-semibold text-accent"
                          >
                            {isOpen ? 'Hide details' : 'Details'}
                          </button>
                        ) : <span />}
                        {onOpenStage && stageKey ? (
                          <button
                            type="button"
                            aria-label={`Settings for ${row.title}`}
                            title={`Settings for ${row.title} on this card`}
                            onClick={() => onOpenStage(stageKey, row.title)}
                            className="ml-auto rounded-full bg-fill-3 px-2.5 py-0.5 text-caption font-semibold text-text-2 hover:bg-surface"
                          >
                            Settings
                          </button>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                  {index < rows.length - 1 || index === copyAfter ? <Chevron /> : null}
                </li>
                {index === copyAfter ? <CopyCard label="Copying back from worker" icon={Download} chevron={index < rows.length - 1} time={copyTime('back')} /> : null}
              </Fragment>
            );
          })}
        </ol>
        {open?.details ? (
          <section id="stage-details-panel" aria-label={`${open.title} details`} className="flex w-full flex-col gap-2 rounded-[14px] bg-fill-2 p-3.5 text-small">
            <p className="font-semibold">{open.title}</p>
            <StageDetailsView
              details={open.details}
              cuts={onChooseCut && onResendCuts && CUTS_CHANGEABLE.includes(card.status) ? { cardStatus: card.status, busy, onChoose: onChooseCut, onResend: onResendCuts } : undefined}
            />
          </section>
        ) : null}
      </section>
    </div>
  );
}
