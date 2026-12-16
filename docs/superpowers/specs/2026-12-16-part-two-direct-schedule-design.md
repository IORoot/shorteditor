# Part 2 onward: schedule on the calendar, not a second pipeline

## Problem

A split video's parts 2 onward are sent to a separate "overflow" Postiz pipeline. That pipeline's queue is its own, so a part 2 lands in the next free slot of the overflow pipeline, not right after its part 1. Parts from later videos then slot into the wrong places.

## Design

- Part 1 and unsplit clips: unchanged. They queue on the main pipeline and take its next free slot.
- Part 2 onward: no pipeline. The post is created directly at a fixed time, which is part 1's publish time plus a gap.
- The gap is `part_gap_minutes`, default 2, set in the Post-iz export stage.
- Part 2 reads part 1's publish time from Postiz. Parts run one at a time within a split, so part 1's export has finished by the time part 2 reaches it.
- Part 2 follows part 1's post type. A draft part 1 gives a draft part 2.
- Part 2 uses the main pipeline's channels. `overflow_caption` still sets its text. `overflow_approval` is still set per card.
- If part 1's computed time has already passed, part 2 is posted at the current time, and the card log says so.
- If part 1 was not queued (upload only, or no record), part 2 blocks with a message. Nothing is sent.
- Removed: `overflow_pipeline_id`, `overflow_channels`, `overflow_post_type`. Saved values are ignored.
- Replacing a part's video uses the existing replace path, which works on any post group.

## Postiz calls

- New `PostizClient.schedule(post_type, when, caption, media, channels)`: `POST /public/v1/posts` with `{type, date, shortLink, tags, posts}`. The `posts` shape matches the existing pipeline enqueue.
- The post group is read back from `GET /public/v1/posts` by the created post ids when the create response does not include it.
- Part 1's publish time is read from `GET /public/v1/posts/group/{group}`.

## Not changed

- Deleting a card still leaves its posts in Postiz. Standing rule: the app never deletes Postiz posts.

## Open verification

The create endpoint and its response shape come from the Postiz public API as documented elsewhere. Confirm them on the NAS with a throwaway draft before relying on them.
