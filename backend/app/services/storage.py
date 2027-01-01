"""Uploaded files on disk, one folder per user, under names we choose."""

import re
import uuid
from pathlib import Path

from app.core.config import get_settings
from app.core.errors import NotFound


def _path(key: str) -> Path:
    root = get_settings().upload_dir.resolve()
    path = (root / key).resolve()
    if not path.is_relative_to(root):
        raise NotFound("File not found")
    return path


def save(user_id: uuid.UUID, suffix: str, data: bytes) -> str:
    if not re.fullmatch(r"\.[a-z]{2,5}", suffix):
        raise ValueError("bad suffix")
    key = f"{user_id}/{uuid.uuid4().hex}{suffix}"
    path = _path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return key


def load(key: str) -> bytes:
    path = _path(key)
    if not path.is_file():
        raise NotFound("The stored file is missing")
    return path.read_bytes()


def remove(key: str) -> None:
    _path(key).unlink(missing_ok=True)
