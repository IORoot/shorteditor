# Repost a sent card with a new cut, and a bigger, frame-accurate review editor

Status: ready-for-agent

Depends on: `docs/superpowers/specs/2026-12-01-card-stage-settings-and-postiz-replace-design.md`. Its code is already committed on this branch: running from any stage, the stage settings modal, the Postiz replace path and the confirm before replace. This spec reuses them and changes them only where listed in Implementation Decisions.

The one external dependency is the Postiz fork changes described in that spec (the group route and the attachments route). They must be deployed to the Postiz server before a repost can replace anything.

## Problem Statement

I review cards after they have gone out to Postiz. Sometimes the cut is wrong: the in or out point is in the wrong place, or I want a different edit. Right now I can't fix that from the card.

- **After sending, I can't repost a fix.** The editor opens for a sent card, but a repost doesn't re-run the cut and doesn't replace the video that's already queued in Postiz.
- **The editor is too small to work in.** The video player is capped at a small height, and the clip editor is smaller still. I can't see the frame properly while I set cut points.
- **The timeline is imprecise.** I can drag the start and end handles, but there's no frame accuracy, no snapping, and no picture of the frame under the handle while I drag. I have to guess where the cut lands.

## Solution

From the card page, I click a sent card to open the editor. It shows a "Posted" badge with the last export status. I can change the in and out points and swap the source video. Captions and channels stay as they are.

When I change something, the Repost button enables. Reposting re-runs the card from the apply-trims stage, renders the new cut, uploads it to the Postiz media library, and swaps the video on the card's queued posts that are attached to the original video. Before it swaps anything, it asks me to confirm, showing the four channels and the new file name. The old video stays in the Postiz library; only the attachment on each post changes. Posts that have already gone out are not changed, and the card shows a message saying so.

The card keeps one previous version, so I can roll back by reposting the old cut.

After a repost, the card shows a download link to the new cut and the Postiz media ID with a copy button, so I can check the file or attach it by hand if I need to.

The editor gets a larger layout. The player sits at the top, filling most of the width. The timeline sits directly below it. The clip settings and repost controls go in a narrow column on the right. Dragging a start or end handle moves the player to that exact frame, and arrow keys step one frame at a time using the video's frame rate, with snapping to whole frames.

## User Stories

1. As a reviewer, I want to click a sent card and open the editor, so that I can fix its cut after it has gone out.
2. As a reviewer, I want a "Posted" badge on a sent card, so that I can tell at a glance it has already been sent.
3. As a reviewer, I want the last export status shown in the editor (posted, replaced, uploaded), so that I know what state the card is in before I change it.
4. As a reviewer, I want to change the in and out points of a clip on a sent card, so that I can correct where the cut lands.
5. As a reviewer, I want to swap the source video of a sent card, so that I can use a different take.
6. As a reviewer, I want captions and channels to stay as they are when I repost, so that I only change what I'm fixing.
7. As a reviewer, I want the Repost button disabled until I have changed something, so that I can't send an unchanged repost by mistake.
8. As a reviewer, I want a repost to re-run from the apply-trims stage, so that earlier stages such as scan and detect don't run again when I only changed the cut.
9. As a reviewer, I want a repost to render the new cut before it uploads, so that the upload is the version I just edited.
10. As a reviewer, I want the new cut uploaded to the Postiz media library, so that the old video stays available in Postiz.
11. As a reviewer, I want the old video to stay in the Postiz media library after a repost, so that I can still reach it if I need it.
12. As a reviewer, I want the repost to swap the video on the card's queued Postiz posts, so that the posts go out with the new cut.
13. As a reviewer, I want a repost to change only the posts that are attached to the original video, so that posts on other media are left alone.
14. As a reviewer, I want a repost to keep each post's caption, channel and queue slot, so that only the video changes.
15. As a reviewer, I want a confirmation before the posts are changed, showing the four channels and the new file name, so that I can check it before anything is sent.
16. As a reviewer, I want a repost to refuse posts that have already gone out, so that I don't try to change a published post.
17. As a reviewer, I want a clear message when some posts have already gone out, so that I know which posts were not changed.
18. As a reviewer, I want a repost that partly fails to say which channels were changed and which were not, so that I can retry only the ones that failed.
19. As a reviewer, I want a card to keep one previous version of the cut, so that I can roll back.
20. As a reviewer, I want to roll back by reposting the previous cut, so that I don't need to re-edit it by hand.
21. As a reviewer, I want the card to show a download link to the new cut after a repost, so that I can check the rendered file.
22. As a reviewer, I want the card to show the new upload's Postiz media ID with a copy button, so that I can use it in Postiz if I need to.
23. As a reviewer, I want the editor's player to fill most of the width at the top, so that I can see the frame clearly while I set cut points.
24. As a reviewer, I want the timeline directly below the player, so that I can see where the cut sits in the clip while I watch it.
25. As a reviewer, I want the clip settings and repost controls in a narrow column on the right, so that they stay out of the way of the video.
26. As a reviewer, I want dragging a start or end handle to move the player to that frame, so that I can see exactly what the cut includes.
27. As a reviewer, I want arrow keys to step the player one frame at a time, so that I can find the exact frame to cut on.
28. As a reviewer, I want cut points to snap to whole frames, so that a cut always lands on a real frame.
29. As a reviewer, I want the frame rate taken from the video's own information, so that frame stepping matches the actual video.
30. As a reviewer, I want the cut-point inputs to show the exact time to the frame, so that I can check a value I typed in.
31. As a reviewer, I want to see the in and out points change on the timeline when I type a value, so that the timeline and the inputs always agree.
32. As a reviewer, I want the trim limits from before (minimum length, within the clip) to still apply, so that an invalid cut can't be saved.
33. As a reviewer, I want the editor locked while a card is running, so that I can't change a cut in the middle of a run.
34. As a reviewer, I want the editor to say why it is locked when it is, so that I know to wait.
35. As a reviewer, I want a trim change on a card that is not its newest run to be refused with a message, so that I know the change would not be used.

## Implementation Decisions

- **Repost is a UI action over existing behavior.** It is "Run from here" at the apply-trims stage, which already exists. The run renders the new cut, uploads it to the Postiz media library, and then runs the existing Post-iz replace path. The render and upload happen before any post changes, so a failed render never changes a live post.
- **Which posts change (new).** The existing replace path changes every post in the card's group. A repost must change only the posts whose current attachment is the card's original video, identified by the media ID stored on the card's last queued record. Each post's current attachments come from the group read that already happens. Posts on other media are left alone and reported as skipped.
- **All or nothing before any change (existing).** Before anything is changed, every post to be replaced is checked. If any is published, claimed, or past its time, nothing is changed and the card shows which channel blocked it. This is existing behavior and is kept as it is.
- **Partial failure (existing).** If a post fails after the swap has started, the card stops in Blocked and lists each channel as replaced or not. Try again replaces only the rest. This is existing behavior.
- **Attachments.** Each changed post's attachment list is replaced with the single new video. The old video stays in the Postiz media library. Captions, channels, the queue slot and the post type are not sent. This is existing behavior.
- **Confirmation.** Before any post changes, the repost asks the user to confirm. The confirmation lists only the channels whose posts will be replaced, read live from Postiz. It does not show the file name or skipped posts. A published, claimed or past-time post on the original video refuses the repost before anything changes, and the message names its channel. Skipped and refused posts are reported in the run log and in the result. This extends the existing replace confirmation.
- **Automatic upload.** After a re-run from apply trims, the upload runs as the last step of that re-run, without a separate click.
- **Previous version.** The card keeps one previous version of its cut, so a repost of the previous cut is a rollback. Older versions are dropped.
- **Card output.** After a repost, the card shows a download link to the new cut and the Postiz media ID with a copy button.
- **Edit gating.** Trim edits save only when the card's run is the newest run, as today. The editor is locked while a card is running, and shows why.
- **Repost button.** It is disabled until the in or out points, or the source video, differ from the last posted values.
- **Editor layout.** The player is the top region, filling most of the width. The timeline is directly below it. The clip settings and repost controls are in a narrow right column.
- **Frame-accurate timeline.** The start and end handles snap to whole frames, computed from the video's frame rate. While a handle is dragged, the player seeks to that frame and shows it. Arrow keys step one frame at a time.
- **Player.** Keep the current plain video element and build the controls around it in the UI. Add no new video or timeline libraries.
- **Trim rules.** The existing trim rules still apply: a minimum clip length, and cut points inside the clip's length. The server remains the source of truth for these checks.
- **Shape of the change.** The change goes into the existing trims module, the existing review components (the clip editor, the trim timeline, the video player, the review route and page), and the existing Post-iz replace path, which gets one new filter (original media only). No new pipeline stage is added.
- **New work, not yet in the code.** The keep-one-previous-cut behavior, the repost action and its disabled state, the download link and media ID on the card, the frame-accurate timeline, and the larger layout. Whether a locked-editor message already exists is to be checked in ticket 3 before it is built.

## Testing Decisions

What makes a good test here: test what the user sees and what gets sent, not how the code is organized. A test should fail if a user would see the wrong thing or if a wrong post would change.

- **Repost, server seam.** Test through the Pass API with a fake Postiz client. Cover: a repost re-runs from apply trims and not earlier stages; the new cut is uploaded before any swap; only posts attached to the original video are swapped; published and claimed posts are refused and reported; each post keeps its caption, channel and slot; a partial failure reports which channels changed and which did not; the old video is not deleted; the previous version is kept and a repost of it works as a rollback; trim edits are refused when the run is not the newest.
- **Repost, UI seam.** Test through the review route with the API mocked. Cover: the Repost button is disabled until something changes; the confirmation lists the four channels and the new file name; after a repost the card shows the download link and the media ID with a working copy button; the "Posted" badge and the last export status show on a sent card.
- **Editor, component seam.** Test through the clip editor component. Cover: dragging a handle seeks the player to that frame; arrow keys step one frame using the frame rate; handles snap to whole frames; typed values update the timeline; the minimum length and the clip bounds still hold; the editor is locked while a card runs and shows why; the layout puts the player at the top and the settings in the right column.
- **Prior art.** The existing review tests (the clip editor, trim timeline, review route and page, and replace confirmation tests) and the server Pass API and Postiz replace tests are the pattern to follow.

## Out of Scope

- Editing captions, channels or post types on a sent card.
- Replacing a post that has already gone out. Published posts are reported and left alone. Deleting and recreating a published post is a later decision.
- Deleting the old video from the Postiz media library.
- Keeping more than one previous version of a cut.
- Per-frame editing beyond stepping and snapping: no waveform, no multi-track timeline, no effects.
- Replacing the Postiz media for posts that are not attached to the original video.
- Any change to the existing run-from-stage and replace behavior beyond what this spec lists.

## Further Notes

- The data behind the design: the Postiz snapshot showed 204 queued posts across 51 queue items, all replaceable right now, and 4 published posts from one queue item that are not replaceable.
- Most reviewed posts have already gone out, so most reposts will be refused for published posts. The confirmation and report must make that clear before any change is made.
- Ticket impact. Ticket 5 (render and upload) is mostly the existing run-from-apply-trims path, so it adds only the new-cut version handling. Ticket 6 (swap on queued posts) is the existing replace path with the original-media filter and reporting added, not a new swap.
- The GitHub issues #9 to #17 were written before this rewrite. Ticket 5 and 6 wording there still describes the swap as new work, so they need updating to match this spec.
