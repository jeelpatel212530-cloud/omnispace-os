"""
Reading PDF, Word, Excel and text files that somebody uploads.

A few kilobytes can be made so that reading them takes minutes or gigabytes. PDF, Word and Excel files are therefore read by a
separate program, which this file is too (`python -m backend.file_reading pdf`): it ends after SECONDS, may use MEMORY and no
more, and is not told any secret of the server. The server itself only waits for it, so nobody else notices.
"""

from __future__ import annotations

import datetime as dt
import html
import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from backend import source_reader

MOST_CHARACTERS, MOST_BYTES, MOST_PAGES = 400_000, 10_000_000, 400
SECONDS = 20.0
MEMORY = 600_000_000  # bytes; only Linux keeps to it, macOS has no such limit
MOST_ON_A_PAGE = 8_000_000  # bytes of content after unpacking
READERS = 2  # at the same time on this server
free_readers = threading.BoundedSemaphore(READERS)
Pages = List[Tuple[str, str]]  # (where, text)
_ROOT = str(Path(__file__).resolve().parent.parent)
_TOO_SLOW = "This file takes too long to read. Save it again as a simpler file, or split it, please."
_TOO_MUCH = "There is too much on one page of this PDF. Save it again as a simpler PDF or as text, please."


def read_document(name: str, data: bytes) -> Pages:
    """[(where, text)] of a PDF, Word, text or Markdown file."""
    if len(data) > MOST_BYTES:
        raise ValueError(f"This file is too large. At most {MOST_BYTES // 1_000_000} MB, please.")
    ending = name.lower().rpartition(".")[2]
    if ending in ("pdf", "docx"):
        pages = [(where, text) for where, text in read_apart(ending, data)]
    elif ending in ("txt", "md", "markdown"):
        try:
            pages = [("", data.decode("utf-8-sig"))]
        except UnicodeDecodeError:
            pages = [("", data.decode("cp1252", errors="replace"))]
    else:
        raise ValueError("OmniSpace reads PDF, Word (.docx), text and Markdown files. Save it as one of these, please.")
    if sum(len(text) for _, text in pages) > 4 * MOST_CHARACTERS:  # not worth tidying up first
        raise ValueError(_too_long())
    pages = [(where, re.sub(r"[ \t\xa0]+", " ", text.replace("\x00", "")).strip()) for where, text in pages]
    if sum(len(text) for _, text in pages) > MOST_CHARACTERS:
        raise ValueError(_too_long())
    return [(where, text) for where, text in pages if text]


def _too_long() -> str:
    return f"This document is too long. At most {MOST_CHARACTERS:,} characters, which is about 150 pages: please split it."


# ----------------------------------------------------------------------
# The server's side
# ----------------------------------------------------------------------
def read_excel(data: bytes) -> source_reader.Sheets:
    """Takes the place of source_reader.read_excel_here, and gives the same."""
    try:
        return [(title, [[_opened(v) for v in row] for row in rows]) for title, rows in read_apart("xlsx", data)]
    except ValueError as exc:
        raise source_reader.SourceProblem(str(exc)) from None


source_reader.read_excel = read_excel


def read_apart(kind: str, data: bytes, module: str = "backend.file_reading", seconds: float = 0, memory: int = 0, cores: int = 1) -> List[Any]:
    from backend.core import ConflictError  # not at the top, because the other program does not need it

    if not free_readers.acquire(blocking=False):  # waiting would take a place that other requests need
        raise ConflictError("Other files are being read just now. Please try again in half a minute.")
    try:
        return _ask_the_other_program(kind, data, module, seconds or SECONDS, memory or MEMORY, cores)
    finally:
        free_readers.release()


def _where_it_broke(trace: str) -> str:
    """The places in the code and the kind of the mistake, without its words: those could hold something of the file."""
    return " > ".join([f"{os.path.basename(f)}:{line}" for f, line in re.findall(r'File "([^"]+)", line (\d+)', trace)][-6:] + re.findall(r"^([\w.]+(?:Error|Exception|Interrupt))\b", trace, re.MULTILINE)[-1:]) or "no trace"


def _ask_the_other_program(kind: str, data: bytes, module: str, seconds: float, memory: int, cores: int = 1) -> List[Any]:
    known = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "LD_LIBRARY_PATH")}
    with subprocess.Popen(  # noqa: S603  (this very program, and nothing from outside in its arguments)
        [sys.executable, "-m", module, kind, str(int(seconds) * cores + 1), str(memory)], cwd=_ROOT,  # its seconds are counted for each processor
        env={**known, "PYTHONPATH": _ROOT, "PYTHONDONTWRITEBYTECODE": "1", "OPENBLAS_NUM_THREADS": "1"},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ) as reader:
        try:
            said, wrong = reader.communicate(data, timeout=seconds)
        except subprocess.TimeoutExpired:
            reader.kill()
            raise ValueError(_TOO_SLOW) from None
    try:
        answer = json.loads(said)
    except ValueError:
        if reader.returncode < 0 or re.search(rb"MemoryError|Insufficient memory|out of memory", wrong):  # it was stopped by its limits
            raise ValueError(_TOO_SLOW) from None
        logging.getLogger("omnispace.files").error("The program that reads files ended with %s: %s", reader.returncode, _where_it_broke(wrong.decode("utf-8", "replace")))
        raise ValueError("Files could not be read here just now. Tell the people who look after OmniSpace: its log says why.") from None
    if "problem" in answer:
        raise ValueError(answer["problem"])
    return list(answer["pages"])


# ----------------------------------------------------------------------
# The other program
# ----------------------------------------------------------------------
def limit_this_program(seconds: int, memory: int) -> None:
    try:
        import resource
    except ImportError:  # Windows
        return
    try:
        os.nice(10)  # everybody else first
    except OSError:  # some servers forbid it
        pass
    for what, most in ((resource.RLIMIT_CPU, seconds), (resource.RLIMIT_AS, memory)):
        try:
            resource.setrlimit(what, (most, most))
        except (ValueError, OSError):  # macOS knows no limit for memory
            pass


def _pdf(data: bytes) -> Pages:
    from pypdf import PdfReader
    from pypdf.errors import LimitReachedError, PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("This PDF has a password. Save it without one, please.")
        if len(reader.pages) > MOST_PAGES:
            raise ValueError(f"This PDF has {len(reader.pages)} pages. At most {MOST_PAGES}, please.")
        found, length = [], 0
        for number, page in enumerate(reader.pages, 1):
            content = page.get_contents()
            if content is not None and len(content.get_data()) > MOST_ON_A_PAGE:
                raise ValueError(_TOO_MUCH)
            text = (page.extract_text() or "")[:MOST_CHARACTERS + 1]
            length += len(text)
            found.append((f"page {number}", re.sub(r"-\n(?=[a-z])", "", text)))
            if length > MOST_CHARACTERS:
                break
        return found
    except LimitReachedError as exc:
        raise ValueError(_TOO_MUCH) from exc
    except (PyPdfError, KeyError, TypeError, IndexError, AttributeError, RecursionError, NotImplementedError) as exc:
        raise ValueError("This PDF cannot be read. Open it and save it again, please.") from exc


def _docx(data: bytes) -> Pages:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as packed:
            entry = packed.getinfo("word/document.xml")
            if entry.file_size > 40_000_000:
                raise ValueError("This document is too long. Please split it.")
            xml = packed.read(entry).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError) as exc:
        raise ValueError("This Word file cannot be read. Save it again as .docx, please.") from exc
    lines = []
    for paragraph in re.split(r"</w:p>", xml):
        pieces = re.findall(r"<w:t(?: [^<>]*)?>([^<]*)</w:t>|<w:(tab|br)\b", paragraph)
        lines.append("".join(html.unescape(text) if text else " " if gap else "" for text, gap in pieces))
    return [("", "\n".join(line for line in lines if line.strip())[:4 * MOST_CHARACTERS + 1])]


def _xlsx(data: bytes) -> List[Any]:
    return [(title, [[_packed(v) for v in row] for row in rows]) for title, rows in source_reader.read_excel_here(data)]


_KINDS: Dict[str, Any] = {"datetime": dt.datetime, "date": dt.date, "time": dt.time}


def _packed(value: Any) -> Any:
    """JSON knows no times. A list of two is one of them: which kind, and its text."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dt.timedelta):
        return ["timedelta", value.total_seconds()]
    kind = type(value).__name__
    return [kind, value.isoformat()] if kind in _KINDS else str(value)


def _opened(value: Any) -> Any:
    if not isinstance(value, list):
        return value
    kind, text = value
    return dt.timedelta(seconds=text) if kind == "timedelta" else _KINDS[kind].fromisoformat(text)


def main() -> None:
    kind, seconds, memory = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    limit_this_program(seconds, memory)
    answer: Dict[str, Any]
    try:
        answer = {"pages": {"pdf": _pdf, "docx": _docx, "xlsx": _xlsx}[kind](sys.stdin.buffer.read())}
    except MemoryError:
        answer = {"problem": _TOO_MUCH}
    except ValueError as exc:
        answer = {"problem": str(exc)}
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()
