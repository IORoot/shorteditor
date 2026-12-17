# Series redesign Implementation Plan

> **How to run this plan:** one task at a time, in order. For each task, a fresh worker subagent does the task, then a second, fresh subagent checks it against the task's tests, the spec and `CODING_STANDARDS.md`. Only then does the next task start. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the Collectors, Pipeline and Production tabs with series (Gather, Make, Post), an Output page, a pipeline library, destinations and a template editor. Nothing v1.0.0 can do may be lost.

**Spec:** `docs/superpowers/specs/2026-12-13-series-redesign-design.md`. The design is the Doop prototype "Studio – one design". Where the two differ, the spec wins.

**Architecture:** A new server package, `series`, owns the series record and composes today's collector, watching batch and pipeline. It reaches them only through contracts in `shared/`, because the architecture test forbids one package importing another. `main.py` wires the real collection, production and pipeline objects into those contracts. A second new package, `templates`, owns the template library, and a new built-in production stage, `template`, renders it. In the web app, the reused components move into `shared/` first, then the new feature areas (`series`, `output`, `pipelines`, `templates`) are built on them, and the old tabs are removed last.

**Tech stack:** Python 3.14, FastAPI, pydantic v2, SQLite, FFmpeg. React 19, TypeScript, Tailwind 4, daisyUI 5, Vitest. One new dependency: Pillow, to draw template text, because the installed FFmpeg has no text filter.

**Order:** server phases 1–4 keep the old web app working, because old endpoints stay. Phase 5 builds the new web app beside the old tabs and switches over in its last task. The app runs and all tests pass after every task.

## Global Constraints

- **Architecture:** `collection`, `production`, `pipeline`, `series`, `templates` and `settings` import only themselves and `shared`. Add `series` and `templates` to `STAGES` in `tests/test_architecture.py` in Task 2. Stage files in `production/stages/` import only `stage_api.py`, `pieces.py` and their own folder. In the web app, each top-level folder imports only itself and `shared/` (`architecture.test.ts`).
- **Words:** use the terms in `GLOSSARY.md`. Internally a card stays a card and a batch a batch; the interface says *video* and never shows *batch*, *pass* or *watch*.
- **Data safety:** no task deletes or moves a user's file except through today's paths: collector moves and undo, card delete, and the new "Also delete its output folders", which uses card delete.
- **Postiz:** no test calls the real Postiz. Replace and repost always ask first, as today.
- **Tests:** write each test to fail first. Use essential tests by default, and mark slow ones (real FFmpeg, migration) `@pytest.mark.full` or `{ tags: ['full'] }`.
  - Server: `cd app/server && .venv/bin/pytest -q` (add `--full` for everything).
  - Web: `cd app/web && npm run typecheck && npm test`.
- **Old databases:** every schema change must apply to an old database. Extend `tests/production/test_old_database.py` or add the equivalent.
- **Commits:** one commit per task, with a message ending in `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. No folder becomes two videos. A folder that two series could both take is refused when a series is saved, and the watch's list of folders already handled is never cleared by a series change.
2. Migration pairs each collector with the right batch. All six real collectors write into the same folder that all six batches watch, so pairing by folder is wrong. Pairing is by sample folder name against the batch's pattern.
3. Destinations are keyed by destination id everywhere a card stores something about one: settings edited for one video, export records, replace, repost and roll back.
4. Remake all videos, approve and repost never replace a Postiz post without a confirm in the request.
5. A cut made before this change can still be rolled back after the source-repost feature is removed.

---

## Phase 0: Words and contracts

### Task 1: Glossary and ADRs

**Files:** `GLOSSARY.md`; create `docs/adr/0001-series-composes-collector-batch-pipeline.md` and `docs/adr/0002-exports-are-series-destinations.md`.

- [ ] Add these terms to the glossary, with the spec's definitions:
  - Series; Gather, Make, Post; Destination;
  - Linked pipeline and own steps; Template and template layer; In Postiz.
- [ ] Widen "Pipeline" to mean a library pipeline that series use, and rename "Output (tab)" to Output page.
- [ ] Write `.scratch/series-redesign/parity.md`: every v1.0.0 control and behaviour from the audit (collectors, schedule, filters, transfer plan, run history and undo, pipelines, batches and watches, bulk actions, views, review page, trims, cuts, repost, Postiz settings, Settings), each with the plan task that must cover it and, for now, an empty test column. Each later task fills in the tests it adds.
- [ ] Write ADR 0001: a series composes today's records rather than replacing them, and why. Write ADR 0002: exports move out of pipelines into destinations, keyed by destination id.
- [ ] Commit "Glossary, ADRs and parity table for series".

### Task 2: Shared contracts for series and templates

**Files:**
- Create `app/server/collector_server/shared/series.py` and `shared/templates.py`.
- Modify `tests/test_architecture.py`.
- Test: `tests/shared/test_series_contract.py`.

**Interfaces (Protocols and CamelModels):**
- `GatherPort`:
  - collector create, update, read, set active, run now, dry run, undo run, run history;
  - `folder_pattern(collector_id) -> str`: the regex worked out from the folder name template;
  - `sample_folder_names(collector_id, count) -> list[str]`;
  - `on_run_finished(callback: Callable[[int, list[str]], None])`: collector id, and the folders the run made.
- `MakingPort`:
  - watching batch create, update and read;
  - `add_folders_now(batch_id, folders)`;
  - batch actions, `remake_impact(batch_id) -> RemakeImpact(cards, queued_posts)`;
  - `health_facts(batch_id) -> HealthFacts`.
- `LibraryPort`: pipeline read and create, `users` (now lists series), and enabled state.
- `TemplateSource` (`shared/templates.py`): `get_template(id) -> TemplateRef | None`, and an image path by id.

Steps:
- [ ] Write failing tests that check each protocol's shape against a small fake, as `test_pipeline_contract.py` does.
- [ ] Implement the protocols and models. Add `series` and `templates` to `STAGES` in the architecture test.
- [ ] Run `tests/shared tests/test_architecture.py`. Expect PASS. Commit "Shared contracts for series and templates".

## Phase 1: Series on the server

### Task 3: Series record and repository

**Files:** create `series/__init__.py`, `series/models.py`, `series/schema.py`, `series/repository.py`. Test: `tests/series/test_repository.py`.

- [ ] Table `series` with:
  - `id`, `name`, `shape`;
  - `mode` (`sort` | `folders`), `collector_id` (null in folders mode), `batch_id`;
  - `pipeline_id` (null when the series has its own steps);
  - `destinations` (JSON list of `{id, type, settings}`), `active`, `deleted_at`, `created_at`.
- [ ] Add a `series_meta` table for one-off markers, such as the migration's.
- [ ] Write failing tests: round trip; deleted series hidden from the list but readable by id; destination ids are unique and stable across saves. Then implement. Commit "Series record".

### Task 4: What collection gives a series

**Files:**
- Modify `collection/token_template.py` (add `FolderTemplate.pattern(group_by, suffix) -> str`), `collection/scheduler.py` and `collection/run_service.py` (run-finished callback).
- Create `collection/series_port.py`, which implements `GatherPort` from `CollectorService`, `RunService` and `Scheduler`.
- Test: `tests/collection/test_series_port.py`.

Failing tests:
- [ ] The pattern made from `{date:YYYY-MM-DD}_{weekday}-class` matches `2026-12-12_Sat-class` and not `2026-12-12_Sat-coach`.
- [ ] `youth-random` with the numbering suffix matches `youth-random-5`.
- [ ] Sample names honour weekday filters: Coach Saturdays only gives Saturdays.
- [ ] After a run that moves clips into two folders, the callback receives exactly those two folder paths, taken from the move records. A dry run and a run that moved nothing do not call it.

Then:
- [ ] Implement. Run `tests/collection`. Commit "Collection port for series".

### Task 5: What production gives a series

**Files:**
- Create `production/series_port.py`, which implements `MakingPort` from `ProductionService` and `BatchWatch`.
- Modify `production/service.py`: add `remake_impact`, and a confirm on `run_again`.
- Test: `tests/production/test_series_port.py`.

Failing tests:
- [ ] `add_folders_now` makes cards at once, with no settle wait (through `check(add_now=…)`), and never twice for one folder.
- [ ] `run_again` without confirm is refused when it would replace queued posts, and the refusal gives the card and post counts.
- [ ] `health_facts` reports:
  - blocked, held-for-approval, held-to-start and failed cards;
  - the watch's last error;
  - that the pipeline is switched off.

Then:
- [ ] Implement. Update callers of `run_again` (API, tests) to pass confirm. Commit "Production port for series".

### Task 6: Series service and API

**Files:** create `series/service.py`, `series/api.py`, `series/overlap.py`, and modify `main.py` (wiring). Tests: `tests/series/test_api.py`, which uses TestClient with real collection and production on a temporary database, as `tests/production/test_api.py` does.

Endpoints under `/api/series`:
- list, read, create, update;
- delete (`deleteOutputFolders` flag), undo delete, duplicate;
- `active`, `check`, `dry-run`, `gather`;
- `actions` (pause, resume, stop), `remake` (with confirm).

Failing tests:
- [ ] Creating a series in sort mode makes a collector and a watching batch whose pattern is the collector's folder pattern.
- [ ] Creating a series in folders mode makes the batch with the user's pattern, and supports "Ignore subfolders".
- [ ] Each part is validated with today's rules, and the refusal names the field.
- [ ] On and off switch the collector, its schedule or auto-collect, and the batch's watching together.
- [ ] Saving is refused when this series' sample names match another series' pattern, or when a folder in the shared folder matches both. The refusal names the other series.
- [ ] Duplicate returns a draft that is switched off, has no folder name, and is not saved.
- [ ] Delete hides the series, keeps its cards, and leaves files on disk. Undo restores it. Delete with `deleteOutputFolders` removes them, using card delete.
- [ ] Remake without confirm is refused with counts.
- [ ] Health is "Pipeline off" when the linked pipeline is switched off, and shows the collector's status note (such as an unreachable source) and the watch's last error.
- [ ] The card list gives each card its series id and name and an "In Postiz" flag (true when a successful export record exists).

Then:
- [ ] Implement `overlap.py` as one function that both save and duplicate call. Commit "Series service and API".

### Task 7: Folders reach their series

**Files:** modify `main.py` and `series/service.py`. Test: `tests/series/test_folders.py` (marked `full`; real files in a temp folder).

Failing tests:
- [ ] Two series share one drop folder. A Gather now on series A makes cards only in A, at once.
- [ ] A matching folder made by hand becomes a card of the right series after it settles.
- [ ] A folder made by A's collector is never also taken by B.

Then:
- [ ] Wire `GatherPort.on_run_finished` to the owning series, which calls `MakingPort.add_folders_now`. Commit "Collected folders become videos at once".

## Phase 2: Make and Post on the server

### Task 8: Destinations, part 1: exports leave pipelines

**Files:**
- Modify `production/catalog.py`: the order check refuses export stages, behind a flag that stays off until the migration (Task 13) has run.
- Modify `production/runner.py`: plan the Make steps, then one export step per destination, from a `DestinationsSource` passed in by wiring.
- Tests: `tests/production/test_destinations.py`.

Failing tests:
- [ ] A batch that belongs to no series (every batch, until the migration runs) plans exactly as today, including the Post-iz steps in its pipeline.
- [ ] A card of a series with no destinations ends at Render, and its output is kept.
- [ ] One Postiz destination posts as today.
- [ ] Two destinations run in their order.
- [ ] Approval mode "Ask me first" still holds the card before its export.
- [ ] Start points and "Run from here" indices for Make steps are unchanged.

Then:
- [ ] Implement. Commit "Exports come from series destinations".

### Task 9: Destinations, part 2: keyed by destination id

**Files:** modify `production/service.py` (per-card stage settings), `production/export_repository.py` (add a `destination_id` column), `production/stages/postiz_export.py`, `production/runner.py`, and the review API models. Tests: extend `tests/production/test_card_stage_settings.py`, `test_exports.py` and `test_postiz_export.py`.

Failing tests:
- [ ] Two Postiz destinations on one card keep separate caption edits, separate export records, and separate replace and repost.
- [ ] Rolling back acts on each destination's own posts.
- [ ] A card with old records (no destination id) still reposts.

Then:
- [ ] Implement. Old rows get the id when Task 12 migrates them. Until then a missing id means the card's only Postiz destination. Commit "Destinations keyed by id".

### Task 10: Linked pipelines, own steps and the library

**Files:** modify `series/service.py`, `series/api.py`, `pipeline/service.py` and `pipeline/api.py` (update takes `choice: change_all | copy_for_series`), and `production/pipeline_usage.py` (users are series). Tests: `tests/series/test_make.py`, plus extend `tests/pipeline/test_api.py`.

Failing tests:
- [ ] Use links a series to a pipeline.
- [ ] Copy stores the steps as the batch's own steps (pipeline id null).
- [ ] Save to the library creates a pipeline from own steps and links the series to it.
- [ ] Updating a pipeline used by two series without a choice is refused, and the refusal lists both series.
- [ ] `change_all` updates it; `copy_for_series` gives one series its own steps and leaves the pipeline as it was.
- [ ] Deleting a pipeline used by a series is refused.
- [ ] A new pipeline starts from the standard steps, with no export step.
- [ ] A new, empty install gets one working pipeline and no series.

Then:
- [ ] Implement. Commit "Pipeline library for series".

### Task 11: Remove the two hidden server features

**Files:** modify `production/models.py` (drop `RerunFrom.source`, `RunCard.pipeline_id` and `RunAgain.pipeline_id`), `production/api.py` (drop `GET /passes/{id}/sources`), `production/service.py`, the repost match in the review code, and `web/src/production/lib/api.ts` (drop `sourceChoices` and the `source` argument). Tests: update `test_rerun_from.py`, `test_api.py` and `ReviewRoute` tests.

Failing tests:
- [ ] Those fields are refused as unknown.
- [ ] Rolling back to a cut made before this change still restores its trims.

Then:
- [ ] Implement. Commit "Remove repost-from-one-source and run-on-another-pipeline".

### Task 12: "Let me pick" on Limit length

**Files:** modify `production/stages/limit_length.py`, `production/service.py` (resolve with picks for this choice), and the review API model. Test: extend `tests/production/test_limit_and_join.py`.

Failing tests:
- [ ] A card over the limit offers three choices.
- [ ] Resolving "Let me pick" with picks keeps only those clips, in pipeline order, and then applies the limit.
- [ ] Picks that are still too long are refused, with the length given.

Then:
- [ ] Implement. Commit "Let me pick for an over-length video".

## Phase 3: Migration

### Task 13: Upgrade a v1.0.0 database to series

**Files:** create `series/migration.py`, and modify `main.py` (run before the loops start). Tests: `tests/series/test_migration.py` (marked `full`), with a fixture builder `tests/series/v1_database.py`.

- [ ] The fixture builder writes a v1.0.0-shaped database with today's schema code. It must not copy the user's real database, which holds private Postiz data. It contains:
  - six collectors writing into one shared folder, with the real folder templates, weekday filters and copy/move;
  - six watching batches on that folder, with the real patterns;
  - six pipelines, each ending with a Post-iz step;
  - cards with trims, cut versions, own stage settings and export records.
- [ ] Failing tests:
  - a file copy of the database exists beside it;
  - each collector pairs with the right batch (Saturday coach with `…Sat-coach$`, and so on);
  - six series, each linked to its pipeline, with Post-iz steps moved into destinations with the same settings;
  - card, cut and export ids are unchanged, and export rows carry the new destination id;
  - per-card Post-iz settings are re-keyed to the destination;
  - an unpaired collector or batch becomes a series that is switched off, with a Needs you item;
  - if two batches share a pipeline whose Post-iz settings differ, they get copies;
  - a collector with no batch becomes a switched-off *sort* series; a batch made from one folder becomes a *folders* series with Ignore subfolders on;
  - running the migration twice changes nothing;
  - after migration, a repost on a migrated card finds its posts (with a fake Postiz).
- [ ] Implement in one transaction. Turn on the export-stage refusal from Task 8 once the migration marker is set. Commit "Migrate collectors, batches and pipelines to series".

## Phase 4: Templates on the server

### Task 14: Template library

**Files:** create `templates/` (models, schema, repository, service, api), and modify `main.py`. Tests: `tests/templates/test_api.py`.

- [ ] Model each layer with:
  - `kind` (text | image | logo | box), `anchor` (one of nine), `x`, `y`, `w`, `h` (fractions of the frame);
  - `timing` (`whole` | `first` | `last`, plus `seconds`);
  - `style` (font size, colour, box colour, opacity), `text` (with tags), `image_id`, `hidden`.
- [ ] Images upload to a folder beside the database. Only PNG and JPEG, at most 10 MB, are accepted.
- [ ] Failing tests:
  - create, edit, reorder, delete;
  - an upload is stored and returned by id;
  - a bad layer is refused with the field named;
  - `users` lists the series whose Make steps use the template.
- [ ] Implement. Commit "Template library".

### Task 15: The Template stage

**Files:**
- Create `production/stages/template.py` and `production/stages/template_layers.py` (rasterise layers with Pillow and a bundled font; the font file goes in the same folder).
- Modify `production/builtin.py` (place it after Join, before Render, and add it to the add-step library), `production/stage_api.py` (the context gives `TemplateSource`) and `requirements.txt` (Pillow).
- Tests: `tests/production/test_template_stage.py` (marked `full`, real FFmpeg, with the generated test clips from the join-fit tests).

Settings: `template_id` (or none), and `text` overrides per layer id, hidden, set per card.

Failing tests:
- [ ] A box layer pinned bottom-left shows its colour at that corner, at 1080×1920 and at 1080×1080.
- [ ] A "first 2 seconds" layer is present at 1 s and absent at 3 s.
- [ ] Text with `{{name}}` draws the card's name (pixel difference against a no-text render).
- [ ] A tag taken from a named part of the folder pattern (for example `{{weekday}}`) draws that part of the folder name.
- [ ] A per-card text override replaces it.
- [ ] No template passes the video through unchanged.
- [ ] Run from Template is a valid start point.
- [ ] Render's size limit includes the overlay.

Then:
- [ ] Implement: one FFmpeg overlay pass with `enable='between(t,a,b)'` per layer. Commit "Template stage".

### Task 16: Template preview

**Files:** `templates/api.py` (`POST /api/templates/{id}/preview?shape=9:16|1:1`), reusing `template_layers.py` through `TemplateSource`. Test: extend `tests/templates/test_api.py`.

- [ ] Failing test: the preview returns a PNG of the frame size, with layers where the template puts them.
- [ ] Implement. Commit "Template preview".

## Phase 5: Web app

Each web task adds tests at the whole-app level, against a fake server (prior art: `Production.integration.test.tsx`), and moves or keeps component tests with their components.

### Task 17: Move reused components into `shared/`

**Files:** move these, unchanged, into `app/web/src/shared/components/`:
- from `collection/features`: filters, schedule, folder previews, plan dialog, run history;
- from `pipeline/features/edit`: step column, stage library dialog, checks panel;
- from `production/features`: review components (clip segments, render timeline, cut versions, repost panel, replace confirm, blocked choices, stage settings modal, pass console, video player), action bar, board, grid and list views, ghost card.

Update the imports. Their tests move with them.

- [ ] Run `npm run typecheck && npm test`. Expect PASS with no behaviour change. Commit "Move reused components into shared".

### Task 18: Shell, sidebar and addresses

**Files:**
- Create `web/src/series/` (API client and types for `/api/series`), and the new shell in `shared/components/shell/`.
- Modify `shared/lib/route.ts`.
- Addresses: `#/series`, `#/series/:id[/gather|make|post]`, `#/output`, `#/videos/:id[/trim]`, `#/pipelines[/:id]`, `#/templates[/:id]`, `#/settings`. `#/production/cards/:id` redirects to `#/videos/:id`.

The new shell sits behind a `?new` switch until Task 29.

Failing tests:
- [ ] The sidebar shows Series, Output (with the Needs you count), Pipelines, Templates and Settings, and the backend status.
- [ ] Back and forward work.
- [ ] An old card link opens the video page.

Then:
- [ ] Implement. Commit "New shell and addresses".

### Task 19: Series page (home)

Failing tests:
- [ ] Needs you lists blocked, approval, start-by-hand, failed, offline-source, Pipeline-off and unpaired-after-upgrade items, each with its one button.
- [ ] The grid card shows the On switch, shape, health and Gather/Make/Post summaries, and its "⋯" menu has every action.
- [ ] The empty first-run page appears when there are no series.
- [ ] Delete shows the dialog with the unticked folders box, then the Undo notice.

Then:
- [ ] Implement in `web/src/series/`. Commit "Series page".

### Task 20: A series: the bar, history and Gather

Failing tests:
- [ ] The Gather/Make/Post bar opens and closes stages.
- [ ] Videos and run history are shown, with outcome, trigger, details listing files left in place, a running state and Undo.
- [ ] Gather now shows the plan and moves nothing until confirmed. Dry run changes nothing.
- [ ] Gather in both modes covers:
  - source on this computer or SSH;
  - when clips arrive, on a schedule or by hand (with next run);
  - filter groups and every rule type;
  - group, transfer, folder name tokens and preview with numbering, folder date;
  - start automatically or by hand, Run on, output folder and video folder name;
  - in folders mode: pattern presets, Ignore subfolders, watching options, folders already there, folders found with their states.
- [ ] Save refused for an overlap shows the other series' name.
- [ ] Settling folders show Process now.

Then:
- [ ] Implement. Commit "Series page and Gather".

### Task 21: Make

Failing tests:
- [ ] The chooser lists enabled pipelines with steps and users. Use, Copy and Build new send the right requests.
- [ ] The strip shows Linked or Own copy.
- [ ] Saving a shared pipeline shows the Change all / Copy dialog and sends the choice.
- [ ] Save to the library works.
- [ ] Every step's settings show (including Review by hand, Apply my trims, FFmpeg command and Template), and reorder, on/off, remove, add step and checks work.

Then:
- [ ] Implement, reusing the shared step components. Commit "Make: pipeline library in a series".

### Task 22: Post

Failing tests:
- [ ] The destination list supports none, one or two destinations. Add destination offers Postiz.
- [ ] Every Postiz setting is there, including each channel's options, and the caption preview fills in tags.
- [ ] The output folder is always shown.

Then:
- [ ] Implement. Commit "Post: destinations".

### Task 23: New series and Duplicate

Failing tests:
- [ ] Gather, Make and Post steps, with Back and Next.
- [ ] "Start from" copies another series.
- [ ] Nothing is saved before "Turn on series".
- [ ] A duplicate opens switched off, with an empty folder name, and cannot be saved until that name does not overlap.

Then:
- [ ] Implement. Commit "New series flow".

### Task 24: Pipelines page

Failing tests:
- [ ] The list shows every column.
- [ ] Switch off shows its impact dialog.
- [ ] Delete of a used pipeline shows the refusal.
- [ ] The editor has name, description, steps, checks, used by and recent videos, with Duplicate and Delete.

Then:
- [ ] Implement. Commit "Pipelines page".

### Task 25: Output page

Failing tests:
- [ ] Tabs, series filter and folder search filter the list.
- [ ] List, Grid and Board views, remembered.
- [ ] Choosing videos, Select all and Select none; Pause, Resume, Start, Stop, Run again, Clear output and Delete, with the outcome report.
- [ ] Delete confirm.
- [ ] Settling folders with Process now.
- [ ] "In Postiz".

Then:
- [ ] Implement. Commit "Output page".

### Task 26: A video

Failing tests:
- [ ] Player, steps, clips and logs by pass.
- [ ] Step settings for this video, with changed fields, reset, Run from here and "pipeline changed".
- [ ] Step details.
- [ ] AI cut versions: choose and send again (one or all).
- [ ] Output details: download, size, format, media ID copy.
- [ ] Earlier cuts with roll back.
- [ ] Each state:
  - approve with caption for this video;
  - pick clips;
  - too long with three choices and the link to the series' limit;
  - failed with Clear output and Run again;
  - waiting to start with Start.
- [ ] Template text for this video, and Run from Template.
- [ ] Remake confirm when a video's run would replace posts.

Then:
- [ ] Implement. Commit "Video page".

### Task 27: Trim and repost

Failing tests:
- [ ] Clip list with AI cut, Your cut or Not used.
- [ ] Points typed and nudged.
- [ ] Add, remove and reset a part, and reset a clip.
- [ ] Timeline drag and zoom; the preview follows the point.
- [ ] Cmd/Ctrl+Z and Shift+Cmd/Ctrl+Z, with a drag as one step.
- [ ] Save, and Save, re-render and repost with the replace confirm.
- [ ] Locked while running, and the no-Apply-my-trims note.

Then:
- [ ] Implement on the shared trim components. Commit "Trim screen".

### Task 28: Templates page and editor

Failing tests:
- [ ] The list with previews and users.
- [ ] The editor can:
  - add each layer kind;
  - drag and resize, which updates the fractions;
  - set anchor, timing and style;
  - reorder, hide and delete;
  - upload an image;
  - switch the preview between 9:16 and 1:1 (from the preview endpoint).
- [ ] The Template step picks a template.

Then:
- [ ] Implement in `web/src/templates/`. Commit "Template editor".

### Task 29: Settings, phone layouts, switch over

Failing tests:
- [ ] The Settings page keeps:
  - Postiz: address, local address, key with Save, Test connection and Remove;
  - AI: key and model with Save and Remove.
- [ ] At 375 px wide, the Series page, Output and the approve screen fit and work.
- [ ] Without `?new`, the new shell is what opens.

Then:
- [ ] Remove the old tabs and every component no longer imported. Run the full suite (`npm test`, `pytest --full`). Commit "Switch to the new interface".

## Phase 6: Check nothing is lost

### Task 30: Parity table and a real run

- [ ] Check `.scratch/series-redesign/parity.md` (from Task 1). Every row must name a passing test. Any row without one is a bug: add the test.
- [ ] Copy the real database to a scratch folder. Start the server on the copy (`SHORT_EDITOR_DB`) with a fake Postiz address, and check that the six series appear correctly paired. Do not use the live database or the real Postiz.
- [ ] Open the app in the browser and walk through each prototype screen, noting anything that differs from the spec.
- [ ] Report the result to the user. Do not switch the live database over; the user does that.
