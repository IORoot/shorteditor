# Glossary

**Pipeline**: an ordered list of stages that every card in a batch goes through. Use this for the v3 Pipeline tab only.

**Export stage**: a pipeline stage that sends the finished video out of the app. It passes the video on unchanged and sits last in the pipeline. The first one is Post-iz.

**Postiz pipeline**: Postiz's own queue of scheduled posts, with its channels. Always say "Postiz pipeline", never plain "pipeline", when you mean this.

**Caption**: the text sent with a post to Postiz. Avoid "description".

**Approval mode**: a setting on an export stage. In *auto* mode the card goes straight through the export stage and lands in Approved. In *manual* mode the card stops in Review before the export stage, and approving it runs the stage, after which the card lands in Approved. Default: auto.

**Channel**: a social account in Postiz that a post goes to. Chosen from Postiz's full list, independent of the Postiz pipeline.

**Post type**: whether the Postiz pipeline schedules a post in its next free slot, or saves it as a draft. Default: schedule.

**Output (tab)**: where the results of export stages are shown.

**Auto-collect**: a collector mode, chosen instead of a schedule, that runs the collector when files matching its filters appear in the source and have stopped changing. It only collects; it does not start Production. Not the same as a Production watch, which creates batches from a folder.

**Watching batch**: a batch made from subfolders with watching on. It checks its input folder every few minutes, and each new matching folder that has stopped changing becomes a new card in the same batch. Separate watches from before were converted into watching batches at startup.

**Cut-point version**: one stored answer of the AI model for one clip piece in Detect action, numbered from 1 per clip piece. The raw time ranges are stored, so padding and joining apply to old versions without a new model call. At most 10 are kept per clip piece; the oldest one no card uses is dropped first.

**Stored cut points / New cut points**: the card view's label for a clip in Detect action. *Stored* means the card reused a version made earlier; *New* means the model was asked in the card's latest run.

**Selected version**: the cut-point version a card uses for a clip. Each card has its own; the newest version is used until the card chooses another, and sending a clip again selects the new version.

**Backup**: a copy of the app's database kept in the backups folder. Two kinds: a *start-up backup* and an *import backup*. Not the same as an export backup.

**Start-up backup**: the copy of the database made before the app opens it at each start, named with a microsecond timestamp and the image sha. Only the newest 10 are kept; import backups are never pruned with them.

**Import backup**: the copy of the database made just before an import replaces it. Kept in the backups folder and never pruned.

**Export backup**: the file downloaded from Settings with the secret settings removed. Not the same as the *Export stage* (a pipeline stage that sends a finished video out of the app), which shares only the word "export".

**Picture cache**: the folder of thumbnails and stills, kept in the cache folder rather than next to the clips. Pictures are keyed on the clip's path, size and modified time. The oldest are trimmed past a size limit.

**Placeholder**: the "Clip not available" image shown when a picture cannot be made or found in the picture cache because the clip cannot be read. Sent with no-store so it is not cached.

**Data folder**: the one folder that holds everything that must survive an update: the database, the output folder, the picture cache and the backups. In the container it is mounted at `/data`.

**Worker**: a machine that runs a batch's FFmpeg work. *This computer* is the worker on the NAS, always listed and never removed. An *SSH worker* is another machine reached over SSH (the Mac). "Run on: any" means the SSH workers in the order the user lists them, and never This computer by itself. Not the same as the worker process in the Python code, which runs one command.

**Fallback order**: the SSH workers in the order Settings lists them, then This computer. A batch or collector can choose it under Run on or Worker. Each card (or each collector run) takes the first worker that is there and passes its check; a busy one is waited for. A Fallback order batch is always process-on-worker; a card on This computer works in the NAS folders with no copies. A card's parts, and its resumed runs, go back to the worker it started on. A collector's folders must be at the same paths on every machine in the order.

**SSH key source**: where the key for SSH workers comes from, checked in order: the `SHORT_EDITOR_SSH_KEY` environment variable, a file named `ssh_key` in the data folder, then a key pasted into the Workers page. A pasted key is stored encrypted with a key derived from `SHORT_EDITOR_SECRET`. Only the source, the key type and the fingerprint are ever shown.

**Waiting for worker**: the state of a queued card whose SSH worker cannot be reached. The card keeps its place, the worker is checked every 60 seconds while a card waits for it (or at once by Check now), and the card starts again from the stage that failed once the worker answers.

**Process-on-worker mode**: a batch mode in which the batch's folders stay on the NAS and its worker renders them. Each card copies its clips to the worker's scratch folder, renders there, and copies back only the final video. Not the same as a *normal* batch, whose folders live on its worker.

**Work folder**: an SSH worker's setting for where its scratch folders go, `/tmp/short-editor-process` when left blank. The worker check refuses one that is not a full path, cannot be created or written, or has no room. A card keeps the folder it started in, and a split's parts keep their first card's.

**Scratch folder (on the worker)**: the folder under a worker's work folder where a process-on-worker card keeps its copied clips and its work while it runs. One per batch, with one folder per card inside it. Removed when the card ends.

**Reserved space**: the disk space a running process-on-worker card holds on its worker, its input plus 50%. A card that draws a template also reserves its input again, for the overlay clip. A card starts only when the worker's free space, less what running cards reserve, covers its own reservation.

**Concurrency limit**: how many process-on-worker cards run on one worker at once. Set per worker in Settings, from 1 to 10, default 2. A normal card still needs its worker to itself.

**Move a batch**: copying a batch's clips and finished videos between a worker and the NAS, then rewriting the batch's stored paths in one transaction, so its cards and videos stay with it. A normal batch moves to the NAS first and on to a worker to become a process-on-worker batch; a process-on-worker batch moves back to a worker's folders to become a normal batch. Refused while a card is queued or running. Not the same as moving a single file.

**NAS source folder**: the folder on the NAS that holds a process-on-worker batch's clips, at `<output root>/<batch folder>/source`. The batch's input folder points here while the batch lives on the NAS, and each card copies its clips from it to the worker's scratch folder.

**Send mode**: how a Detect action stage sends a clip to the AI model. *Frames* sends still frames sampled at the stage's frames per second; *proxy* sends an AI proxy as video. Chosen per Detect action stage; default frames.

**AI proxy**: the low-resolution MP4 of a clip that proxy send mode sends to the model, encoded at the stage's height, CRF and frame rate and kept per setting. Not the same as the timeline proxy, which is for playback in the editor.

**Chunk**: a part of a clip, up to the chunk length (default 110 seconds, at most 120), that is one model call. Neighbouring chunks overlap, and their intervals are merged over the whole clip.

**AI detect log**: the Logs tab that lists one JSON entry per model call a Detect action stage makes, with its settings, raw answers, intervals and any error. It never holds the API key or the prompt.

**Test connection**: the button in the AI settings that checks the saved key and model ID with two read-only requests to OpenRouter. It sends no frames or video.

**AI test modal**: the Settings dialog that tries the Detect action's settings and prompt on one video, before any pipeline uses them. Changes in it affect test runs only.

**Test run**: one run of the Detect action from the AI test modal, on one whole video on this computer. It writes nothing to batches, cards or logs; its proxy files stay in the proxy cache. Not the same as a pipeline run.

**Session log**: the list of test runs in the AI test modal, kept only while the modal is open. Not the same as the AI detect log.

**Comparison row**: a timeline row in the AI test modal that draws a selected test run's clips over the others, so the runs can be compared on one axis.

**Template**: a saved overlay design with one shape, a length and a stack of layers.

**Layer**: one item in a template, with its own look, position, timing and animations.

**Placement**: one use of a template on a video: which template, when it starts, and which parts get it.

**Asset**: an uploaded image, SVG, video or font, shared by all templates.

**Overlay clip**: the transparent video made from the placements, which FFmpeg lays over the card's video.
