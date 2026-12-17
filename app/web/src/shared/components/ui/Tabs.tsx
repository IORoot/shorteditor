import type { ReactNode } from 'react';

export interface TabsProps<T extends string> {
  /** The name of the tab list, for screen readers. */
  label: string;
  /** Tells the tab ids apart when more than one tab list is on the page. */
  idPrefix: string;
  tabs: { value: T; label: string; content: ReactNode }[];
  value: T;
  onChange: (value: T) => void;
}

/** A row of tabs with one panel each. Every panel stays mounted, so what is open in it survives switching tabs; the others are hidden. */
export function Tabs<T extends string>({ label, idPrefix, tabs, value, onChange }: TabsProps<T>) {
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <div role="tablist" aria-label={label} className="flex flex-wrap gap-1.5 border-b border-line pb-2">
        {tabs.map((tab) => {
          const active = tab.value === value;
          return (
            <button
              key={tab.value}
              id={`${idPrefix}-tab-${tab.value}`}
              type="button"
              role="tab"
              aria-selected={active}
              aria-controls={`${idPrefix}-panel-${tab.value}`}
              tabIndex={active ? 0 : -1}
              onClick={() => onChange(tab.value)}
              className={`rounded-xl px-3 py-2 text-small font-semibold ${active ? 'bg-accent-soft text-primary' : 'text-text-2 hover:bg-fill-2'}`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>
      {tabs.map((tab) => (
        <div
          key={tab.value}
          id={`${idPrefix}-panel-${tab.value}`}
          role="tabpanel"
          aria-labelledby={`${idPrefix}-tab-${tab.value}`}
          hidden={tab.value !== value}
          className="flex min-w-0 flex-col gap-5"
        >
          {tab.content}
        </div>
      ))}
    </div>
  );
}
