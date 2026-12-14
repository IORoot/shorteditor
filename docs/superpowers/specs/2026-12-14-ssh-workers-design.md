# SSH workers: the NAS runs the app, the Mac does the FFmpeg work

Status: ready-for-agent

Builds on: [Docker on the NAS](2026-12-14-docker-on-the-nas-design.md), which must be done first.

Realises the worker part of the [production design](2026-11-17-production-design.md): "a worker is This computer or an SSH host that sees the same clips through a shared mount".

## Problem Statement

Once the app runs on the NAS, every stage runs there too. The NAS is not powerful, and rendering, joining and making AI proxy videos with FFmpeg on it is slow. The clips also live on a USB drive plugged into the Mac, so the NAS reads every frame over the network.

The Mac is fast, has FFmpeg, and has the clips on a local drive. The user wants the NAS to hand the heavy FFmpeg work to the Mac over SSH whenever the Mac is on, and to post the finished video to Postiz from the NAS as usual. Running stages on the NAS must stay possible, but only when the user asks for it.

Today the app has exactly one worker, "This computer", and a batch's "Run on" setting can only be "any" or that worker. There is no way to add another worker, store an SSH key, or say what should happen when a worker can't be reached.

## Solution

**Settings → Workers** lists the workers. "This computer" (the NAS) is always there. The user adds the Mac as an SSH worker with a name, a list of addresses tried in order (LAN IP first, then the Tailscale IP), a user name and the FFmpeg and FFprobe paths. A **Test connection** button checks that it can log in and run FFmpeg, and the page shows which address worked last.

The SSH key can come from three places, checked in this order: an environment variable, a file in the data folder, or a key pasted into the Workers page. A pasted key is encrypted before it is stored, and is never shown again.

Stages that run FFmpeg send the command to the worker over SSH. Because the Mac's `/Volumes/Data` is mounted at the same path in the container, every path is the same on both sides and nothing needs mapping. Everything else (scanning folders, reading recipes, thumbnails and stills, sending to OpenRouter, uploading to Postiz) stays on the NAS, reading the shared folder.

"Run on: any" now means: the SSH workers, in the order the user lists them. It never falls back to the NAS by itself. A batch runs on the NAS only when the user pins it to "This computer".

When the Mac can't be reached, its cards wait in the queue, shown as **Waiting for Mac · checked 20s ago**, with a **Check now** button. While anything is waiting, the NAS checks the Mac every 60 seconds and starts the cards as soon as it answers.

## User Stories

1. As the user, I want to add my Mac as a worker, so that FFmpeg runs on a fast machine with local clips.
2. As the user, I want "This computer" always listed, so that I can still run a batch on the NAS when I choose to.
3. As the user, I want to give a worker several addresses tried in order, so that it works at home over the LAN and away over Tailscale.
4. As the user, I want to see which address worked last, so that I know how the NAS reached the Mac.
5. As the user, I want to set the FFmpeg and FFprobe paths per worker, so that Homebrew's binaries are found over a non-interactive SSH login.
6. As the user, I want a Test connection button, so that I know the login, the key and FFmpeg all work before a card depends on them.
7. As the user, I want Test connection to say what failed (no address answered, the key was refused, FFmpeg not found), so that I can fix it.
8. As the user, I want to supply the SSH key as an environment variable, so that it can live in my compose file's secrets.
9. As the user, I want to supply the SSH key as a file in the data folder, so that I can drop it there once.
10. As the user, I want to paste the SSH key into the Workers page, so that I don't need shell access to the NAS.
11. As the user, I want the environment variable to win over the file, and the file over the pasted key, so that I always know which key is used.
12. As the user, I want the page to show which source the key came from and its type and fingerprint, so that I can check it is the right key.
13. As the user, I want a pasted key encrypted before it is stored, so that a copy of the database doesn't give away my Mac.
14. As the user, I want the paste field turned off, with a reason, when the encryption secret isn't set, so that a key is never stored in plain text.
15. As the user, I want a pasted key never shown again, only replaced or removed, so that it can't leak through the UI.
16. As the user, I want the key kept out of backups, logs and API responses, so that it never leaves the NAS.
17. As the user, I want to rename, edit, reorder and remove workers, so that the list matches my machines.
18. As the user, I want a worker I remove to stop being offered under "Run on", and its pinned batches to say they need a new worker, so that nothing waits forever for a machine that's gone.
19. As the user, I want FFmpeg stages to run on the Mac, so that rendering is fast.
20. As the user, I want the stage log to show FFmpeg's output from the Mac line by line, as it does today, so that I can follow a render.
21. As the user, I want stopping a card to stop FFmpeg on the Mac, so that a cancelled render doesn't keep running there.
22. As the user, I want "Run on: any" to use my SSH workers in my order and never the NAS, so that the NAS isn't slowed down by surprise.
23. As the user, I want to pin a batch to "This computer", so that I can run it on the NAS when the Mac is away for a long time.
24. As the user, I want to pin a batch to the Mac, so that it always waits for the Mac.
25. As the user, I want cards for an unreachable Mac to wait instead of failing, so that closing the lid doesn't break anything.
26. As the user, I want waiting cards to show "Waiting for Mac · checked Ns ago", so that I know why nothing is happening.
27. As the user, I want a Check now button, so that I don't wait up to a minute after opening the Mac.
28. As the user, I want the NAS to check the Mac every 60 seconds only while something is waiting, so that it isn't knocking on the Mac's door all day.
29. As the user, I want a card to start as soon as the Mac answers, so that work resumes on its own.
30. As the user, I want a card that loses the Mac mid-render to go back to waiting, and start the stage again when the Mac returns, so that a sleep in the middle of a render doesn't leave the card failed.
31. As the user, I want one card at a time per worker, as today, so that the Mac isn't overloaded.
32. As the user, I want thumbnails, stills and Postiz posting to stay on the NAS, so that the Mac only does the heavy work.
33. As the user, I want the AI key to stay on the NAS, with the AI step's proxy video made on the Mac and the request sent from the NAS, so that the key never reaches a worker.
34. As the user, I want the Needs you list to show when the Mac has been unreachable for over a day with cards waiting, so that I notice a setup problem.

## Implementation Decisions

**Workers**
- A new worker store in the database: id, name, kind (`local` or `ssh`), an ordered list of addresses, SSH user, port, FFmpeg path, FFprobe path, position in the order, last working address, last check time and last check result. "This computer" is a fixed `local` worker that can't be removed.
- The production queue gets its workers from this store instead of a fixed list, and sees edits without a restart. The existing worker list for "Run on" in the production defaults comes from it too.
- `run_on` keeps its stored values: `any`, or a worker id. The existing `local` id stays "This computer". The meaning of `any` changes to "the SSH workers, in order"; with no SSH workers at all, `any` uses "This computer", so a setup without a Mac behaves as today.

**SSH worker**
- A new worker type that implements the existing `Worker` interface (`run(argv, on_line) -> exit code`), so stages and the FFmpeg runner don't change.
- It runs the system `ssh` client, not a Python SSH library. Options: the key file, batch mode (never prompt), a short connect timeout, keep-alives, and a known-hosts file in the data folder. The first successful Test connection records the Mac's host key (trust on first use) and later connections refuse a changed key.
- Each argument is quoted for the remote shell, so the argument list never needs a shell on either side to be trusted. The FFmpeg runner's binary name is replaced by the worker's FFmpeg or FFprobe path.
- Addresses are tried in order; the first that connects is used and recorded as the last working address.
- Stopping a card ends the local `ssh` process with a forced remote terminal, so the remote FFmpeg ends too.
- A connection failure (no address answers, or `ssh` exits with its own connection error code) is reported as "worker unreachable", distinct from FFmpeg failing.
- The FFmpeg runner gains a way to pick FFprobe on a worker too, for stages that probe on the worker.

**Where work happens**
- Only commands sent through the worker run on the Mac. Folder scans, recipe and marker files, thumbnails, stills, the AI request and the Postiz upload stay on the NAS, reading the shared folder at the same path.
- No path mapping. The setup guide from the previous spec mounts the share at `/Volumes/Data` in the container.

**SSH key**
- One key source chooser, used by every SSH worker: an environment variable with the key text, else a key file in the data folder, else the pasted key stored in the database.
- A pasted key is encrypted with a key derived from `SHORT_EDITOR_SECRET` (environment only) using authenticated encryption, and stored under a secret setting. Without the secret, pasting is refused and the page says to set it.
- At run time the key is written to a private temporary file readable only by the app user, used, and removed.
- The API returns only the key's source, type and fingerprint. The stored key is in the secret settings list that backup export strips and import keeps.

**Unreachable workers**
- The queue treats a worker as unavailable while its last check failed. Cards for it stay queued with a "waiting for worker" state that carries the worker name and the last check time.
- While at least one card waits for an unreachable worker, that worker is checked every 60 seconds (a quick connect plus `true`). Check now runs one check at once.
- A card whose stage fails with "worker unreachable" goes back to the front of the queue in the waiting state and reruns the stage that failed when the worker returns. FFmpeg failures still fail the card as today.
- A card waiting more than 24 hours for an unreachable worker adds a Needs you entry for its series.

**API and UI**
- Settings gains a Workers section: list, add, edit, reorder, remove, Test connection, and the key panel (source, fingerprint, paste, replace, remove).
- The card and batch views show the waiting state and the Check now button.
- "Run on" lists "Any (SSH workers)", then each worker by name.

## Testing Decisions

- A good test drives the queue or the API and checks what the user would see: which card started on which worker, what the API returns, what text a waiting card shows. It does not check private calls.
- **The HTTP API** through `create_default_app()` and `TestClient`: adding, editing, ordering and removing workers; "This computer" can't be removed; key source order (environment, file, pasted); a pasted key never comes back in any response; pasting is refused without the secret; the key is not in a backup export.
- **`JobQueue` with fake workers**, extending the existing queue tests: `any` picks SSH workers in order and never the local one; with no SSH workers `any` uses the local one; a pinned batch waits for its worker; an unreachable worker's cards wait and start after a successful check; checks happen every 60 seconds only while something waits; Check now checks at once; a stage that loses the worker mid-run goes back to waiting and reruns that stage; one card per worker still holds. Fake workers can be set reachable or unreachable, and the queue's clock is the existing fake clock.
- **The SSH worker through the `Worker` interface**, with a stand-in `ssh` program put first on the PATH. It records its arguments and runs the command locally. Tests check: addresses tried in order and the working one recorded; the key file and batch-mode options passed; FFmpeg's path replaced by the worker's; arguments with spaces, quotes and shell characters arrive unchanged (as the existing local worker test does); output lines stream; a connection error is reported as unreachable, not as an FFmpeg failure; stopping ends the process.
- One optional test, under the existing `full` marker, runs against a real local `sshd` when one is available.
- Prior art: `tests/production/test_queue.py`, `tests/production/test_worker.py`, `tests/production/test_main.py` and the `FakeWorker` helper.

## Out of Scope

- Running thumbnails and stills on the Mac.
- Copying scripts or installing anything on the Mac; the Mac only needs Remote Login, FFmpeg and the shared drive.
- Path mapping between machines with different mount points.
- More than one card at a time on one worker.
- Waking the Mac (Wake-on-LAN).
- SSH sources for collectors (collectors still say "SSH sources can't be scanned yet").
- Password logins over SSH.

## Further Notes

- The Mac needs Remote Login switched on, the NAS's public key in the user's authorized keys, and FFmpeg installed (usually under `/opt/homebrew/bin`). The setup guide from the previous spec gains a short section for this.
- Tailscale on the NAS lets the container reach the Mac's Tailscale address through the NAS's own network.
- A Mac that sleeps drops SSH connections. The "worker unreachable" path is the normal way this shows up, not an error case.
