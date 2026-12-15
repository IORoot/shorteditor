/** The look of a card in a left sidebar list (Production batches, Collection collectors), so both lists match. */
export const SIDEBAR_LIST_CLASS = 'flex flex-col gap-1.5 pt-2';
export const SIDEBAR_HEADING_CLASS = 'text-small font-semibold uppercase tracking-wide text-text-2';
export const SIDEBAR_CARD_TITLE_CLASS = 'truncate text-body font-semibold';
export const SIDEBAR_CARD_SUBLINE_CLASS = 'truncate text-caption text-text-2';
export const SIDEBAR_CARD_META_CLASS = 'text-caption font-medium text-text-3';

/** Frame of one card. `highlighted` is the shown (or chosen) card. */
export function sidebarCardClass({ highlighted }: { highlighted: boolean }): string {
  return `flex flex-col gap-2 rounded-[14px] border border-transparent p-3.5 text-left hover:border-primary ${highlighted ? 'bg-surface shadow-sm' : ''}`;
}
