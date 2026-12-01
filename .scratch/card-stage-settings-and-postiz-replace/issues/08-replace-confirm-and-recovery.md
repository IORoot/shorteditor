# Confirm before replace, Post as new, Skip, and manual approval

Status: resolved
Blocked by: 02, 07

## What to build

A run that would replace a queued Postiz item asks for confirmation first, naming the number of channels. The server refuses an unconfirmed run that would reach Post-iz with a queued record, as cut-point changes on a finished card are refused today. Runs that stop before Post-iz don't need confirm until the approval that would replace. Gone posts block the card with **Post as new** (a new queue item with the card's current Post-iz settings) and **Skip** (approve the card, send nothing). Manual approval still stops in Review before the replace, and approving runs it. The Post-iz modal says a replace sends only the video. The replace confirm is a dialog shown from Run from here, the play icon, and Approve.

## Acceptance criteria

- [ ] A run that would replace is refused without confirm, and the dialog names the channel count.
- [ ] A confirmed run replaces.
- [ ] Manual approval stops in Review before the replace; approving runs the replace.
- [ ] Post as new queues a new item with the current settings and records it.
- [ ] Skip approves the card without sending anything.
- [ ] The Post-iz modal states that a replace sends only the video.

## Blocked by

- 02 (stage modal)
- 07 (Post-iz replace)

## Comments

## Answer

Done in 1c4ccd2 on integrate/card-stage-settings: confirm before a replace (server and dialog), Post as new and Skip when posts are gone, manual approval kept, Run from here in the stage modal, Post-iz note. Tests: 95 server passing; 24 web passing (StageSettingsModal, ReviewRoute).

Open: the batch-level Run again, auto-run and watch are not gated by confirm. A run from an earlier stage holds at a manual Post-iz. Stale Post as new or Skip choices are cleared only by rerun-from and the new-run path.
