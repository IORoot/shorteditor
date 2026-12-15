import type { Collector, ScheduleDraft } from './types';

/** The schedule fields of a saved Collector, as a draft the edit screen can change. */
export function draftFrom(collector: Collector): ScheduleDraft {
  const { enabled, kind, time, weekdays, dayOfMonth, cron, mode, pollSeconds, settleSeconds, maxFiles } = collector.schedule;
  return { enabled, kind, time, weekdays, dayOfMonth, cron, mode, pollSeconds, settleSeconds, maxFiles };
}
