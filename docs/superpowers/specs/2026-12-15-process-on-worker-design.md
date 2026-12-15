# Process on worker: copy in, render, copy out

## Problem Statement

The NAS is too slow to run FFmpeg for production batches. Workers (the Mac, reached over SSH) are much faster. Today a batch that runs on a worker needs its input folder, working folder and output folder to be on that worker's disk. The app only avoids moving media between machines because the batch is bound to that worker.

The user wants to keep input and output folders on the NAS, and pick a worker to do the rendering. The app should copy the clips to the worker, run the whole pipeline there, and copy the finished video back to the NAS. No network mount is needed. Only files move, and the copy time is accepted because renders are long.

This reverses one rule in the earlier worker specs (`2026-12-14-worker-file-access-design.md`): media never moves between machines. That rule stays for existing worker-bound batches. This spec adds a new mode that is allowed to move media.

## Solution

A batch gets a new **process on worker** choice when it is created. Its input and output folders stay on the NAS disk, and its `run_on` names a worker from Settings. For each card (pass) in such a batch, the app:

1. Reserves disk space on the worker for the card.
2. Copies the card's whole source clips to the worker.
3. Runs the full pipeline on the worker, including trims. Intermediate files stay on the worker.
4. Copies only the final output back to the batch's output folder on the NAS, in the same layout a local batch uses.
5. Checks the copy and deletes the worker's copies, then releases the reservation.

Previews, thumbnails, frame grabs and timeline proxies read the NAS files directly. Only renders use the worker.

## User Stories

1. As a user, I want to choose a worker for a batch whose input and output folders are on the NAS, so that the render runs on a faster machine.
2. As a user, I want clips copied to the worker automatically for each card, so that I don't move files by hand.
3. As a user, I want the finished video written to my output folder on the NAS in the usual layout, so that nothing changes after the render.
4. As a user, I want the worker's copies removed once the output is safely back, so that the worker's disk doesn't fill up.
5. As a user, I want a card to wait, not fail, when the worker is offline or short of disk, so that a long queue carries on by itself.
6. As a user, I want a broken or short copy to be detected and retried, so that a bad file never reaches the output.
7. As a user, I want to limit how many cards run on one worker at once, so that the Mac stays responsive.
8. As a user, I want previews and the timeline to open from the NAS, so that they don't need the worker.
9. As a user, I want existing worker-bound batches to keep working exactly as now.

## Implementation Decisions

- **Batch option.** A new-batch choice, "process on worker", stored on the batch. The batch's input and output folders are NAS paths. `run_on` names the worker. Batches without the option keep today's behaviour.
- **Per-card copy-in.** Each card copies its own source clips, whole, to a scratch folder on the worker. Trims are not applied before copying. They are applied by the render on the worker, as today.
- **Transfer method.** Raw binary streamed over the existing SSH connection, in both directions. The base64-over-text method used today is not used in this mode. Transfers use the existing worker key sources, address order, host key handling and reachability checks. No new credentials.
- **Copy-back.** Only the card's final output is copied to the NAS. It is written straight into the batch's output folder, in the same folder layout a local batch uses. No `final_videos` copy is made in this mode. Intermediate files are not copied.
- **Size checks.** Every copied-in clip is checked against its source size on the NAS before the render starts. The final output is checked against its size on the worker before the copy is accepted. A mismatch removes the copy and retries.
- **Cleanup.** After a verified copy-back, the card's clips and intermediates are deleted on the worker.
- **Disk reservation.** Before copying in, the card reserves its total input size plus 50% on the worker. The card starts only when the worker's free space minus existing reservations covers the new reservation. The reservation is released after a verified copy-back, or when the card stops or fails.
- **Concurrency.** Several cards may run on one worker at once, up to a per-worker limit set in Settings (default 2). Existing worker-bound batches keep their current one-card-per-worker rule.
- **Waiting.** A worker that is unreachable, or short of disk, puts the card in the existing waiting state, with a message shown. It is rechecked every 60 seconds, as today.
- **Interrupted copies.** A copy that is interrupted (worker dropped, connection lost) is removed on both sides and restarted from the beginning when the worker returns.
- **Previews and timeline.** Thumbnails, frame grabs and timeline proxies are generated from the NAS files directly, without SSH. Trim points are saved on the NAS as they are today.
- **Settings.** The per-worker limit is added to the worker's settings in Settings.

## Out of scope

- Trimming clips before copying them to the worker.
- Moving a batch between workers.
- Changing existing worker-bound batches.
- Posting to Postiz.

## Testing Decisions

- Tests drive the app through its external interfaces: the batch and run API, the worker settings API and the output folder. They check what a user sees: the output file and its size, the waiting state, the reservation and the final cleanup. They don't check which internal helper ran.
- The existing SSH worker test stand-in is extended to cover raw streaming in both directions, a dropped connection, and free-space reporting. This lets the transfer and disk paths be tested without a Mac.
- Cases to cover: a successful card; a dropped worker mid-copy-in and mid-copy-back; a short worker disk that waits and then starts; two cards on one worker within the reservation; a size mismatch on copy-in and on copy-back; cleanup after success; and unchanged behaviour for existing worker-bound batches.

## Split videos on a worker

A process_on_worker batch can split an over-length video (the overflow split, `2026-12-15-overflow-split-design.md`). The split is no longer refused for these batches.

**Decision.** The first card of the split keeps its worker copies after its run ends, until its last part card finishes. Each part card renders from those kept copies on the worker, one part at a time, in part order. Nothing moves back to the NAS between parts. Each part's final video is copied to its own output folder on the NAS, as for any card.

**Reservation rule.** The disk reservation for the split is the first card's reservation (input plus 50%). It is taken when the first card starts and is held while any card of the split is still queued, held, paused, blocked or running. Part cards take no new reservation. It is released when the split is closed, and not when the first card's run ends.

**Cleanup rule.**
- While a split is open, the first card's worker folder keeps its `input` copies and loses its other intermediates.
- When the last card of the split finishes, the split's whole worker folder is removed, and the reservation is released.
- A part that fails or is stopped abandons the split. Its parts that have not started are marked failed with a message to run the first card again, and the copies are removed once nothing in the split is running.
- A deleted card releases its share of the split. When nothing is left open, the copies are removed.
- A restart abandons the split. Its copies are removed, and its parts fail with a message when they start.
- A rerun of the first card from the limit stage recopies the clips and replaces its part cards, as the overflow split rules describe. Parts never run while the first card is queued or running, and the first card never starts while one of its parts is running.
