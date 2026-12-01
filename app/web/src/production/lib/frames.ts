/** Moves a time to the nearest whole frame, kept inside the clip. With no frame rate, the time is returned as it is. */
export function snapToFrame(seconds: number, fps: number | null, length: number): number {
  const clamped = Math.min(Math.max(seconds, 0), length);
  if (fps === null) return clamped;
  return Math.min(Math.max(Math.round(clamped * fps) / fps, 0), length);
}

/** The time one frame forward (direction 1) or back (direction -1) from the frame the time is in. Unchanged with no frame rate. */
export function stepFrame(seconds: number, direction: 1 | -1, fps: number | null, length: number): number {
  if (fps === null) return seconds;
  const frame = Math.round(seconds * fps) + direction;
  return Math.min(Math.max(frame / fps, 0), length);
}
