"""
Files that an institution shows in its buildings in 3D: pictures, short videos and sounds (backend/interiors.py).

Nothing that comes from outside is trusted. What a file is, is told by its content and never by its name. A picture is opened in the separate
program with limits, made smaller and saved anew, so that nothing else that was in the file (a place, a program) is kept. A video is looked
through without being played: MP4 with H.264, which every phone can play, and the place where it was filmed is taken out. SVG and HTML are
not accepted, because they can hold programs.

The content has a table of its own (omnispace_files) and is not held in memory: only what a file is stands in the store. The free database is
small, so there are limits; an institution with its own server can raise them (INTERIOR_FILES_MB, INTERIOR_FILES_MB_ALL_BRANCHES, INTERIOR_VIDEO_MB), or leave large videos at
an https address of its own.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import os
import secrets
import struct
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Tuple

from backend.branches import family
from backend.core import OmniSpaceStore, TenantIsolationError, iso_now
from backend.file_reading import read_apart

PICTURE_SIDE = 1600  # pixels
SOUND_BYTES = 1_500_000
MOST_FILES = 200
SECONDS, MEMORY = 20.0, 1_200_000_000
CACHE_BYTES = 150_000_000
_TYPES = {"picture": "image/webp", "video": "video/mp4"}
_BOXES_WITH_BOXES = {b"moov", b"trak", b"mdia", b"minf", b"stbl"}
_NOT_NEEDED = {b"udta", b"meta", b"uuid"}  # where phones note the place, the model and the day


def _megabytes(name: str, usual: float) -> int:
    try:
        return int(float(os.getenv(name, "") or usual) * 1_000_000)
    except ValueError:
        return int(usual * 1_000_000)


def video_limit() -> int:
    return min(_megabytes("INTERIOR_VIDEO_MB", 6), 11_000_000)  # a request carries 16 MB of text at most


def total_limit() -> int:
    return _megabytes("INTERIOR_FILES_MB", 20)


def organisation_limit() -> int:
    """For all branches of an organisation together: they are as many as it likes, and the free database is small."""
    return _megabytes("INTERIOR_FILES_MB_ALL_BRANCHES", 100)


class Film(NamedTuple):
    data: bytes
    seconds: float
    width: int
    height: int
    has_sound: bool


# ---- looking into a video --------------------------------------------------------------------------------------------
def _boxes(data: bytes, start: int, end: int) -> Iterator[Tuple[bytes, int, int, int]]:
    """The parts of an MP4 file: name, where it begins, where its content begins and where it ends."""
    at = start
    while at + 8 <= end:
        size, name = struct.unpack(">I4s", data[at:at + 8])
        head = 8
        if size == 1 and at + 16 <= end:
            size, head = struct.unpack(">Q", data[at + 8:at + 16])[0], 16
        elif size == 0:
            size = end - at
        if size < head or at + size > end:
            raise ValueError("This video is broken or was not saved completely.")
        yield name, at, at + head, at + size
        at += size


def look_through(data: bytes) -> Film:
    """An MP4 file with what phones and browsers can play, without the notes about where and with what it was filmed. Raises for everything else."""
    if data[4:8] != b"ftyp":
        raise ValueError("Send the video as MP4, please. Phones and most programs can save it as that.")
    clean = bytearray(data)
    seconds, codecs, kinds, sizes = 0.0, set(), set(), []

    def walk(start: int, end: int, deep: int) -> None:
        nonlocal seconds
        for name, begin, inside, stop in _boxes(data, start, end):
            if name in _NOT_NEEDED:
                clean[begin + 4:begin + 8] = b"free"
                clean[inside:stop] = bytes(stop - inside)
            elif name in _BOXES_WITH_BOXES and deep < 8:
                walk(inside, stop, deep + 1)
            elif name == b"mvhd":
                wide = data[inside] == 1
                scale, long = struct.unpack(">IQ" if wide else ">II", data[inside + (20 if wide else 12):inside + (32 if wide else 20)])
                seconds = long / scale if scale else 0.0
            elif name == b"tkhd":
                w, h = struct.unpack(">II", data[stop - 8:stop])
                sizes.append((w >> 16, h >> 16))
            elif name == b"hdlr":
                kinds.add(data[inside + 8:inside + 12])
            elif name == b"stsd" and stop - inside >= 16:
                codecs.add(data[inside + 12:inside + 16])

    try:
        walk(0, len(data), 0)
    except struct.error as exc:
        raise ValueError("This video is broken or was not saved completely.") from exc
    if codecs & {b"hvc1", b"hev1", b"dvh1", b"dvhe"}:
        raise ValueError("This video is saved as HEVC, which many devices cannot play. On an iPhone choose Settings, Camera, Formats, Most Compatible, or export it as MP4 with H.264.")
    if b"vide" in kinds and not codecs & {b"avc1", b"avc3"}:
        raise ValueError("This video cannot be played on every device. Export it as MP4 with H.264, please.")
    width, height = max(sizes, default=(0, 0))
    return Film(bytes(clean), round(seconds, 1), width, height, b"soun" in kinds)


def _sound_type(data: bytes) -> str:
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data[:3] == b"ID3" or (len(data) > 2 and data[0] == 0xFF and data[1] & 0xE6 == 0xE2):
        return "audio/mpeg"
    return ""


# ---- keeping -----------------------------------------------------------------------------------------------------------
class OwnFiles:
    def __init__(self, store: OmniSpaceStore, persistence: Any) -> None:
        self.store, self.persistence = store, persistence
        self._folder = Path(tempfile.gettempdir()) / f"omnispace-files-{os.getuid() if hasattr(os, 'getuid') else 0}"

    def _mine(self, tenant_id: str) -> List[Dict[str, Any]]:
        return [f for f in self.store.own_files.values() if f["tenant_id"] == tenant_id]

    def overview(self, tenant_id: str) -> Dict[str, Any]:
        """What there is and how much still fits, for whoever adds something."""
        mine = sorted(self._mine(tenant_id), key=lambda f: f["added_at"], reverse=True)
        return {"files": [{k: v for k, v in f.items() if k != "tenant_id"} for f in mine], "used": sum(f["bytes"] for f in mine),
                "most": total_limit(), "video_most": video_limit(), "sound_most": SOUND_BYTES}

    def one(self, tenant_id: str, file_id: str) -> Dict[str, Any]:
        found = self.store.own_files.get(file_id)
        if not found or found["tenant_id"] != tenant_id:  # another institution's file is not there
            raise TenantIsolationError("This file is not there any more.")
        return found

    def add(self, tenant_id: str, name: str, data: bytes) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        name = " ".join(str(name).replace("\x00", "").split())[:80].rpartition(".")[0] or " ".join(str(name).split())[:80] or "File"
        more: Dict[str, Any]
        if data[4:8] == b"ftyp" and data[8:11] != b"M4A" and data[8:12] not in (b"heic", b"heix", b"mif1", b"avif"):
            if len(data) > video_limit():
                raise ValueError(f"This video is too large. At most {video_limit() / 1_000_000:.0f} MB fit here: half a minute at 720p. A longer one can stay at an https address of your institution.")
            film = look_through(data)
            data, kind, kept_as = film.data, "video", _TYPES["video"]
            more = {"w": film.width, "h": film.height, "seconds": film.seconds, "has_sound": film.has_sound}
        elif said := _sound_type(data):
            if len(data) > SOUND_BYTES:
                raise ValueError(f"This sound is too large. At most {SOUND_BYTES / 1_000_000:g} MB, please.")
            kind, kept_as, more = "sound", said, {}
        else:
            picture = read_apart("own", data, "backend.own_files", SECONDS, MEMORY)[0]
            data = base64.b64decode(picture["data"])
            kind, kept_as, more = "picture", _TYPES["picture"], {"w": picture["w"], "h": picture["h"]}
        self.check_room(tenant_id, len(data))
        return self._keep(tenant_id, data, {"name": name, "kind": kind, "type": kept_as, "bytes": len(data), "added_at": iso_now(), **more})

    def check_room(self, tenant_id: str, more: int, files: int = 1, copied: Optional[int] = None) -> None:
        """`copied`: how much of it is new for the whole organisation, when a building brings its files from another branch."""
        mine = self._mine(tenant_id)
        used = sum(f["bytes"] for f in mine)
        if len(mine) + files > MOST_FILES:
            raise ValueError(f"There are {len(mine)} files already, and {MOST_FILES} is the most. Delete some that you do not need any more.")
        if used + more > total_limit():
            raise ValueError(f"There is no room for this file: {used / 1_000_000:.1f} of {total_limit() / 1_000_000:.0f} MB are used. Delete one, or leave the video at an https address of your institution.")
        branches = set(family(self.store.organizations, tenant_id))
        if len(branches) > 1 and sum(f["bytes"] for f in self.store.own_files.values() if f["tenant_id"] in branches) + (more if copied is None else copied) > organisation_limit():
            raise ValueError(f"There is no room for this file: all branches together have {organisation_limit() / 1_000_000:.0f} MB. Delete one in any branch, or leave the video at an https address of your institution.")

    def hand_over(self, file_id: str, start: str, goal: str, stays: bool) -> str:
        """The same file for another branch, under a new number. The old one is gone if it was only seen there. check_room() comes before."""
        about, data = self.one(start, file_id), self.content(start, file_id)
        new = self._keep(goal, data, {k: v for k, v in about.items() if k not in ("file_id", "tenant_id")})
        if not stays:
            self.delete(start, file_id)
        return str(new["file_id"])

    def _keep(self, tenant_id: str, data: bytes, about: Dict[str, Any]) -> Dict[str, Any]:
        file_id = f"f{secrets.token_hex(8)}"
        with self.persistence.transaction_of(tenant_id) as db:
            db.execute("INSERT INTO omnispace_files (tenant_id, file_id, data) VALUES (?, ?, ?)", (tenant_id, file_id, base64.b64encode(data).decode()))
        self.store.own_files[file_id] = {"file_id": file_id, "tenant_id": tenant_id, **about}
        return self.store.own_files[file_id]

    def delete(self, tenant_id: str, file_id: str) -> None:
        self.one(tenant_id, file_id)
        with self.persistence.transaction_of(tenant_id) as db:
            db.execute("DELETE FROM omnispace_files WHERE tenant_id = ? AND file_id = ?", (tenant_id, file_id))
        del self.store.own_files[file_id]
        self._place(tenant_id, file_id).unlink(missing_ok=True)

    # ---- reading ---------------------------------------------------------------------------------------------------------
    def _place(self, tenant_id: str, file_id: str) -> Path:
        return self._folder / hashlib.sha256(f"{tenant_id}/{file_id}".encode()).hexdigest()

    def content(self, tenant_id: str, file_id: str) -> bytes:
        """From a copy on this computer if there is one, because every reading costs the free database some of its traffic."""
        about = self.one(tenant_id, file_id)
        place = self._place(tenant_id, file_id)
        with contextlib.suppress(OSError):
            data = place.read_bytes()
            if len(data) == about["bytes"]:
                os.utime(place)
                return data
        with self.persistence.transaction_of(tenant_id) as db:
            row = db.execute("SELECT data FROM omnispace_files WHERE tenant_id = ? AND file_id = ?", (tenant_id, file_id)).fetchone()
        if not row:
            raise TenantIsolationError("This file is not there any more.")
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

    def _tidy(self) -> None:
        there = sorted(((p.stat().st_mtime, p.stat().st_size, p) for p in self._folder.iterdir()), reverse=True)
        total = 0
        for used_at, size, path in there:
            total += size
            if total > CACHE_BYTES or (path.suffix and used_at < time.time() - 600):
                path.unlink(missing_ok=True)


# ---- the other program ----------------------------------------------------------------------------------------------------
def main() -> None:
    import json
    import sys

    from backend.file_reading import limit_this_program

    limit_this_program(int(sys.argv[2]), int(sys.argv[3]))
    from backend.pictures import NotReadable, TooLarge, for_the_web

    answer: Dict[str, Any]
    try:
        data, width, height = for_the_web(sys.stdin.buffer.read(), PICTURE_SIDE)
        answer = {"pages": [{"data": base64.b64encode(data).decode(), "w": width, "h": height}]}
    except (TooLarge, MemoryError):
        answer = {"problem": "This picture is too large. Make it smaller first, please."}
    except NotReadable:
        answer = {"problem": "This is not a picture, a video or a sound that can be shown. Send a PNG, JPEG, WebP or GIF picture, an MP4 video, or an MP3 or WAV sound."}
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()
