# Card stage settings: read, save, reset

Status: resolved
Blocked by: none

## What to build

The server side of per-card stage settings. A card's settings over its pipeline are read, saved, and reset through the production service, using the card's existing overrides store. Saving is checked against the stage's settings model. Saving is refused while the card is queued or running. Card settings carry into a new "Run again" of the same folder, like trims do. One-run fields (resend, a version chosen once, picks, the approval caption and choice) keep their current behaviour.

This is a thin end-to-end slice: service call in, stored override and merged result out, visible on the next read of the card.

## Acceptance criteria

- [ ] Reading a card's stage returns the pipeline value, the card value, and the merged value per field.
- [ ] Saving a partial change stores only the changed fields, and a bad value is refused with the field named.
- [ ] Resetting one field, or a whole stage, removes the card's value and returns the pipeline value.
- [ ] Saving while the card is queued or running is refused.
- [ ] Card settings are inherited by a new run of the same folder; one-run fields are not.

## Blocked by

None.

## Comments

## Answer

Done in a168dd0 on integrate/card-stage-settings: stage_settings, save_stage_settings and reset_stage_settings on the production service; tests/production/test_card_stage_settings.py (9 passing). Paused cards may still save (the ticket names only queued and running).
