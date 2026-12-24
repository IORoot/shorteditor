import { describe, expect, it } from 'vitest';
import { beginGroup, endGroup, openHistory, undoHistory, updateGroup } from './history';

describe('editor history', () => {
  it('records one named drag and restores the snapshot from before it', () => {
    let history = openHistory({ x: 0 });
    history = beginGroup(history, 'Move layer', { x: 4 });
    history = updateGroup(history, { x: 8 });
    history = updateGroup(history, { x: 12 });
    history = endGroup(history);
    expect(history.entries.map((entry) => entry.name)).toEqual(['Open', 'Move layer']);
    expect(history.present).toEqual({ x: 12 });
    history = undoHistory(history);
    expect(history.present).toEqual({ x: 0 });
  });
});
