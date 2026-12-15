# Overflow split for over-length videos

Status: ready-for-agent

## Problem Statement

Videos longer than 10 minutes never get posted to TikTok or Instagram. Today the limit-length stage only offers two ways to handle a batch that runs over its limit: drop the shortest pieces, or keep the first pieces and trim the one that crosses the limit. Both throw away part of the video. There is no way to keep the whole video by splitting it into posts that each fit the platform.

The post stage also has no way to send one clip's output to two different places. Every card goes to one pipeline with one caption, one approval setting and one post type, so even if a video were split, the second half could not be posted to a different pipeline with its own settings.

## Solution

Add a "split" option to the limit-length stage. When a video is over the limit, it is cut into parts. Part 1 runs to the maximum length. Each further part also runs to the maximum length, and the final remainder becomes the last part, unless it is shorter than a minimum length, in which case it is dropped and noted on the card. Split is the default for new limit-length stages.

Each part after the first becomes its own card, linked to the original clip and clearly labelled as a second (or third, and so on) video. Later stages run on every part. The post stage gets a second, overflow section with its own pipeline, caption, approval setting and post type. Part 1 uses the main section. Parts 2 onward use the overflow section. The user schedules timing by choosing a pipeline that handles it; there is no delay setting.

## User Stories

1. As an editor, I want an over-length video to be split into parts, so that every part is short enough for TikTok and Instagram to accept.
2. As an editor, I want the split to run to the maximum length for each part, so that every part except the last one uses the full allowed length.
3. As an editor, I want the maximum length per part to be a setting on the limit-length stage, so that I can change it without touching code.
4. As an editor, I want the maximum length to default to 10 minutes, so that the common case works without configuration.
5. As an editor, I want the minimum remainder length to be a setting on the limit-length stage, so that I can decide how short a final piece may be before it is dropped.
6. As an editor, I want the minimum remainder length to default to 30 seconds, so that very short leftovers are not posted as near-empty videos.
7. As an editor, I want a final remainder shorter than the minimum to be dropped, so that I don't get a stub video.
8. As an editor, I want a dropped remainder to be recorded on the card's stage details, so that I can see exactly how many seconds were removed.
9. As an editor, I want a final remainder at or above the minimum to become its own part, so that no usable footage is lost.
10. As an editor, I want a video split into three or more parts when it is well over the limit, so that a 25-minute video is handled the same way as a 12-minute one.
11. As an editor, I want the split to happen before rendering, so that each part is rendered once and the full video is not encoded again.
12. As an editor, I want the split to happen on the cut list, so that the video is not split again after rendering.
13. As an editor, I want "split" to be the default choice for new limit-length stages, so that I don't have to pick it each time.
14. As an editor, I want existing limit-length stages to keep the choice they already have, so that the change does not alter pipelines I have already set up.
15. As an editor, I want the "drop shortest" choice to remain available, so that I can still cut a video down without splitting it.
16. As an editor, I want the "keep first" choice to remain available, so that I can still trim a video to one length without splitting it.
17. As an editor, I want the "Ask me" choice to remain available, so that I can decide case by case when I want to.
18. As an editor, I want each part after the first to be a separate card, so that each part has its own routing, caption and approval.
19. As an editor, I want each part card to be linked to the original clip, so that I can see which parts came from the same video.
20. As an editor, I want each part card to be labelled "Part N of T", so that I can see its position and the total number of parts at a glance.
21. As an editor, I want each part card after the first to have a distinct background or highlight pill, so that second and later videos are easy to tell apart from main cards.
22. As an editor, I want a single-part video to look exactly as it does now, so that nothing changes for videos under the limit.
23. As an editor, I want later stages to run on every part, so that a part gets the same treatment as a main video, such as the same captions, trims and checks.
24. As an editor, I want a part card to start from the split point, so that earlier stages such as collection and selection are not run again for it.
25. As an editor, I want the post stage to have an overflow section, so that second and later parts can go somewhere other than the main pipeline.
26. As an editor, I want the overflow section to have its own pipeline, so that I can send part 2 to a pipeline that schedules it after part 1.
27. As an editor, I want the overflow section to have its own caption, so that each part can say "Part 2" or match the series title.
28. As an editor, I want the overflow section to have its own approval setting, so that part 2 can be approved separately from part 1.
29. As an editor, I want the overflow section to have its own post type, so that part 2 can be scheduled, drafted or sent differently from part 1.
30. As an editor, I want Part 1 to use the main section of the post stage, so that the first part behaves as it does today.
31. As an editor, I want a video under the limit to use only the main section, so that single videos are unaffected.
32. As an editor, I want an overflow card to block and ask me for a pipeline when none is set in the overflow section, so that it is never posted to the main pipeline by mistake.
33. As an editor, I want the blocked overflow card to tell me which pipeline to choose, so that I know what to do.
34. As an editor, I want each card's approval to be independent, so that holding part 1 for approval does not hold part 2 unless I have set it to.
35. As an editor, I want to see a log line on the limit-length stage saying how many parts were made and how many seconds were dropped, so that I can check the result.
36. As an editor, I want the number of parts on a card to be correct after a rerun, so that changing the maximum length updates the split.
37. As an editor, I want to rerun the limit-length stage with new settings and get a fresh split, so that I can correct a split I did not want.
38. As an editor, I want the split to behave the same way for both TikTok and Instagram, so that one setting covers both platforms.
39. As an editor, I want the maximum length to be editable per pipeline, so that a pipeline for a different platform can use a different limit.
40. As an editor, I want existing cards, with their existing outputs and exports, to keep working after the change, so that nothing already posted is affected.

## Implementation Decisions

- The limit-length stage gains a new over-limit choice, "split". "Split" becomes the default choice for newly created limit-length stages. Existing stages keep their stored choice.
- The limit-length stage gains a minimum-remainder setting, default 30 seconds, editable. The existing maximum-length setting is reused as the per-part length, with its default changed to 10 minutes for new stages only.
- The split runs on the cut list before rendering. Each part is a set of cut pieces whose total length is at most the maximum. Pieces are cut at the maximum length boundary and may be partly trimmed.
- A final remainder shorter than the minimum is dropped. The drop is written to the stage details of the card, with the number of seconds removed.
- Each part after the first is created as a new card linked to the original clip. The new card begins at the split point and reuses the cut list for its part. Earlier stages are not re-run for it.
- Card labels show "Part N of T". Cards after the first get a distinct background or highlight pill.
- The post stage gains an overflow section, separate from the main section, with these settings: pipeline, caption, approval setting, and post type. The main section is unchanged.
- Part 1 uses the main section. Parts 2 onward use the overflow section. Clips that are not split use only the main section.
- There is no delay or offset setting. Timing is determined by the pipeline chosen in the overflow section.
- If a split occurs and no overflow pipeline is set, the overflow card blocks and asks the user to choose a pipeline. It does not fall back to the main pipeline.
- Each card's approval is independent of other cards from the same video.
- Changing the maximum length or minimum remainder on a stage and rerunning produces a fresh split for the affected cards.
- The "drop shortest" and "keep first" choices, and the "Ask me" behaviour, remain available unchanged.

## Testing Decisions

- A good test checks behaviour from the outside: given a cut list, settings and a stage run, does it produce the expected parts, dropped seconds, and log line? Tests should not inspect internal helper functions.
- Behaviour to cover:
  - A video under the limit produces one part and no overflow.
  - A video over the limit produces parts that each fit the maximum length, in order, with the last part as the remainder.
  - A remainder shorter than the minimum is dropped and reported.
  - A remainder at or above the minimum is kept as its own part.
  - A video needing three or more parts produces the correct count and labels.
  - The overflow card is created with a link to the original and the correct part label.
  - Existing stages with a stored choice keep that choice, and new stages default to split.
  - An overflow card with no overflow pipeline blocks rather than posting to the main pipeline.
  - Approval on one card does not change another card's approval.
  - Rerunning with changed settings produces an updated split.
- Modules to test: the limit-length stage (split behaviour, reached through its run with a given cut list and settings), the production pipeline service (card creation for parts, labels, and blocking for a missing overflow pipeline), and the post stage (main and overflow routing, using the existing Postiz export test patterns with a mocked Postiz client).
- Prior art: the existing limit-length tests in the production test suite, the limit-and-join tests, the postiz-export tests, and the card-stage-settings tests show how these stages are exercised.

## Out of Scope

- Automatic detection of each platform's maximum duration. The maximum is a user setting.
- Scheduling offsets or delays between parts. Timing comes from the pipeline chosen in the overflow section.
- Automatic captions such as "Part 1/2" text. The user writes overflow captions in the overflow section.
- Changes to the other choices of the limit-length stage, beyond adding "split" and the minimum-remainder setting.
- Changes to how videos are rendered, uploaded or exported, beyond creating one card per part.
- Re-splitting a part that has already been rendered or posted.

## Further Notes

- Specs live in `docs/superpowers/specs/`. This spec was written there by request and is not stored in the issue tracker.
- Assumptions for the user to confirm: each card's approval is independent; a split video's main card does not wait for its overflow cards; the pill colour and style are chosen during implementation.
- The main card and its overflow cards are linked so that the parts of one video can be traced, but their posting is independent.
