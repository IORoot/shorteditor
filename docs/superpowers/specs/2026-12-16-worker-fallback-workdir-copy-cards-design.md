# Worker fallback order, work folder per worker, and copy cards

Date: 2026-12-16

## Goal

Three additions to SSH workers in Short Editor:

1. A single **fallback order** of workers, set in Settings, that collection and batches can select.
2. A **work folder** setting per worker, defaulting to `/tmp/short-editor-process`.
3. **Copy cards** on the edit page's pipeline for process-on-worker batches, showing where clips are copied to and back from a worker.

## Decisions

- **Fallback choice.** Collection and batch worker pickers gain a new choice, "Fallback order", beside "Any worker" and the single workers. "Any worker" keeps its current behaviour.
- **One order, in Settings.** There is one fallback order for the whole app. Batches and collection do not have their own orders.
- **Order editing.** Settings shows one ordered list of workers with up and down buttons. Local is pinned at the bottom and cannot be moved. A newly added worker goes to the end of the list above Local.
- **When a worker is picked.** For each card, at the moment it starts, not once per batch. If a worker goes down mid-batch, the remaining cards move to the next worker in the order.
- **What counts as unavailable.** Only a worker that is offline or fails its check is skipped. A busy worker (at its concurrency limit) is waited for, not skipped.
- **Local at the end.** The chain always ends at Local, so every card has somewhere to run.
- **Work folder.** Each worker has its own Work folder field in its worker settings. Blank means `/tmp/short-editor-process`. The worker check validates it: absolute path, can be created, writable, and enough room for the disk-space reservation. Changes apply to cards that start after the save.
- **Copy cards.** Shown only on process-on-worker batches. Two thin cards: "Copying to worker" and "Copying back from worker".
  - "Copying to worker" goes immediately before the first stage that works on the clips (trim, order, join).
  - "Copying back from worker" goes immediately after the render stage.
  - They show the batch's planned route from its settings, not the route a card took at run time.
- **Editing a process-on-worker batch.** The worker picker in the edit dialog is unlocked for process-on-worker batches. The batch can switch between a specific worker, Fallback order and Any worker. The copy cards update to match the new choice.
- **Deleting a worker.** Removes it from the fallback order. Batches that pointed at it switch to Fallback order, and the switch is written to the batch's log.

## Out of scope

- Per-batch or per-collection work folders.
- Per-batch or per-collection fallback orders.
- Skipping a busy worker to try the next one.
- Showing the actual route on the copy cards (the card's log already shows it).

## Open implementation notes

- Scratch paths currently come from a constant in `process_on_worker.py`. The per-worker work folder replaces that constant for workers that set one.
- The edit dialog currently locks the worker picker for process-on-worker batches; this spec lifts that lock.
- Tickets: #157 to #162.
