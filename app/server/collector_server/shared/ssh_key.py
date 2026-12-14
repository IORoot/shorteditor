from __future__ import annotations

import base64
import hashlib
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization


class KeyRefused(ValueError):
    """The text is not a key this app can use. The message never repeats the text."""


@dataclass(frozen=True)
class KeyInfo:
    """What the app may show about a key: its type and fingerprint. Never the key itself."""

    key_type: str  # for example ssh-ed25519
    fingerprint: str  # SHA256 of the public key, in the form ssh-keygen prints


def describe_key(text: str) -> KeyInfo:
    """Reads an OpenSSH private key and returns its type and fingerprint. Refuses anything else."""
    try:
        key = serialization.load_ssh_private_key(text.strip().encode() + b"\n", password=None)
    except TypeError as error:  # the key is encrypted with a passphrase, which batch mode cannot ask for
        raise KeyRefused("That key has a passphrase. Use a key without one, because the app cannot type it in") from error
    except UnsupportedAlgorithm as error:
        raise KeyRefused("That key uses a format this app cannot read") from error
    except (ValueError, IndexError) as error:
        raise KeyRefused("That is not an OpenSSH private key") from error
    public = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).split()
    digest = base64.b64encode(hashlib.sha256(base64.b64decode(public[1])).digest()).decode().rstrip("=")
    return KeyInfo(key_type=public[0].decode(), fingerprint=f"SHA256:{digest}")


@contextmanager
def key_file(text: str) -> Iterator[str]:
    """The key written to a private temporary file for one use, removed afterwards even when the use fails."""
    descriptor, path = tempfile.mkstemp(prefix="short-editor-key-")
    try:
        os.chmod(path, 0o600)  # only this user can read it
        with os.fdopen(descriptor, "w") as file:
            file.write(text.strip() + "\n")
        yield path
    finally:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
