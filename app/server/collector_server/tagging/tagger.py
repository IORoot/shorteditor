from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Any

from collector_server.shared.clock import Clock
from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.openrouter import OpenRouterError, OpenRouterRefused

from .file_repository import FileListing, FileRepository, TaggingStamp
from .image_input import ImageUnreadable, resized_jpeg_data_url
from .model_answer import ChosenTag, KnownNames, ParsedAnswer, build_messages, build_video_messages, parse_frames_reply, parse_reply
from .options_repository import VIDEO_FRAME_MODE_SPREAD, TaggingOptions, TaggingOptionsRepository
from .proposal_queue import ProposalQueue
from .proposal_store import FileProposal
from .tag_repository import Tag, TagRepository
from .video_input import NoFrameTaken, VideoHasNoLength, VideoHasNoPicture, VideoUnreadable, frame_urls, single_frame_time, spread_frame_times, video_duration

ENGINE_OPENROUTER = "openrouter"
UNREADABLE_REPLY = "OpenRouter sent an answer that could not be read, so the file was left as it was. Try again"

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

    def messages(self, offered_names: Sequence[str]) -> list[dict[str, Any]]:
        return build_video_messages(offered_names, self.images) if self.frames_answered_each else build_messages(offered_names, self.images[0])

    def parse(self, text: str, known: KnownNames) -> ParsedAnswer | None:
        return parse_frames_reply(text, known, len(self.images)) if self.frames_answered_each else parse_reply(text, known)


class TaggingError(Exception):
    """Tagging a file did not work, and the file is left as it was. The message is for the user."""

    def __init__(self, message: str, *, status: int) -> None:
        super().__init__(message)
        self.status = status  # the HTTP status the API answers with


class Tagger:
    """Tags one file: sends its image, or the frames of its video, to the model with the offered tags, and stores the tags it chose, and the new tags it proposed, with the settings used."""

    def __init__(
        self, files: FileRepository, tags: TagRepository, proposals: ProposalQueue, options: TaggingOptionsRepository, clock: Clock, ffmpeg: FfmpegRunner,
        *, send: Send, key: Callable[[], str | None], model: Callable[[], str],
    ) -> None:
        self._files, self._tags, self._proposals, self._options, self._clock, self._ffmpeg = files, tags, proposals, options, clock, ffmpeg
        self._send, self._key, self._model = send, key, model

    def pipeline_model(self) -> str:
        """The model the pipeline uses (Settings, else the default): what tagging uses when no model is chosen for it."""
        return self._model()

    def tag(self, file_id: int) -> FileListing:
        """Tag the file, replacing any tags it had. Raises TaggingError, changing nothing, when it cannot be done."""
        file = self._files.get(file_id)
        if file is None:
            raise TaggingError("That file is not in the library", status=404)
        key = self._key()
        if not key:
            raise TaggingError("Add your OpenRouter key in Settings", status=400)
        vocabulary, version = self._tags.list_with_version()
        offered = {tag.name: tag.id for tag in vocabulary if tag.offered}  # primary names only: aliases are never sent
        if not offered:
            raise TaggingError("Add some tags offered to the AI model first", status=400)
        options = self._options.get()
        model_input = self._model_input(file.kind, file.path, options)
        model = options.model or self._model()
        try:
            text, _ = self._send(model, model_input.messages(sorted(offered)), key)
        except OpenRouterRefused as error:
            raise TaggingError(f"OpenRouter would not look at this {file.kind}, so it was left pending", status=422) from error
        except OpenRouterError as error:
            raise TaggingError(str(error), status=502) from error
        except (ValueError, OSError) as error:  # e.g. a reply that was not JSON; the file is left as it was
            raise TaggingError(UNREADABLE_REPLY, status=502) from error
        parsed = model_input.parse(text, _known_names(vocabulary, self._proposals.rejected_names()))
        if parsed is None:
            raise TaggingError("The model's answer could not be read, so the file was left pending. Try again", status=502)
        ids = {tag.name: tag.id for tag in vocabulary}
        stamp = TaggingStamp(
            engine=ENGINE_OPENROUTER, model=model, vocabulary_version=version,
            input_settings=model_input.settings, tagged_at=self._clock.now().isoformat(),
        )
        applied, queued = split_by_threshold(parsed.tags, options.threshold, options.max_tags)
        self._files.replace_tags(
            file_id, applied=[(offered[tag.name], tag.confidence) for tag in applied], queued=[(offered[tag.name], tag.confidence) for tag in queued], stamp=stamp,
            proposals=[FileProposal(p.name, p.confidence, ids.get(p.suggested_primary) if p.suggested_primary else None) for p in parsed.proposals],
        )
        listing = self._files.listing(file_id)
        assert listing is not None
        return listing

    def _model_input(self, kind: str, path: str, options: TaggingOptions) -> ModelInput:
        """The images to send for the file, and the settings they were made with. Raises TaggingError when the file cannot be read."""
        max_edge = options.image_max_edge
        if kind == "image":
            try:
                image = resized_jpeg_data_url(self._ffmpeg, path, max_edge)
            except ImageUnreadable as error:
                raise TaggingError("That image could not be read", status=400) from error
            return ModelInput([image], {"kind": "image", "maxEdge": max_edge}, frames_answered_each=False)
        try:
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
