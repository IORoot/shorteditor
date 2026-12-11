from __future__ import annotations

import base64
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Any

from collector_server.shared.clock import Clock
from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.openrouter import OpenRouterError, OpenRouterRefused

from .file_repository import TAGGED, FileListing, FileRepository, TaggedFile
from .image_input import ImageUnreadable, resized_jpeg_data_url
from .model_answer import ChosenTag, KnownNames, ParsedAnswer, build_messages, build_proxy_messages, build_video_messages, parse_frames_reply, parse_reply
from .options_repository import VIDEO_FRAME_MODE_SPREAD, VIDEO_INPUT_PROXY, TaggingOptions, TaggingOptionsRepository
from .proposal_queue import ProposalQueue
from .proposal_store import FileProposal
from .proxy_cache import ProxyCache, ProxyTooLarge
from .proxy_video import PROXY_QUALITIES, build_proxy
from .stamps import CurrentStamps, StampPolicy, TaggingStamp, engine_and_model, input_settings
from .tag_repository import Tag, TagRepository
from .video_input import NoFrameTaken, VideoHasNoLength, VideoHasNoPicture, VideoUnreadable, frame_urls, single_frame_time, spread_frame_times, video_duration

MAX_PROXY_BYTES = 20 * 1024 * 1024  # the most a proxy file may be (before it is base64 encoded for the request) to be sent
UNREADABLE_REPLY = "OpenRouter sent an answer that could not be read, so the file was left as it was. Try again"


def _megabytes(size: int) -> str:
    """One decimal place, so a size just over the cap is never shown as equal to it."""
    return f"{size / 1024 / 1024:.1f}"


# Sends one chat request to OpenRouter: (model, messages, key) -> (answer text, finish reason).
Send = Callable[[str, list[dict[str, Any]], str], tuple[str, str]]


def split_by_threshold(chosen: Sequence[ChosenTag], threshold: float, max_tags: int) -> tuple[list[ChosenTag], list[ChosenTag]]:
    """The tags to apply (confidence at or above the threshold) and the tags to queue for review (below it), best first,
    each group cut to at most max_tags."""
    ranked = sorted(chosen, key=lambda tag: -tag.confidence)
    return [t for t in ranked if t.confidence >= threshold][:max_tags], [t for t in ranked if t.confidence < threshold][:max_tags]


def _known_names(vocabulary: Sequence[Tag], rejected: Collection[str]) -> KnownNames:
    return KnownNames(
        offered={tag.name for tag in vocabulary if tag.offered}, primaries={tag.name for tag in vocabulary},
        aliases={alias: tag.name for tag in vocabulary for alias in tag.aliases}, rejected=rejected,
    )


@dataclass(frozen=True)
class ModelInput:
    """What one file sends to the model: its images in order, the input settings for its stamp, and how the answer is read."""

    images: list[str]  # JPEG data URLs
    settings: dict[str, Any]
    frames_answered_each: bool  # the model answers for each image, and a tag's confidence is the share of images showing it
    proxy_video: str | None = None  # instead of images: the whole video's proxy as an MP4 data URL, answered like one image

    def messages(self, offered_names: Sequence[str]) -> list[dict[str, Any]]:
        if self.proxy_video is not None:
            return build_proxy_messages(offered_names, self.proxy_video)
        return build_video_messages(offered_names, self.images) if self.frames_answered_each else build_messages(offered_names, self.images[0])

    def parse(self, text: str, known: KnownNames) -> ParsedAnswer | None:
        return parse_frames_reply(text, known, len(self.images)) if self.frames_answered_each else parse_reply(text, known)


@dataclass(frozen=True)
class _AiSetup:
    key: str
    vocabulary: list[Tag]
    version: int
    offered: dict[str, int]  # primary name -> tag id, for the tags offered to the model


@dataclass(frozen=True)
class _Outcome:
    """What a file's tagging came to, to be stored as one change."""

    applied: list[tuple[int, float]]  # tag id and confidence
    queued: list[tuple[int, float]]
    stamp: TaggingStamp
    proposals: list[FileProposal]


class TaggingError(Exception):
    """Tagging a file did not work, and the file is left as it was. The message is for the user."""

    def __init__(self, message: str, *, status: int, lasting: bool = False) -> None:
        super().__init__(message)
        self.status = status  # the HTTP status the API answers with
        # The next file will fail the same way until the user changes something (the key, the model, the offered tags or the connection),
        # as opposed to a failure about this one file. A run pauses when several files in a row fail like this.
        self.lasting = lasting


class Tagger:
    """Tags one file: sends its image, or the frames of its video, to the model with the offered tags, and stores the tags it chose, and the new tags it proposed, with the settings used."""

    def __init__(
        self, files: FileRepository, tags: TagRepository, proposals: ProposalQueue, options: TaggingOptionsRepository, clock: Clock, ffmpeg: FfmpegRunner,
        proxies: ProxyCache, *, send: Send, key: Callable[[], str | None], model: Callable[[], str],
    ) -> None:
        self._files, self._tags, self._proposals, self._options, self._clock, self._ffmpeg = files, tags, proposals, options, clock, ffmpeg
        self._proxies = proxies
        self._send, self._key, self._model = send, key, model
        self._stamps = StampPolicy(options, tags, model)

    def current_stamps(self) -> CurrentStamps:
        """The stamp a file of each kind would get if tagged now, which is what decides whether a tagged file is out of date."""
        return self._stamps.current()

    def pipeline_model(self) -> str:
        """The model the pipeline uses (Settings, else the default): what tagging uses when no model is chosen for it."""
        return self._model()

    def tag(self, file_id: int) -> FileListing:
        """Tag the file, replacing any tags it had. Raises TaggingError, changing nothing, when it cannot be done."""
        file = self._files.get(file_id)
        if file is None:
            raise TaggingError("That file is not in the library", status=404)
        if file.missing:
            raise TaggingError("That file is missing", status=409)
        options = self._options.get()
        setup = self._ai_setup()
        succeeded = False
        try:
            outcome = self._ai_outcome(file, options, setup)
            self._files.replace_tags(file_id, applied=outcome.applied, queued=outcome.queued, stamp=outcome.stamp, proposals=outcome.proposals)
            succeeded = True
        finally:  # a settled file keeps no proxy after any attempt; only a first try that failed on a pending file keeps it, for the retry
            if file.kind == "video" and (succeeded or file.status == TAGGED):
                self._proxies.release_if_settled([file_id])
        listing = self._files.listing(file_id, self.current_stamps())
        assert listing is not None
        return listing

    def _ai_setup(self) -> _AiSetup:
        """The key and the vocabulary the model needs. Raises TaggingError when there is no key or nothing is offered."""
        key = self._key()
        if not key:
            raise TaggingError("Add your OpenRouter key in Settings", status=400, lasting=True)
        vocabulary, version = self._tags.list_with_version()
        offered = {tag.name: tag.id for tag in vocabulary if tag.offered}  # primary names only: aliases are never sent
        if not offered:
            raise TaggingError("Add some tags offered to the AI model first", status=400, lasting=True)
        return _AiSetup(key, vocabulary, version, offered)

    def _ai_outcome(self, file: TaggedFile, options: TaggingOptions, setup: _AiSetup) -> _Outcome:
        """Ask the model about the file and read what it chose. Raises TaggingError."""
        model_input = self._model_input(file, options)
        engine, model = engine_and_model(options, self._model())
        try:
            text, _ = self._send(model, model_input.messages(sorted(setup.offered)), setup.key)
        except OpenRouterRefused as error:
            raise TaggingError(f"OpenRouter would not look at this {file.kind}, so it was left pending", status=422) from error
        except OpenRouterError as error:
            raise TaggingError(str(error), status=502, lasting=error.lasting) from error
        except (ValueError, OSError) as error:  # e.g. a reply that was not JSON; the file is left as it was
            raise TaggingError(UNREADABLE_REPLY, status=502) from error
        parsed = model_input.parse(text, _known_names(setup.vocabulary, self._proposals.rejected_names()))
        if parsed is None:
            raise TaggingError("The model's answer could not be read, so the file was left pending. Try again", status=502)
        ids = {tag.name: tag.id for tag in setup.vocabulary}
        stamp = TaggingStamp(
            engine=engine, model=model, vocabulary_version=setup.version,
            input_settings=model_input.settings, tagged_at=self._clock.now().isoformat(),
        )
        applied, queued = split_by_threshold(parsed.tags, options.threshold, options.max_tags)
        return _Outcome(
            applied=[(setup.offered[tag.name], tag.confidence) for tag in applied], queued=[(setup.offered[tag.name], tag.confidence) for tag in queued], stamp=stamp,
            proposals=[FileProposal(p.name, p.confidence, ids.get(p.suggested_primary) if p.suggested_primary else None) for p in parsed.proposals],
        )

    def _model_input(self, file: TaggedFile, options: TaggingOptions) -> ModelInput:
        """The images (or the proxy video) to send for the file, and the settings they were made with. Raises TaggingError when the file cannot be read."""
        max_edge = options.image_max_edge
        if file.kind == "image":
            try:
                image = resized_jpeg_data_url(self._ffmpeg, file.path, max_edge)
            except ImageUnreadable as error:
                raise TaggingError("That image could not be read", status=400) from error
            return ModelInput([image], input_settings(file.kind, options), frames_answered_each=False)
        path = file.path
        try:
            if options.video_input == VIDEO_INPUT_PROXY:
                return self._proxy_input(file, options)
            duration = video_duration(self._ffmpeg, path)
            if options.video_frame_mode == VIDEO_FRAME_MODE_SPREAD:
                images = frame_urls(self._ffmpeg, path, spread_frame_times(duration, options.video_frame_count), max_edge)
                return ModelInput(images, input_settings(file.kind, options), frames_answered_each=True)
            images = frame_urls(self._ffmpeg, path, [single_frame_time(duration, options.video_frame_position)], max_edge)
            return ModelInput(images, input_settings(file.kind, options), frames_answered_each=False)
        except VideoHasNoPicture as error:
            raise TaggingError("That file has no picture, so there is nothing to tag", status=400) from error
        except VideoHasNoLength as error:
            raise TaggingError("That video has no length, so no frames could be taken from it", status=400) from error
        except NoFrameTaken as error:
            raise TaggingError("No frame could be taken from that video, so it was left pending", status=400) from error
        except VideoUnreadable as error:
            raise TaggingError("That video could not be read", status=400) from error

    def _proxy_input(self, file: TaggedFile, options: TaggingOptions) -> ModelInput:
        """The whole video as its proxy at the chosen quality, made now unless the cache holds it. Raises VideoUnreadable, or TaggingError when the proxy is too big to send."""
        quality = PROXY_QUALITIES[options.proxy_quality]
        try:
            data = self._proxies.read_or_make(file.fingerprint, quality.name, lambda target: build_proxy(self._ffmpeg, file.path, target, quality), MAX_PROXY_BYTES)
        except ProxyTooLarge as error:  # it was removed: the same quality will be as big next time
            raise TaggingError(
                f"The proxy of that video is {_megabytes(error.size)} MB, over the {_megabytes(MAX_PROXY_BYTES)} MB that can be sent. Lower the proxy quality in the options and try again",
                status=400,
            ) from error
        except OSError as error:
            raise VideoUnreadable(file.path) from error
        return ModelInput([], input_settings(file.kind, options), frames_answered_each=False, proxy_video="data:video/mp4;base64," + base64.b64encode(data).decode("ascii"))
