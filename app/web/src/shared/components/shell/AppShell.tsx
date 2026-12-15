import type { ReactNode } from 'react';

export interface AppShellProps {
  sidebar: ReactNode;
  /** The label for the sidebar landmark. */
  sidebarLabel?: string;
  /** The page title, full width and at the far left, above the sidebar and the main area (as on Pipelines). */
  title?: ReactNode;
  /** Page-level buttons, at the right of the title row. */
  actions?: ReactNode;
  main: ReactNode;
  /** Without a panel the grid has two columns: the sidebar and the main area, which fills the rest. */
  panel?: ReactNode;
}

export function AppShell({ sidebar, sidebarLabel = 'Collectors', title, actions, main, panel }: AppShellProps) {
  const hasHeader = Boolean(title) || Boolean(actions);
  const columns = panel === undefined
    ? 'grid-cols-[320px_minmax(0,1fr)] max-[1200px]:grid-cols-[280px_minmax(0,1fr)]'
    : 'grid-cols-[320px_minmax(0,1fr)_360px] max-[1200px]:grid-cols-[280px_minmax(0,1fr)]';
  return (
    <div className="flex flex-1 flex-col gap-5">
      {hasHeader ? (
        <header className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex min-w-0 flex-col">{title}</div>
          <div className="flex flex-wrap items-center gap-2.5">{actions}</div>
        </header>
      ) : null}
      <div className={`grid flex-1 gap-x-4 gap-y-5 ${columns}`}>
        <aside aria-label={sidebarLabel} className="col-start-1 row-start-1 row-span-2 flex flex-col gap-1.5">
          {sidebar}
        </aside>
        <main className="col-start-2 row-start-1 row-span-2 flex min-w-0 flex-col">{main}</main>
        {panel === undefined ? null : (
          <section aria-label="Schedule" className="col-start-3 row-start-1 row-span-2 flex flex-col max-[1200px]:col-start-2 max-[1200px]:row-start-3 max-[1200px]:row-span-1">
            {panel}
          </section>
        )}
      </div>
    </div>
  );
}
