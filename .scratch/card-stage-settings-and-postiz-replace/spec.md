# Card stage settings, run from any stage, and replace in Postiz

Status: ready-for-agent

## Problem Statement

A card runs every stage of its batch's pipeline, and the finished video is sent to Postiz. Sometimes I don't like that video. I want to fix it in the short editor, for example with different trims or another cut-point version, and send the fixed video to Postiz in place of the one already queued.

Today I can't do that well:

- **Settings.** The only way to change a stage's settings is to change the pipeline. That changes them for every batch that uses it, not just for this card.
- **Running from a stage.** I can only run a card again from an export stage. To run from any other stage, the whole card runs again, including Scan folder and Detect action, even when I only changed trims.
- **Postiz.** Post-iz never replaces anything. A card that has already posted logs "Already posted. Not sent again". Running it again from Post-iz makes a **second** post in the Postiz pipeline, so the old video still goes out and the new one takes a new slot.

## Solution

On the card page, I click any stage in the card's Pass flow to open a modal.

**The stage modal**
- It shows that stage's settings for **this card only**, on top of the pipeline's settings. Settings that differ from the pipeline are marked.
- Each changed setting has its own reset, and there is a "Reset all to pipeline".
- **Save** keeps my changes without running anything.
- **Run from here** runs the card from that stage, reusing what the earlier stages saved from the last run. It is greyed out, with the reason, when that stage can't be a start point.

**Replacing in Postiz**
- When the run reaches Post-iz and the card already has an item in the Postiz pipeline, the stage **replaces the video** on that item's posts. The posts keep their place in the queue, their caption, channels and settings. Only the video changes.
- I confirm before any run that would replace.
- Manual approval still stops the card in Review before the replace.
- If Postiz no longer has the posts, the card stops in Blocked and lets me choose to post as new or skip.

## User Stories

### Card settings

1. As an editor, I want to click any stage in a card's Pass flow to open a modal of that stage's settings, so that I can change how this card runs without leaving the card page.
2. As an editor, I want the settings I change in the modal to apply to this card only, so that the pipeline and every other batch that uses it stay as they are.
3. As an editor, I want the modal to show every visible setting of the stage, with hidden settings left out, so that I see the same fields as in the Pipeline tab.
4. As an editor, I want the modal to start from the pipeline's values with my card's changes on top, so that I see what the card will actually run with.
5. As an editor, I want each setting that differs from the pipeline marked, so that I can see at a glance what I changed for this card.
6. As an editor, I want a reset next to each changed setting, so that I can undo one change without touching the others.
7. As an editor, I want a "Reset all to pipeline" button, so that I can drop all of this stage's card changes at once.
8. As an editor, I want every stage to be editable in the modal, Scan folder included, so that no stage is out of reach.
9. As an editor, I want Save to keep my changes without starting a run, so that I can change several stages and then run once.
10. As an editor, I want my card settings checked when I save them, with any error shown beside the field, so that a typo never surfaces halfway through a long run.
11. As an editor, I want a card's settings to carry over to the next "Run again" of the same folder, as trims already do, so that my fixes aren't lost when the batch runs again.
12. As an editor, I want one-run choices (a resend, a version chosen once, a caption edited at approval) to keep behaving as they do today, so that nothing already working changes.
13. As an editor, I want saving settings to be refused while the card is running, so that a run never changes under me.
14. As an editor, I want the modal to say "Pipeline changed since this card ran" when the batch's pipeline is no longer the one the card ran with, so that I know a full run will use the new pipeline.

### Run from any stage

15. As an editor, I want every stage's output saved when it finishes, clip lists as well as videos, so that a later run can start from any stage.
16. As an editor, I want "Run from here" in the stage modal, so that I can run the card from the stage I just changed.
17. As an editor, I want the play icon on each stage to stay as a one-click shortcut for "Run from here", so that a run takes one click when I don't need to change settings.
18. As an editor, I want a run from stage N to reuse the saved outputs of stages 1 to N−1 and not run them, so that Scan folder and Detect action aren't repeated when I only changed trims or render settings.
19. As an editor, I want "Run from here" allowed only at or before the earliest stage I changed since the card last ran, so that a run never continues from out-of-date output.
20. As an editor, I want saving trims to count as a change to Apply my trims, so that after a trim I can run from Apply my trims or earlier, but not from Join or Render.
21. As an editor, I want choosing a cut-point version to count as a change to Detect action, so that a run after that choice starts at Detect action or earlier.
22. As an editor, I want start points that aren't allowed greyed out with the reason, such as "Apply my trims changed since the last run" or "The output of Join from the last run is gone", so that I know what to do instead.
23. As an editor, I want "Run from here" on the first stage always allowed, so that I can always run the whole card.
24. As an editor, I want a run from a later stage to use the card's own copy of its stages plus its card settings, so that it matches the outputs it continues from.
25. As an editor, I want a run from the first stage to use the batch's pipeline as it is now plus my card settings, so that a full run picks up pipeline changes.
26. As an editor, I want "Run from here" refused while the card is queued or running, so that a card is never run twice at once.
27. As an editor, I want "Run from here" available on cards that are failed, stopped, blocked, in Review or Approved, so that I can fix any finished or stuck card.
28. As an editor, I want the stages before the start point to stay shown as done, with their details from the last run, so that the Pass flow still tells the whole story.
29. As an editor, I want the in-between files that a later start needs (such as Join's video) kept only for the card's latest run, in a hidden folder inside the card's output folder, so that disk use stays at one extra set per card.
30. As an editor, I want "Clear output" to remove those in-between files with the rest of the card's output, so that clearing a card frees all of its space.
31. As an editor, I want a run from Detect action to reuse stored cut points unless I ask for a resend, as today, so that running from Detect action doesn't cost a model call by itself.
32. As an editor, I want start points worked out from the card's latest run only, so that an older run's leftovers are never mixed in.

### Replace in Postiz

33. As an editor, I want Post-iz to replace the video on the card's existing item in the Postiz pipeline when the card runs again, so that the fixed video goes out and no second post is made.
34. As an editor, I want a replace to keep the posts in their place in the Postiz pipeline, so that the post still goes out in the same slot.
35. As an editor, I want a replace to change only the video, so that the caption, channels and channel settings in Postiz stay as they are, including edits I made in Postiz.
36. As an editor, I want caption, channel, Postiz pipeline, mode and post type changes ignored on a replace, with the Post-iz modal saying so, so that I'm not surprised when they don't reach Postiz.
37. As an editor, I want the app to check every channel's post before replacing any of them, and replace none if any one can't be replaced, so that my channels never end up with different videos.
38. As an editor, I want a replace refused when any of the posts has already been published, with a message saying which channel, so that nothing that has already gone out is quietly posted again.
39. As an editor, I want a replace that fails partway through to stop the card in Blocked and show, for each channel, whether it has the new video, so that I know exactly what to fix in Postiz.
40. As an editor, I want a card whose posts are gone from Postiz to stop in Blocked with **Post as new** and **Skip**, so that I decide whether to post again.
41. As an editor, I want **Post as new** to queue a new item using the card's current Post-iz settings, so that a fresh post gets my latest caption and channels.
42. As an editor, I want **Skip** to approve the card without sending anything, so that I can keep the new video without posting it.
43. As an editor, I want a Postiz that doesn't have the group route yet to stop the card in Blocked with "Postiz needs updating", so that an out-of-date server is never mistaken for deleted posts.
44. As an editor, I want a replace with exactly the same video file as the one already sent to log "Same video, nothing replaced" and move on, so that nothing is uploaded for nothing.
45. As an editor, I want to confirm any run that would replace a video in Postiz, with the number of channels named, so that I never replace by accident.
46. As an editor, I want manual approval mode to stop a rerun in Review before the replace, and approving to run the replace, so that I can watch the new video before it reaches Postiz.
47. As an editor, I want an unclear answer from Postiz during a replace handled like an unclear upload today (Blocked, check Postiz first), so that a replace is never tried twice without me checking.
48. As an editor, I want a card that only uploads (no Postiz pipeline) to upload the new video on a rerun and record its new media ID, so that the new file is in the Postiz media library.
49. As an editor, I want cards posted before this feature, which only have a queue ID and group, to be replaceable too, so that existing posts in the queue can be fixed.

### Records and the Output tab

50. As an editor, I want each replace saved as a new export record linked to the one it replaced, so that the history of a card's sends is kept.
51. As an editor, I want the Output tab to show a replace as "Replaced", with the old and new media IDs, so that I can find the old file and remove it from the Postiz media library by hand.
52. As an editor, I want the post IDs that Postiz returns for each channel saved on the export record, so that a later replace doesn't have to look them up.
53. As an editor, I want the old video left in the Postiz media library, so that nothing is deleted that I might still need.

## Implementation Decisions

### Card settings
- A card already holds per-stage settings over the pipeline (the card's overrides). They are used today for trims, cut-point choices, picks and the approval caption. **Card settings from the modal use the same store.** There is no new batch-level layer.
- New service calls:
  - read a card's stage settings: the pipeline's value, the card's value and the merged result, for each field;
  - save a card's stage settings: a partial change, checked against the stage's settings model;
  - reset one field, or a whole stage, to the pipeline.
- Saving is refused while the card is queued or running.
- When a new run starts, card settings are inherited like trims. The existing one-run exclusions (resend, a version chosen once, picks, the approval caption and choice) stay as they are.
- The stage's settings model and its field metadata (title, description, widget, hidden) drive the modal, the same way the Pipeline tab's stage editor works. The modal reuses that editor's field rendering.

### Saved stage outputs and start points
- Each stage row of a card already keeps its video. It now also keeps its **output data**, whatever it is: clip pieces, a video, or none. A run from stage N starts from stage N−1's saved output.
- The rule that "only export stages can run again on their own" is removed. Any enabled stage can be a start point when all of these are true:
  - the card's latest run reached it;
  - every stage before it finished as done;
  - the saved output of the stage before it is readable, and any file it points to still exists;
  - the keys of the stages before it still match the card's copy of its stages;
  - no stage before it has **changed since the last run**.
- **Changed since the last run**:
  - Each stage row records a fingerprint of the merged settings it ran with.
  - A stage has changed when its current merged settings (pipeline plus card) no longer match that fingerprint.
  - Trims are settings of Apply my trims, and cut-point choices are settings of Detect action, so both are covered by the same rule.
  - One-run fields (resend, a version chosen once) are left out of the fingerprint.
- The existing per-stage "can run from here" list on the card is extended to hold a reason for each stage that can't be a start point. The play icon and the modal both use it.
- A partial run uses the card's saved copy of its stages with the card's settings merged in. A run from the first stage reads the pipeline as it is now and saves a new copy. This is today's behaviour, extended.
- In-between files: files a stage writes that a later stage reads (for example Join's video) go in a hidden folder inside the card's output folder, not in the work folder that is removed after every run.
  - A full run empties that folder before it starts.
  - A partial run keeps the files of the stages before its start and replaces the rest.
  - "Clear output" and deleting the card remove it.
  - The existing rule that a card's output folder is its own (the owner marker) covers this folder too.
- A run from the first stage behaves exactly as a full run does today.

### Postiz client
- `enqueue` reads the new `posts` field (`[{id, integration}]`) from the response. A response without it is still accepted, for an older server.
- New `group_posts(group)` calls `GET /public/v1/posts/group/:group`. It returns `{posts: [{id, state, publishDate, integration: {id, providerIdentifier, name}, image: [...]}]}`.
  - A 404 whose message says the posts are gone means the posts are gone.
  - A 404 for a route that doesn't exist means "Postiz needs updating".
  - The two must be told apart.
- New `replace_media(post_id, media)` calls `PUT /public/v1/posts/:id/attachments` with `{attachments: [{id, path}]}`. It returns `{postId, publishDate}`.
  - Postiz refuses with 400 for a comment ID, a post that isn't in QUEUE or DRAFT, or a QUEUE post whose time has passed.
- The existing error classes keep their meaning. A write with no readable answer is `PostizUnclear`.

### Post-iz stage: replace
- Decision order when Post-iz runs for a card:
  1. **Earlier record is unclear.** Blocked: check Postiz first (unchanged).
  2. **Earlier record is queued.** Replace path:
     - The same fingerprint as the newest record means "Same video, nothing replaced". Pass the video through.
     - Get the post IDs from the record, or from `group_posts` for a record that has none.
     - Posts gone: Blocked with **Post as new** / **Skip**.
     - Server too old: Blocked with "Postiz needs updating" and **Try again**.
     - Any post not in QUEUE or DRAFT, or a QUEUE post whose time has passed: Blocked, naming the channel. Nothing is sent.
     - Otherwise, upload the new video once, move it into the media folder as today, then call `replace_media` for each post.
     - A failure after the first post was replaced: Blocked, listing each channel as replaced or not. The record keeps which posts were done, so **Try again** only does the rest.
  3. **Earlier record is upload only** (no queue). Upload the new video and record it.
  4. **No earlier record, or the record is failed or checked.** First post, as today.
- On a replace, caption, channels, Postiz pipeline, mode and post type are not read.
- **Post as new** runs the first-post path with the card's current settings. **Skip** passes the video through, and the card is approved.
- Approval mode is unchanged. Manual mode holds the card in Review before Post-iz, and approving runs it (including a replace).
- The old fingerprint guard ("Already posted. Not sent again") goes. The newest record of the card or its folder decides what happens. The fingerprint is only compared with that record.

### Export records
- New fields on an export record:
  - the post IDs for each channel (`[{id, integration}]`);
  - the ID of the record it replaced;
  - a kind: `post`, `replace` or `upload`;
  - for a replace, the state of each post (replaced or not).
- The schema change is additive. Old rows read as kind `post` with no post IDs.
- A replace adds a new record linked to the one it replaces. "The newest record for the card or folder" stays the lookup, so a chain of replaces always works from the latest one.
- The Output tab shows the kind. For a replace it shows the old and new media IDs.

### Confirm before replace
- "Run from here" (and the play icon) on a card whose newest export record is queued asks the client to confirm.
- The server refuses an unconfirmed run that would reach Post-iz with a queued record, the same way cut-point changes on a finished card need confirm today. The message names the number of channels.
- Runs that stop before Post-iz (manual approval) don't need confirm until the approval that would replace.

### Web
- Pass flow: clicking a stage opens the stage modal. The play icon stays.
- The stage modal:
  - shows the fields, with changes marked;
  - has a reset for each field and "Reset all to pipeline";
  - has Save, and Run from here with its reason when it is greyed out;
  - shows the "Pipeline changed since this card ran" note;
  - on Post-iz, says that a replace sends only the video.
- The replace confirm is a dialog. It is shown by the modal's Run from here, by the play icon, and by Approve when a held card would replace.

### Postiz fork (done)
- These changes are already made in the fork (IORoot/postiz-app, commits `2eedf93c` and `6ec2906f`):
  - enqueue returns `posts`;
  - a new public route, `GET /public/v1/posts/group/:group`;
  - the ported `PUT /public/v1/posts/:id/attachments`.
- The fork has to be deployed before a replace can work. The app copes with an older server (see "Postiz needs updating").

## Testing Decisions

- **Good tests** drive the system the way the user does and check what the user can see: the card's status, its stages and details, its blocked reason and choices, its "can run from here" list and reasons, its export records, and the requests that reached Postiz. They never assert on private helpers, the order of internal calls, or how the database stores things.
- **Seam 1, server.** The production service and the pass runner together, on a real test database, with fake stages and a real Postiz client built on a fake HTTP opener. One seam covers:
  - card settings: save, check, reset, inheritance into Run again;
  - saved stage outputs, start points and their reasons;
  - in-between files and Clear output;
  - the whole replace path: queued, same video, posts gone, server too old, published post, failure partway through and Try again, unclear, upload only, a record from before this feature, Post as new, Skip;
  - confirm before replace;
  - manual approval before a replace.
  - Prior art: the rerun-from tests (fake Make and Post stages over the service and runner), the Postiz client tests (fake opener and recorded requests), the export tests and the end-to-end tests.
- **Seam 2, web.** Component tests on the card's Pass flow with a mocked API. They cover:
  - opening a stage's modal;
  - changed fields marked, and both kinds of reset;
  - Save doesn't run;
  - Run from here and the play icon, both allowed and greyed out with the reason;
  - the replace confirm dialog;
  - the Post-iz "video only" note.
  - Prior art: the Pass flow, Pass flow cuts and cut-versions component tests.
- **Run only the tests a change needs.** Run the test files for the seam you touched (the rerun-from, export and Postiz client files on the server; the Pass flow files on the web). Never run the full server or web suite unless asked. Testing should be fast.
- No new seams beyond these two. Stage-only and client-only tests that exist today stay, but new behaviour is tested through the two seams above.

## Out of Scope

- Sending caption, channel settings, channel set, Postiz pipeline, mode or post type changes to an existing Postiz item. A replace sends only the video.
- Keeping a slot when the channels or Postiz pipeline change, or moving an item between Postiz pipelines.
- Deleting the old video from the Postiz media library (the API key can't delete media).
- Making the fork's enqueue honour the post type (it always saves pipeline posts as drafts).
- Batch-level settings between the pipeline and the card.
- Running several cards from a stage at once.
- New kinds of manual edit in the short editor: reordering clips, dropping a whole clip, adding a clip from the folder. Only trims and cut-point versions are in scope.
- Replacing posts that have already been published.

## Further Notes

- Glossary candidates to add with this work:
  - **Card settings:** a card's own stage settings over the pipeline.
  - **Start point:** the stage a card runs from.
  - **Replace:** swapping the video on a card's existing Postiz posts, keeping their slot.
- Postiz facts behind these decisions were read from the fork's source on 2026-11-26:
  - pipeline items hold one draft post per channel in a group;
  - their slot comes from their position in the queue;
  - posts stay DRAFT until a slot claims them;
  - the attachments update keeps the post's link to its queue item, its ID, group, date and content, and doesn't restart the publish workflow.
- The tests in the fork were not run from this repo.
