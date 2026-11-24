# Detect action: stored cut-point versions

Status: ready-for-agent

## Problem Statement

Detect action asks an AI model for the start and end of every action in each clip. Today each answer is saved in a hidden cache, and the "Reuse saved results" checkbox decides whether it is used again. I cannot see whether a card is using a saved answer or a fresh one. The cache only matches when the model, every prompt, the variables and the frame rate are identical, so a small prompt tweak silently discards good cuts. I cannot send a clip again to get a second opinion without losing the first, and I cannot go back to an answer I preferred.

## Solution

Detect action keeps every model answer for a clip as a numbered **version** of that clip's cut points. A setting chooses whether a normal run uses the stored cut points when they exist, or always sends the clips again. The card view shows, for each clip, whether it is using a stored or new version and which one, lets me pick another version, and lets me send the clip again to make a new version. A play button on the Detect action stage sends every clip in the card again. Choosing a version re-runs the card from Detect action without calling the model.

## User Stories

1. As an editor, I want a Detect action setting to "use stored cut points when they exist", so that clips I have already analysed are not sent to the model again.
2. As an editor, I want the same setting to offer "always send the clips again", so that a run can force fresh analysis.
3. As an editor, I want "use stored" to be the default, so that existing behaviour of saving cost is kept.
4. As an editor, I want a clip with no stored versions to be sent regardless of the setting, so that no clip is left without cuts.
5. As an editor, I want the old "Reuse saved results" checkbox replaced by this setting, so that there is one control, not two.
6. As an editor, I want stored cut points to be matched on the clip itself (path, size, modified time, part start and end), so that changing a prompt or model does not hide good cuts.
7. As an editor, I want each send to the model stored as a new numbered version of that clip, so that nothing I paid for is overwritten.
8. As an editor, I want each version to record when it was made, the model and a summary of the prompt, so that I can tell versions apart.
9. As an editor, I want a version to store the model's raw time ranges, so that changing padding, join-gap or minimum length applies to old versions without another model call.
10. As an editor, I want a stored version to be found by every card and batch that contains the same clip, so that I never pay for the same clip twice.
11. As an editor, I want my chosen version to belong to one card, so that picking a version in one card does not change another card.
12. As an editor, I want the newest version selected by default, so that I get the latest result without choosing.
13. As an editor, I want a re-send to select the new version for that clip, so that "send again" always shows me the new result.
14. As an editor, I want an edited or replaced clip file to be treated as a new clip with no versions, so that stale cuts are never applied to different footage.
15. As an editor, I want a clip piece with a different start or end to have its own versions, so that cuts for one part are not used for another.
16. As an editor, I want at most 10 versions kept per clip, so that the store does not grow without limit.
17. As an editor, I want the oldest unselected version dropped when an 11th is made, so that the store stays small.
18. As an editor, I want a version that any card has selected never to be dropped, so that no card loses its cuts.
19. As an editor, I want clips that OpenRouter refuses on content-safety grounds not to be stored, so that the next run asks again.
20. As an editor, I want the card view to show, for each clip in Detect action, a badge such as "Stored · v2 of 3" or "New · v4", so that I know what the card is using.
21. As an editor, I want the badge to say "New" for a version made in this card's most recent run and "Stored" for one reused, so that I can tell reuse from fresh analysis.
22. As an editor, I want each clip to show the date, model and prompt summary of its selected version, so that I know where the cuts came from.
23. As an editor, I want a dropdown of the other versions of a clip, each with its cut count and total kept time, so that I can compare them at a glance.
24. As an editor, I want a timeline preview of each version's cuts on the clip's timeline, so that I can see how the versions differ.
25. As an editor, I want the timeline to stack all versions as rows with the selected one highlighted, so that I can compare them in one view.
26. As an editor, I want to select a different version from the card view, so that I can choose the cuts I prefer.
27. As an editor, I want selecting a version to re-run the card from Detect action with no model call, so that the downstream stages use the chosen cuts.
28. As an editor, I want a confirmation before a version change re-runs a card that is already in Review or Approved, so that I do not undo finished work by accident.
29. As an editor, I want a "Send again" button on each clip, so that I can get a new version for one clip.
30. As an editor, I want "Send again" to re-run the card from Detect action, so that the new cuts flow through the pipeline.
31. As an editor, I want a play button on the Detect action stage in the card view that sends every clip in that card again, so that I can refresh the whole card in one step.
32. As an editor, I want the play button to make a new version for every clip in the card, each selected by default, so that the card is fully refreshed.
33. As an editor, I want "Send again" and the play button to send clips even when the setting is "use stored", so that the setting only controls normal runs.
34. As an editor, I want the log to say when a clip's stored version was used and which one, so that the console explains why no model call happened.
35. As an editor, I want old cards that ran before this change to show their clips as having no stored version until the next run, so that nothing breaks for existing cards.
36. As an editor, I want the old hash-named cache files left alone, so that nothing is lost, even though they are no longer used.
37. As an editor, I want a clip with no stored version to be sent on its first run and stored as v1, so that the version list starts the first time it is needed.
38. As an editor, I want changing padding, join-gap or minimum length to take effect on the selected version without sending again, so that tuning is free.

## Implementation Decisions

- **Glossary:** add *Cut-point version* (one stored model answer for a clip piece, numbered from 1 per clip piece), *Stored cut points* (a version reused from an earlier run) and *New cut points* (a version made in the card's latest run) to `GLOSSARY.md`. Use "version" for the stored answer and "selected version" for the one a card uses.
- **Version store:** replaces the hash-keyed result cache. It is keyed on clip identity: path, size, modified time, part start and part end. It holds an ordered list of versions per key. Each version has a number, a created time, the model name, a prompt summary and the raw time ranges. It is stored under the same cache root as today. The old cache files are not read or migrated.
- **Versioning rule:** numbers increase and are never reused within a clip key. When there would be more than 10 versions, the oldest version that no card has selected is dropped. If every version is selected by some card, the limit is exceeded rather than a selected version dropped.
- **Selection:** each card records a selected version number per clip piece. If a card has no recorded selection, the newest version is used. A re-send, "Send again" or the stage play button writes the new version number as the selection. A card's selection is part of the card's state, not of the version store, so selections stay per card while versions are shared.
- **Setting:** `reuse_results` (boolean) is replaced by a two-value choice: use stored cut points when they exist (default) or always send the clips again. Existing saved pipelines that have `reuse_results` map true to "use stored" and false to "always send". The stage's setting form shows the new choice.
- **Run behaviour:** for each clip piece, Detect action reads the card's selected version if one exists and the setting is "use stored". Otherwise it sends the clip, stores the answer as a new version, selects it and uses it. Clips refused for content-safety reasons are skipped and nothing is stored. Padding, join-gap and minimum length are applied to the raw ranges on every run.
- **Reporting what was used:** the stage result for a card records, for each clip piece, the version used, how many versions exist, whether it was stored or new, and the version's date, model and prompt summary. The card view reads this. It also carries each version's cut count and total kept time, and the raw ranges needed for the timeline.
- **Card view API:** the existing card and pass endpoints expose the per-clip version information above for the Detect action stage. New endpoints (or extensions of the existing "run from stage" endpoint) allow: selecting a version for a clip in a card, sending one clip again, and sending every clip in the card again. Each of these re-runs the card from Detect action using the existing re-run-from-stage mechanism. Selecting an existing version makes no model call.
- **Re-run guard:** selecting a version, sending again, or playing the stage on a card already in Review or Approved requires the client to send a confirmation flag. Without it the server refuses, so the guard holds for API callers too.
- **Card view UI:** the Detect action stage details show one row per clip with the badge, the selected version's date, model and prompt summary, a version dropdown (cut count and total kept time per version), a "Send again" button and a timeline preview stacking every version's cuts as rows with the selected one highlighted. The Detect action stage box has a play button that sends every clip in that card again. The UI follows the existing stage-details pattern (one details panel per stage).
- **Scope of play button:** one card only. A batch-wide send is not part of this spec.
- **Logging:** the stage logs which version it used for each clip and whether the model was called.

## Testing Decisions

- A good test checks behaviour a user can observe: which version a card ends up using, whether the model was called, and what the card view shows. It does not check how the store is laid out or call internal helpers.
- **Seam 1 (primary): the Detect action stage run**, with the model call replaced by a fake that counts calls. It covers: first run stores v1; a second run in "use stored" makes no call; "always send" makes a call and v2 is selected; changing prompt or model still reuses stored cuts; a changed file size or modified time or part start/end gives no stored versions; the 10-version limit drops the oldest unselected version and never a selected one; refused clips store nothing; padding changes apply without a call; the old setting maps correctly.
- **Seam 2: the card API**, using the same fake model. It covers: version information returned for each clip; selecting a version re-runs from Detect action with no model call and updates only that card; "Send again" and the stage play button make new versions and select them; the confirmation guard on Review and Approved cards; a second card sharing the same clip sees the same versions but keeps its own selection.
- **Seam 3 (UI): the card view components**, rendered against API fixtures. It covers: badge text for stored and new; the dropdown and its entries; the timeline rows with the selected highlighted; the confirm dialog; the "Send again" and play buttons calling the right endpoints.
- Prior art: the existing Detect action stage tests (fake model, temp cache folder), the re-run-from-stage tests for the card API, and the existing review component tests with the shared fixtures for the UI.

## Out of Scope

- A batch-wide "send all cards again" button.
- Migrating the old hash-named cache files into versions.
- Pruning settings other than the fixed limit of 10, and a way to delete a single version by hand.
- A "use latest for every clip" card-level shortcut.
- Changing the model call, the prompts or how the model's answer is parsed.
- Comparing versions by anything other than counts, total time and the timeline preview.

## Further Notes

- The Detect action stage already runs per clip piece. The version store and per-card selection should hang off that same unit.
- Because versions are shared across cards and selection is per card, the "never drop a selected version" rule has to look across all cards, not just the current one.
- The seams above were proposed by me and have not yet been confirmed with the user.
