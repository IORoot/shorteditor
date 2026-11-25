# Production batch workspace: batch sidebar and board on one page

Status: ready-for-agent. Written to the local tracker (`.scratch/`). Design: `designs/video-editor.pen`, frames "Production – Batches sidebar + board – Light" and "Production – Batches sidebar – Choose mode – Light" (approved).

## Problem Statement

Production is two pages. One lists batches (`BoardPage` / `BatchList`); clicking a batch opens a second page with that batch's Kanban board (`BatchBoardPage`). To look at another batch I go back, pick again, and wait for the page to load. The Collection page does not have this problem: its sidebar lists every collector and the main area follows the selection.

## Solution

One two-pane Production page, laid out like the Collection page.

- **Left:** a new `BatchSidebar` in the same `AppShell` sidebar slot the Collection page uses. It lists every batch.
- **Right:** the selected batch's header (name, status, batch actions) and its four-column Kanban board: Queued, Running, Review, Approved.
- Clicking a batch in the sidebar changes the right pane. The selected batch id lives in the URL hash, for example `#/production/batch/12`.
- `BoardPage` and `BatchBoardPage` are replaced by this page. `CollectorList` and the Collection page are not touched.

## User Stories

1. As an editor, I want every batch in a sidebar, so that I can move between batches without leaving the page.
2. As an editor, I want the right pane to show the selected batch's board, so that I see its cards and what they are doing.
3. As an editor, I want each sidebar row to show the batch name, a status chip and its card counts, so that I can scan batches quickly.
4. As an editor, I want filter chips at the top of the sidebar, so that I can narrow the list by status as I can today.
5. As an editor, I want a New batch button at the top of the sidebar, so that I can still create batches.
6. As an editor, I want the selected batch in the URL, so that refresh, links and the browser Back button return to the same batch.
7. As an editor, I want the first batch selected when the URL names none, so that the page is never empty while batches exist.
8. As an editor, I want the "New batch" prompt when there are no batches, so that I know what to do next.
9. As an editor, I want the batch actions (pause, resume, stop, run again, edit, delete) in the right-hand header, so that they act on the batch I am looking at.
10. As an editor, I want a Choose mode with a checkbox on each sidebar row, so that I can still act on several batches at once.
11. As an editor, I want a row click in Choose mode to toggle its checkbox and leave the right pane on the last-selected batch, so that choosing does not jump the board around.
12. As an editor, I want a bulk-action bar in Choose mode, so that the actions that work across batches stay available.
13. As an editor, I want clicking a card to open the full Review page, as today, so that nothing is lost.
14. As an editor, I want Back on the Review page to return to the same batch, already selected, so that I keep my place.
15. As an editor, I want the next batch down selected after I delete the selected batch (or the previous one if it was last), so that I do not land on the wrong batch or an empty pane.
16. As an editor, I want the empty state when the last batch is deleted, so that the page still makes sense.
17. As an editor, I want the sidebar and board to keep updating live, so that I see progress without refreshing.

## Implementation Decisions

- **Replace, not add.** The batch list page and the per-batch board page both go. There is no alternative view.
- **Right pane stays Kanban.** The four columns (Queued, Running, Review, Approved) are kept. It is not a list view.
- **Selection in the URL hash.** `#/production/batch/<id>`. Selecting in the sidebar updates the hash. The first-batch default applies only when no batch id is in the URL. An id that no longer exists falls back to the first batch.
- **New `BatchSidebar`.** Built on the `AppShell` sidebar slot with the Collection sidebar's styling. No shared component is extracted from `CollectorList`.
- **Sidebar rows.** Slim: name, status chip, card counts. Row icons (pause, resume and so on) move to the right-hand header. Filters, New batch and multi-select stay in the sidebar.
- **Choose mode.** Checkboxes on rows; a row click toggles the checkbox; the right pane keeps the last-selected batch; a bulk-action bar acts on the checked batches.
- **After delete.** Select the next batch down, else the previous one, else show the empty state.
- **Data.** Both pollers stay as they are: the batch list feeds the sidebar, and `api.cards()` filtered by `batchId` feeds the board. No per-batch cards endpoint. Revisit only if card counts make it slow.
- **Card click.** Unchanged: full Review page by card hash. Its Back link returns to `#/production/batch/<id>`.
- **Narrow screens.** Whatever `AppShell` already does for the Collection page. No extra responsive work.
- **Review drawer.** Not part of this page.

## Testing Decisions

- Adapt the existing `BoardPage` and `BatchBoardPage` tests rather than writing new ones from scratch. Test through user-visible behaviour: what the sidebar lists, what the right pane shows after a click, what the URL hash says.
- Cover: first-batch default; empty state; hash selection and refresh; stale id fallback; Choose mode (row click toggles, pane unchanged, bulk bar); delete selects next / previous / empty; card click then Back returns to the same batch.
- Do not run the full web suite; run the touched test files only.

## Out of Scope

- A list view of cards (the right pane stays Kanban).
- Refactoring the Collection page or `CollectorList`.
- A per-batch cards API or any poller change.
- New responsive behaviour for narrow screens.
- A dark variant, unless asked for (the design has Light frames only).
- Changes to the Review page itself.

## Further Notes

- The design shows seven sample batches and card names for illustration only.
- Terms: **Batch**, **Card**, **Pipeline** and **Watching batch** are as in `GLOSSARY.md`. "Review" and "Approved" are the existing card states.
