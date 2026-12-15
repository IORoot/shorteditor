from __future__ import annotations

import base64
import json
import os
import shutil
from typing import Protocol

from .worker import Worker

# Runs on the worker: one file operation per call, arguments from the argument list (never a shell string). A result prints
# as "result: <json>"; an operating system error prints "error: <errno> <why>" and exits 2.
FILES_SCRIPT = """
import base64, json, os, shutil, sys
op, args = sys.argv[1], sys.argv[2:]
def out(value):
    print("result: " + json.dumps(value))
def nearest(path):
    while not os.path.exists(path) and os.path.dirname(path) != path:
        path = os.path.dirname(path)
    return path
try:
    if op == "isdir": out(os.path.isdir(args[0]))
    elif op == "isfile": out(os.path.isfile(args[0]))
    elif op == "exists": out(os.path.exists(args[0]))
    elif op == "lexists": out(os.path.lexists(args[0]))
    elif op == "islink": out(os.path.islink(args[0]))
    elif op == "realpath": out(os.path.realpath(args[0]))
    elif op == "listdir": out(sorted(os.listdir(args[0])))
    elif op == "makedirs": os.makedirs(args[0], exist_ok=True); out(True)
    elif op == "remove":
        try:
            os.remove(args[0])
        except FileNotFoundError:
            pass
        out(True)
    elif op == "rmtree": shutil.rmtree(args[0], ignore_errors=True); out(True)
    elif op == "replace": os.replace(args[0], args[1]); out(True)
    elif op == "copy": shutil.copy2(args[0], args[1]); out(True)
    elif op == "size": out(os.path.getsize(args[0]))
    elif op == "free": out(shutil.disk_usage(nearest(args[0])).free)
    elif op == "mtime": out(os.path.getmtime(args[0]))
    elif op == "created":
        info = os.stat(args[0])
        out(getattr(info, "st_birthtime", info.st_mtime))
    elif op == "touch": open(args[0], "a").close(); out(True)
    elif op == "read_text":
        with open(args[0], encoding="utf-8") as file: out(file.read())
    elif op == "write_text":
        with open(args[0], "w", encoding="utf-8") as file: file.write(args[1])
        out(True)
    elif op == "read_bytes":
        with open(args[0], "rb") as file: out(base64.b64encode(file.read()).decode())
    else:
        print("error: 22 unknown operation"); sys.exit(2)
except OSError as error:
    print("error: " + str(error.errno) + " " + str(error.strerror)); sys.exit(2)
"""
_RESULT = "result: "
_ERROR = "error: "
_NOT_FOUND = "2"  # errno ENOENT


class Files(Protocol):
    """The file operations a pass needs, on the disk the batch's files are on: this computer's, or a worker's."""

    def isdir(self, path: str) -> bool: ...
    def isfile(self, path: str) -> bool: ...
    def exists(self, path: str) -> bool: ...
    def lexists(self, path: str) -> bool: ...
    def islink(self, path: str) -> bool: ...
    def realpath(self, path: str) -> str: ...
    def listdir(self, path: str) -> list[str]: ...  # sorted; OSError when it cannot be read
    def makedirs(self, path: str) -> None: ...
    def remove(self, path: str) -> None: ...  # a missing file is not an error
    def rmtree(self, path: str) -> None: ...  # errors are ignored
    def replace(self, source: str, target: str) -> None: ...
    def copy(self, source: str, target: str) -> None: ...
    def size(self, path: str) -> int: ...  # FileNotFoundError when it is missing
    def free(self, path: str) -> int: ...  # bytes free on the disk that holds path, or on the nearest folder above it that exists
    def mtime(self, path: str) -> float: ...
    def created(self, path: str) -> float: ...  # when the file was made, or last changed where that is not kept
    def touch(self, path: str) -> None: ...
    def read_text(self, path: str) -> str: ...
    def write_text(self, path: str, text: str) -> None: ...
    def read_bytes(self, path: str) -> bytes: ...


class LocalFiles:
    """Files on this computer's own disk."""

    def isdir(self, path: str) -> bool:
        return os.path.isdir(path)

    def isfile(self, path: str) -> bool:
        return os.path.isfile(path)

    def exists(self, path: str) -> bool:
        return os.path.exists(path)

    def lexists(self, path: str) -> bool:
        return os.path.lexists(path)

    def islink(self, path: str) -> bool:
        return os.path.islink(path)

    def realpath(self, path: str) -> str:
        return os.path.realpath(path)

    def listdir(self, path: str) -> list[str]:
        return sorted(os.listdir(path))

    def makedirs(self, path: str) -> None:
        os.makedirs(path, exist_ok=True)

    def remove(self, path: str) -> None:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

    def rmtree(self, path: str) -> None:
        shutil.rmtree(path, ignore_errors=True)

    def replace(self, source: str, target: str) -> None:
        os.replace(source, target)

    def copy(self, source: str, target: str) -> None:
        shutil.copy2(source, target)

    def size(self, path: str) -> int:
        return os.path.getsize(path)

    def free(self, path: str) -> int:
        while not os.path.exists(path) and os.path.dirname(path) != path:
            path = os.path.dirname(path)
        return shutil.disk_usage(path).free

    def mtime(self, path: str) -> float:
        return os.path.getmtime(path)

    def created(self, path: str) -> float:
        info = os.stat(path)
        return getattr(info, "st_birthtime", info.st_mtime)

    def touch(self, path: str) -> None:
        open(path, "a").close()

    def read_text(self, path: str) -> str:
        with open(path, encoding="utf-8") as file:
            return file.read()

    def write_text(self, path: str, text: str) -> None:
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)

    def read_bytes(self, path: str) -> bytes:
        with open(path, "rb") as file:
            return file.read()


LOCAL_FILES = LocalFiles()


class RemoteFiles:
    """Files on a worker's disk, reached with one remote command per operation over the worker's own connection.

    An unreachable worker raises WorkerUnreachable, so a pass that loses its worker waits for it. A path the worker
    cannot read raises OSError, FileNotFoundError when it is missing, as a local disk would.
    """

    def __init__(self, worker: Worker) -> None:
        self._worker = worker

    def _call(self, op: str, *args: str):  # noqa: ANN202 - whatever the operation answers, as JSON
        lines: list[str] = []
        code = self._worker.run(["python3", "-c", FILES_SCRIPT, op, *args], lines.append)
        if code != 0:
            why = next((line[len(_ERROR):] for line in lines if line.startswith(_ERROR)), "")
            number, _, text = why.partition(" ")
            if number == _NOT_FOUND:
                raise FileNotFoundError(2, text or "No such file or directory", args[0] if args else "")
            raise OSError(f"{op} failed on the worker: {text or f'exit {code}'}")
        answer = next((line[len(_RESULT):] for line in reversed(lines) if line.startswith(_RESULT)), None)  # anything else is terminal noise
        if answer is None:
            raise OSError(f"{op} on the worker gave no answer")
        return json.loads(answer)

    def isdir(self, path: str) -> bool:
        return bool(self._call("isdir", path))

    def isfile(self, path: str) -> bool:
        return bool(self._call("isfile", path))

    def exists(self, path: str) -> bool:
        return bool(self._call("exists", path))

    def lexists(self, path: str) -> bool:
        return bool(self._call("lexists", path))

    def islink(self, path: str) -> bool:
        return bool(self._call("islink", path))

    def realpath(self, path: str) -> str:
        return str(self._call("realpath", path))

    def listdir(self, path: str) -> list[str]:
        return list(self._call("listdir", path))

    def makedirs(self, path: str) -> None:
        self._call("makedirs", path)

    def remove(self, path: str) -> None:
        self._call("remove", path)

    def rmtree(self, path: str) -> None:
        self._call("rmtree", path)

    def replace(self, source: str, target: str) -> None:
        self._call("replace", source, target)

    def copy(self, source: str, target: str) -> None:
        self._call("copy", source, target)

    def size(self, path: str) -> int:
        return int(self._call("size", path))

    def free(self, path: str) -> int:
        return int(self._call("free", path))

    def mtime(self, path: str) -> float:
        return float(self._call("mtime", path))

    def created(self, path: str) -> float:
        return float(self._call("created", path))

    def touch(self, path: str) -> None:
        self._call("touch", path)

    def read_text(self, path: str) -> str:
        return str(self._call("read_text", path))

    def write_text(self, path: str, text: str) -> None:
        self._call("write_text", path, text)

    def read_bytes(self, path: str) -> bytes:
        return base64.b64decode(self._call("read_bytes", path))
