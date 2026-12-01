# Run from any stage, with start-point rules

Status: resolved
Blocked by: 01, 03

## What to build

A run can start at any stage. The card's stage list reports, for each stage, whether it can be a start point, and gives the reason when it can't. A run from stage N reuses the saved output of stage N−1 and does not run stages before N. A stage is changed when its merged settings no longer match the fingerprint recorded when it last ran; trims count as a change to Apply my trims, and cut-point choices count as a change to Detect action. One-run fields are left out of the fingerprint. The rule that only export stages can run alone is removed. The first stage is always allowed. The card's own copy of its stages is used for partial runs; a run from the first stage uses the pipeline as it is now. A card that is queued or running can't start a run. The play icon on each stage starts "Run from here" as a shortcut.

## Acceptance criteria

- [ ] A run from stage N does not run stages 1 to N−1, and their saved output is used.
- [ ] A start point is refused when an earlier stage changed since the last run, with the reason shown.
- [ ] Saving trims makes Apply my trims changed; choosing a cut-point version makes Detect action changed.
- [ ] A start point is refused when a needed saved output is missing or its file is gone, with the reason shown.
- [ ] The first stage is always a valid start point.
- [ ] Run from here is refused while the card is queued or running.
- [ ] Stages before the start point keep showing as done with their last-run details.
- [ ] Start points are worked out from the latest run only.

## Blocked by

- 01 (card settings and fingerprint source)
- 03 (saved outputs)

## Comments

## Answer

Done in 5307a4e on integrate/card-stage-settings: start_points.py (fingerprints, reasons, changed flags); partial runs use the card's own steps; any enabled stage can be a start point; export-only rule removed; fingerprint per done stage. Tests: test_rerun_from.py, 17 passing. Open: the play icon and modal are not wired to the new reasons yet (web untouched); rerun_from still deletes queued or failed export records on any run, to be replaced by the replace rule in ticket 07.
