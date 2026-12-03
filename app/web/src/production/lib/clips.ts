import { timelineSource } from './timelineSource';
import type { Range } from './trims';
import type { Pass, StageRun } from './types';

/** One clip of the card as the clip library and the editor show it. */
export interface ClipRow {
  name: string;
  length: number;
  /** The parts the AI kept, in clip time. */
  parts: Range[];
  /** Whether the user has set their own cut for this clip. */
  own: boolean;
  /** The user's own trims for this clip; empty when the clip is not used. */
  trims: Range[];
  /** Where the picture is taken from: the start of the first part, or the start of the clip. */
  stillAt: number;
  /** What detection found: found, none (detection ran and kept nothing), or still waiting. */
  found: 'found' | 'none' | 'waiting';
  /** The clip's frame rate, or null when it is not known: the timeline then does not snap to frames. */
  fps: number | null;
}

/** The cut the card has saved for a clip: its own trims, or the AI's parts when it has none. */
export const savedCut = (row: ClipRow): Range[] => (row.own ? row.trims : row.parts);

/** The cut shown for a clip: the draft being edited when there is one, else the saved cut. */
export const cutIn = (row: ClipRow, drafts: Record<string, Range[]>): Range[] => drafts[row.name] ?? savedCut(row);

/** The clips of the card, in scan order, with their parts and trims. */
export function clipRows(stages: StageRun[], overrides: Pass['overrides']): ClipRow[] {
  const scan = stages.find((stage) => stage.key === 'scan_folder')?.details;
  const scanned = scan?.kind === 'clips' ? scan.clips : [];
  const detect = stages.find((stage) => stage.key === 'detect_action');
  const detected = detect?.status === 'done';
  const pieces = timelineSource(stages).pieces;
  const trimmed = (overrides.apply_trims as { trims?: Record<string, Range[]> } | undefined)?.trims ?? {};
  return scanned.map((clip) => {
    const parts = pieces.filter((piece) => piece.name === clip.name).map((piece) => ({ start: piece.start, end: piece.end }));
    return {
      name: clip.name,
      length: clip.length,
      parts,
      own: clip.name in trimmed,
      trims: trimmed[clip.name] ?? [],
      stillAt: parts.length > 0 ? Math.min(parts[0].start, Math.max(clip.length - 0.05, 0)) : 0,
      found: parts.length > 0 ? 'found' : detected ? 'none' : 'waiting',
      fps: clip.fps ?? null,
    };
  });
}
