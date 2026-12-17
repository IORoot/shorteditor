# Move a worker batch between workers, through the NAS

## Problem Statement

A normal batch that runs on a worker keeps everything on that worker's disk: its input folder, its working files and its output folder. Its paths are stored in the database. So the edit dialog locks the worker, and a batch can only be moved by making a new one.

The user wants to change the worker of an existing batch. When they do, the same thing must happen as for a process-on-worker batch: the clips are copied across, the pipeline runs on the new worker, and the outputs come back. The user chose to route the move through the NAS rather than copy directly between workers. The NAS is where the batch's folders live while it moves, so nothing is left split across machines.

The user also needs the move to be reversible. A batch that was moved to a worker can be moved back to a normal batch on a worker, and a process-on-worker batch can be changed to a normal one.

This spec builds on `2026-12-15-process-on-worker-design.md`, which already copies clips in, renders on the worker and copies the output back. It also keeps the rule from `2026-12-14-worker-file-access-design.md`: media only moves between machines in the process-on-worker mode, and a move is the one exception that goes through the NAS.

## Solution

There are two kinds of move, and both go through the NAS.

**Normal to process-on-worker (the first move).** Changing the worker of a normal batch turns it into a process-on-worker batch, with its folders on the NAS. In one operation the app:

1. Checks the new worker, the batch's state, and that the NAS has room for everything it is about to copy.
2. Copies the batch's source clips from the old worker to the NAS source folder, keeping their folder layout. Each file is checked by size before it counts as copied.
3. Copies every finished video from the old worker's output folder into the NAS output folder, in the same layout, checked the same way.
4. Rewrites the batch's stored paths to the NAS folders, and sets `mode` to process on worker and `run_on` to the new worker. This happens in one database transaction, after every copy has been verified.
5. Deletes the old worker's copies only after the transaction commits.

**Process-on-worker to normal (the reverse move).** The batch's clips and outputs are on the NAS. The user chooses a worker and a folder on it for the input and the output, checked as a new normal batch would be. The app copies the NAS source folder and the NAS output folder to those worker folders, checks each copy by size, rewrites the stored paths and sets `mode` to normal, then deletes the NAS copies only after commit. Nothing is removed from the NAS until the move has committed, so the reverse move leaves the batch's files in one place at every step.

If any copy fails in either direction, the batch stays where it was, unchanged, and the partial copies on the destination are removed. The source side is not deleted until the move has committed.

### What the move changes

- The batch's `input_folder` and `output_root` move to the destination's folders.
- `mode` and `run_on` change to match the destination.
- Each card's `folder` is rewritten to its path in the new input folder.
- Each finished output and each stage's stored output path is rewritten to the new output folder.
- Watched-folder records, batch-seen records, export records and cleanup records that hold paths are rewritten the same way. The rule is one function that maps a path under the old root to the new one, so no record is missed.

## User Stories

1. As a user, I want to change the worker of an existing batch, so that I can move it to a faster machine without making a new batch.
2. As a user, I want to move a batch back to a normal batch on a worker, so that I can undo a move.
3. As a user, I want the clips and finished videos copied through the NAS automatically, so that I don't move files by hand.
4. As a user, I want the batch to keep its cards, outputs and history after the move, so that nothing is redone.
5. As a user, I want a failed move to leave the batch exactly as it was, so that a broken copy never half-moves a batch.
6. As a user, I want the source copies removed only after the destination copies are verified, so that no video is lost.
7. As a user, I want the move refused while cards are waiting or running, so that no render is pulled out from under its files.
8. As a user, I want the move to show its size before it starts, so that I know how long it will take.

## Implementation Decisions

- **Where the NAS source folder is.** A new folder under the batch's output folder: `<output_root>/<batch folder>/source/`. It sits with the batch's outputs so it is found when the batch is moved or backed up. It is named by the batch, not by the worker, so a second move writes to the same place.
- **Worker-side folders for the reverse move.** The user picks the input and output folders on the destination worker, in the same way as for a new normal batch. The app checks they exist on that worker and do not overlap. The app does not invent worker paths.
- **Copy order and checks.** Clips are copied before outputs, per file. Each copy is checked by size before it counts. Copies use the raw binary transfer from the process-on-worker spec, in both directions. A file that fails its size check is copied again once; a second failure aborts the move.
- **Space.** Before copying, the app checks the destination has room for all source clips and outputs plus 10% headroom. A short destination refuses the move with the amount needed, and nothing is copied.
- **All or nothing.** Copies come first. The database rewrite runs in one transaction that commits only if every copy is verified. Deletion of the source copies happens after commit. A crash between copy and commit leaves the batch on its old place, with some destination copies that the next move attempt overwrites.
- **Refused while running.** The move is refused while any card is queued or running, with the same message as the pipeline rule. A card that is paused or in review is allowed.
- **Cards in review or with a finished video.** Their finished outputs are copied, and their stored paths rewritten. Intermediate stage files are not copied. Any card that would need them to rerun from an early stage is marked to render from the source again, so it cannot resume from a file that is no longer there.
- **Reversible.** Both directions are the same mechanism with source and destination swapped. The batch keeps its id, cards and history in both directions.
- **Cut-version caches.** Their keys use the copy's size and time, so after a move they miss once and rebuild in the new place. Their stored paths are rewritten like any other path.
- **Previews and the timeline.** They read the files directly from wherever the batch's folders are, so they keep working through a move.

## Testing Decisions

- A good test checks behaviour through the service and the stored records, not through internal helpers: after a move, the batch reads its clips and outputs from the new paths, and the source side is untouched until commit.
- Fake workers in the existing test style (`MacDisk` in `test_worker_batch_create.py`) stand in for the workers. Each test checks one of: a clean move in each direction, a failed copy that leaves the batch unchanged, a short destination, a card that is running, and a round trip back to the start.
- A test checks that every stored path is rewritten by reading back each table that holds a path, so none is missed.
- The full `full`-marked server tests and the web suite run before merge.

## Out of Scope

- Copying directly between two workers.
- Moving a batch while its cards render; the user pauses or stops it first.
- Changing the output folder of a batch that already has finished videos, which the earlier rule already refuses.

## Suggested Tickets

1. Path-rewrite function and a test that every stored path table is covered.
2. Copy a batch's clips and finished videos between the NAS and a worker, with size checks and a dry run that reports the amount to copy.
3. Atomic move in both directions: commit the database rewrite, then delete the source copies; roll back on failure.
4. Refuse the move while cards run, and refuse it when the destination is short.
5. Edit dialog: allow the worker change on a normal batch, and the move back on a process-on-worker batch, with a confirmation that shows the amount to copy and the chosen worker folders.
6. Rerun a card whose intermediate files were left behind, from the source clips.
