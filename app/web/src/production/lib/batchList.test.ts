import { describe, expect, it } from 'vitest';
import { nextSelection } from './batchList';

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
