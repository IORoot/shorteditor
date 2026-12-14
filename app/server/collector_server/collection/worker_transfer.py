from __future__ import annotations

from ..shared.worker import Worker
from .file_transfer import TransferError

# Runs on the worker: <operation> <source> <destination>. Prints "made: <folder>" for each folder it creates, and on
# failure prints "error: <why>" and exits 2. A copy is checked by size and checksum before it counts.
TRANSFER_SCRIPT = """
import hashlib, os, shutil, sys
operation, source, destination = sys.argv[1:4]


def fail(why):
    print("error: " + why)
    sys.exit(2)


def checksum(path):
    digest = hashlib.blake2b()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def prepare():
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    if os.path.lexists(destination):
        fail("Destination already exists: " + destination)


def copy():
    prepare()
    shutil.copy2(source, destination)
    if checksum(source) != checksum(destination):
        os.remove(destination)
        fail("Verification failed for " + os.path.basename(source))


try:
    if operation == "mkdirs":
        missing, folder = [], os.path.dirname(destination)
        while folder and not os.path.isdir(folder):
            missing.append(folder)
            folder = os.path.dirname(folder)
        for path in reversed(missing):
            os.mkdir(path)
            print("made: " + path)
    elif operation == "move":
        prepare()
        if os.stat(source).st_dev == os.stat(os.path.dirname(destination)).st_dev:
            os.rename(source, destination)
        else:
            shutil.copy2(source, destination)
            if checksum(source) != checksum(destination):
                os.remove(destination)
                fail("Verification failed for " + os.path.basename(source))
            os.remove(source)
    elif operation == "exists":
        print("exists: " + ("yes" if os.path.lexists(source) else "no"))
    elif operation == "remove":
        os.remove(source)
    elif operation == "rmdir":
        if os.path.isdir(source):
            if os.listdir(source) == [".DS_Store"]:
                os.remove(os.path.join(source, ".DS_Store"))
            os.rmdir(source)
    elif operation == "copy":
        copy()
    elif operation == "link":
        prepare()
        os.symlink(source, destination)
    else:
        fail("Unknown operation " + operation)
except SystemExit:
    raise
except Exception as error:
    fail(str(getattr(error, "strerror", None) or error))
"""
_FAILED = 2


class WorkerTransfer:
    """FileTransfer's methods, run on a worker over its SSH connection. Paths are paths on the worker. Nothing touches this computer's disk."""

    def __init__(self, worker: Worker) -> None:
        self._worker = worker

    def make_folders(self, destination: str) -> list[str]:
        """Creates any missing parent folders for destination on the worker and returns them, outermost first."""
        lines = self._run("mkdirs", "", destination)
        return [line[len("made: "):] for line in lines if line.startswith("made: ")]

    def move(self, source: str, destination: str) -> None:
        self._run("move", source, destination)

    def copy(self, source: str, destination: str) -> None:
        self._run("copy", source, destination)

    def link(self, source: str, destination: str) -> None:
        self._run("link", source, destination)

    def exists(self, path: str) -> bool:
        return "exists: yes" in self._run("exists", path, "")

    def remove(self, path: str) -> None:
        self._run("remove", path, "")

    def remove_folder(self, folder: str) -> None:
        """Removes a folder on the worker once it is empty. A folder that still holds files raises TransferError."""
        self._run("rmdir", folder, "")

    def _run(self, operation: str, source: str, destination: str) -> list[str]:
        lines: list[str] = []
        code = self._worker.run(["python3", "-c", TRANSFER_SCRIPT, operation, source, destination], lines.append)  # an argument list: the worker quotes every path
        if code != 0:
            reason = next((line for line in lines if line.startswith("error: ")), None)
            if code == _FAILED and reason:
                raise TransferError(reason[len("error: "):])
            raise TransferError(f"the {operation} did not run on the worker (exit {code})")
        return lines
