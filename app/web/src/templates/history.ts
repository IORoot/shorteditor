/** One named point in the editor: the change, and the template as it was after it. */
export interface HistoryEntry<T> {
  name: string;
  snapshot: T;
}

/** Editor history. Later tickets record named changes and restore a snapshot from here. */
export interface EditorHistory<T> {
  present: T;
  entries: HistoryEntry<T>[];
  index: number;
  /** Field whose typing is still one burst, or null. */
  burst: string | null;
  /** True while a drag is still one change. */
  grouping: boolean;
}

export function openHistory<T>(snapshot: T, name = 'Open'): EditorHistory<T> {
  return { present: snapshot, entries: [{ name, snapshot }], index: 0, burst: null, grouping: false };
}

function settle<T>(history: EditorHistory<T>): EditorHistory<T> {
  return { ...history, burst: null, grouping: false };
}

/** Records a named change. Pass the same `burst` while one field is being typed, so it stays one entry. */
export function recordChange<T>(history: EditorHistory<T>, name: string, snapshot: T, burst: string | null = null): EditorHistory<T> {
  if (burst && history.burst === burst && history.index === history.entries.length - 1 && history.index > 0) {
    const entries = history.entries.slice();
    entries[history.index] = { name, snapshot };
    return { present: snapshot, entries, index: history.index, burst, grouping: false };
  }
  const kept = history.entries.slice(0, history.index + 1);
  return {
    present: snapshot,
    entries: [...kept, { name, snapshot }],
    index: kept.length,
    burst,
    grouping: false,
  };
}

export function endBurst<T>(history: EditorHistory<T>): EditorHistory<T> {
  return history.burst ? { ...history, burst: null } : history;
}

/** Starts a drag (or other grouped gesture). Later updates replace this entry until `endGroup`. */
export function beginGroup<T>(history: EditorHistory<T>, name: string, snapshot: T): EditorHistory<T> {
  const started = recordChange(settle(history), name, snapshot);
  return { ...started, grouping: true };
}

export function updateGroup<T>(history: EditorHistory<T>, snapshot: T): EditorHistory<T> {
  if (!history.grouping || history.index === 0) {
    return { ...history, present: snapshot };
  }
  const entries = history.entries.slice();
  entries[history.index] = { ...entries[history.index], snapshot };
  return { ...history, present: snapshot, entries };
}

export function endGroup<T>(history: EditorHistory<T>): EditorHistory<T> {
  return history.grouping ? { ...history, grouping: false } : history;
}

export function undoHistory<T>(history: EditorHistory<T>): EditorHistory<T> {
  if (history.index === 0) return settle(history);
  const index = history.index - 1;
  return settle({ ...history, present: history.entries[index].snapshot, index });
}

export function redoHistory<T>(history: EditorHistory<T>): EditorHistory<T> {
  if (history.index >= history.entries.length - 1) return settle(history);
  const index = history.index + 1;
  return settle({ ...history, present: history.entries[index].snapshot, index });
}

export function canUndo<T>(history: EditorHistory<T>): boolean {
  return history.index > 0;
}

export function canRedo<T>(history: EditorHistory<T>): boolean {
  return history.index < history.entries.length - 1;
}

export function jumpHistory<T>(history: EditorHistory<T>, index: number): EditorHistory<T> {
  if (index < 0 || index >= history.entries.length || index === history.index) return settle(history);
  return settle({ ...history, present: history.entries[index].snapshot, index });
}
