from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_KEY_URL = "https://openrouter.ai/api/v1/key"  # read-only: says whether the key is accepted
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"  # read-only: the model listing


class OpenRouterError(Exception):
    """OpenRouter could not answer, for a reason the user can read as it is."""


class OpenRouterRefused(Exception):
    """OpenRouter would not look at what was sent (HTTP 422)."""


class OpenRouterVideoRejected(OpenRouterError):
    """OpenRouter rejected a video for its length, size or resolution. A smaller or shorter video may be accepted."""


class OpenRouterOutOfCredit(OpenRouterError):
    """The OpenRouter account has no credit left, so nothing can be sent until credit is added."""


_VIDEO_LIMIT_WORDS = re.compile(r"too long|too large|too big|file size|unsupported (video )?resolution|resolution is not supported", re.IGNORECASE)
_CREDIT_WORDS = re.compile(r"out of credits?|insufficient credits?|not enough credits?|requires more credits?", re.IGNORECASE)


def send(model: str, messages: list[dict[str, Any]], key: str) -> tuple[str, str]:
    """The model's answer text and why it stopped ("length" when it ran out of room)."""
    body = json.dumps({"model": model, "messages": messages}).encode("utf-8")
    request = urllib.request.Request(OPENROUTER_URL, data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            reply = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        text = _openrouter_error_text(error)
        if error.code == 402 or _CREDIT_WORDS.search(text):
            raise OpenRouterOutOfCredit(_with_text("OpenRouter says the account is out of credit. Add credit at OpenRouter", text)) from error
        if error.code in (400, 413, 422) and _VIDEO_LIMIT_WORDS.search(text):
            raise OpenRouterVideoRejected(_with_text("OpenRouter would not accept the video, because it is too long, too large or at an unsupported resolution", text)) from error
        if error.code == 422:
            raise OpenRouterRefused() from error
        if error.code in (401, 403):
            raise OpenRouterError("OpenRouter did not accept the key. Check it in Settings") from error
        if error.code == 404:
            raise OpenRouterError(f"OpenRouter does not know the model {model}. Check the model in Settings") from error
        raise OpenRouterError(f"OpenRouter answered {error.code}. Try again, or check the model in Settings") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise OpenRouterError("Could not reach OpenRouter. Check the connection") from error
    try:
        choice = reply["choices"][0]
        return str(choice["message"]["content"] or ""), str(choice.get("finish_reason") or "")
    except (KeyError, IndexError, TypeError) as error:
        raise OpenRouterError("OpenRouter sent an answer the stage could not read") from error


@dataclass(frozen=True)
class Check:
    passed: bool
    error: str | None = None  # the text the user reads when the check fails


@dataclass(frozen=True)
class ConnectionCheck:
    key_accepted: Check
    model_exists: Check
    input_types: list[str] = field(default_factory=list)  # empty when OpenRouter reports none


def _get_json(url: str, key: str) -> Any:
    """A read-only GET to OpenRouter. Sends no frames, video or prompt text."""
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        text = _openrouter_error_text(error)
        if error.code in (401, 403):
            raise OpenRouterError(_with_text("OpenRouter did not accept the key. Check it in Settings", text)) from error
        raise OpenRouterError(_with_text(f"OpenRouter answered {error.code}. Try again later", text)) from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise OpenRouterError("Could not reach OpenRouter. Check the connection") from error
    except ValueError as error:
        raise OpenRouterError("OpenRouter sent an answer the app could not read") from error


def _openrouter_error_text(error: urllib.error.HTTPError) -> str:
    try:
        message = json.loads(error.read().decode("utf-8"))["error"]["message"]
    except Exception:
        return ""
    return str(message) if message else ""


def _with_text(message: str, text: str) -> str:
    return f"{message}. OpenRouter said: {text}" if text else message


def check_connection(key: str, model: str) -> ConnectionCheck:
    """Asks OpenRouter whether the key is accepted and whether the model ID exists, with no frames or prompt sent."""
    try:
        _get_json(OPENROUTER_KEY_URL, key)
        key_check = Check(True)
    except OpenRouterError as error:
        key_check = Check(False, str(error))
    try:
        listing = _get_json(OPENROUTER_MODELS_URL, key)
        entries = listing.get("data") if isinstance(listing, dict) else None
        if not isinstance(entries, list):
            raise OpenRouterError("OpenRouter sent an answer the app could not read")
        entry = next((item for item in entries if isinstance(item, dict) and item.get("id") == model), None)
        if entry is None:
            return ConnectionCheck(key_check, Check(False, f"OpenRouter does not know the model {model}. Check the model in Settings"))
        architecture = entry.get("architecture") or {}
        modalities = architecture.get("input_modalities") if isinstance(architecture, dict) else None
        input_types = [str(item) for item in modalities] if isinstance(modalities, list) else []
        return ConnectionCheck(key_check, Check(True), input_types)
    except OpenRouterError as error:
        return ConnectionCheck(key_check, Check(False, str(error)))
