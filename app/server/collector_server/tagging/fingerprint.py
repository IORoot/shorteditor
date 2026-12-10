from __future__ import annotations

import hashlib
import os

SAMPLE_BYTES = 64 * 1024  # read from the start and from the end of the file, never the whole of a big video


def fingerprint(path: str) -> str:
    """A file's identity: its size and a hash of its first and last bytes. It does not depend on the name or the folder, so a moved or renamed file keeps it."""
    size = os.path.getsize(path)
    digest = hashlib.sha256(str(size).encode())
    with open(path, "rb") as handle:
        digest.update(handle.read(SAMPLE_BYTES))
        if size > SAMPLE_BYTES:
            handle.seek(max(SAMPLE_BYTES, size - SAMPLE_BYTES))
            digest.update(handle.read(SAMPLE_BYTES))
    return f"{size}-{digest.hexdigest()}"
