from __future__ import annotations

import hashlib
import os
import shutil


class TransferError(Exception):
    pass


class FileTransfer:
    def move(self, source: str, destination: str) -> None:
        self._prepare(destination)
        if self._same_device(source, os.path.dirname(destination)):
            os.rename(source, destination)
            return
        self.copy(source, destination)
        os.remove(source)

    def copy(self, source: str, destination: str) -> None:
        self._prepare(destination)
        shutil.copy2(source, destination)
        if self.checksum(source) != self.checksum(destination):
            os.remove(destination)
            raise TransferError(f"Verification failed for {os.path.basename(source)}")

    def link(self, source: str, destination: str) -> None:
        self._prepare(destination)
        os.symlink(source, destination)

    @staticmethod
    def exists(path: str) -> bool:
        """Whether anything is at path, a broken link included."""
        return os.path.lexists(path)

    @staticmethod
    def remove(path: str) -> None:
        os.remove(path)

    @staticmethod
    def remove_folder(folder: str) -> None:
        """Removes a folder once it is empty. Finder's .DS_Store doesn't count as content. A folder that still holds files raises OSError."""
        if not os.path.isdir(folder):
            return
        if os.listdir(folder) == [".DS_Store"]:
            os.remove(os.path.join(folder, ".DS_Store"))
        os.rmdir(folder)

    @staticmethod
    def checksum(path: str) -> str:
        digest = hashlib.blake2b()
        with open(path, "rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    @staticmethod
    def make_folders(destination: str) -> list[str]:
        """Creates any missing parent folders for destination and returns them, outermost first."""
        missing: list[str] = []
        folder = os.path.dirname(destination)
        while folder and not os.path.isdir(folder):
            missing.append(folder)
            folder = os.path.dirname(folder)
        created = list(reversed(missing))
        for path in created:
            os.mkdir(path)
        return created

    @staticmethod
    def _prepare(destination: str) -> None:
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        if os.path.lexists(destination):
            raise FileExistsError(f"Destination already exists: {destination}")

    @staticmethod
    def _same_device(source: str, directory: str) -> bool:
        return os.stat(source).st_dev == os.stat(directory).st_dev
