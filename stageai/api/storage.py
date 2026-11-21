"""File storage for uploads and results.

Keys look like  users/<user_id>/rooms/<room_id>/original.jpg  so ownership can be
checked from the key itself. Local disk for now; an S3-compatible backend can
implement the same four methods later.
"""

import shutil
from pathlib import Path

from stageai.api.settings import get_settings


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not p.is_relative_to(self.root):
            raise ValueError("bad storage key")
        return p

    def save(self, key: str, data: bytes) -> str:
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return key

    def exists(self, key: str) -> bool:
        try:
            return self.path(key).is_file()
        except ValueError:
            return False

    def delete_prefix(self, prefix: str) -> None:
        p = self.path(prefix)
        if p.is_dir():
            shutil.rmtree(p)


def room_prefix(user_id: str, room_id: str) -> str:
    return f"users/{user_id}/rooms/{room_id}"


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    if _storage is None:
        _storage = LocalStorage(get_settings().storage_dir)
    return _storage
