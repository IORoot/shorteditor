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

**Tagging (tab)**: the first tab. It holds the list of Tagging folders and, in later work, the tagging of the files in them.

**Tagging folder**: a folder the user has added to the Tagging tab's list so its videos and images can be tagged. It is only read, never changed, and stays on the list until the user removes it. Not the same as a Collection source or a Production input folder.

**Fingerprint**: a file's identity in the Tagging tab: its size plus a hash of a small sample of its bytes (the first and last 64 KiB). It does not depend on the file's name or folder, so a moved or renamed file keeps it. Two files with the same fingerprint count as the same file, so two different files with the same size and identical first and last 64 KiB would be mistaken for one; this is a deliberate trade-off that keeps hashing cheap on huge videos.

**Registered file**: a video or image that a scan of a Tagging folder has found and recorded, with its fingerprint, current path and status. Scans include subfolders and skip hidden files.

**Missing file**: a registered file that a scan of its folder could not find. It is marked by a separate `missing` flag, so it keeps its status (pending or tagged), its tags, queued tags, proposed tags and stamp. At the end of a scan the files registered in that folder whose path was not found, and that were not matched to a moved or renamed file by their fingerprint, are marked missing. If the folder itself is not on disk (for example an unplugged drive) all its files are marked missing and the scan says "Folder not found; its files are marked missing". If the folder is there but cannot be listed, or any part of it cannot be read, or the scan fails, nothing is marked. **Empty folder rule**: if the folder is there but the scan finds no videos or images in it at all while files are registered in it that are not missing (for example the empty mount point of an unplugged drive), nothing is marked and the scan result says `emptyFolder` ("That folder is empty, so nothing was marked missing. If the drive is not connected, connect it and scan again."). Other files in the folder do not count: only media files do. A folder with no registered files, or whose registered files are all already missing, scans as usual. The rule also holds back the marks when the user really did delete every file of a folder, which then stay unmarked until one file is there. A scan never deletes a record. A file found again at its path, or by fingerprint at a new path (in this folder or another listed one, which takes over the record), is no longer missing. A missing file is left out of runs, run previews and the pending count (the folder list shows "N missing" apart from it), and tagging it by hand is refused with "That file is missing".

**Clear missing files**: the button on the Files card, and `DELETE /api/tagging/files/missing` (optionally `?folderId=`), that removes every missing file from the library after the user confirms, including the missing files of folders no longer on the list (the dialog and the Files card's missing line use `GET /api/tagging/files/missing/count`, the count of all of them, while a folder row shows only its own `missingCount`): their records, tags, queued tags, proposed tags, stamps, run items and proxies, in one transaction. A file on disk is never touched.

**Pending file**: a registered file that has not been tagged yet. Every file starts pending, and a file whose tagging failed or was refused stays pending. The Tagging tab shows each folder's pending count.

**Tag**: an entry on the Tagging tab's controlled tag list, with a primary name, optional aliases and an "offered to the AI model" flag. The list is flat: there are no parents or tree. A name is lowercase letters and digits (any script) joined by single hyphens, at most 40 characters; typing spaces or capitals is fine, as "Balance Beam" is stored as "balance-beam". A name is unique across all primary names and aliases. Names starting with `apple-` are reserved for labels imported from Apple's classifier, so hand-made tags and aliases cannot use them.

**Alias**: another wording of a tag, such as "balance" for "rail". It will rewrite to its tag when the model's answers are read, and is never put on a file itself. Searching the tag list also matches aliases.

**Offered to the AI model**: a tag's flag for whether the model is shown the tag as an option when it tags a file. On by default for hand-made tags.

**Vocabulary version**: a single number kept in the database that goes up by one each time a change could alter what the model is asked or how its answers are rewritten: adding a tag, renaming a tag, adding or removing an alias, or changing an offered flag. Saving unchanged values does not change it. The tagging stamp records it with each file's tags, to show which files were tagged with an older vocabulary.

**Tagged file**: a registered file whose tags have been made, with status `tagged`. A tagged file can carry no tags when the model found none that fit. Tagging a file again replaces its tags and its tagging stamp together.

**Tagging stamp**: the record kept with a tagged file's tags of how they were made: the engine (`openrouter` for the AI model, `apple` for Apple Vision), the model id used (`apple-vision` for Apple Vision), the vocabulary version at the time, the input settings as JSON (for an image: the kind `image` and the `maxEdge` it was resized to; for a video: the kind `video`, the `mode` (`spread` with its `frames`, or `single` with its `position`) and the `maxEdge`; for a video sent as a proxy: the kind `video`, the `mode` `proxy`, the `quality` and the `maxHeight` and `fps` it stands for) and when. Later work compares it with the current settings to tell which files are out of date.

**File tag**: a tag stored against a file with a confidence from 0 to 1. For an image, or a video tagged by one frame, the confidence is the model's own score; for a video tagged by several frames it is the *share of frames*. It is either an *applied tag* or a *queued tag*. A file keeps at most the tagging option "tags per file" (default 5) of each kind, best first.

**Threshold**: the tagging option (0 to 1, shown as a percentage, default 60%) that decides where a new file tag goes when a file is tagged: a confidence at or above it makes an applied tag, a lower one a queued tag. Changing it does not re-sort tags already stored.

**Applied tag**: a file tag the file carries: one that met the threshold, or a queued tag the user approved.

**Queued tag**: a file tag that fell below the threshold and waits for the user. It keeps its confidence. A file with any queued tags is still `tagged` but is *waiting for review*. Tagging the file again replaces its queued tags along with its applied ones.

**Review queue**: every queued tag, newest file first, shown in the Tagging tab's Review card. The user approves a queued tag (it becomes applied, even past the tags-per-file limit) or rejects it (it is removed), one at a time or all at once, optionally for one file.

**Proposed tag**: a new wording the model suggested when nothing in the offered list fitted, with a confidence and, when it has one, the name of an offered tag it would rewrite to, otherwise none (for example "balancing-on-a-rail" for `balance`). At most 3 are kept per file. Files that proposed the same wording share one proposal, listed in the Proposed tags card with the number of files, up to 3 example file names and the suggested tag (the one most files suggested). A file with any proposal waiting is *waiting for review*. Approving one adds the wording as an alias of the tag the user chooses, or makes it a tag of its own, and applies that tag to every file that proposed it, whatever the threshold or the tags-per-file limit. The alias itself is never put on a file. A name that is already a tag or an alias, that starts with `apple-`, or that belongs to a tag the user did not offer is never proposed.

**Rewrite**: reading a model's answer so that an alias becomes its tag. Once a proposal is approved as an alias, any later answer using that wording, as a tag or as a proposal, counts as the tag it rewrites to, with the answer's own confidence and the usual threshold, and is never proposed again.

**Rejected proposal**: a wording the user rejected. It is remembered by name and dropped silently from every later answer. It does not stop the user making a tag or alias with that name by hand. There is no screen yet to undo a rejection.

**Tagging options**: the small set of settings on the Tagging tab, kept in the database: tags per file (default 5), image longest edge (default 1024 pixels, also used for video frames), the threshold (default 60%), the engine, the tagging model, the video input (frames or proxy), the video frame settings (mode, number of frames, frame position) and the proxy quality. The OpenRouter key comes from Settings, not from here.

**Tagging model**: the OpenRouter vision model id used to tag files. It is a tagging option; when none is chosen (the default) tagging uses the pipeline's model: the model chosen in Settings, else `nvidia/nemotron-3.5-super-vl`. The model is read each time a file is tagged, so changing it affects only files tagged afterwards, and each file's tagging stamp records the model id actually used. The user may type any model id (no spaces, at most 200 characters); the Tagging tab also suggests vision-capable models from OpenRouter's public list, or a short built-in list when that cannot be loaded.

**Video frames**: how a video is tagged in the Tagging tab: by sampling still frames from it with FFmpeg, resized to the image longest edge, and sending them to the model. The tagging option "video frames" is `spread` (the default: a number of frames, 2 to 16, default 6, taken across the video) or `single` (one frame at a frame position). In `spread` mode the frames are taken at the middles of equal segments of the video, which keeps clear of the often black first and last instants, and all go to the model in one request, which answers for each frame. A video whose length cannot be read, or from which any frame cannot be taken, is left pending with a plain message.

**Frame position**: in `single` video mode, how far through the video the frame is taken, as a percentage from 0 (the start) to 100 (the end, taken just inside it). Default 50.

**Share of frames**: the confidence of a tag on a video tagged from several frames: the number of sampled frames the model says show the tag, divided by the number of frames sent. A frame the model's answer leaves out counts as showing nothing, and a tag named twice in one frame counts once. A proposed tag's confidence is worked out the same way, from the frames that proposed it.

**Proxy**: a small copy of a whole video, made with FFmpeg for tagging when the tagging option "video input" is `proxy` (the other value, `frames`, is the default and uses *video frames*). It is H.264 in MP4 without sound, never taller than the source, with an even width, and is sent to the model as one video in one request; the model answers as it does for an image, so a tag's confidence is the model's own score, which is less reliable than a *share of frames*. A proxy over 20 MB is not sent: the user is asked to lower the proxy quality. Not every model accepts video, so the Tagging tab says when the chosen model is known not to. A proxy is only ever made in the *proxy cache*, never beside the original, and the original is never changed.

**Proxy quality**: the tagging option (`low`, the default, `medium` or `high`) that sets how small a proxy is made: low is 240 pixels tall at 4 frames a second, medium 360 at 6, high 480 at 8. The tagging stamp records the quality with its height and frame rate, so a change counts as different input settings.

**Proxy cache**: the `tagging-proxies` folder in the app's own data folder (beside the database), holding the proxies. Each is named by a hash of its file's fingerprint and the proxy quality, so a file's proxy is made once per quality and reused, and an original's name or path is never used. A proxy is written under a temporary name and renamed when whole. A file's proxies are removed as soon as it has no queued tags and no proposed tags waiting: when the last is decided in the Review or Proposed tags card, and at the end of every tagging attempt on a video that succeeded or that was tagged before (so a failed re-tag of a settled file leaves no proxy). Only a file never tagged, left pending by a failed first attempt, keeps its proxy for the next try. "Clear proxy cache" removes all that remain.

**Run**: one go at tagging many files, started by "Tag now". It takes a snapshot of the pending files in the Tagging folders on the list at that moment, oldest first, and works through them. It is kept in the database, so it survives a restart. Only one run is active (`running` or `paused`) at a time; it ends as `finished` (nothing left to do) or `stopped` (the user ended it). A file that fails stays pending and the run carries on.

**Run item**: one file in a run, with a state: `queued`, `running`, `done`, `failed` (with the plain error message) or `skipped` (still queued when the run was stopped). Each file is saved the moment its tags come back, so only files that were being tagged at a crash have to be tagged again; they go back to `queued` at the next start.

**Safety stop**: a run pausing itself, with a message saying why, after 5 files in a row fail for a reason that trying the next file will not fix: no OpenRouter key, a key OpenRouter refuses, a model it does not know, no tags offered to the model, no connection, Apple Vision that cannot be used, or a video tagged by Apple Vision while the video input is `proxy`. A failure about one file (such as an unreadable image) never causes it, and any other outcome starts the count again.

**Concurrency**: the tagging option (1 to 8, default 2) for how many files a run tags at the same time. A change applies to a run that is going. A related option, "Resume interrupted runs automatically" (default on), decides whether a run that was going when the app stopped carries on by itself at the next start or waits, paused.

**Engine**: the tagging option (`ai`, the default, or `apple`) that decides what chooses a file's tags: a vision model through OpenRouter, or Apple Vision. It is read each time a file is tagged, so a change affects only files tagged afterwards, runs included, and tagging a file with the other engine replaces that file's tags, queued tags and proposed tags and its stamp, and no other file's. `apple` can only be chosen where Apple Vision can be used (see *Apple Vision*); otherwise the choice is refused with a plain message and nothing changes. The model and the proxy video input do not apply to it.

**Apple Vision**: Apple's built-in image classifier, an optional engine on macOS only. A small Swift program kept in the repo (`tagging/apple_helper/classify.swift`) runs it on one picture at a time and prints every label with a confidence; the app compiles it with `swiftc` on first use into the `tagging-apple` folder in the app's data folder, and reuses it while it is newer than its source. It needs the Xcode command line tools (`xcode-select --install`). It runs entirely on this Mac: nothing is sent over the internet, no OpenRouter key is needed and it costs nothing. It takes the same resized picture as the AI model (an image, or the frames of a video chosen by the video frame options; a proxy is refused). Labels under a confidence of 0.05 are ignored, since it gives hundreds. The usual threshold and tags-per-file rules then decide *applied* versus *queued* tags, best first. For a video with several frames, a label shows in a frame at a confidence of 0.5 or more, and its confidence is the *share of frames* showing it; for an image, or one frame, it is Apple's own.

**Apple tag**: a tag made from an Apple Vision label, named `apple-` then the label in lowercase with each run of spaces and underscores turned into one hyphen (the label `sports_car` is the tag `apple-sports-car`). It is added to the tag list automatically the first time it is kept on a file, with no mapping and no review of its name, and it is not offered to the AI model. Labels that cannot make a valid name (symbols, or over 34 characters, since the whole name with its `apple-` prefix is at most 40) are skipped. Otherwise it is a normal tag: listed, searched, and applied or queued like any other. Importing one does not change the *vocabulary version*, because it changes neither what the model is asked nor how its answers are read. The `apple-` prefix stays reserved, so the AI model's proposals and hand-made tags can never be one.
