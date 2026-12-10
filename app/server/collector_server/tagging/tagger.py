from __future__ import annotations

import base64
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Any

from collector_server.shared.clock import Clock
from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.openrouter import OpenRouterError, OpenRouterRefused

from .apple_vision import AppleAvailability, AppleVision, AppleVisionFailed, AppleVisionUnavailable
from .file_repository import TAGGED, FileListing, FileRepository, TaggedFile, TaggingStamp
from .image_input import ImageUnreadable, resized_jpeg_data_url, with_resized_jpeg
from .model_answer import ChosenTag, KnownNames, ParsedAnswer, build_messages, build_proxy_messages, build_video_messages, parse_frames_reply, parse_reply, share_of_frames
from .options_repository import APPLE_PROXY_REFUSAL, ENGINE_APPLE, VIDEO_FRAME_MODE_SPREAD, VIDEO_INPUT_PROXY, TaggingOptions, TaggingOptionsRepository
from .proposal_queue import ProposalQueue
from .proposal_store import FileProposal
from .proxy_cache import ProxyCache, ProxyTooLarge
from .proxy_video import PROXY_QUALITIES, build_proxy, proxy_settings
from .tag_repository import Tag, TagRepository, apple_tag_name
from .video_input import NoFrameTaken, VideoHasNoLength, VideoHasNoPicture, VideoUnreadable, frame_urls, single_frame_time, spread_frame_times, take_frames, video_duration

ENGINE_OPENROUTER = "openrouter"  # the engine named in the stamp of a file the AI model tagged (the option for it is ENGINE_AI)
APPLE_MODEL_NAME = "apple-vision"  # the stamp always has a model, so an Apple tagged file names the classifier
APPLE_MIN_CONFIDENCE = 0.05  # a label Apple gives less than this is noise (it returns hundreds) and is ignored
APPLE_FRAME_SHOWS_AT = 0.5  # in a video's frame, Apple's label counts as showing at this confidence or more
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
        proxies: ProxyCache, *, send: Send, key: Callable[[], str | None], model: Callable[[], str], apple: AppleVision,
    ) -> None:
        self._files, self._tags, self._proposals, self._options, self._clock, self._ffmpeg = files, tags, proposals, options, clock, ffmpeg
        self._proxies = proxies
        self._send, self._key, self._model, self._apple = send, key, model, apple

    def pipeline_model(self) -> str:
        """The model the pipeline uses (Settings, else the default): what tagging uses when no model is chosen for it."""
        return self._model()

    def apple_availability(self) -> AppleAvailability:
        return self._apple.availability()

    def tag(self, file_id: int) -> FileListing:
        """Tag the file, replacing any tags it had. Raises TaggingError, changing nothing, when it cannot be done."""
        file = self._files.get(file_id)
        if file is None:
            raise TaggingError("That file is not in the library", status=404)
        if file.missing:
            raise TaggingError("That file is missing", status=409)
        options = self._options.get()
        if options.engine == ENGINE_APPLE:
            self._require_apple()
            if file.kind == "video" and options.video_input == VIDEO_INPUT_PROXY:  # refused before any proxy work, so the release below never runs for it
                raise TaggingError(APPLE_PROXY_REFUSAL, status=400, lasting=True)
            produce: Callable[[], _Outcome] = lambda: self._apple_outcome(file, options)
        else:
            setup = self._ai_setup()
            produce = lambda: self._ai_outcome(file, options, setup)
        succeeded = False
        try:
            outcome = produce()
            self._files.replace_tags(file_id, applied=outcome.applied, queued=outcome.queued, stamp=outcome.stamp, proposals=outcome.proposals)
            succeeded = True
        finally:  # a settled file keeps no proxy after any attempt; only a first try that failed on a pending file keeps it, for the retry
            if file.kind == "video" and (succeeded or file.status == TAGGED):
                self._proxies.release_if_settled([file_id])
        listing = self._files.listing(file_id)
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
        model = options.model or self._model()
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
            engine=ENGINE_OPENROUTER, model=model, vocabulary_version=setup.version,
            input_settings=model_input.settings, tagged_at=self._clock.now().isoformat(),
        )
        applied, queued = split_by_threshold(parsed.tags, options.threshold, options.max_tags)
        return _Outcome(
            applied=[(setup.offered[tag.name], tag.confidence) for tag in applied], queued=[(setup.offered[tag.name], tag.confidence) for tag in queued], stamp=stamp,
            proposals=[FileProposal(p.name, p.confidence, ids.get(p.suggested_primary) if p.suggested_primary else None) for p in parsed.proposals],
        )

    def _require_apple(self) -> None:
        """Raises TaggingError, a lasting one, when Apple Vision cannot be used."""
        availability = self._apple.availability()
        if not availability.available:
            raise TaggingError(availability.reason or "Apple Vision cannot be used on this computer", status=400, lasting=True)

    def _apple_outcome(self, file: TaggedFile, options: TaggingOptions) -> _Outcome:
        """Classify the file's picture, or the frames of its video, with Apple Vision, and make tags of what it saw. Raises TaggingError.

        A label becomes the tag apple-<label> (apple_tag_name). Only the labels that are kept, best first, are imported into the tag list, not every label Apple gave.
        For an image, or the one frame of a single-frame video, a tag's confidence is Apple's own for the label. For several frames, it is the share of the frames
        in which Apple's confidence for the label is at least APPLE_FRAME_SHOWS_AT, the same share the AI model's frame answers give."""
        max_edge = options.image_max_edge
        try:
            if file.kind == "image":
                settings: dict[str, Any] = {"engine": ENGINE_APPLE, "kind": "image", "maxEdge": max_edge}
                frames = [self._classify_frame(file.path, max_edge, None)]
            else:
                duration = video_duration(self._ffmpeg, file.path)
                if options.video_frame_mode == VIDEO_FRAME_MODE_SPREAD:
                    times = spread_frame_times(duration, options.video_frame_count)
                    settings = {"engine": ENGINE_APPLE, "kind": "video", "mode": VIDEO_FRAME_MODE_SPREAD, "frames": options.video_frame_count, "maxEdge": max_edge}
                else:
                    times = [single_frame_time(duration, options.video_frame_position)]
                    settings = {"engine": ENGINE_APPLE, "kind": "video", "mode": options.video_frame_mode, "position": options.video_frame_position, "maxEdge": max_edge}
                frames = take_frames(times, lambda moment: self._classify_frame(file.path, max_edge, moment))
        except ImageUnreadable as error:
            raise TaggingError("That image could not be read", status=400) from error
        except VideoHasNoPicture as error:
            raise TaggingError("That file has no picture, so there is nothing to tag", status=400) from error
        except VideoHasNoLength as error:
            raise TaggingError("That video has no length, so no frames could be taken from it", status=400) from error
        except NoFrameTaken as error:
            raise TaggingError("No frame could be taken from that video, so it was left pending", status=400) from error
        except VideoUnreadable as error:
            raise TaggingError("That video could not be read", status=400) from error
        except AppleVisionUnavailable as error:
            raise TaggingError(str(error), status=400, lasting=True) from error
        except AppleVisionFailed as error:
            raise TaggingError(str(error), status=422) from error
        chosen = frames[0] if len(frames) == 1 else share_of_frames(({tag.name for tag in frame if tag.confidence >= APPLE_FRAME_SHOWS_AT} for frame in frames), len(frames))
        applied, queued = split_by_threshold(chosen, options.threshold, options.max_tags)
        ids = self._tags.import_apple([tag.name for tag in (*applied, *queued)])
        stamp = TaggingStamp(
            engine=ENGINE_APPLE, model=APPLE_MODEL_NAME, vocabulary_version=self._tags.vocabulary_version(), input_settings=settings, tagged_at=self._clock.now().isoformat(),
        )
        return _Outcome(applied=[(ids[tag.name], tag.confidence) for tag in applied], queued=[(ids[tag.name], tag.confidence) for tag in queued], stamp=stamp, proposals=[])

    def _classify_frame(self, path: str, max_edge: int, at_seconds: float | None) -> list[ChosenTag]:
        """Apple's labels for the picture (the frame at at_seconds for a video) as tags: names made, labels under the floor dropped, the best confidence kept for a name made twice."""
        labels = with_resized_jpeg(self._ffmpeg, path, max_edge, self._apple.classify, at_seconds=at_seconds)
        best: dict[str, float] = {}
        for label, confidence in labels:
            name = apple_tag_name(label)
            if name is not None and confidence >= APPLE_MIN_CONFIDENCE:
                best[name] = max(best.get(name, 0.0), confidence)
        return [ChosenTag(name, confidence) for name, confidence in best.items()]

    def _model_input(self, file: TaggedFile, options: TaggingOptions) -> ModelInput:
        """The images (or the proxy video) to send for the file, and the settings they were made with. Raises TaggingError when the file cannot be read."""
        max_edge = options.image_max_edge
        if file.kind == "image":
            try:
                image = resized_jpeg_data_url(self._ffmpeg, file.path, max_edge)
            except ImageUnreadable as error:
                raise TaggingError("That image could not be read", status=400) from error
            return ModelInput([image], {"kind": "image", "maxEdge": max_edge}, frames_answered_each=False)
        path = file.path
        try:
            if options.video_input == VIDEO_INPUT_PROXY:
                return self._proxy_input(file, options)
            duration = video_duration(self._ffmpeg, path)
            if options.video_frame_mode == VIDEO_FRAME_MODE_SPREAD:
                images = frame_urls(self._ffmpeg, path, spread_frame_times(duration, options.video_frame_count), max_edge)
                settings = {"kind": "video", "mode": VIDEO_FRAME_MODE_SPREAD, "frames": options.video_frame_count, "maxEdge": max_edge}
                return ModelInput(images, settings, frames_answered_each=True)
            images = frame_urls(self._ffmpeg, path, [single_frame_time(duration, options.video_frame_position)], max_edge)
            settings = {"kind": "video", "mode": options.video_frame_mode, "position": options.video_frame_position, "maxEdge": max_edge}
            return ModelInput(images, settings, frames_answered_each=False)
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
        return ModelInput([], proxy_settings(quality), frames_answered_each=False, proxy_video="data:video/mp4;base64," + base64.b64encode(data).decode("ascii"))
