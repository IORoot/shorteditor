from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .camel_model import CamelModel

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MODELS_URL = "https://openrouter.ai/api/v1/models"
MODELS_TIMEOUT_SECONDS = 10
LOAD_FAILED = "Could not load the list of models from OpenRouter"


class OpenRouterError(Exception):
    """OpenRouter could not answer, for a reason the user can read as it is."""

    def __init__(self, message: str = "", *, lasting: bool = False) -> None:
        super().__init__(message)
        self.lasting = lasting  # the next request will fail the same way until the user changes something: the key, the model or the connection


class OpenRouterRefused(Exception):
    """OpenRouter would not look at what was sent (HTTP 422)."""


def send(model: str, messages: list[dict[str, Any]], key: str) -> tuple[str, str]:
    """The model's answer text and why it stopped ("length" when it ran out of room)."""
    body = json.dumps({"model": model, "messages": messages}).encode("utf-8")
    request = urllib.request.Request(OPENROUTER_URL, data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            reply = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code == 422:
            raise OpenRouterRefused() from error
        if error.code in (401, 403):
            raise OpenRouterError("OpenRouter did not accept the key. Check it in Settings", lasting=True) from error
        if error.code == 404:
            raise OpenRouterError(f"OpenRouter does not know the model {model}. Check the model in Settings", lasting=True) from error
        raise OpenRouterError(f"OpenRouter answered {error.code}. Try again, or check the model in Settings") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise OpenRouterError("Could not reach OpenRouter. Check the connection", lasting=True) from error
    try:
        choice = reply["choices"][0]
        return str(choice["message"]["content"] or ""), str(choice.get("finish_reason") or "")
    except (KeyError, IndexError, TypeError) as error:
        raise OpenRouterError("OpenRouter sent an answer the stage could not read") from error


class VisionModel(CamelModel):
    """A model that can be sent an image: its OpenRouter id, the name it is shown under, and whether it also takes video."""

    id: str
    name: str
    video: bool = False


def _vision_model(entry: object) -> VisionModel | None:
    """The model an entry on OpenRouter's list describes, or None when it takes no images or is not shaped as expected."""
    if not isinstance(entry, dict):
        return None
    model_id, architecture = entry.get("id"), entry.get("architecture")
    if not isinstance(model_id, str) or not model_id or not isinstance(architecture, dict):
        return None
    modalities = architecture.get("input_modalities")
    if not isinstance(modalities, list) or "image" not in modalities:
        return None
    name = entry.get("name")
    return VisionModel(id=model_id, name=name if isinstance(name, str) and name else model_id, video="video" in modalities)


def vision_models() -> list[VisionModel]:
    """The models on OpenRouter's public list that take images, sorted by name. Sends no key and nothing else about the user. An entry that is not shaped as expected is skipped."""
    try:
        with urllib.request.urlopen(urllib.request.Request(MODELS_URL), timeout=MODELS_TIMEOUT_SECONDS) as response:
            listed = json.loads(response.read().decode("utf-8"))["data"]
        if not isinstance(listed, list):
            raise ValueError("The model list is not a list")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as error:
        raise OpenRouterError(LOAD_FAILED) from error
    found = [model for model in map(_vision_model, listed) if model is not None]
    return sorted(found, key=lambda model: (model.name.casefold(), model.id))
