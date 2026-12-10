# Auto-tagging tab: design

Date: 2026-12-10
Status: agreed in grilling session; not yet planned or built.

## Goal

Tag large folders of videos and images automatically with what is in them (for example "balance", "rail", "parkour"), so that later the app can pull random sets of matching clips into collections. This spec covers only the tagging tab. Selecting clips by tag, and the Collection tab using those tags, come later.

## Tab and workflow

- A new **Tagging** tab, placed first in the tab bar, before Collection.
- The user adds one or more folders to a list on the tab and presses **Tag now**.
- Nothing is watched automatically in v1. New files are tagged only when a run starts.
- Runs can be paused and resumed. Progress is saved after each file, so a run resumes after an app restart and a crash loses at most one in-flight file.
- Concurrency defaults to 2 files at a time, and is configurable.
- Tagging settings live on the Tagging tab. The OpenRouter key stays in Settings.

## Engines

- **Default: `nvidia/nemotron-3.5-super-vl` via OpenRouter**, the same model the pipeline uses (`DEFAULT_AI_MODEL` in `app/server/collector_server/production/stage_api.py`). Uses the existing OpenRouter key from Settings.
- **Model choice:** the user can pick any other vision-capable model on OpenRouter, for example NVIDIA Nemotron Nano 12B 2 VL (`nvidia/nemotron-nano-12b-v2-vl`). The tab stores the chosen model ID per run, and each file's tags record the model used (see Re-tagging).
- **Optional: Apple's built-in classifier.** Available on macOS only; the UI marks it so. Its labels are imported as tags with the prefix `apple-`, in lowercase with hyphens for spaces (for example `apple-sports-car`). Imported labels are applied automatically, with no mapping.

## Vocabulary and tags

- The vocabulary is a flat, controlled list. Each tag has:
  - a primary name,
  - optional aliases (searchable, never applied to files),
  - an "offered to the AI model" flag. Default: on for hand-made and approved tags, off for imported Apple labels.
- The model picks only from tags flagged as offered. If nothing fits, it may propose a new tag, with a suggested primary tag to rewrite it to. For example, "balancing on a rail" is proposed as an alias of **balance**.
- Proposals and low-confidence tags go to the review queue (see below). Approving a proposal adds the tag or alias to the list. Rejecting it stops it being proposed again.
- An approved alias rewrites future matches automatically. The original wording is kept as a searchable alias; only the primary tag is applied to files.
- Details that deserve their own tag are proposed separately. For example, "balancing on a rail" gives **balance** and **rail**, so a file can carry both.
- A file carries up to 5 tags by default (configurable).

## Media inputs

- **Video:** the whole file is tagged, using one of:
  - a set number of frames sampled across the video,
  - one chosen frame,
  - a low-resolution proxy of the whole video, at a quality the user picks.
- **Images:** sent once, resized to a maximum long edge (default 1024 px). Frame and proxy options do not apply.

## Confidence, threshold and review

- For frame-based inputs, a tag's confidence is the share of sampled frames that show it.
- For a whole-file proxy, confidence is the model's own score. The tab marks this as less reliable.
- Apple labels use Apple's own confidence.
- Tags at or above the threshold (user-configurable) are applied.
- Tags below the threshold, and new proposals, go to the review queue. Approving or rejecting clears them from the queue.

## Proxies

- Stored in the app's data folder, keyed by file and proxy quality. Never written beside originals.
- A proxy is removed once its file has no tags waiting in the review queue.
- A re-tag that needs a proxy makes a new one from the original.
- A "Clear proxy cache" button removes all remaining proxies.

## Files and the database

- Each file is identified by its size plus a hash of a small sample of its bytes, not by path. A moved or renamed file keeps its tags.
- A file that can no longer be found is marked **missing**. Its tags are kept. A button clears missing files from the library.

## Re-tagging

- Each file's tags record the engine, model, vocabulary version and input settings used.
- A run skips files already tagged with the current settings.
- A **Re-tag** action processes only files whose settings are out of date, or a single file the user picks.

## Tag clean-up

- A **Delete unused tags** button lists every tag with zero files, with counts.
- The user confirms before anything is deleted. The list covers hand-made, approved and Apple-imported tags alike.
- Deleting a tag removes its aliases and its offered-to-model flag. It never touches a file.
- Apple-imported tags deleted this way may return on a later Apple run.

## Out of scope for v1

- Selecting clips by tag, and the Collection tab reading tags (later).
- Automatic watching of folders for new files.
- Timed tags within a video (tags are per file).
- Writing tags to Finder or to the files themselves.
- Apple classifier on non-macOS systems.

## Open items for the implementation plan

- Confirm the live OpenRouter price for the default model before a large run. Sources disagree for Nemotron 3.5 Super VL: $0.10 input and $0.40 output on OpenRouter, with some aggregators showing $0.15 and $0.50. Images are assumed to bill as input tokens, which no source states directly.
- Decide how the Apple classifier is called from the Python server (for example a small Swift helper).
- Decide the database tables for files, tags, aliases, file tags, proxies and the review queue.
