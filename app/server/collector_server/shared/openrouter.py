from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterError(Exception):
    """OpenRouter could not answer, for a reason the user can read as it is."""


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
