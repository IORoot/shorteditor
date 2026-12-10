from __future__ import annotations

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

from .proxy_cache import ProxyCache
from .run_store import RunStore


class MissingFilesCleared(CamelModel):
    removed: int


class MissingFiles:
    """Clearing the missing files from the library. Only the app's own records go: a file on disk is never touched."""

    def __init__(self, db: Database, proxies: ProxyCache) -> None:
        self._db, self._proxies = db, proxies
        RunStore(db)  # makes the run tables, which clearing deletes from

    def clear(self, folder_id: int | None = None) -> MissingFilesCleared:
        """Remove the files marked missing (those of one folder when given), with their tags, queued tags, proposed tags, stamps and run items, in one
        transaction; then their proxies. Files that are not missing are left whole."""
        where = "missing = 1" + (" AND folder_id = ?" if folder_id is not None else "")
        params = () if folder_id is None else (folder_id,)
        with self._db.transaction() as conn:
            fingerprints = [row["fingerprint"] for row in conn.execute(f"SELECT fingerprint FROM tagging_files WHERE {where}", params)]
            for table in ("tagging_file_tags", "tagging_stamps", "tagging_proposals", "tagging_run_items"):
                conn.execute(f"DELETE FROM {table} WHERE file_id IN (SELECT id FROM tagging_files WHERE {where})", params)
            conn.execute(f"DELETE FROM tagging_files WHERE {where}", params)
        self._proxies.discard_all(fingerprints)  # after the records: a proxy that cannot be removed is only a cache file left behind
        return MissingFilesCleared(removed=len(fingerprints))
