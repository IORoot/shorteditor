from __future__ import annotations

import ipaddress
import json
import os
import re
import urllib.error
import urllib.request
import urllib.parse
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

CLIENT_NAME = "ldnpk-video-editor/1.0"  # the name the user's Cloudflare rule lets through
_READ_SECONDS = 30
_UPLOAD_SECONDS = 180


class PostizError(Exception):
    """Postiz refused, or could not be reached before anything was sent. Nothing was created."""

    status: int | None = None  # the HTTP status, when Postiz answered with one
    detail: str = ""  # the start of Postiz's answer, with the key removed


class PostizUnclear(PostizError):
    """No readable answer after the request was sent. Postiz may have acted, so never try again unchecked."""


class PostizRefusal(PostizError):
    """Postiz refused the request and said why (for example a published post cannot be replaced)."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"Postiz refused: {reason}")
        self.reason = reason


class PostizPostsGone(PostizError):
    """Postiz has no posts for this group any more."""


class PostizNeedsUpdate(PostizError):
    """This Postiz does not have the route the app needs, so it is older than the app expects."""


@dataclass(frozen=True)
class Channel:
    id: str
    name: str
    identifier: str  # the platform: instagram, facebook, youtube ...
    disabled: bool = False


@dataclass(frozen=True)
class Pipeline:
    id: str
    name: str
    channels: list[Channel]  # the channels the pipeline posts to


@dataclass(frozen=True)
class Folder:
    id: str
    name: str


@dataclass(frozen=True)
class Media:
    id: str
    path: str


@dataclass(frozen=True)
class ChannelPost:
    id: str
    identifier: str
    settings: dict


@dataclass(frozen=True)
class EnqueuedPost:
    id: str
    integration: str  # the channel's ID
    publish_date: str = ""  # the slot Postiz projects for a pipeline post, or the stored time; "" when unknown
    slot_source: str = ""  # "projected" for a slot not yet claimed, "claimed" once stored, "" when there is none


@dataclass(frozen=True)
class Enqueued:
    id: str
    group: str
    posts: list[EnqueuedPost] = field(default_factory=list)  # empty when an older server did not send them


@dataclass(frozen=True)
class GroupPost:
    id: str
    state: str
    publish_date: str
    channel: Channel
    image: list[Media]
    slot_source: str = ""  # "projected" or "claimed" for a pipeline post; "" otherwise


@dataclass(frozen=True)
class ListedPost:
    id: str
    content: str
    state: str
    group: str
    integration: str  # the channel's ID
    publish_date: str


def _message(detail: str) -> str:
    """The message in Postiz's JSON error answer, or the answer itself when it is not JSON."""
    try:
        message = json.loads(detail).get("message")
    except (AttributeError, ValueError):
        return detail.strip()
    if isinstance(message, list):
        message = "; ".join(str(m) for m in message)
    return str(message) if message else detail.strip()


_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def _is_private_host(host: str) -> bool:
    """A LAN or Tailscale host, where plain http cannot be read from the internet."""
    host = host.lower().strip("[]")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.endswith((".local", ".lan", ".ts.net"))  # a short name such as omarchy, or a MagicDNS name
    return ip.is_private or ip.is_loopback or ip in _TAILSCALE


def base_url(raw: str, local: bool = False) -> str:
    """The API address: no trailing slash, no /public/v1, ending /api. https unless it is a local address on a private network."""
    text = (raw or "").strip()
    if not text:
        raise PostizError("Enter the Postiz address")
    if "://" not in text:
        text = ("http://" if local and _is_private_host(urllib.parse.urlsplit("//" + text).hostname or "") else "https://") + text
    if not text.startswith("https://"):
        if not (local and text.startswith("http://") and _is_private_host(urllib.parse.urlsplit(text).hostname or "")):
            raise PostizError("The Postiz address must use https" if not local else "Plain http is only allowed for addresses on your LAN or Tailscale")
    text = text.rstrip("/")
    if text.endswith("/public/v1"):
        text = text[: -len("/public/v1")].rstrip("/")
    if not text.endswith("/api"):
        text += "/api"
    return text


class PostizClient:
    def __init__(self, url: str, key: str, opener: Callable = urllib.request.urlopen) -> None:
        self._base = base_url(url, local=True)  # the address was checked when saved; plain http passes only for private hosts
        self._key = key
        self._opener = opener

    def channels(self) -> list[Channel]:
        rows = self._request("GET", "/public/v1/integrations")
        if not isinstance(rows, list):
            raise PostizError("Postiz sent an unexpected list of channels")
        return [Channel(id=r["id"], name=r.get("name", ""), identifier=r.get("identifier", ""), disabled=bool(r.get("disabled"))) for r in rows if not r.get("disabled")]

    def pipelines(self) -> list[Pipeline]:
        rows = self._request("GET", "/public/v1/pipelines")
        if not isinstance(rows, list):
            raise PostizError("Postiz sent an unexpected list of pipelines")
        return [
            Pipeline(id=r["id"], name=r.get("name", ""), channels=[Channel(id=c["id"], name=c.get("name", ""), identifier=c.get("identifier", "")) for c in r.get("channels") or []])
            for r in rows
        ]

    def folders(self) -> list[Folder]:
        rows = self._request("GET", "/media/folders")
        if not isinstance(rows, list):
            raise PostizError("Postiz sent an unexpected list of media folders")
        return [Folder(id=r["id"], name=r.get("name", "")) for r in rows if not r.get("deletedAt")]

    def upload(self, path: str) -> Media:
        boundary = uuid.uuid4().hex
        with open(path, "rb") as video:
            content = video.read()
        head = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{os.path.basename(path)}"\r\nContent-Type: video/mp4\r\n\r\n'.encode()
        body = head + content + f"\r\n--{boundary}--\r\n".encode()
        media = self._request("POST", "/public/v1/upload", body, f"multipart/form-data; boundary={boundary}", _UPLOAD_SECONDS)
        if not isinstance(media, dict) or not media.get("id") or not media.get("path") or media.get("status") not in (None, "ready"):
            raise PostizError("Postiz did not return a ready media file after the upload")
        return Media(id=media["id"], path=media["path"])

    def move(self, media_id: str, folder_id: str) -> None:
        self._request("POST", "/media/move", json.dumps({"id": media_id, "folderId": folder_id}).encode())

    def enqueue(self, pipeline_id: str, post_type: str, caption: str, media: Media, channels: list[ChannelPost]) -> Enqueued:
        posts = [
            {"integration": {"id": c.id}, "value": [{"content": caption, "image": [{"id": media.id, "path": media.path}]}], "settings": {"__type": c.identifier, **c.settings}}
            for c in channels
        ]
        payload = {"pipelineId": pipeline_id, "post": {"type": post_type, "tags": [], "shortLink": False, "posts": posts}}
        result = self._request("POST", "/pipelines/enqueue", json.dumps(payload).encode())
        if not isinstance(result, dict) or not result.get("id"):
            raise PostizUnclear("Postiz did not return a queue ID, so the post may or may not exist")
        posts = []
        for row in result.get("posts") or []:
            if isinstance(row, dict) and row.get("id"):
                integration = row.get("integration")
                posts.append(EnqueuedPost(id=str(row["id"]), integration=str(integration.get("id", "") if isinstance(integration, dict) else integration or ""),
                                          publish_date=str(row.get("publishDate") or ""), slot_source=str(row.get("slotSource") or "")))
        return Enqueued(id=str(result["id"]), group=str(result.get("group", "")), posts=posts)

    def schedule(self, post_type: str, when: datetime, caption: str, media: Media, channels: list[ChannelPost]) -> Enqueued:
        """A post at a fixed time, on the calendar, not in a pipeline's queue. The group is read back from the posts when the answer leaves it out."""
        posts = [
            {"integration": {"id": c.id}, "value": [{"content": caption, "image": [{"id": media.id, "path": media.path}]}], "settings": {"__type": c.identifier, **c.settings}}
            for c in channels
        ]
        stamp = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        payload = {"type": post_type, "date": stamp, "shortLink": False, "tags": [], "posts": posts}
        result = self._request("POST", "/public/v1/posts", json.dumps(payload).encode())
        rows = result if isinstance(result, list) else (result.get("posts") or [] if isinstance(result, dict) else [])
        group = str(result.get("group") or "") if isinstance(result, dict) else ""
        created = []
        for row in rows:
            if isinstance(row, dict) and (row.get("postId") or row.get("id")):
                integration = row.get("integration")
                created.append(EnqueuedPost(id=str(row.get("postId") or row["id"]), integration=str(integration.get("id", "") if isinstance(integration, dict) else integration or "")))
                group = group or str(row.get("group") or "")
        if not created:
            raise PostizUnclear("Postiz did not return the scheduled post, so it may or may not exist")
        if not group:
            ids = {post.id for post in created}
            window = (when - timedelta(hours=1)).isoformat(timespec="seconds"), (when + timedelta(hours=1)).isoformat(timespec="seconds")
            group = next((listed.group for listed in self.posts_between(*window) if listed.id in ids and listed.group), "")
        if not group:
            raise PostizUnclear("Postiz did not say which group the scheduled post is in, so it may or may not exist")
        return Enqueued(id=group, group=group, posts=created)

    def group_posts(self, group: str) -> list[GroupPost]:
        try:
            result = self._request("GET", f"/public/v1/posts/group/{urllib.parse.quote(group, safe='')}")
        except PostizError as error:
            if error.status == 404:
                if re.match(r"Cannot (GET|PUT|POST|PATCH|DELETE) ", _message(error.detail)):  # Nest's answer for a route it does not have
                    raise PostizNeedsUpdate("This Postiz does not have the group route yet, so it needs updating") from None
                raise PostizPostsGone("Postiz no longer has the posts for this group") from None
            raise
        if not isinstance(result, dict) or not isinstance(result.get("posts"), list):
            raise PostizError("Postiz sent an unexpected list of posts for the group")
        posts = []
        for row in result["posts"]:
            if row.get("parentPostId"):  # a comment on a post, not a main post
                continue
            integration = row.get("integration") or {}
            posts.append(GroupPost(
                id=str(row["id"]), state=str(row.get("state") or ""), publish_date=str(row.get("publishDate") or ""),
                channel=Channel(id=str(integration.get("id", "")), name=integration.get("name", ""), identifier=integration.get("providerIdentifier", "")),
                image=[Media(id=str(i.get("id", "")), path=i.get("path", "")) for i in row.get("image") or []],
                slot_source=str(row.get("slotSource") or ""),
            ))
        return posts

    def posts_between(self, start: str, end: str) -> list[ListedPost]:
        """Every post whose publish date is between the two ISO times, in any state and on any channel."""
        result = self._request("GET", "/public/v1/posts?" + urllib.parse.urlencode({"startDate": start, "endDate": end}))
        if not isinstance(result, dict) or not isinstance(result.get("posts"), list):
            raise PostizError("Postiz sent an unexpected list of posts")
        return [
            ListedPost(id=str(row["id"]), content=str(row.get("content") or ""), state=str(row.get("state") or ""), group=str(row.get("group") or ""),
                       integration=str((row.get("integration") or {}).get("id", "")), publish_date=str(row.get("publishDate") or ""))
            for row in result["posts"]
        ]

    def replace_media(self, post_id: str, media: Media) -> str:
        body = json.dumps({"attachments": [{"id": media.id, "path": media.path}]}).encode()
        try:
            result = self._request("PUT", f"/public/v1/posts/{urllib.parse.quote(post_id, safe='')}/attachments", body)
        except PostizError as error:
            if error.status == 400:
                raise PostizRefusal(_message(error.detail)) from None
            raise
        if not isinstance(result, dict) or not result.get("postId"):
            raise PostizUnclear("Postiz did not return the post ID after the replace, so the post may or may not have changed")
        return str(result["postId"])

    def _clean(self, text: str) -> str:
        return text.replace(self._key, "[KEY]") if self._key else text

    def _request(self, method: str, path: str, data: bytes | None = None, content_type: str = "application/json", timeout: int = _READ_SECONDS):  # noqa: ANN202
        reading = method == "GET"
        headers = {"Authorization": self._key, "Accept": "application/json", "User-Agent": CLIENT_NAME}
        if data is not None:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(self._base + path, data=data, headers=headers, method=method)
        try:
            with self._opener(request, timeout=timeout) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            try:
                detail = error.read(400).decode("utf-8", "replace")
            except OSError:
                detail = ""
            message = self._clean(f"Postiz said {error.code} for {path}: {detail}".strip())
            if not reading and (error.code >= 500 or error.code == 408):  # a gateway can answer after Postiz has already acted
                raise PostizUnclear(message + "; the request may have been processed") from None
            refusal = PostizError(message)
            refusal.status = error.code
            refusal.detail = self._clean(detail)
            raise refusal from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            reason = f"Postiz could not be reached for {path} ({type(error).__name__})"
            raise (PostizError(reason) if reading else PostizUnclear(reason + "; the request may have been processed")) from None
        try:
            return json.loads(body) if body else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            message = f"Postiz sent an answer that could not be read for {path}"
            raise (PostizError(message) if reading else PostizUnclear(message)) from None
