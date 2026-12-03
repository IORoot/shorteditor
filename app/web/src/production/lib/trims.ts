/** A part of a clip, in seconds into the clip. */
export interface Range {
  start: number;
  end: number;
}

/** The shortest part a trim can be. */
export const MIN_LENGTH = 0.1;
const TOLERANCE = 0.001;

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), high);

export function sortRanges(ranges: Range[]): Range[] {
  return [...ranges].sort((a, b) => a.start - b.start);
}

/**
 * Moves one edge of a range to a new time. The edge stops at the neighbouring range, at the clip's ends, and
 * before the range would become shorter than MIN_LENGTH. Other ranges are not touched.
 */
export function dragEdge(ranges: Range[], index: number, edge: 'start' | 'end', seconds: number, length: number): Range[] {
  const range = ranges[index];
  const previousEnd = index > 0 ? ranges[index - 1].end : 0;
  const nextStart = index < ranges.length - 1 ? ranges[index + 1].start : length;
  const moved = edge === 'start'
    ? { ...range, start: clamp(seconds, previousEnd, range.end - MIN_LENGTH) }
    : { ...range, end: clamp(seconds, range.start + MIN_LENGTH, nextStart) };
  return ranges.map((item, position) => (position === index ? moved : item));
}

/** Adds a part between two times, or returns null when it is too short, outside the clip, or overlaps a part. */
export function addRange(ranges: Range[], from: number, to: number, length: number): Range[] | null {
  const start = clamp(Math.min(from, to), 0, length);
  const end = clamp(Math.max(from, to), 0, length);
  if (end - start < MIN_LENGTH) return null;
  if (ranges.some((range) => start < range.end && end > range.start)) return null;
  return sortRanges([...ranges, { start, end }]);
}

/**
 * Moves a whole part along its clip, keeping its length. It stops at the neighbouring parts and at the clip's ends.
 * Other parts are not touched.
 */
export function moveRange(ranges: Range[], index: number, start: number, length: number): Range[] {
  const size = ranges[index].end - ranges[index].start;
  const previousEnd = index > 0 ? ranges[index - 1].end : 0;
  const nextStart = index < ranges.length - 1 ? ranges[index + 1].start : length;
  const newStart = clamp(start, previousEnd, Math.max(previousEnd, nextStart - size));
  return ranges.map((item, position) => (position === index ? { start: newStart, end: newStart + size } : item));
}

export function removeRange(ranges: Range[], index: number): Range[] {
  return ranges.filter((_, position) => position !== index);
}

/**
 * A new part of up to `want` seconds, placed at the start of the largest stretch of the clip that no part covers.
 * Returns null when no stretch is long enough for a part.
 */
export function gapRange(ranges: Range[], length: number, want: number): Range[] | null {
  const sorted = sortRanges(ranges);
  let best: Range | null = null;
  let from = 0;
  for (const range of [...sorted, { start: length, end: length }]) {
    const gap = { start: from, end: range.start };
    if (gap.end - gap.start >= MIN_LENGTH && (best === null || gap.end - gap.start > best.end - best.start)) best = gap;
    from = Math.max(from, range.end);
  }
  if (best === null) return null;
  return addRange(sorted, best.start, Math.min(best.end, best.start + want), length);
}

/** Two lists of parts are the same when every part has the same start and end, to a millisecond. */
export function sameRanges(a: Range[], b: Range[]): boolean {
  const first = sortRanges(a);
  const second = sortRanges(b);
  return first.length === second.length && first.every((range, i) => Math.abs(range.start - second[i].start) < TOLERANCE && Math.abs(range.end - second[i].end) < TOLERANCE);
}

/** One part that covers the whole clip. */
export function isWhole(ranges: Range[], length: number): boolean {
  return ranges.length === 1 && ranges[0].start <= TOLERANCE && ranges[0].end >= length - TOLERANCE;
}

/** Seconds as m:ss.hh, for the list of parts. */
export function seconds(value: number): string {
  const minutes = Math.floor(value / 60);
  const rest = value - minutes * 60;
  return `${minutes}:${rest.toFixed(2).padStart(5, '0')}`;
}

/** The size of one plus or minus step. */
export const NUDGE = 0.1;

/** Seconds as m:ss.s, to one decimal place, for the in and out fields. */
export function formatTime(value: number): string {
  const tenths = Math.round(Math.max(value, 0) * 10);
  const minutes = Math.floor(tenths / 600);
  const rest = (tenths - minutes * 600) / 10;
  return `${minutes}:${rest.toFixed(1).padStart(4, '0')}`;
}

export type ParsedTime = { ok: true; seconds: number } | { ok: false; reason: string };

/** Reads a typed m:ss or m:ss.s time. Anything else is refused with a reason. */
export function parseTime(text: string): ParsedTime {
  const match = /^(\d+):([0-5]\d)(?:\.(\d+))?$/.exec(text.trim());
  if (!match) return { ok: false, reason: 'Type a time like 1:05.3 (minutes:seconds.tenths).' };
  return { ok: true, seconds: Number(match[1]) * 60 + Number(match[2]) + (match[3] ? Number(`0.${match[3]}`) : 0) };
}

/** Moves one edge by NUDGE seconds in a direction, stopping at the same bounds as dragEdge. */
export function nudgeEdge(ranges: Range[], index: number, edge: 'start' | 'end', direction: 1 | -1, length: number): Range[] {
  const moved = Math.round((ranges[index][edge] + direction * NUDGE) * 1000) / 1000;
  return dragEdge(ranges, index, edge, moved, length);
}

export type TypedEdge = { ok: true; ranges: Range[] } | { ok: false; reason: string };

/**
 * Sets one edge of a range to a typed time. Refused, with the reason to show next to the field, when the time is
 * outside the clip, would overlap a neighbouring part, or would leave the part shorter than MIN_LENGTH.
 */
export function typeEdge(ranges: Range[], index: number, edge: 'start' | 'end', value: number, length: number): TypedEdge {
  if (!Number.isFinite(value) || value < -TOLERANCE || value > length + TOLERANCE) {
    return { ok: false, reason: `${formatTime(value)} is outside the clip. It runs from ${formatTime(0)} to ${formatTime(length)}.` };
  }
  const range = ranges[index];
  const previousEnd = index > 0 ? ranges[index - 1].end : 0;
  const nextStart = index < ranges.length - 1 ? ranges[index + 1].start : length;
  if (edge === 'start') {
    if (value < previousEnd - TOLERANCE) return { ok: false, reason: `That in point would overlap the part before it, which ends at ${formatTime(previousEnd)}.` };
    if (value > range.end - MIN_LENGTH + TOLERANCE) return { ok: false, reason: `A part must be at least ${MIN_LENGTH} seconds long.` };
  } else {
    if (value > nextStart + TOLERANCE) return { ok: false, reason: `That out point would overlap the part after it, which starts at ${formatTime(nextStart)}.` };
    if (value < range.start + MIN_LENGTH - TOLERANCE) return { ok: false, reason: `A part must be at least ${MIN_LENGTH} seconds long.` };
  }
  return { ok: true, ranges: ranges.map((item, position) => (position === index ? { ...item, [edge]: value } : item)) };
}
