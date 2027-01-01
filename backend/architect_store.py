"""
The files of an architect, kept exactly as they came: a 3D model can have fifty megabytes, and a picture keeps every point. Nothing is made smaller or saved anew, and a fingerprint (SHA-256)
says that what comes out is what went in.

They come in pieces, because one request carries 16 MB at most, and lie in pieces in the table omnispace_files, whose rows belong to one institution (row-level security).
What a file is stands in its project (backend/architect.py). ARCHITECT_FILES_MB says how much one institution may keep: the free database is small, an own server is not.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import os
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any, Iterator, List

PIECE = 4_000_000  # bytes
CACHE_BYTES = 600_000_000


def total_limit() -> int:
    try:
        return int(float(os.getenv("ARCHITECT_FILES_MB", "") or 100) * 1_000_000)
    except ValueError:
        return 100_000_000


def new_id() -> str:
    return f"a{secrets.token_hex(8)}"


class ArchitectStore:
    def __init__(self, persistence: Any) -> None:
        self.persistence = persistence
        self._folder = Path(tempfile.gettempdir()) / f"omnispace-architect-{os.getuid() if hasattr(os, 'getuid') else 0}"

    @staticmethod
    def pieces_of(size: int) -> int:
        return max(1, -(-size // PIECE))

    def put(self, tenant_id: str, file_id: str, number: int, data: bytes) -> None:
        """A piece that is sent twice, because the connection broke, is there once."""
        with self.persistence.transaction_of(tenant_id) as db:
            db.execute("DELETE FROM omnispace_files WHERE tenant_id = ? AND file_id = ?", (tenant_id, f"{file_id}.{number}"))
            db.execute("INSERT INTO omnispace_files (tenant_id, file_id, data) VALUES (?, ?, ?)", (tenant_id, f"{file_id}.{number}", base64.b64encode(data).decode()))

    def put_all(self, tenant_id: str, file_id: str, data: bytes) -> None:
        for number in range(self.pieces_of(len(data))):
            self.put(tenant_id, file_id, number, data[number * PIECE:(number + 1) * PIECE])

    def piece(self, tenant_id: str, file_id: str, number: int) -> bytes:
        """From a copy on this computer if there is one, because every reading costs the free database some of its traffic."""
        place = self._folder / hashlib.sha256(f"{tenant_id}/{file_id}.{number}".encode()).hexdigest()
        with contextlib.suppress(OSError):
            data = place.read_bytes()
            os.utime(place)
            return data
        with self.persistence.transaction_of(tenant_id) as db:
            row = db.execute("SELECT data FROM omnispace_files WHERE tenant_id = ? AND file_id = ?", (tenant_id, f"{file_id}.{number}")).fetchone()
        if not row:
            return b""
        data = base64.b64decode(row[0])
        with contextlib.suppress(OSError):  # without a disk it only takes longer
            self._folder.mkdir(mode=0o700, exist_ok=True)
            if hasattr(os, "getuid") and self._folder.stat().st_uid != os.getuid():
                return data  # somebody else has made a folder of this name
            unfinished = place.with_suffix(f".{secrets.token_hex(4)}")
            unfinished.write_bytes(data)
            unfinished.replace(place)
            self._tidy()
        return data

    def all(self, tenant_id: str, file_id: str, size: int) -> Iterator[bytes]:
        for number in range(self.pieces_of(size)):
            yield self.piece(tenant_id, file_id, number)

    def some(self, tenant_id: str, file_id: str, first: int, last: int) -> bytes:
        """The bytes from `first` to `last`, both with."""
        parts: List[bytes] = [self.piece(tenant_id, file_id, number) for number in range(first // PIECE, last // PIECE + 1)]
        start = first // PIECE * PIECE
        return b"".join(parts)[first - start:last - start + 1]

    def fingerprint(self, tenant_id: str, file_id: str, size: int) -> str:
        """Of what really lies in the database. "" if a piece is missing."""
        found, there = hashlib.sha256(), 0
        for data in self.all(tenant_id, file_id, size):
            found.update(data)
            there += len(data)
        return found.hexdigest() if there == size else ""

    def delete(self, tenant_id: str, file_id: str, size: int) -> None:
        with self.persistence.transaction_of(tenant_id) as db:
            for number in range(self.pieces_of(size)):
                db.execute("DELETE FROM omnispace_files WHERE tenant_id = ? AND file_id = ?", (tenant_id, f"{file_id}.{number}"))
        for number in range(self.pieces_of(size)):
            with contextlib.suppress(OSError):
                (self._folder / hashlib.sha256(f"{tenant_id}/{file_id}.{number}".encode()).hexdigest()).unlink(missing_ok=True)

    def _tidy(self) -> None:
        there = sorted(((p.stat().st_mtime, p.stat().st_size, p) for p in self._folder.iterdir()), reverse=True)
        total = 0
        for used_at, size, path in there:
            total += size
            if total > CACHE_BYTES or (path.suffix and used_at < time.time() - 600):
                path.unlink(missing_ok=True)
