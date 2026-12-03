/** How a batch's cards are laid out: the grid (default), the list log, or the status columns. */
export type BoardView = 'grid' | 'list' | 'kanban';

export const BOARD_VIEWS: BoardView[] = ['grid', 'list', 'kanban'];
export const DEFAULT_BOARD_VIEW: BoardView = 'grid';

const KEY = 'production.batchView';

/** The view chosen last time in this browser, or the grid when nothing usable is stored. */
export function readBoardView(): BoardView {
  try {
    const stored = window.localStorage.getItem(KEY);
    return BOARD_VIEWS.includes(stored as BoardView) ? (stored as BoardView) : DEFAULT_BOARD_VIEW;
  } catch {
    return DEFAULT_BOARD_VIEW;
  }
}

/** Remembers the view. If storage is unavailable the choice just is not kept. */
export function saveBoardView(view: BoardView): void {
  try {
    window.localStorage.setItem(KEY, view);
  } catch {
    // Storage unavailable: nothing to keep.
  }
}
