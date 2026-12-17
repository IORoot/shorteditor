# AI detect: test connection, proxy video input, chunking and an AI detect log

Date: 2026-12-17
Status: settled in grill-me rounds 1–3; the open question is decided (see the end)

## Context

The Detect action stage (`app/server/collector_server/production/stages/detect_action.py`) sends the model JPEG frames only. The model is `nvidia/nemotron-3.5-super-vl` on OpenRouter. NVIDIA's published video input limits are:

| Source resolution | Sampling rate | Maximum frames | Duration |
|---|---|---|---|
| 1080p | 1 FPS | 128 | about 2 minutes |
| 720p or lower | 2 FPS | 256 | about 2 minutes |

The stage scales everything to 360 px high, so the second row applies. Pieces can be longer than 2 minutes, so they must be chunked.

## Decisions

### 1. Test connection (AI settings)

A "Test connection" button in the AI settings section makes two read-only requests to OpenRouter using the saved key and model ID: one checks that the key is accepted, and one lists the models to find the model ID and the input types it reports. It sends no frames, video or prompt. Each check is shown on its own line, pass or fail, with OpenRouter's error text when it fails:

- the key is accepted;
- the model ID exists;
- the input types the model reports, when OpenRouter includes them.

### 2. Send mode, per Detect stage

Each Detect stage chooses one mode: `frames` (default, the current behaviour) or `proxy`. Not both.

### 3. Proxy settings, per Detect stage

These apply when the mode is `proxy`:

- **Height:** 240, 360, 480 or 720. Default 720.
- **CRF:** 18 to 40. Default 32.
- **Frame rate:** 1 to 2 fps. Default 2. The 30 fps option is removed. The model samples at 2 fps for 720p and below, so a higher rate only adds file size.
- **Chunk length:** default 110 seconds (1:50). Maximum 120 seconds. A value above 120 is refused with a reason.

### 4. Proxy encoding and cache

Each piece is encoded once at the chosen settings, on the worker for process-on-worker batches and locally otherwise, the same as the timeline proxy. Chunks are then cut from that encoded file by time. The encoded file is kept in `ProxyCache`, keyed by the clip path, its fingerprint and the proxy settings, and uses the existing 10 GB limit. Different quality settings get separate files and do not overwrite each other.

### 5. Chunking (both modes)

A piece longer than the chunk length is split into chunks. Each chunk is one model call. Chunks overlap by 5 seconds by default, and the overlap is settable on the stage.

- Every interval a chunk returns is shifted to source seconds.
- **Cut points are worked out on the full clip.** After all chunks return, intervals from the whole piece are merged across chunk boundaries, where they overlap or touch. The merged intervals are then used to make the clips. Cut points are never worked out separately for each chunk.
- In frames mode, the frame rate is the existing `frames_per_second` setting (0.1 to 2.0). Chunking replaces the current 120-frame-per-piece cap.

### 6. Fallback when the model rejects the video

If the model rejects a call because the video is too long, too large or at an unsupported resolution, the stage retries that chunk with:

- the next lower height in the list above (720, then 480, then 360, then 240); and
- a chunk length 20 seconds shorter than before.

It retries at most 3 times. If the error says the account is out of credit, it does not retry and the stage fails with that message. Each attempt is logged (see 8).

### 7. AI detect log

Every model call adds one entry to the pass log, with kind `ai_detect`, in the existing `production_logs` table. Each entry holds:

- the model ID and send mode;
- the frame count, or the proxy height, CRF, fps and chunk start and end times, and the overlap;
- the attempt number, if this is a fallback retry;
- the raw response text;
- the parsed `sections` JSON;
- the intervals in source seconds;
- the error, if the call failed.

The API key and the prompt text are never logged. Retention follows the pipeline log.

The production card and batch card sidebars show an **AI detect** tab. It appears only when the pass has a Detect stage. The JSON is collapsible.

## Decided: known no-video model

If the model's listed input types show that it does not take video, proxy mode is refused before any clip is encoded, with a clear error that names the model and the types it takes. The stage does not fall back to frames. When OpenRouter reports no input types, the stage does not refuse and the model decides. Each proxy run makes the same two read-only requests as Test connection before encoding.

## Out of scope

- Changing the prompt text. The current prompt says "the supplied proxy has the same duration and playback speed as the source", which does not match what is sent. It is noted here and will be fixed separately.
- Choosing a different model.
