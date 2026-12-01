"""What media.upload can send: a file path, bytes, or an open binary file."""

from __future__ import annotations

import io
import mimetypes
import os
from typing import IO, AsyncIterator, Iterator, Optional, Union

import anyio.to_thread

FileInput = Union[str, "os.PathLike[str]", bytes, bytearray, memoryview, IO[bytes]]
"""A file path, the file's bytes, or a file opened in binary mode (``open(path, "rb")``)."""

IMAGE_LIMIT = 5 * 1024 * 1024
PART_TIMEOUT = 600.0
"""Default seconds for each video part (up to 16 MB) and for completing the upload: slow uplinks need minutes."""
CHUNK = 64 * 1024

TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "gif": "image/gif",
    "mp4": "video/mp4",
    "m4v": "video/mp4",
    "mov": "video/quicktime",
}


GENERIC_TYPES = frozenset({"", "application/octet-stream", "binary/octet-stream"})


def specific(content_type: Optional[str]) -> Optional[str]:
    """The content type, unless it says nothing about the file (then the extension decides)."""
    if content_type and content_type.split(";")[0].strip().lower() not in GENERIC_TYPES:
        return content_type
    return None


def content_type_for(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return TYPES.get(ext) or specific(mimetypes.guess_type(name)[0]) or ""


class Source:
    """A file to upload, read a range at a time so a large video never sits in memory."""

    def __init__(self, file: FileInput, *, filename: Optional[str], content_type: Optional[str]) -> None:
        self._data: Optional[bytes] = None
        self._handle: Optional[IO[bytes]] = None
        self._owns_handle = False
        self._base = 0
        name: Optional[str] = filename

        if isinstance(file, (str, os.PathLike)):
            path = os.fspath(file)
            self._handle = open(path, "rb")  # noqa: SIM115 (closed in close())
            self._owns_handle = True
            self.size = os.fstat(self._handle.fileno()).st_size
            name = name or os.path.basename(path)
        elif isinstance(file, (bytes, bytearray, memoryview)):
            self._data = bytes(file)
            self.size = len(self._data)
        else:
            handle_name = getattr(file, "name", None)
            if not name and isinstance(handle_name, str):
                name = os.path.basename(handle_name)
            if file.seekable():
                self._handle = file
                self._base = file.tell()
                self.size = file.seek(0, io.SEEK_END) - self._base
                file.seek(self._base)
            else:
                self._data = file.read()
                self.size = len(self._data)

        self.name = name or "file"
        self.type = specific(content_type) or content_type_for(self.name)

    @property
    def is_video(self) -> bool:
        return self.type.strip().lower().startswith("video/")

    def read(self, start: int, end: int) -> bytes:
        if self._data is not None:
            return self._data[start:end]
        assert self._handle is not None
        self._handle.seek(self._base + start)
        out = bytearray()
        while len(out) < end - start:
            chunk = self._handle.read(min(CHUNK, end - start - len(out)))
            if not chunk:
                break
            out += chunk
        return bytes(out)

    def iter_range(self, start: int, end: int) -> Iterator[bytes]:
        """The bytes from start to end, a chunk at a time."""
        if self._data is not None:
            yield self._data[start:end]
            return
        pos = start
        while pos < end:
            chunk = self.read(pos, min(pos + CHUNK, end))
            if not chunk:
                return
            pos += len(chunk)
            yield chunk

    async def aiter_range(self, start: int, end: int) -> AsyncIterator[bytes]:
        if self._data is not None:
            yield self._data[start:end]
            return
        pos = start
        while pos < end:
            chunk = await anyio.to_thread.run_sync(self.read, pos, min(pos + CHUNK, end))
            if not chunk:
                return
            pos += len(chunk)
            yield chunk

    def close(self) -> None:
        if self._owns_handle and self._handle is not None:
            self._handle.close()
