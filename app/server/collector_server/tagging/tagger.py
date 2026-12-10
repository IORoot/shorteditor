from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from typing import Any

from collector_server.shared.clock import Clock
from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.openrouter import OpenRouterError, OpenRouterRefused

from .file_repository import FileListing, FileRepository, TaggingStamp
from .image_input import ImageUnreadable, resized_jpeg_data_url
from .model_answer import ChosenTag, KnownNames, build_messages, parse_reply
from .options_repository import TaggingOptionsRepository
from .proposal_queue import ProposalQueue
from .proposal_store import FileProposal
from .tag_repository import Tag, TagRepository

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


class TaggingError(Exception):
    """Tagging a file did not work, and the file is left as it was. The message is for the user."""

    def __init__(self, message: str, *, status: int) -> None:
        super().__init__(message)
        self.status = status  # the HTTP status the API answers with


class Tagger:
    """Tags one file: sends its image to the model with the offered tags, and stores the tags it chose, and the new tags it proposed, with the settings used."""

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
        if file.kind != "image":
            raise TaggingError("Video tagging is not available yet", status=400)
        key = self._key()
        if not key:
            raise TaggingError("Add your OpenRouter key in Settings", status=400)
        vocabulary, version = self._tags.list_with_version()
        offered = {tag.name: tag.id for tag in vocabulary if tag.offered}  # primary names only: aliases are never sent
        if not offered:
            raise TaggingError("Add some tags offered to the AI model first", status=400)
        options = self._options.get()
        try:
            image = resized_jpeg_data_url(self._ffmpeg, file.path, options.image_max_edge)
        except ImageUnreadable as error:
            raise TaggingError("That image could not be read", status=400) from error
        model = options.model or self._model()
        try:
            text, _ = self._send(model, build_messages(sorted(offered), image), key)
        except OpenRouterRefused as error:
            raise TaggingError("OpenRouter would not look at this image, so it was left pending", status=422) from error
        except OpenRouterError as error:
            raise TaggingError(str(error), status=502) from error
        except (ValueError, OSError) as error:  # e.g. a reply that was not JSON; the file is left as it was
            raise TaggingError(UNREADABLE_REPLY, status=502) from error
        parsed = parse_reply(text, _known_names(vocabulary, self._proposals.rejected_names()))
        if parsed is None:
            raise TaggingError("The model's answer could not be read, so the file was left pending. Try again", status=502)
        ids = {tag.name: tag.id for tag in vocabulary}
        stamp = TaggingStamp(
            engine=ENGINE_OPENROUTER, model=model, vocabulary_version=version,
            input_settings={"kind": "image", "maxEdge": options.image_max_edge}, tagged_at=self._clock.now().isoformat(),
        )
        applied, queued = split_by_threshold(parsed.tags, options.threshold, options.max_tags)
        self._files.replace_tags(
            file_id, applied=[(offered[tag.name], tag.confidence) for tag in applied], queued=[(offered[tag.name], tag.confidence) for tag in queued], stamp=stamp,
            proposals=[FileProposal(p.name, p.confidence, ids.get(p.suggested_primary) if p.suggested_primary else None) for p in parsed.proposals],
        )
        listing = self._files.listing(file_id)
        assert listing is not None
        return listing
