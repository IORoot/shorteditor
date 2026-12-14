# Worker file access: browse, preview and produce over SSH

## Problem Statement

The app now runs on the NAS in a container, but the video files live on the Mac. Today the only way the NAS can see the Mac's clips is an sshfs mount into the container, which needs a privileged helper container and a separate setup. Production already runs its FFmpeg work on the Mac through the SSH worker, but it only works because the paths it uses happen to exist on both machines through that mount.

The user wants one connection to do everything. The SSH worker set up in Settings should be the only link to the Mac. Browsing folders, previewing clips, editing the timeline, collecting clips and rendering should all use it, and the media should stay on the Mac. The only file that crosses to the NAS is the finished video, which is copied in so it can be posted to Postiz.

## Solution

A collector can take its clips from a **worker** source. Choosing one lets the user browse that worker's folders over the existing SSH connection, using the worker already defined in Settings. Previews (thumbnails, frame grabs, timeline proxies) are generated on the worker and only the image bytes come back. Collector moves, copies and links run on the worker. A batch is tied to one worker and runs all its stages there. When a render finishes, its final video is copied into the NAS data folder, ready for Postiz.

Timeline in and out points are still saved on the NAS. Only the frame previews the timeline shows travel over SSH, and a cached proxy keeps scrubbing fast.

The sshfs helper container and the mounted clips folder are removed.

## User Stories

1. As a user, I want to pick a worker as a collector source, so that I can collect clips that live on the Mac without mounting its drive.
2. As a user, I want to browse the worker's folders from the collector editor, so that I can choose the input and output folders visually.
3. As a user, I want to define a worker once in Settings and refer to it by name, so that I don't re-enter its host, user or key for every collector.
4. As a user, I want existing SSH collectors converted to worker sources automatically, so that nothing I set up before breaks.
5. As a user, I want a local folder source to stay available, so that I can collect from folders on the NAS's own disk.
6. As a user, I want the planner and the filter preview to read the worker's files, so that I see exactly which clips a worker collector would take.
7. As a user, I want collector moves, copies and links to happen on the worker, so that clips never travel through the NAS.
8. As a user, I want to preview a clip's thumbnail and frame grabs from the worker, so that cards and lists show pictures without copying the file.
9. As a user, I want the timeline to open quickly and scrub smoothly, so that setting in and out points still feels local.
10. As a user, I want my in and out edits saved straight away on the NAS, so that a worker outage doesn't lose them.
11. As a user, I want a batch to run all its stages on the worker it was created on, so that media never moves between machines.
12. As a user, I want a run to wait when the worker is offline and carry on when it returns, so that a Mac asleep or on the move doesn't fail a batch.
13. As a user, I want an interrupted render to resume from the stage that was running, so that finished stages are not redone.
14. As a user, I want the final video copied to the NAS data folder after the render, checked by size, so that Postiz can post it from the NAS.
15. As a user, I want the worker to keep its own copy of the final video until the batch is deleted, so that I can re-download or re-post it.
16. As a user, I want the scrubbing proxies capped in total size and cleared when a batch is deleted, so that the NAS disk doesn't fill up.
17. As a user, I want to see "worker unreachable" instead of a generic error in the browser, timeline and collector list, so that I know the cause.
18. As a user, I want the sshfs helper container and its setup steps removed from the NAS guide, so that deployment is just the one container.

## Implementation Decisions

- **Worker is the only remote link.** All remote work (listing, reading metadata, previews, proxies, transfers, renders, final copy) goes through the existing worker connection: the same key sources, address order, host key handling and reachability checks. No new credentials are introduced.
- **Worker source replaces typed SSH source.** The collector's source type becomes `local` or `worker`. A `worker` source refers to a worker by its id in Settings, and stores only the folder path on that worker. Existing `ssh` collectors are migrated to `worker` sources pointing at a worker created from their host, user and key, so their behaviour is unchanged.
- **Remote folder listing.** A worker-side listing returns folder names, file names, sizes and modified times for a path on the worker. Errors map to the existing unreachable and key-refused reasons. The folder browser and the planner both use this listing, so the planner needs no separate SSH logic.
- **Planner and filter preview take a file source, not the local disk.** The clip reading step is the only place that touches the filesystem, so it is where the worker listing plugs in. The filter, date and folder rules are unchanged.
- **Collector transfers run on the worker.** Move, copy and link are performed by remote commands on the worker, in the same connection. The output folder is a path on the worker.
- **Previews are rendered on the worker.** A thumbnail or frame grab is produced by the worker's ffmpeg and returned as image bytes. The app does not keep copies of source media.
- **Timeline proxy and frame strip.** When a batch's timeline is first opened, the worker makes a low-resolution proxy of each clip and a strip of frames. These are cached on the NAS. The cache has a total size cap (10 GB) and removes the least recently used proxies when over the cap. Proxies for a batch are removed when the batch is deleted.
- **Trims are plain data.** In and out points are saved in the NAS database as they are today. They are not sent to the worker until a render asks for them.
- **A batch is bound to one worker.** Its input, working and output paths are paths on that worker. A batch cannot be moved to another worker. Re-running a batch on a different worker is a fresh run, not a move.
- **Runs wait for the worker.** When a worker is unreachable during a scan, preview, proxy or run, the work goes to the existing waiting state and is checked every 60 seconds, the same as today's queue.
- **Resume at stage boundaries.** If the worker drops during a stage, the stage is restarted from the beginning, and any partly written output from it is removed. Stages that finished are kept, so the run continues from the interrupted stage, not from the start of the batch.
- **Final copy to the NAS.** When a render finishes, the final video is copied over SSH into the NAS data folder. The copy is checked against the worker's file size before the batch is marked done. The worker keeps its copy until the batch is deleted. The copy is the file Postiz posts from. Posting itself is out of scope.
- **Intermediate files stay on the worker.** Only the final video crosses to the NAS.
- **Remove the mount.** The sshfs helper container, its compose entries and its guide steps are removed. The app's container no longer binds a Mac path.
- **Local folder sources remain** for folders on the NAS's own disk.
- **Failure messages.** Unreachable workers show "worker unreachable" in the browser, timeline, collector list and batch status. Other failures keep their current messages.

## Testing Decisions

- A good test drives the app through its external interfaces: the collector API, the batch and run API, and the preview endpoints. It checks what a user sees, such as the listing, the verdicts, the output file and its size, and the waiting state. It does not check which internal helper ran.
- The worker's external commands are the seam. The existing SSH worker tests use a stand-in for the ssh program. Extend the same stand-in so the listing, preview, proxy, transfer and copy paths can be tested without a Mac.
- Test the planner and filter preview with a fake worker listing, to confirm that worker sources give the same verdicts as local sources for the same files.
- Test the stage-boundary resume: a worker drop in the middle of a stage restarts that stage only, and removes its partial output.
- Test the proxy cache: size cap, least-recently-used removal, and removal when a batch is deleted.
- Test the final copy: a size mismatch leaves the batch not done.
- Test the migration of existing `ssh` collectors to `worker` sources.
- Prior art: the SSH worker tests and the production queue tests.
- Running the tests is deferred. The user has turned CI tests off and asked for tests to be skipped while the SSH work is being built. They will be run once the worker path is working.

## Out of Scope

- Posting to Postiz from the NAS (the copy is the hand-off point).
- Moving a batch from one worker to another.
- Running more than one worker on the same batch.
- SMB or any other mount of the Mac's drive.
- A Needs-you list for long-waiting cards (still not built).
- Changing how renders are encoded.

## Further Notes

- Current state: the local `master` checkout is behind `origin/master`. This spec is written against `origin/master`.
- The SSH worker spec `docs/superpowers/specs/2026-12-14-ssh-workers-design.md` is the base this builds on. The Docker spec `docs/superpowers/specs/2026-12-14-docker-on-the-nas-design.md` covers the container that this simplifies.
- Delivery order: (1) worker browsing and worker collectors; (2) previews and timeline proxies; (3) batches on the worker, with the stage resume and the final copy to the NAS.
