# Post-iz stage: replace the video on existing posts

Status: resolved
Blocked by: 05, 06

## What to build

When Post-iz runs for a card, it picks a path from the newest export record. Queued record: check every post first (state and publish time), refuse the whole replace if any can't be replaced, then upload the new video once, move it into the media folder, and replace each post. Same fingerprint as the newest record: log "Same video, nothing replaced" and pass the video through. Upload-only record: upload and record the new media ID. No record, or a failed or checked one: first post, as today. Unclear earlier record: Blocked with "check Postiz first", as today. If a replace fails partway, the card is Blocked with each channel's state, and the record keeps which posts were done so Try again only does the rest. Caption, channels, Postiz pipeline, mode and post type are not read on a replace. The old "Already posted" guard is removed.

## Acceptance criteria

- [ ] A queued card's rerun replaces the video on every post, in place, and records a linked replace.
- [ ] If any post is published or can't be replaced, nothing is sent and the card is Blocked naming the channel.
- [ ] The same video fingerprint logs "Same video, nothing replaced" and nothing is uploaded.
- [ ] A partial failure blocks the card, lists each channel's state, and Try again only does the remaining posts.
- [ ] An unclear answer blocks the card with "check Postiz first" and is not retried unchecked.
- [ ] An upload-only card uploads the new video and records its media ID.
- [ ] A record from before this feature (queue ID and group only) is replaceable through the group lookup.
- [ ] Gone posts block the card with Post as new and Skip available (wired in ticket 08).
- [ ] A too-old Postiz blocks the card with "Postiz needs updating".

## Blocked by

- 05 (Postiz client)
- 06 (export records)

## Comments

## Answer

Done in 46e994e on integrate/card-stage-settings: replace path, same-video check, partial-failure resume, upload-only record, pre-feature record via group lookup. Tests: 107 passing across postiz_export, rerun_from, exports, postiz_client.

Open: (1) a pre-feature record has no group; the code falls back to its queue ID, which is not a group, so the lookup 404s and the card blocks as posts gone. (2) A replace marked unclear, then Try again, takes the first-post path and could post a duplicate. (3) Try again after a partial failure re-uploads the video, so remaining posts get a new media ID. (4) An upload-only earlier record follows the current mode and may queue.

## Follow-up

Fixed: an unclear replace resumes as a replace on Try again (ba5cd19); upload-only records stay upload-only on rerun (ba5cd19); records sent before groups were saved find their group by searching Postiz for the same caption, on the record's channels, in QUEUE or DRAFT, between its created time and a year later, and replace only when exactly one group matches (5e0739f). Otherwise the card blocks with a note to replace by hand or Skip. Not changed in the fork, by decision. Still open: a partial-failure Try again re-uploads the video (accepted).
