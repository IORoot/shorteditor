Status: ready-for-agent

# Card edit page: one card, one screen

## Problem Statement

The card review page splits editing across screens. To change where a clip starts or ends, the user clicks a segment or clip in the timeline or clip library, which opens a separate clip editor. The editor only covers one clip at a time, so a card with several clips means several trips in and out of the editor.

The page's buttons also reach beyond the card. "Run again" on the card page starts a new run of the whole batch, which replaces every card in it. The user wanted to change one card's cut points and re-render only that card's output, but the page does not make that clear, and the wrong button is one click away.

The result is that the user cannot easily see every cut in a card at once, cannot set exact in and out times, and can accidentally re-run a whole batch from a page they opened to edit one video.

## Solution

The card edit page becomes a single screen for one card. It shows the card's output video, a timeline with one row per clip, and a list of every segment in every clip with its in and out points. Every in and out point can be changed by typing a time or by nudging it. Each clip and each segment has a reset control that returns it to the AI's cut.

The separate clip editor screen, the clip library list on this page, and the batch-wide "Run again" button are removed from the card page. Anything that acts on a whole batch or several batches belongs on the production board.

Actions on the card page apply to this card only:

- **Save** stores the in and out points without re-rendering.
- **Save and re-render this card** stores them and re-renders only this card's output.
- **Run this card again** restarts the card from its first stage.
- The stage play buttons restart the card from a chosen stage.
- Both run actions can switch this card to a different pipeline without changing the other cards in its batch.
- Approve, pause, resume, stop and delete act on this card only.

Terms: a **clip** is one video file in the card. A **card** is one folder: it holds several clips and makes one output video. A **batch** is several cards. Use "card" and "clip" in the UI and tests with these meanings.

## User Stories

1. As a user, I want to open a card and see its output video on one screen, so that I can review and edit it without going to another page.
2. As a user, I want the card page to show a timeline with one row per clip, so that I can see the whole card's cuts at a glance.
3. As a user, I want each clip row on the timeline to span the clip's full length, so that I can see where each segment sits within the clip.
4. As a user, I want the segments of each clip drawn inside its row on the timeline, so that I can see which parts of the clip are kept.
5. As a user, I want a list under the timeline, grouped by clip, so that I can read every in and out point in the card in one place.
6. As a user, I want each clip heading in that list to show the clip's name, so that I know which clip the segments belong to.
7. As a user, I want each segment to be its own row in the list, so that I can edit one cut without affecting the others.
8. As a user, I want each segment row to show its in point and its out point, so that I know exactly where it starts and ends.
9. As a user, I want to type an in point or out point as a time in `m:ss.s` form, so that I can set an exact cut.
10. As a user, I want plus and minus buttons beside each in and out point, so that I can nudge it in small steps.
11. As a user, I want each nudge to move the point by 0.1 seconds, so that the step is small enough for precise cuts but still quick to use.
12. As a user, I want a typed time that is not valid to be refused with a clear message, so that I know the value was not saved.
13. As a user, I want a time that falls outside its clip to be refused and named, so that I do not save a cut that does not exist.
14. As a user, I want segments in one clip not to overlap, so that the cut is well-formed.
15. As a user, I want a segment to stay at least 0.1 seconds long, so that I never create an empty cut.
16. As a user, I want a reset button on each segment, so that I can return that one cut to the AI's version.
17. As a user, I want a reset button on each clip heading, so that I can return all of that clip's cuts to the AI's version at once.
18. As a user, I want to see when a clip's cuts are the AI's and when they are mine, so that I know whether I have changed anything.
19. As a user, I want to add a segment to a clip, so that I can keep a part of the clip the AI left out.
20. As a user, I want to remove a segment from a clip, so that I can cut out a part the AI kept.
21. As a user, I want the playhead on the output video to show on the timeline, so that I can see where I am while I scrub.
22. As a user, I want to click on the timeline to move the video's playhead, so that I can find a point to cut at.
23. As a user, I want Save to store my in and out points without re-rendering, so that I can make several changes before I spend time on a render.
24. As a user, I want Save and re-render this card to store my in and out points and re-render only this card's output, so that the other cards in the batch are left alone.
25. As a user, I want the Save and re-render button to be disabled while the card is running, so that I cannot change the cuts under a render in progress.
26. As a user, I want a message on the page when the card is running, so that I know why the cut controls are locked.
27. As a user, I want Run this card again to restart this card from its first stage, so that I can run the card fresh without touching the batch.
28. As a user, I want to choose a stage to restart from, using the stage play buttons, so that I can re-run the card from the point I changed.
29. As a user, I want to pick a different pipeline when I re-run this card, so that I can compare a pipeline on one video without changing the rest of the batch.
30. As a user, I want the batch-wide Run again button gone from the card page, so that I cannot re-run every card by accident.
31. As a user, I want Approve, pause, resume, stop and delete on the card page to act on this card only, so that each action matches the card in front of me.
32. As a user, I want the batch's other cards left untouched by anything I do on this page, so that I can edit one video without disturbing the rest.
33. As a user, I want the card page to tell me which buttons act on the whole batch and send me to the production board for them, so that I know where batch-wide actions live.
34. As a user, I want the edit to persist when I leave and come back to the page, so that my cuts are not lost.
35. As a user, I want an error from a save or re-render shown next to the controls that caused it, so that I know which action failed.

## Implementation Decisions

- **Card edit page** is the existing review page for one card. It is restructured to show the output video, the timeline and the clips-and-segments list in one screen. The separate clip editor is removed from this page. The clip library list on this page is removed.
- **Timeline** shows one row per clip. Each row spans the full clip length, with its segments drawn as blocks inside it. The existing render timeline component is replaced or reshaped to do this. It stays in sync with the video's playhead, and clicking it seeks the video.
- **Clips-and-segments list** is a panel below the timeline. Each clip is a heading with its name and a clip-level reset. Under each heading, every segment is a row with an in field, an out field, plus and minus buttons on each field (0.1 second steps), and a segment-level reset.
- **Time format** is `m:ss.s` in the fields and in the buttons' steps. Typed times are parsed in the same format. The minimum segment length is 0.1 seconds.
- **Segment editing rules** are the existing trim rules: a segment cannot overlap a neighbour, cannot leave its clip, and cannot be shorter than the minimum. The existing pure trim module already holds these rules and is reused.
- **Save** stores the current in and out points of the card through the existing save-trims operation for each changed clip. It does not re-render.
- **Save and re-render this card** stores the points as Save does, then re-renders this card's output from the saved points through the existing re-run-from operation at the render stage. It does not ask the model again.
- **Resend cuts to the model** stays a separate action on each clip. It is not part of Save.
- **Run this card again** uses the existing per-card run action. It must accept an optional pipeline. Today the per-card action does not take a pipeline, so this needs a small backend change: a per-card run that takes a pipeline choice, matching the batch-level run, but scoped to one card. This is the only new backend endpoint in this spec.
- **Stage play buttons** keep using the existing per-card re-run-from operation.
- **Batch-level Run again** is removed from the card page. The batch-level run operation is unchanged and stays available from the production board.
- **Reset to AI** for a clip or segment uses the existing reset-trims operation for that clip, and the per-clip reset removes the card's own cuts for that clip only.
- **Locking while running**: while the card's status is running, all in/out controls and Save buttons are disabled, and a status line says the cuts can change when the card stops.
- **Errors** from each action are shown next to the control that triggered it, and cleared when the card changes state.
- **Contracts unchanged**: the existing endpoints for save-trims, reset-trims, re-run-from, cut-version choice, resend, approve, stage run and card actions keep their current shapes. The only new contract is the per-card run with an optional pipeline choice.
- **Glossary**: "clip", "card" and "batch" are used with the meanings above. No ADRs exist in this repo that this change contradicts.

## Testing Decisions

A good test checks external behaviour: what the user sees, what is stored, and what is re-rendered. It does not check which internal helper ran or how the component is built.

- **Pure trim rules** (overlap, minimum length, bounds, reset, sameRanges): tested through the existing trims unit tests, extended for nudges in 0.1 second steps and for time parsing and formatting.
- **Production HTTP API** (the main seam): tested through the existing trims API tests and rerun-from tests as prior art. New tests cover:
  - saving trims for one clip leaves the card's other clips untouched;
  - a per-card run with a pipeline choice re-runs only that card and not its siblings in the batch;
  - a per-card run is refused while the card is running;
  - save-and-re-render re-renders only this card's output.
- **Review page component** (secondary seam): tested through the existing review page tests as prior art, with `ReviewRoute.test.tsx` and `ClipEditor.test.tsx` as the closest examples. Tests cover:
  - the page shows one timeline row per clip and one list entry per segment;
  - typing a valid time updates the segment, and an invalid time shows an error next to the field;
  - plus and minus move a point by 0.1 seconds and respect the bounds;
  - the clip-level reset and the segment-level reset each restore the AI's cut;
  - the batch-wide Run again is absent from the card page;
  - Save and Save-and-re-render call the right operations and nothing else;
  - controls are disabled and show a status line while the card runs.
- **Test seam count**: the existing seams (HTTP production API and review page) are sufficient. The only new piece is the per-card pipeline run, which is added to the existing HTTP seam, so no new seam is introduced.

## Out of Scope

- The production board and its batch-wide actions (run again, pause, stop, delete across cards or batches). These are unchanged.
- Changing how the AI chooses cuts, or how many cut versions are kept.
- The Postiz export stage and approval modes.
- Changing the pipeline editor or the Pipeline tab.
- Keyboard shortcuts for nudging, and frame-accurate nudging. Nudges are 0.1 seconds.
- Multi-card selection on the card page.

## Further Notes

- Decided in a grilling session, which settled the scope, the layout, the save behaviour, and the per-card pipeline switch.
- Open point for the implementer: the per-card run with a pipeline choice needs a backend endpoint. Confirm the exact request shape against the existing batch-level run before building.
- The existing segment and clip editor code is replaced, so its tests move to the new card page. Remove any tests that only covered the removed screen.
- Uncommitted work exists on other production files (batch board, batch card, board helpers). This spec does not touch them. Keep changes to the review page and the production API for card actions.
