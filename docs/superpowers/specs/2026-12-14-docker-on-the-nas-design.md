# Docker on the NAS: one container, built by CI, pulled by the NAS

Status: ready-for-agent

Followed by: [SSH workers](2026-12-14-ssh-workers-design.md). This spec works on its own, with the NAS as the only worker.

## Problem Statement

The short editor only runs on the user's Mac. It starts with two development scripts (the API server with auto-reload, and the Vite dev server), and the database is a file in the working copy. When the Mac sleeps or is closed, nothing runs: collectors miss their slots, watching batches stop checking, and nothing posts to Postiz.

The user has a UGREEN NAS (x86_64) at home that is always on. They want the app hosted there, on the LAN, and they want updates to be easy: change code on the Mac, push to GitHub, then pull the new version on the NAS. They do not want to build anything on the NAS by hand.

Some things make this harder:

- In production nothing serves the UI. The API server does not serve the React build, and the dev proxy only exists in the Vite dev server.
- The database and output folder default to paths relative to where the server starts, which would land inside a container and be lost on the next update.
- The app needs FFmpeg and FFprobe for thumbnails, stills and stages.
- The clips stay on a USB drive plugged into the Mac (`/Volumes/Data`). They do not move to the NAS.
- The repository is public, and the database holds the OpenRouter and Postiz keys, so the database must never be committed.
- On first start the app seeds demo collectors whose paths only make sense on a development machine.

## Solution

GitHub Actions builds one Docker image on every push to `master` (after the checks pass) and on every `v*` tag, and pushes it to the GitHub Container Registry as a public image. The NAS runs it with a committed compose file. Updating is `docker compose pull && docker compose up -d`.

The container holds the whole app: the API server also serves the built UI, on one port. Everything that must survive an update lives in one mounted data folder on the NAS: the database, the output folder, a cache, automatic backups and (for the next spec) the SSH key.

The Mac shares `/Volumes/Data` over SMB. The NAS mounts that share itself and passes it into the container at the same path, `/Volumes/Data`, so the paths stored in the database work unchanged. When the Mac is off, the folder is simply empty. The container still starts, and the app reports missing folders as it does today.

Settings gains **Export backup** and **Import backup**, so the user can move the database between the NAS and the Mac and keep copies outside git. Exports never contain secrets.

Thumbnails and stills are made on the NAS and cached on the NAS, so they show even when the Mac is off. Anything not cached shows a placeholder.

The CI checks can be skipped or narrowed when the user wants a quick image.

## User Stories

1. As the user, I want the app to run on my NAS, so that collectors, watching batches and posting keep going when my Mac is closed.
2. As the user, I want pushing to `master` to build a new image, so that I never build anything on the NAS by hand.
3. As the user, I want the image built only after the checks pass, so that a broken change never reaches the NAS.
4. As the user, I want each image tagged `latest`, with its commit sha, and with the version for `v*` tags, so that I can go back to an earlier build.
5. As the user, I want to put `[skip tests]` in a commit message, so that a small fix becomes an image quickly.
6. As the user, I want to start the workflow by hand and choose all checks, web only, server only, none, or a pytest name filter, so that I can run just the checks that matter.
7. As the user, I want a normal push to run every check, so that the default is safe.
8. As the user, I want the image to be public, so that the NAS can pull it without a GitHub token to set up and renew.
9. As the user, I want the image to contain no secrets, so that a public image is safe.
10. As the user, I want a committed compose file, so that the image name, port, mounts and environment are written down and not typed by hand.
11. As the user, I want to update with one pull and one up command, so that updating takes seconds.
12. As the user, I want the app and its UI on one port, so that I open one address in the browser.
13. As the user, I want the UI and the API to keep working when I reload a deep link, so that bookmarks to a page work.
14. As the user, I want the app reachable only on my LAN (and over Tailscale), so that nothing is exposed to the internet.
15. As the user, I want the database, output, cache, backups and SSH key in one data folder on the NAS, so that updating the image never touches my data.
16. As the user, I want the container to back up the database every time it starts, keeping the last 10, so that a bad schema upgrade can be undone.
17. As the user, I want each automatic backup named with the date and the image sha, so that I know which version wrote it.
18. As the user, I want the NAS to start from my current database, copied over once, so that my series, collectors, batches and keys carry over.
19. As the user, I want my clips to stay on the Mac's USB drive, so that I don't have to move or duplicate footage.
20. As the user, I want the container to see my clips at `/Volumes/Data`, the same path as on the Mac, so that every stored path keeps working.
21. As the user, I want the container to start even when the Mac is off, so that posting and the UI still work.
22. As the user, I want missing clip folders reported the way they are today, so that a sleeping Mac looks like a missing folder and not a crash.
23. As the user, I want thumbnails and stills cached on the NAS, so that pages load fast and work while the Mac is off.
24. As the user, I want a cached image to be made again when the clip changes, so that I never see a stale picture.
25. As the user, I want a placeholder when a picture can't be made because the clip can't be read, so that the page still loads.
26. As the user, I want an Export backup button, so that I can download the database to keep a copy outside the NAS.
27. As the user, I want the export to leave out the OpenRouter key, the Postiz key and the SSH key, so that a backup file is safe to keep anywhere.
28. As the user, I want an Import backup button, so that I can move data from the Mac to the NAS or restore an older copy.
29. As the user, I want import to save a copy of the current database first, so that an import can be undone.
30. As the user, I want import to keep the keys already saved on this machine, so that restoring a backup doesn't break Postiz or the AI step.
31. As the user, I want import to refuse a file that isn't a short editor backup, so that I can't wipe my data by mistake.
32. As the user, I want the database never committed to git, so that my keys and private paths stay out of a public repo.
33. As the user, I want the demo seed skipped in the container, so that a fresh NAS database doesn't fill up with collectors pointing at folders that don't exist.
34. As the user, I want the container in the `Europe/London` timezone, so that collector schedules fire at the right local times.
35. As the user, I want FFmpeg and FFprobe in the image, so that thumbnails, stills and stages work on the NAS.
36. As the user, I want the image to be x86_64, so that it runs on my NAS without emulation.
37. As the user, I want my local development scripts to keep working as they do, so that Docker changes nothing about developing on the Mac.
38. As the user, I want a setup guide for the SMB share, the NAS mount, the first database copy and Tailscale, so that I can set up the NAS without guessing.
39. As the user, I want CI to start the built image and check it answers before pushing it, so that an image that can't start never reaches the NAS.

## Implementation Decisions

**Image**
- Multi-stage build. A Node 26 stage runs a clean install and the production build of the web app from source; the committed web build is ignored. A Python 3.14 slim stage installs the server's requirements, FFmpeg, an OpenSSH client (for the next spec) and timezone data, and copies in the built UI.
- One process: uvicorn without reload and with a single worker process, because the app assumes one server process (start-up recovery and the production queue rely on it).
- Platform `linux/amd64` only.
- The container runs as a non-root user. The data folder must be writable by that user; the setup guide says how.
- `TZ=Europe/London` is set in the image.
- A `.dockerignore` keeps out `.git`, virtual environments, `node_modules`, `*.db`, `production_output`, `.run`, `.scratch`, `designs`, `.env`, test caches and the committed web build.

**Serving the UI**
- The API server serves the built UI when a UI folder is configured (an environment variable set in the image, unset in development). API routes are registered first, so `/api/...` always wins.
- Any other path that isn't a file in the build returns the UI's `index.html`, so client-side routes survive a reload. Unknown `/api/...` paths still return the API's 404.
- In development nothing changes: no UI folder is set, and Vite keeps proxying `/api`.

**Configuration**
- The compose file sets `SHORT_EDITOR_DB` to the database in the data folder and `SHORT_EDITOR_OUTPUT` to the output folder in the data folder. Both variables exist today.
- New variables: the UI folder; a switch that turns off the demo seed (off in the image, on by default in development); the cache folder; the backups folder. Each defaults to something next to the database, so development needs no new setup.
- The compose file mounts two things: the NAS data folder at `/data`, and the NAS's mount of the Mac share at `/Volumes/Data`. The share mount uses propagation that lets the container see the share appear and disappear while it runs.
- The compose file publishes port 8000, restarts the container unless stopped, and uses the `latest` tag.

**Start-up backup**
- Before the database is opened, if it exists, it is copied into the backups folder as `short_editor-<date>-<image sha>.db`. Only the newest 10 automatic backups are kept. The image sha comes from a build argument baked into the image; development uses `dev`.
- The date part is a timestamp with microseconds, not just the day, so several starts on one day do not overwrite each other. This is a deliberate deviation from the day-only name in the user stories.
- The copy uses SQLite's online backup so it is consistent.

**Backup export and import**
- A new settings area with two endpoints. Export returns a consistent copy of the database as a download, with every secret setting removed (the OpenRouter key, the Postiz key, and any stored SSH key from the next spec). Production logs stay in; they are the card history.
- Import takes an uploaded file and checks it is an SQLite database with the app's tables before touching anything. It then makes a backup of the current database (named as an import backup, not counted in the 10 automatic ones), copies the secret settings from the current database into the imported one, swaps it in, and restarts the app's state so the new data is used without a container restart.
- Import is refused while a card is running.
- The list of secret setting keys lives in one place, used by both export and import.

**Thumbnails and stills cache**
- Card thumbnails, batch thumbnails and stills are read through one cache in the cache folder. The cache key is the clip's path, size and modified time, plus whatever already makes a still unique (the frame time). A changed clip gives a new key.
- Stills are no longer cached next to the clips on the share; the old next-to-clip files are left alone.
- When the clip can't be read (missing, share offline), a cached image is returned if any exists for that path; otherwise a placeholder image with a short "Clip not available" message, with a status that tells the UI not to cache it.
- Old cache files are trimmed by age when the cache grows past a size limit.

**Seeding**
- The demo seed runs only when the seed switch is on. Pipeline seeding of the first pipeline stays as it is.

**CI**
- `checks.yml` becomes reusable (called by the Docker workflow) as well as running on pull requests. It takes inputs for which suites to run and a pytest filter. The existing `full` marker is untouched.
- A new Docker workflow runs on pushes to `master`, on `v*` tags and by hand. By hand, the user picks the checks: all, web, server, none, or server with a pytest `-k` filter. On a push, checks are skipped only when the head commit message contains `[skip tests]`.
- The build job needs the checks job (or runs when checks were skipped on purpose). It logs in to GHCR with the workflow token, builds with layer caching, starts the image and smoke-tests it (the UI at `/`, one `/api` call, `ffmpeg -version` and `ssh -V` inside), then pushes the tags.
- The package is made public once by hand; the setup guide says how.

**Setup guide**
- A short guide in the repo's docs covering: sharing `/Volumes/Data` from the Mac over SMB; mounting it on the NAS so it comes back after the Mac wakes; creating the data folder with the right owner; copying the current database the first time; installing Tailscale on the NAS; the update command; going back to an earlier tag.

## Testing Decisions

- A good test drives the app the way a user or the NAS does and checks what comes out: HTTP responses, files in the data folder. It does not reach into private functions or check how many times something was called.
- **The app's HTTP API**, through `create_default_app()` with a temporary database and `TestClient`, as `test_main.py` does today, is the main seam. Tests cover:
  - with a UI folder set: `/` returns `index.html`, a client route returns `index.html`, a built asset returns itself, `/api/...` still answers, an unknown `/api/...` path returns 404;
  - with no UI folder set: behaviour is as today;
  - start-up backup: a backup file appears per start, named with the sha, and only 10 are kept;
  - export: the download opens as a database, has the data, and has no secret settings;
  - import: secrets from the current database survive, a pre-import copy exists, a non-database file and a database without the app's tables are refused, import is refused while a card runs, and the API shows the imported data straight away;
  - seed switch off: a fresh database has no demo collectors;
  - thumbnails and stills: the second request for the same clip doesn't run FFmpeg again (checked by the clip being removed after the first request and the image still coming back), a changed clip gives a new image, and an unreadable clip with nothing cached gives the placeholder.
- Tests needing FFmpeg use the existing `requires_ffmpeg` helper, as the thumbnail and stills tests do.
- **The built container** is checked by the smoke test in the Docker workflow, not by pytest.
- The CI choices (`[skip tests]`, the manual picker) are checked by running the workflow once with each choice. They have no unit tests.

## Out of Scope

- Running stages on the Mac over SSH, Mac-first routing and waiting for the Mac. These are the next spec.
- Moving clips onto the NAS.
- Exposing the app to the internet, a reverse proxy, HTTPS, or logging in to the app.
- ARM images.
- Committing the database or any backup to git.
- Automatic updates on the NAS (for example Watchtower).
- Changing the development scripts.

## Further Notes

- The untracked empty `short_editor.db` at the repo root is left alone; the user can delete it.
- The push trigger that issue #97 gave `checks.yml` was removed on purpose. `checks.yml` now runs on pull requests and when the Docker workflow calls it, so a push to `master` runs the checks only through the Docker workflow, which gates the build on them.
- Containers often can't resolve `.local` names; anything that needs to reach the Mac uses a LAN IP or Tailscale address.
- Postiz has a LAN URL setting today. From the NAS, the LAN URL should still be right, but the setup guide reminds the user to press Test in Settings after the move.
