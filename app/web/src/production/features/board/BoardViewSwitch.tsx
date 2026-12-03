import { BOARD_VIEWS, type BoardView } from '../../lib/boardView';

const LABEL: Record<BoardView, string> = {
  grid: 'Grid',
  list: 'List',
  kanban: 'Kanban',
};

export interface BoardViewSwitchProps {
  view: BoardView;
  onChange: (view: BoardView) => void;
}

export function BoardViewSwitch({ view, onChange }: BoardViewSwitchProps) {
  return (
    <div role="group" aria-label="Board view" className="inline-flex rounded-full bg-fill-2 p-1">
      {BOARD_VIEWS.map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={view === option}
          onClick={() => onChange(option)}
          className={`rounded-full px-3.5 py-1.5 text-small font-semibold ${view === option ? 'bg-surface shadow-sm' : 'text-text-2'}`}
        >
          {LABEL[option]}
        </button>
      ))}
    </div>
  );
}
