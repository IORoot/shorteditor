# Issue tracker: ask each time (local Markdown or GitHub)

Specs always go in `docs/superpowers/specs/<YYYY-MM-DD-feature-slug>-design.md`, never in the tracker, and need no question. Tickets can live in two places. Do not pick one by default. Every time a skill needs to publish tickets, ask the user which to use: **local** (markdown files in `.scratch/`) or **GitHub** (issues on `IORoot/shorteditor`). Wait for the answer before writing anything.

## Local Markdown

Files live in `.scratch/`.

- One feature per directory: `.scratch/<feature-slug>/`
- The spec is not stored here. It lives in `docs/superpowers/specs/<YYYY-MM-DD-feature-slug>-design.md`
- Implementation tickets are one file per ticket at `.scratch/<feature-slug>/issues/<NN>-<slug>.md`, numbered from `01`, never a single combined tickets file
- Triage state is recorded as a `Status:` line near the top of each ticket file (see `triage-labels.md` for the role strings)
- Comments and conversation history append to the bottom of the file under a `## Comments` heading

## GitHub

Issues go to `IORoot/shorteditor` via the `gh` CLI. The repo is **public**, so do not put private details in an issue body: no local file paths, no personal data, no machine-specific locations.

- One issue per ticket, created in dependency order (blockers first) so each "Blocked by" can reference a real issue number
- Blocking is recorded as a `## Blocked by` section listing `#NN` references, since the repo has no native blocking relationship in use
- Apply the `ready-for-agent` label (it exists in the repo)
- Titles use a prefix that matches the feature, for example `Repost: ...`
- Comments go in the issue thread, not in a local file

## When a skill says "publish to the issue tracker"

Ask the user: local or GitHub. Then:

- **Local:** create the file under `.scratch/<feature-slug>/` (creating the directory if needed).
- **GitHub:** create the issue with `gh issue create --repo IORoot/shorteditor`.

## When a skill says "fetch the relevant ticket"

- **Local:** read the file at the referenced path. The user will normally pass the path.
- **GitHub:** run `gh issue view <number> --repo IORoot/shorteditor`. The user will normally pass the issue number or URL.

## Wayfinding operations (local only)

Used by `/wayfinder`. These operations are defined only for local files, so `/wayfinder` always uses the local tracker, and does not ask.

- **Map**: `.scratch/<effort>/map.md` (the Notes / Decisions-so-far / Fog body).
- **Child ticket**: `.scratch/<effort>/issues/NN-<slug>.md`, numbered from `01`, with the question in the body. A `Type:` line records the ticket type (`research`/`prototype`/`grilling`/`task`); a `Status:` line records `claimed`/`resolved`.
- **Blocking**: a `Blocked by: NN, NN` line near the top. A ticket is unblocked when every file it lists is `resolved`.
- **Frontier**: scan `.scratch/<effort>/issues/` for files that are open, unblocked, and unclaimed; first by number wins.
- **Claim**: set `Status: claimed` and save before any work.
- **Resolve**: append the answer under an `## Answer` heading, set `Status: resolved`, then append a context pointer (gist + link) to the map's Decisions-so-far in `map.md`.
