# Stage settings modal on the card

Status: resolved
Blocked by: 01

## What to build

On the card's Pass flow, clicking a stage opens a modal with that stage's visible settings for this card. Changed fields are marked against the pipeline, each has its own reset, and there is "Reset all to pipeline". Save keeps the changes without running. The modal shows "Pipeline changed since this card ran" when the batch's pipeline differs from the one the card ran with. It reuses the Pipeline tab's field rendering. Hidden settings stay hidden. Every stage is editable, Scan folder included.

The Run from here button is added in ticket 04, so it is not here.

## Acceptance criteria

- [ ] Clicking a stage in the Pass flow opens its modal; the play icon still exists and does nothing new yet.
- [ ] Each visible setting shows the merged value, and changed ones are marked.
- [ ] Each changed field has its own reset; "Reset all to pipeline" clears all of the stage's card changes.
- [ ] Save sends the changes and closes without starting a run.
- [ ] Field errors from the server appear beside the field.
- [ ] The "Pipeline changed since this card ran" note shows only when the two differ.
- [ ] Every stage opens, Scan folder included.

## Blocked by

- 01

## Comments

## Answer

Done in dd8dde5 on integrate/card-stage-settings: stage settings modal on the Pass flow, with GET/PUT/DELETE routes for card stage settings. Field errors are matched by message text, not a structured field. The "video only" note on Post-iz waits for ticket 07/08.
