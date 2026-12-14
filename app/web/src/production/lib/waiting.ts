/** Whole seconds since an ISO time, never negative; null when there is no time. */
export function secondsSince(iso: string | null, now: number = Date.now()): number | null {
  if (!iso) return null;
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return null;
  return Math.max(0, Math.floor((now - then) / 1000));
}

/** "Waiting for Mac · checked 20s ago", or "not checked yet" when the worker has no check time. */
export function waitingText(workerName: string, lastCheckedAt: string | null, now: number = Date.now()): string {
  const seconds = secondsSince(lastCheckedAt, now);
  return `Waiting for ${workerName} · ${seconds === null ? 'not checked yet' : `checked ${seconds}s ago`}`;
}
