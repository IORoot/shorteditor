# AI test modal: try the Detect stage on a video before using it in a pipeline

Date: 2026-12-17
Status: settled in grill-me rounds 1–2. All answers yes; the user asked for every setting to be editable.

## Context

The Detect action stage (see [the AI detect design](2026-12-17-ai-detect-video-and-logs-design.md)) is now built and deployed. Changing its prompt, proxy size or chunk length means editing a pipeline and running a card to see the result, which is slow. The user wants an experimental area to try the model on a real video, compare responses, and see the proposed clips on a timeline, before any pipeline uses those settings.

## Decisions

### 1. Video source

The test modal has a file picker that browses the NAS only. It reuses the existing folder browser with a file mode that lists `.mp4` and `.mov` files. Videos on SSH workers are out of scope for this version.

### 2. Where a test runs, and what it leaves behind

A test runs on the NAS, through the same code path the Detect stage uses, so the results match a pipeline run for the same settings. A test writes nothing to batches, cards, or the production logs.

The modal keeps its own log for the session. The log is cleared when the modal closes. Test runs keep their proxy files in the proxy cache, under batch 0; these are files, not database records.

### 3. Settings in the modal

The modal holds every Detect stage setting: send mode, proxy height, CRF, frame rate, chunk length, chunk overlap, frames per second, and the model.

- It starts from the AI settings (model) and the Detect stage defaults.
- Changing a setting affects test runs only. Nothing is saved to a pipeline stage. There is no "copy to stage" action in this version.
- Every setting is editable, including the video choice.

### 4. The prompt

The full prompt is an editable text box, starting from the stage's default prompt. Variables are filled in per run. A prompt naming an unknown variable is reported before the call, as the stage already does.

### 5. The timeline

Each test adds a row to the modal:

- a single timeline track of the whole video, with each proposed clip drawn as a bar labelled with its start and end time;
- chunk boundaries shown as faint marks, so the user can see where the model was asked to look at different parts;
- a small video preview; clicking a bar seeks it to that clip's start.

Older rows can be selected to compare their bars.

### 6. The log

For each test, the log section shows:

- the settings used, including the prompt text;
- for each model call, the chunk times, attempt number, raw response and parsed JSON;
- any errors.

The API key is never shown.

## Out of scope

- Videos on SSH workers.
- Copying settings back to a pipeline stage.
- Saving test runs to the database.
- Cost estimates or spending limits.

## Open question

- None for this version. Cost controls can be a follow-up.
