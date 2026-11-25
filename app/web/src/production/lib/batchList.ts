import type { BatchListItem } from './types';

export type BatchFilter = 'all' | 'running' | 'queued' | 'review' | 'failed' | 'approved';

export const FILTERS: { id: BatchFilter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'running', label: 'Running' },
  { id: 'queued', label: 'Queued' },
  { id: 'review', label: 'Review' },
  { id: 'failed', label: 'Failed' },
  { id: 'approved', label: 'Approved' },
];

/** Whether a batch belongs under a filter tab. A batch with a failed card is under Failed as well as its own status. */
export function inFilter(item: BatchListItem, filter: BatchFilter): boolean {
  if (filter === 'all') return true;
  if (filter === 'failed') return item.failedCount > 0;
  return item.status === filter;
}

/**
 * The batch to show after some batches are deleted. A selection that survives stays; one that was deleted
 * moves to the next batch down the list, or the one above when it was last, or null when nothing is left.
 */
export function nextSelection(items: { id: number }[], removed: number[], selectedId: number | null): number | null {
  const gone = new Set(removed);
  if (items.every((item) => gone.has(item.id))) return null;
  if (selectedId === null || !gone.has(selectedId)) return selectedId;
  const at = items.findIndex((item) => item.id === selectedId);
  const below = items.slice(at + 1).find((item) => !gone.has(item.id));
  return (below ?? items.slice(0, at).reverse().find((item) => !gone.has(item.id)))?.id ?? null;
}
