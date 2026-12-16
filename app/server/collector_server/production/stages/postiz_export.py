from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import Field, field_validator

from collector_server.shared.camel_model import CamelModel

from ..pattern import compile_pattern
from ..pieces import VideoData
from ..postiz_client import ChannelPost, GroupPost, Media, PostizError, PostizNeedsUpdate, PostizPostsGone, PostizUnclear
from ..stage_api import POST_AS_NEW, POST_IT, SKIP, TRY_AGAIN, BlockedError, StageContext, StageError
_TAG = re.compile(r"\{\{\s*(\w+)\s*\}\}")
_BUILT_IN = ("name", "id", "date", "part", "parts")  # the run's own tags; a folder regex cannot reuse these names
# Matches the default collection folders, made from {date:YYYY-MM-DD}_{weekday}-class, such as 2026-11-20_Fri-class
DEFAULT_FOLDER_REGEX = r"(?P<session_date>\d{4}-\d{2}-\d{2})_(?P<weekday>[A-Za-z]+)-class"
_YOUTUBE_TITLE = 100


class ChannelChoice(CamelModel):
    id: str = Field(max_length=100)
    identifier: str = Field(max_length=50)  # the platform, for example instagram
    name: str = Field("", max_length=200)
    settings: dict = {}  # this channel's own options, over the platform's defaults


class PostizSettings(CamelModel):
    mode: Literal["upload_only", "upload_and_queue"] = Field("upload_and_queue", title="What to do", description="Upload only puts the video in your Postiz media library. Upload and queue also adds it to a Postiz pipeline.")
    folder_id: str | None = Field(None, max_length=100, title="Media folder", description="The Postiz media folder for the video. Empty uses the Postiz root.", json_schema_extra={"widget": "postiz_folder"})
    pipeline_id: str | None = Field(None, max_length=100, title="Postiz pipeline", description="The Postiz pipeline whose queue gets the post. Empty skips the queue.", json_schema_extra={"widget": "postiz_pipeline"})
    channels: list[ChannelChoice] = Field([], max_length=20, title="Channels", description="The channels come from the pipeline. Set each channel's options here.", json_schema_extra={"widget": "postiz_channels"})
    caption: str = Field("{{name}}", max_length=2000, title="Caption")
    source_pattern: str = Field(DEFAULT_FOLDER_REGEX, max_length=200, title="Folder regex", description="Matches the card's folder inside the scan folder, with / between folders. Each named part, such as (?P<session_date>\\d{4}-\\d{2}-\\d{2}), becomes a caption tag. Name and date are built in and cannot be used. The default matches the default collection folders, such as 2026-11-20_Fri-class.")
    approval: Literal["auto", "manual"] = Field("auto", title="Approval", description="Auto approves the card and posts as soon as it reaches this stage. Manual keeps the card in Review, and approving it posts.")
    post_type: Literal["schedule", "draft"] = Field("schedule", title="Post type", description="Schedule puts the post in the next free slot of the Postiz pipeline. Draft saves it for you to schedule in Postiz.")
    part_gap_minutes: int = Field(2, ge=0, le=1440, title="Part 2 gap (minutes)", description="Part 2 onward goes on the calendar this many minutes after part 1's time, not into a pipeline. Part 2 follows part 1's post type.")
    overflow_caption: str = Field("{{name}}", max_length=2000, title="Part 2 caption", description="The caption for part 2 onward. Uses the same tags as the caption.")
    overflow_approval: Literal["auto", "manual"] = Field("auto", title="Part 2 approval", description="Set separately for each part card. Auto posts a part as soon as it reaches this stage. Manual holds that part in Review until you approve it.")
    choice: str | None = Field(None, json_schema_extra={"hidden": True})  # set from the blocked card, not by hand
    caption_override: str | None = Field(None, max_length=2000, json_schema_extra={"hidden": True})  # the caption edited for one card

    @field_validator("source_pattern")
    @classmethod
    def _pattern_names_parts(cls, value: str) -> str:
        if not value:
            return value
        names = compile_pattern(value).groupindex
        if not names:
            raise ValueError("Name at least one part of the folder regex, such as (?P<class>[^/]+)$, so the caption can use it")
        for name in names:
            if name in _BUILT_IN:
                raise ValueError(f"{name} is built in. Pick another name for that part of the folder regex")
        return value


def for_part(settings: PostizSettings, part_number: int | None) -> PostizSettings:
    """The settings a card posts with. Part 1 and unsplit clips use the main section; part 2 onward use the same channels with the part 2 caption and approval, and always post."""
    if part_number is None or part_number < 2:
        return settings
    return settings.model_copy(update={"mode": "upload_and_queue", "caption": settings.overflow_caption, "approval": settings.overflow_approval})


def part_slot(first_record, postiz, gap_minutes: int, part_number: int, now: datetime) -> tuple[datetime, str, str | None]:  # noqa: ANN001
    """When and how a part 2 onward goes out. Part n goes at part 1's slot plus (n - 1) gaps, each part after the one before it.

    Part 1's slot is the time Postiz gives its pipeline post: projected before it is claimed, stored after. A pipeline post with no time is a DRAFT with no slot.
    With a slot in the future the part is scheduled as part 1's post type. With no slot yet it is saved as a draft to place by hand, which never publishes.
    A slot that has passed blocks the card. Nothing posts now.
    Returns (when, post type, a line for the card log or None). Raises when part 1 was not queued.
    """
    if first_record is None or first_record.status != "queued" or not first_record.group_id:
        raise BlockedError("Part 1 was not queued in Postiz, so this part has no time to follow. Nothing was sent", [])
    try:
        posts = postiz.group_posts(first_record.group_id)
    except PostizError as error:
        raise StageError(str(error)) from None
    slots = []
    for post in posts:
        if post.slot_source not in ("projected", "claimed") and post.state != "QUEUE":
            continue
        try:
            when = datetime.fromisoformat(post.publish_date.replace("Z", "+00:00"))
        except ValueError:
            continue
        slots.append(when if when.tzinfo else when.replace(tzinfo=timezone.utc))
    if not slots:
        return now, "draft", "Part 1 has no slot in Postiz yet, so this part is saved as a draft to place by hand. It is not posted"
    slot = min(slots)
    if slot <= now:
        raise BlockedError("Part 1's slot in Postiz has passed, so this part was not sent. Nothing was sent", [])
    return slot + timedelta(minutes=gap_minutes * (part_number - 1)), first_record.post_type, None


def caption_labels(template: str, labels: dict[str, str], source_pattern: str, source_path: str) -> dict[str, str]:
    """The tags for one caption: the run's own, plus the named parts of the folder regex found in the card's folder."""
    if not source_pattern:
        return labels
    regex = compile_pattern(source_pattern)
    used = set(_TAG.findall(template)) & set(regex.groupindex)
    found = regex.search(source_path)
    if found is None:
        if used:
            raise StageError(f"The caption uses {{{{{sorted(used)[0]}}}}}, but the card's folder '{source_path}' does not match the folder regex")
        return labels
    return {**labels, **{name: value or "" for name, value in found.groupdict().items()}}


def render_caption(template: str, labels: dict[str, str]) -> str:
    def swap(match: re.Match) -> str:
        tag = match.group(1)
        if tag not in labels:
            names = ", ".join("{{" + name + "}}" for name in sorted(labels))
            raise StageError(f"The caption has an unknown tag {{{{{tag}}}}}. Use {names}")
        return labels[tag]

    return _TAG.sub(swap, template)


def channel_defaults(identifier: str) -> dict:
    if identifier == "instagram":
        return {"post_type": "post", "collaborators": [], "is_trial_reel": False}
    if identifier == "youtube":
        return {"title": "", "type": "public"}
    return {}


def _file(data: VideoData) -> str:
    """The file Postiz gets: a worker batch's copy on the NAS, which this computer can read, else the video itself."""
    return data.nas_path or data.path


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as video:
        for block in iter(lambda: video.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _posts(settings: PostizSettings, caption: str) -> list[ChannelPost]:
    posts = []
    for channel in settings.channels:
        options = {**channel_defaults(channel.identifier), **channel.settings}
        if channel.identifier == "youtube" and not options.get("title"):
            options["title"] = caption[:_YOUTUBE_TITLE]
        posts.append(ChannelPost(channel.id, channel.identifier, options))
    return posts


def _passed(publish_date: str, now: datetime) -> bool:
    """Whether a queued post's time is past. A time that cannot be read counts as passed, so nothing is replaced on a guess."""
    try:
        when = datetime.fromisoformat(publish_date.replace("Z", "+00:00"))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when <= now


def cut_of(overrides: dict) -> dict:
    """The cut a card's overrides describe: its trims by clip, and its source video ('' for every video). A queued record keeps it, and so does a saved cut."""
    return {"trims": overrides.get("apply_trims", {}).get("trims", {}), "source": overrides.get("scan_folder", {}).get("source", "")}


def _cut(ctx: StageContext) -> dict:
    return cut_of(ctx.overrides)


def _states(post_ids: list[str], done: set[str]) -> list[dict]:
    return [{"id": post_id, "replaced": post_id in done} for post_id in post_ids]


class _Gone(Exception):
    """The earlier record's posts cannot be found in Postiz."""


def _is_replace(record) -> bool:  # noqa: ANN001
    """Whether a record was on the replace path: it names a group or posts, or is a replace."""
    return record.kind == "replace" or bool(record.group_id or record.post_ids)


class PostizExport:
    key = "postiz_export"
    title = "Post-iz"
    description = "Sends the finished video to Postiz, and can add it to a Postiz pipeline."
    settings_model = PostizSettings
    transitions = {"video": "video"}
    position = "last"
    export = True  # an export stage comes after every other stage that must be last, and a pipeline may hold only one

    @staticmethod
    def settings_for_part(settings: PostizSettings, part_number: int | None) -> PostizSettings:
        """The card's own settings: the overflow section for part 2 onward. The runner uses these for the approval hold and the run."""
        return for_part(settings, part_number)

    @staticmethod
    def holds_for_approval(settings: PostizSettings) -> bool:
        """Manual: the runner stops the card in Review before this stage, and approving the card runs it."""
        return settings.approval == "manual"

    def run(self, data: VideoData, settings: PostizSettings, ctx: StageContext) -> VideoData:
        postiz, exports = ctx.postiz(), ctx.exports
        settings = for_part(settings, ctx.part_number)
        if postiz is None or exports is None:
            raise StageError("Postiz is not set up. Add the address and key in Settings")
        sha = _sha256(_file(data))
        earlier = exports.for_card(ctx.card_id)  # the newest record decides the path
        if earlier and earlier.status == "unclear":
            raise BlockedError("Postiz may already have this video. Check Postiz first", [TRY_AGAIN])  # choosing try again marks it checked
        if earlier and earlier.status == "queued":
            if earlier.sha256 == sha and all(state.replaced for state in earlier.post_states):
                ctx.log("Same video, nothing replaced")
                return data
            return self._replace(data, settings, ctx, postiz, exports, earlier, sha)
        if earlier and earlier.status == "checked" and _is_replace(earlier):
            return self._replace(data, settings, ctx, postiz, exports, earlier, sha)  # an unclear replace resumes as a replace, never a first post
        if earlier and earlier.status == "checked":
            exports.delete(earlier.id)
        return self._post(data, settings, ctx, postiz, exports, sha, earlier)

    def _post(self, data: VideoData, settings: PostizSettings, ctx: StageContext, postiz, exports, sha: str, earlier) -> VideoData:  # noqa: ANN001
        """The first post, or an upload of a card whose earlier record was only an upload, failed, or was checked. A part 2 onward goes on the calendar at part 1's time."""
        when = None
        if ctx.part_number is not None and ctx.part_number >= 2:
            first = exports.for_card(ctx.first_card_id) if ctx.first_card_id else None
            when, post_type, note = part_slot(first, postiz, settings.part_gap_minutes, ctx.part_number, datetime.now(timezone.utc))
            settings = settings.model_copy(update={"post_type": post_type})  # part 2 follows part 1's post type, or is a draft while part 1 has no slot
            if note:
                ctx.log(note)
        caption = settings.caption_override or render_caption(settings.caption, caption_labels(settings.caption, ctx.labels, settings.source_pattern, ctx.source_path))
        record = exports.start(ctx.card_id, sha, caption)
        try:
            ctx.log("Uploading the video to Postiz")
            media = postiz.upload(_file(data))
            upload_only = earlier is not None and earlier.status == "uploaded" and earlier.kind == "upload"  # an upload-only record stays upload-only, whatever the mode is now
            queue = not upload_only and settings.mode == "upload_and_queue"
            queues = queue and bool(settings.channels) and (when is not None or bool(settings.pipeline_id))
            exports.update(record, status="uploaded", media_id=media.id, folder=settings.folder_id, post_type=settings.post_type, kind="post" if queues else "upload")
            ctx.log(f"Uploaded as media {media.id}")
            if settings.folder_id:
                try:
                    postiz.move(media.id, settings.folder_id)
                    ctx.log("Moved it into the media folder")
                except PostizError as error:  # the video is already in Postiz; a folder is only tidiness, so the post goes ahead
                    ctx.log(f"Could not move it into the media folder, so it stays in the library root: {error}")
            if queues and when is not None:
                scheduled = postiz.schedule(settings.post_type, when, caption, media, _posts(settings, caption))
                exports.update(record, status="queued", queue_id=scheduled.id, pipeline_id=settings.pipeline_id, group_id=scheduled.group,
                               post_ids=[{"id": post.id, "integration": post.integration} for post in scheduled.posts], **_cut(ctx))
                ctx.log(f"Scheduled for {when.isoformat(timespec='minutes')} ({settings.post_type})")
            elif queues:
                queued = postiz.enqueue(settings.pipeline_id, settings.post_type, caption, media, _posts(settings, caption))
                exports.update(record, status="queued", queue_id=queued.id, pipeline_id=settings.pipeline_id, group_id=queued.group,
                               post_ids=[{"id": post.id, "integration": post.integration} for post in queued.posts], **_cut(ctx))
                ctx.log(f"Queued as {queued.id} ({settings.post_type})")
            elif queue:
                ctx.log("Queue skipped: no Postiz pipeline ID or no channels are set")
        except PostizUnclear as error:
            exports.update(record, status="unclear", message=str(error))
            raise BlockedError("Postiz may already have this video. Check Postiz first", [TRY_AGAIN]) from None
        except PostizError as error:
            exports.update(record, status="failed", message=str(error))
            raise StageError(str(error)) from None
        return data

    def _gone(self, data: VideoData, settings: PostizSettings, ctx: StageContext, postiz, exports, earlier, sha: str, reason: str) -> VideoData:  # noqa: ANN001
        """The earlier posts are gone. The user decides: post as new, or skip, which approves the card and sends nothing."""
        if settings.choice == POST_AS_NEW:
            ctx.log("The earlier posts are gone, so the video is posted as new")
            return self._post(data, settings, ctx, postiz, exports, sha, earlier)
        if settings.choice == SKIP:
            ctx.log("Skipped: nothing was sent to Postiz")
            return data
        raise BlockedError(reason, [POST_AS_NEW, SKIP])

    def _replace(self, data: VideoData, settings: PostizSettings, ctx: StageContext, postiz, exports, earlier, sha: str) -> VideoData:  # noqa: ANN001
        """Swap the video on the queued posts of the newest record. Caption, channels, pipeline, mode and post type are not read."""
        try:
            group = earlier.group_id or _find_group(earlier, settings, postiz, exports)  # a record from before groups were saved is searched for once
            found = postiz.group_posts(group)
        except _Gone as gone:
            return self._gone(data, settings, ctx, postiz, exports, earlier, sha, str(gone))
        except PostizNeedsUpdate:
            raise BlockedError("Postiz needs updating before the video can be replaced in it. Update Postiz, then try again", [TRY_AGAIN]) from None
        except PostizPostsGone as error:
            return self._gone(data, settings, ctx, postiz, exports, earlier, sha, f"{error}, so the video cannot be replaced")
        except PostizError as error:  # a read that failed changes nothing, so the record stays as it was
            raise StageError(str(error)) from None
        by_id = {post.id: post for post in found}
        wanted = [post.id for post in earlier.post_ids] or [post.id for post in found]
        if not wanted or any(post_id not in by_id for post_id in wanted):
            return self._gone(data, settings, ctx, postiz, exports, earlier, sha, "Postiz no longer has these posts, so the video cannot be replaced")
        done = {state.id for state in earlier.post_states if state.replaced} if earlier.sha256 == sha else set()  # a partial replace of this same video carries on
        original = _original_media(earlier, sha)
        on_original = [post_id for post_id in wanted if post_id in done or any(media.id == original for media in by_id[post_id].image)]
        for post_id in wanted:
            if post_id not in on_original:
                ctx.log(f"Skipped {_name(by_id[post_id])}: it is not on the original video, so it was not replaced")
        wanted = on_original  # only the posts on the original video change; the rest are left alone
        if not wanted:
            ctx.log("No post is on the original video, so nothing was replaced. Nothing was sent")
            return data
        remaining: list[GroupPost] = [by_id[post_id] for post_id in wanted if post_id not in done]
        now = datetime.now(timezone.utc)
        for post in remaining:
            blocker = post_blocker(post, now)
            if blocker:
                raise BlockedError(blocker, [])

        post_ids = [{"id": post_id, "integration": by_id[post_id].channel.id} for post_id in wanted]
        record = exports.start(ctx.card_id, sha, earlier.caption, kind="replace", replaces_id=earlier.id)
        exports.update(record, status="queued", queue_id=earlier.queue_id, pipeline_id=earlier.pipeline_id, group_id=group, folder=settings.folder_id,
                       post_type=earlier.post_type, post_ids=post_ids, post_states=_states(wanted, done), **_cut(ctx))
        try:
            ctx.log("Uploading the video to Postiz")
            media: Media = postiz.upload(_file(data))
            exports.update(record, media_id=media.id)
            ctx.log(f"Uploaded as media {media.id}")
            if settings.folder_id:
                try:
                    postiz.move(media.id, settings.folder_id)
                    ctx.log("Moved it into the media folder")
                except PostizError as error:
                    ctx.log(f"Could not move it into the media folder, so it stays in the library root: {error}")
            failure = None
            for post in remaining:
                try:
                    postiz.replace_media(post.id, media)
                except PostizUnclear as error:
                    exports.update(record, status="unclear", message=str(error), post_states=_states(wanted, done))
                    raise BlockedError("Postiz may already have this video. Check Postiz first", [TRY_AGAIN]) from None
                except PostizError as error:
                    failure = (post, error)
                    break
                done.add(post.id)
                exports.update(record, post_states=_states(wanted, done))
                ctx.log(f"Replaced the video on {_name(post)}")
        except PostizUnclear as error:
            exports.update(record, status="unclear", message=str(error), post_states=_states(wanted, done))
            raise BlockedError("Postiz may already have this video. Check Postiz first", [TRY_AGAIN]) from None
        except PostizError as error:  # the upload itself failed: nothing was replaced, and the record still points at the queued posts
            exports.update(record, message=str(error))
            raise StageError(str(error)) from None
        if failure:
            exports.update(record, message=str(failure[1]))
            lines = [f"{_name(by_id[post_id])}: {'replaced' if post_id in done else 'not replaced'}" for post_id in wanted]
            raise BlockedError("The video was not replaced on every post. " + "; ".join(lines) + ". Try again replaces only the rest", [TRY_AGAIN])
        return data


def replaceable_posts(record, found: list[GroupPost]) -> list[GroupPost]:  # noqa: ANN001
    """The posts a replace of this record acts on: one of the record's posts that is on the record's original video.

    The new video is not known until it is rendered, so the original video is found without it. Whether each one may be replaced is post_blocker's rule.
    """
    wanted = {post.id for post in record.post_ids} or {post.id for post in found}
    original = _original_media(record, "")
    return [post for post in found if post.id in wanted and any(media.id == original for media in post.image)]


def post_blocker(post: GroupPost, now: datetime) -> str | None:
    """Why a post on the original video cannot be replaced, or None. The one rule the replace path and the confirm before a repost both use."""
    name = _name(post)
    if post.state not in ("QUEUE", "DRAFT"):
        return f"{name} is {post.state.lower() or 'not waiting'} in Postiz, so nothing was replaced. Nothing was sent"
    if post.state == "QUEUE" and _passed(post.publish_date, now):
        return f"The time for {name} has passed, so nothing was replaced. Nothing was sent"
    return None


def _name(post: GroupPost) -> str:
    return post.channel.name or post.channel.identifier


def _original_media(earlier, sha: str) -> str | None:  # noqa: ANN001
    """The video the card's posts were on before this repost. An unfinished replace keeps its unchanged posts on the video it replaced."""
    if earlier.kind == "replace" and (earlier.media_id is None or earlier.sha256 == sha):
        return earlier.replaced_media_id
    return earlier.media_id


def _find_group(earlier, settings: PostizSettings, postiz, exports) -> str:  # noqa: ANN001
    """The group of a record sent before groups were saved: the one group holding a queued or draft post with this caption on the pipeline's channels."""
    start = earlier.created_at
    end = (datetime.fromisoformat(start) + timedelta(days=365)).isoformat(timespec="seconds")
    channels = {post.integration for post in earlier.post_ids} or {channel.id for channel in settings.channels}
    try:
        listed = postiz.posts_between(start, end)
    except PostizError as error:  # a read that failed changes nothing, so the record stays as it was
        raise StageError(str(error)) from None
    groups = {post.group for post in listed if post.group and post.content == earlier.caption and post.integration in channels and post.state in ("QUEUE", "DRAFT")}
    if len(groups) != 1:
        raise _Gone("The post was sent before groups were saved, so it cannot be found to replace. It needs replacing in Postiz by hand, or choose Post as new or Skip. Nothing was sent")
    group = groups.pop()
    exports.update(earlier.id, group_id=group)  # saved, so the next run does not search again
    return group


STAGE = PostizExport()
