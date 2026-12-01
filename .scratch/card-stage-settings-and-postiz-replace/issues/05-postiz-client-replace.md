# Postiz client: group lookup and media replace

Status: resolved
Blocked by: none

## What to build

Three things in the Postiz client. Enqueue reads the new `posts` field from the response; a response without it is still accepted, for older servers. A new group lookup calls `GET /public/v1/posts/group/:group` and returns the main posts with state, date, channel and image. A new replace call sends `PUT /public/v1/posts/:id/attachments` with the one new video. A 404 meaning "posts gone" is kept separate from a 404 for a route that doesn't exist on an older server, which means "Postiz needs updating". A 400 from the replace call is a refusal. A write with no readable answer stays `PostizUnclear`.

The fork changes are already made (commits 2eedf93c and 6ec2906f in IORoot/postiz-app); this ticket is the app side only.

## Acceptance criteria

- [ ] Enqueue returns the post IDs per channel when the response has them, and still works when it doesn't.
- [ ] The group lookup returns main posts only, with state, date, channel and image.
- [ ] A 404 for an unknown group is reported as "posts gone".
- [ ] A 404 for a missing route is reported as "Postiz needs updating", not as posts gone.
- [ ] The replace call sends the media ID and path and returns the post ID.
- [ ] A 400 from the replace is reported as a refusal that names the reason.
- [ ] A write with no readable answer is PostizUnclear.

## Blocked by

None.

## Comments

## Answer

Done in 2cd4b16 on integrate/card-stage-settings: enqueue returns post IDs when present; group lookup skips comments (parentPostId, same field the fork uses); replace call; PostizPostsGone, PostizNeedsUpdate and PostizRefusal. Tests: test_postiz_client.py (33) and test_postiz_export.py together 61 passing.
