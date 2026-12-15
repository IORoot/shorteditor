import type { ReactNode } from 'react';

export interface AppShellProps {
  sidebar: ReactNode;
  /** The label for the sidebar landmark. */
  sidebarLabel?: string;
  /** Buttons above the sidebar, at its left. */
  sidebarActions?: ReactNode;
  /** Page-level buttons, above the main area. */
  actions?: ReactNode;
  main: ReactNode;
  /** Without a panel the grid has two columns: the sidebar and the main area, which fills the rest. */
  panel?: ReactNode;
}

export function AppShell({ sidebar, sidebarLabel = 'Collectors', sidebarActions, actions, main, panel }: AppShellProps) {
  const columns = panel === undefined
    ? 'grid-cols-[320px_minmax(0,1fr)] max-[1200px]:grid-cols-[280px_minmax(0,1fr)]'
    : 'grid-cols-[320px_minmax(0,1fr)_360px] max-[1200px]:grid-cols-[280px_minmax(0,1fr)]';
  return (
    <div className="flex flex-1 flex-col gap-5">
      {sidebarActions || actions ? (
        <div className={`grid items-center gap-x-4 ${columns}`}>
          {sidebarActions ? <div className="col-start-1 row-start-1 flex items-center gap-1.5">{sidebarActions}</div> : null}
          {actions ? <div className="row-start-1 [grid-column:2/-1] flex min-w-0 flex-1 items-center justify-end">{actions}</div> : null}
        </div>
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
