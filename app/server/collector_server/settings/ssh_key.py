from __future__ import annotations

import base64
import os
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter
from pydantic import Field

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.errors import InvalidInputError, guarded
from collector_server.shared.ssh_key import KeyInfo, KeyRefused, describe_key

from .app_settings import AppSettings

SSH_KEY_SETTING = "ssh_key"  # the pasted key, encrypted. A secret setting: backup export leaves it out
KEY_ENV = "SHORT_EDITOR_SSH_KEY"  # the key text itself, from the environment
SECRET_ENV = "SHORT_EDITOR_SECRET"  # from the environment only; it is never stored
KEY_FILE_NAME = "ssh_key"  # a key file in the data folder
_MAX_KEY_LENGTH = 20000
_SECRET_NEEDED = "Set SHORT_EDITOR_SECRET before pasting a key, so that the key can be stored encrypted"
_SECRET_MISSING_FOR_READ = "The pasted key cannot be read until SHORT_EDITOR_SECRET is set"
_SECRET_CHANGED = "The pasted key cannot be read with this SHORT_EDITOR_SECRET. Paste the key again"

KeySource = Literal["environment", "file", "pasted", "none"]


class KeyStatus(CamelModel):
    """The key the workers will use. Only where it came from and what it is: never the key itself."""

    source: KeySource
    key_type: str | None = None
    fingerprint: str | None = None
    error: str | None = None  # why the key in use cannot be read, in words
    paste_blocked: str | None = None  # why a key cannot be pasted now; None when it can


class SshKeyPaste(CamelModel):
    key: str = Field(max_length=_MAX_KEY_LENGTH)


class SshKeySources:
    """Where the SSH key comes from, checked in order: the environment, a file in the data folder, then a pasted key."""

    def __init__(self, settings: AppSettings, data_dir: str | None) -> None:
        self._settings, self._data_dir = settings, data_dir

    def active_text(self) -> str | None:
        """The key text the next SSH connection uses, or None when there is no usable key."""
        source, text, _ = self._active()
        return text if source is not None else None

    def status(self) -> KeyStatus:
        source, text, problem = self._active()
        info: KeyInfo | None = None
        if text is not None:
            try:
                info = describe_key(text)
            except KeyRefused as error:
                problem = str(error)
        return KeyStatus(
            source=source or "none", key_type=info.key_type if info else None, fingerprint=info.fingerprint if info else None,
            error=problem, paste_blocked=None if self._secret() else _SECRET_NEEDED,
        )

    def paste(self, text: str) -> KeyStatus:
        """Stores a pasted key, encrypted. Refused without the secret, because the key would then be kept in plain text."""
        secret = self._secret()
        if not secret:
            raise InvalidInputError(_SECRET_NEEDED)
        key = text.strip()
        if not key:
            raise InvalidInputError("Paste the whole private key, from its BEGIN line to its END line")
        try:
            describe_key(key)
        except KeyRefused as error:
            raise InvalidInputError(str(error)) from error
        self._settings.put(SSH_KEY_SETTING, self._fernet_for(secret).encrypt(key.encode()).decode())
        return self.status()

    def remove_pasted(self) -> KeyStatus:
        self._settings.put(SSH_KEY_SETTING, None)
        return self.status()

    def _active(self) -> tuple[KeySource | None, str | None, str | None]:
        """The source in use, its text and, when the text cannot be used, why."""
        environment = os.environ.get(KEY_ENV, "").strip()
        if environment:
            return "environment", environment, None
        from_file = self._file_text()
        if from_file:
            return "file", from_file, None
        token = self._settings.get(SSH_KEY_SETTING)
        if token:
            return self._read_pasted(token)
        return None, None, None

    def _file_text(self) -> str | None:
        if not self._data_dir:
            return None
        path = os.path.join(self._data_dir, KEY_FILE_NAME)
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as file:
            return file.read().strip() or None

    def _read_pasted(self, token: str) -> tuple[KeySource, str | None, str | None]:
        secret = self._secret()
        if not secret:
            return "pasted", None, _SECRET_MISSING_FOR_READ
        try:
            return "pasted", self._fernet_for(secret).decrypt(token.encode()).decode(), None
        except InvalidToken:
            return "pasted", None, _SECRET_CHANGED

    @staticmethod
    def _secret() -> str | None:
        return os.environ.get(SECRET_ENV) or None

    @staticmethod
    def _fernet_for(secret: str) -> Fernet:
        """A key for encrypting, derived from the secret. Authenticated, so a changed token is refused rather than decrypted wrongly."""
        derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"short-editor ssh key").derive(secret.encode())
        return Fernet(base64.urlsafe_b64encode(derived))


def build_ssh_key_router(keys: SshKeySources) -> APIRouter:
    router = APIRouter(prefix="/api/settings", tags=["settings"])

    @router.get("/ssh-key", response_model=KeyStatus)
    def read_key() -> KeyStatus:
        return keys.status()

    @router.put("/ssh-key", response_model=KeyStatus)
    def paste_key(body: SshKeyPaste) -> KeyStatus:
        return guarded(lambda: keys.paste(body.key))

    @router.delete("/ssh-key", response_model=KeyStatus)
    def remove_key() -> KeyStatus:
        return keys.remove_pasted()

    return router
