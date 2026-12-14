from __future__ import annotations

import base64
import binascii
import os
import shutil

from collector_server.shared.worker import Worker

from .stage_api import StageError

# Runs on the worker: prints a file as base64 lines ("data: ..."), then "done: <bytes sent>". A terminal would mangle raw
# bytes, so the file travels as text, a few KB a line, and is written out as it arrives. A missing file exits 2.
SEND_FILE_SCRIPT = """
import base64, sys
sent = 0
try:
    with open(sys.argv[1], "rb") as file:
        while True:
            chunk = file.read(3072)
            if not chunk:
                break
            sent += len(chunk)
            print("data: " + base64.b64encode(chunk).decode())
except OSError:
    print("error: unreadable")
    sys.exit(2)
print("done: " + str(sent))
"""
DATA_PREFIX = "data: "
DONE_PREFIX = "done: "
FINAL_FOLDER = "final_videos"


def final_root_for(data_dir: str) -> str:
    """The folder in the NAS data folder that holds the final videos copied from workers."""
    return os.path.join(data_dir, FINAL_FOLDER)


def final_batch_dir(final_root: str, batch_id: int) -> str:
    return os.path.join(final_root, str(batch_id))


def final_video_path(final_root: str, batch_id: int, number: int, file_name: str) -> str:
    """Where a card's final video is kept on the NAS: one folder for each batch, one for each card."""
    return os.path.join(final_batch_dir(final_root, batch_id), f"pass-{number}", file_name)


def fetch_file(worker: Worker, remote_path: str, local_path: str, expected_size: int) -> None:
    """Copies a file from the worker to this computer over the worker's connection, and checks it is `expected_size` bytes
    (the size the worker has). The file appears at `local_path` only when it is whole; a short or long copy is removed and
    raises StageError. An unreachable worker raises WorkerUnreachable."""
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    part = local_path + ".part"
    received, reported = 0, None
    try:
        with open(part, "wb") as out:
            def on_line(line: str) -> None:
                nonlocal received, reported
                if line.startswith(DATA_PREFIX):
                    chunk = base64.b64decode(line[len(DATA_PREFIX):], validate=True)
                    out.write(chunk)
                    received += len(chunk)
                elif line.startswith(DONE_PREFIX):
                    reported = int(line[len(DONE_PREFIX):])

            code = worker.run(["python3", "-c", SEND_FILE_SCRIPT, remote_path], on_line)
        if code != 0 or reported is None:
            raise StageError("The final video could not be copied from the worker")
        if received != expected_size or reported != expected_size:
            raise StageError(f"The copy of the final video is {received} bytes but the worker's file is {expected_size} bytes")
        os.replace(part, local_path)
    except (binascii.Error, ValueError) as error:
        raise StageError("The final video arrived damaged") from error
    finally:
        if os.path.exists(part):
            os.remove(part)


def remove_batch_copies(final_root: str | None, batch_id: int) -> None:
    """Removes a batch's final videos from the NAS. The worker's own copy goes with the batch's output folder."""
    if final_root:
        shutil.rmtree(final_batch_dir(final_root, batch_id), ignore_errors=True)
