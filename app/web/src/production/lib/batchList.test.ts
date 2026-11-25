import { describe, expect, it } from 'vitest';
import { inFilter, nextSelection } from './batchList';
import type { BatchListItem } from './types';

const item = (over: Partial<BatchListItem>): BatchListItem => ({
  id: 1, name: 'Coach', inputFolder: '/in/coach', pipelineName: 'Join clips', runNumber: 1, runAt: null,
  folderCount: 2, approvedCount: 0, failedCount: 0, status: 'review', ...over,
});

describe('batch list filters', () => {
  it('puts a batch with a failed card under Failed as well as its own status', { tags: ['full'] }, () => {
    const mixed = item({ status: 'failed', failedCount: 1 });
    expect(inFilter(mixed, 'failed')).toBe(true);
    expect(inFilter(mixed, 'review')).toBe(false);
    expect(inFilter(item({ status: 'approved' }), 'all')).toBe(true);
  });
});

describe('selection after a delete', () => {
  const items = [{ id: 1 }, { id: 2 }, { id: 3 }];

  it('moves to the next batch down, or the one above when the last was deleted', () => {
    expect(nextSelection(items, [2], 2)).toBe(3);
    expect(nextSelection(items, [3], 3)).toBe(2);
  });

  it('skips other deleted batches, keeps a selection that survives, and ends empty', () => {
    expect(nextSelection(items, [1, 2], 1)).toBe(3);
    expect(nextSelection(items, [3, 2], 3)).toBe(1);
    expect(nextSelection(items, [2], 1)).toBe(1);
    expect(nextSelection(items, [1, 2, 3], 2)).toBeNull();
  });
});
