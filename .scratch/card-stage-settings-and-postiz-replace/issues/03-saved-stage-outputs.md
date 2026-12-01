# Save every stage's output, and keep in-between files

Status: resolved
Blocked by: none

## What to build

Each stage row of a card keeps its output data, whatever it is: clip pieces, a video, or nothing. Files that a later stage reads (for example Join's video) are written to a hidden folder inside the card's output folder, kept only for the card's latest run, and replaced on each run. A full run empties that folder first. Clear output and deleting the card remove it. The owner marker covers this folder too.

Nothing about start points changes yet; this ticket only makes the outputs exist.

## Acceptance criteria

- [ ] After a full run, each stage row stores its output data, and a stage that produced a video keeps its video file.
- [ ] Files a later stage needs are in the hidden folder, not in the work folder removed at the end of the run.
- [ ] A new full run clears the hidden folder before it starts.
- [ ] Clear output removes the hidden folder with the rest of the output.
- [ ] Deleting the card removes the hidden folder.

## Blocked by

None.

## Comments

## Answer

Done in 9c14101 on integrate/card-stage-settings: StageRun keeps each stage output; a video left in the work folder is kept under .stage-files in the output folder, one set per run. Start points not touched. Tests: tests/production/test_stage_outputs.py (5 passing).
