# Export records: post IDs, kind, and replace links

Status: resolved
Blocked by: none

## What to build

Export records gain these fields: the post ID per channel, the ID of the record a replace replaced, a kind (`post`, `replace` or `upload`), and for a replace the state of each post (replaced or not). The schema change is additive; old rows read as kind `post` with no post IDs. Each replace adds a new record linked to the one it replaced. The lookup for "the newest record of this card or folder" still decides what happens. The Output tab shows the kind, and for a replace it shows the old and new media IDs.

## Acceptance criteria

- [ ] An existing database upgrades without losing rows; old rows read as kind `post` with no post IDs.
- [ ] A new record stores the post IDs per channel.
- [ ] A replace creates a new record linked to the record it replaced.
- [ ] A chain of replaces always finds the newest record.
- [ ] The Output tab shows the kind, and shows old and new media IDs for a replace.

## Blocked by

None.

## Comments

## Answer

Done in b431e4c on integrate/card-stage-settings: post IDs, kind, replace links on export records (additive schema), GET /api/production/passes/:id/export, ExportMeta on the Output aside. Tests: test_exports.py and test_postiz_export.py, 46 passing. Known failing web test (not caused by this ticket): review.test.tsx "lets the user play, approve or run again" expects "46.2 MB"; formatMegabytes is decimal and was not changed by b431e4c.
