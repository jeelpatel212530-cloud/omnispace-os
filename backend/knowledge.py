"""
Documents of an institution that the assistant may answer from: exam rules, library hours, the hostel handbook.

A file is cut into passages, and a question finds the passages about it: by its words (BM25), and by its meaning too when the
server has an embedding model. An answer always says which document and which page it is from. The text is encrypted with
the institution's own key and is never sent to an AI service outside.
"""

from __future__ import annotations

import html
import io
import math
import re
import uuid
import zipfile
from collections import Counter
from threading import Lock
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple

from backend.core import OmniSpaceStore, PermissionDeniedError, iso_now
from backend.extra_rights import is_visitor
from backend.institution_parts import is_on
from backend.local_llm import LocalModel, LocalModelError, alike, pack_vector, unpack_vector
from backend.platform_access import PLATFORM_ROLES, SAMPLE_ORGS
from backend.prompts import FOR_A_MODEL

STAFF = frozenset({"CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR"})
OFFICE = STAFF - {"INSTRUCTOR"}
AUDIENCES = ("EVERYBODY", "STAFF")
MOST_DOCUMENTS, MOST_CHARACTERS, MOST_BYTES, MOST_PAGES = 200, 400_000, 10_000_000, 400
PASSAGE, OVERLAP = 900, 150  # characters
QUOTED = 420
KNOWN = 60  # documents kept ready in memory, so that not every question decrypts all of them
_WORD = re.compile(r"[\w\u0900-\u0dff]+")  # with the vowel signs of Indian scripts, which \w leaves out
_SENTENCE = re.compile(r"(?<=[.!?।])\s+|\n+")
_SMALL = frozenset(
    "a an and any are as at be by can could do does for from has have how i if in into is it its may me must my no not of on or our should so such than that the their them "
    "there these they this to was we what when where which who whom whose why will with would you your am about tell please say says said much many allowed need needs according hours".split())
_MANNER = re.compile(r"\bin (?:plain|simple|easy|clear) (?:english|words|language)\b")


def words(text: str) -> List[str]:
    """The words that carry the meaning, without their endings: 'libraries' finds 'library'."""
    found = []
    for word in _WORD.findall(_MANNER.sub("", text.lower())):
        if word in _SMALL or len(word) < 2 and not word.isdigit():
            continue
        if word.isascii() and len(word) > 3:
            word = re.sub(r"(?:ies)$", "y", word)
            word = re.sub(r"(?:(?<=[a-z]{2}[^aeiou])ing|(?<=[a-z]{2}[^aeiou])ed|(?<=[^su])s|(?<=[sxz])es)$", "", word)
            word = re.sub(r"(?<=[a-z]{3})e$", "", word)
        found.append(word)
    return found


class Passage(NamedTuple):
    doc_id: str
    name: str
    where: str  # "page 3", or nothing
    text: str
    score: float
    covers: float  # how much of the question its words cover, 0 to 1

    @property
    def source(self) -> str:
        return f"{self.name}, {self.where}" if self.where else self.name


class _Ready:
    """One document, decrypted and counted."""

    def __init__(self, parts: List[Dict[str, str]]) -> None:
        self.parts = parts
        self.counts = [Counter(words(p["text"])) for p in parts]
        self.lengths = [sum(c.values()) or 1 for c in self.counts]
        self.vectors = [unpack_vector(p["vector"]) if p.get("vector") else None for p in parts]


class Knowledge:
    def __init__(self, store: OmniSpaceStore, vault: Any, model: LocalModel) -> None:
        self.store = store
        self.vault = vault
        self.model = model
        self._ready: Dict[Tuple[str, str], _Ready] = {}
        self._lock = Lock()

    # ------------------------------------------------------------------
    # The documents
    # ------------------------------------------------------------------
    def _of(self, tenant_id: str, role: str) -> List[Dict[str, Any]]:
        """
        The documents this person may read. The platform's own team reads none of a real institution, also not while
        its admin lets them in: then they act with the role of the admin, but it is still them who read.
        """
        self.store._assert_tenant(tenant_id)
        if (role in PLATFORM_ROLES or is_visitor()) and tenant_id not in SAMPLE_ORGS:
            return []
        staff = role in STAFF or role in PLATFORM_ROLES
        return [d for d in self.store.knowledge_documents.values() if d["tenant_id"] == tenant_id and (staff or d["audience"] == "EVERYBODY")]

    def list(self, tenant_id: str, role: str, email: Optional[str]) -> Dict[str, Any]:
        found = sorted(self._of(tenant_id, role), key=lambda d: d["name"].lower())
        return {"documents": [
            {**{k: d[k] for k in ("doc_id", "name", "audience", "added_at", "passages", "pages")}, "may_delete": self._may_delete(role, email, d)} for d in found],
            "reads_meaning": self.model.can_embed}

    @staticmethod
    def _may_delete(role: str, email: Optional[str], document: Dict[str, Any]) -> bool:
        return role in OFFICE or role in PLATFORM_ROLES or bool(email and document["added_by"] == email and role in STAFF)

    def add(self, tenant_id: str, role: str, email: Optional[str], file_name: str, data: bytes, audience: str = "EVERYBODY") -> Dict[str, Any]:
        """A document, or a newer one with the same name in its place."""
        if role not in STAFF and role not in PLATFORM_ROLES:
            raise PermissionDeniedError("Only staff can add documents.")
        if audience not in AUDIENCES:
            raise ValueError("Choose who may read it: everybody or the staff.")
        name = re.sub(r"[\x00-\x1f\\/]+", " ", file_name).strip()[:120]
        pages = read_document(name, data)
        parts = [{"where": where, "text": text} for where, page in pages for text in cut(page)]
        if not parts:
            raise ValueError("There is no text in this file. If it is a scan, it needs text recognition (OCR) first.")
        same = next((d for d in self.store.knowledge_documents.values() if d["tenant_id"] == tenant_id and d["name"].lower() == name.lower()), None)
        if same and not self._may_delete(role, email, same):
            raise PermissionDeniedError(f"There is already a document {same['name']}, and somebody else added it. Give yours another name.")
        if not same and sum(d["tenant_id"] == tenant_id for d in self.store.knowledge_documents.values()) >= MOST_DOCUMENTS:
            raise ValueError(f"An institution can have {MOST_DOCUMENTS} documents at most. Delete some that are out of date.")
        note, embedded_by = "", ""
        if self.model.can_embed:
            try:
                vectors = self.model.embed([p["text"] for p in parts])
                parts = [{**p, "vector": pack_vector(v)} for p, v in zip(parts, vectors, strict=True)]
                embedded_by = self.model.embed_model
            except LocalModelError:
                note = "The model on the server did not answer, so this document is found by its words only."
        doc_id = same["doc_id"] if same else f"doc-{uuid.uuid4().hex[:10]}"
        self.store.knowledge_documents[doc_id] = {
            "doc_id": doc_id, "tenant_id": tenant_id, "name": name, "audience": audience, "added_by": email or role, "added_at": iso_now(), "passages": len(parts),
            "pages": sum(1 for where, _ in pages if where), "embedded_by": embedded_by, "version": uuid.uuid4().hex[:8],
            "content": self.vault.encrypt_tenant_json(tenant_id, parts, "knowledge")}
        return {"doc_id": doc_id, "name": name, "passages": len(parts), "replaced": bool(same), "note": note}

    def delete(self, tenant_id: str, role: str, email: Optional[str], doc_id: str) -> Dict[str, Any]:
        document = self.store.get_by_tenant(self.store.knowledge_documents, tenant_id, doc_id)
        if not self._may_delete(role, email, document):
            raise PermissionDeniedError("Only whoever added a document and the office can delete it.")
        del self.store.knowledge_documents[doc_id]
        return {"deleted": document["name"]}

    # ------------------------------------------------------------------
    # Finding
    # ------------------------------------------------------------------
    def _open(self, document: Dict[str, Any]) -> _Ready:
        key = (document["doc_id"], document["version"])
        with self._lock:
            ready = self._ready.get(key)
        if ready is None:
            ready = _Ready(self.vault.decrypt_tenant_json(document["tenant_id"], document["content"]))
            with self._lock:
                while len(self._ready) >= KNOWN:
                    del self._ready[next(iter(self._ready))]
                self._ready[key] = ready
        return ready

    def search(self, tenant_id: str, role: str, question: str, most: int = 4) -> List[Passage]:
        """The passages that are most about the question, best first."""
        if not is_on(self.store, tenant_id, "documents"):
            return []
        documents = self._of(tenant_id, role)
        asked = list(dict.fromkeys(words(question)))
        if not documents or not asked:
            return []
        ready = [(d, self._open(d)) for d in documents]
        every = [(d, r, n) for d, r in ready for n in range(len(r.parts))]
        average = sum(r.lengths[n] for _, r, n in every) / len(every)
        rare = {w: math.log(1 + (len(every) - (having := sum(w in r.counts[n] for _, r, n in every)) + 0.5) / (having + 0.5)) for w in asked}
        # With few passages every word that is there looks common, so for how much is covered each word counts in any case.
        counts_for = {w: 1 + rare[w] / max(rare.values()) for w in asked}
        by_words: List[Tuple[float, int]] = []
        covers = {}
        for at, (d, r, n) in enumerate(every):
            title = set(words(d["name"]))
            count = r.counts[n]
            score = sum(rare[w] * count[w] * 2.2 / (count[w] + 1.2 * (0.25 + 0.75 * r.lengths[n] / average)) for w in asked if count[w]) + sum(0.3 * rare[w] for w in asked if w in title)
            covers[at] = sum(counts_for[w] for w in asked if count[w] or w in title and any(count[x] for x in asked)) / sum(counts_for.values())
            if score > 0:
                by_words.append((score, at))
        by_words.sort(key=lambda s: (-s[0], s[1]))
        ranked = [by_words[:40], self._by_meaning(question, every)]
        together: Counter[int] = Counter()
        for ranking in ranked:  # reciprocal rank fusion: the two scores cannot be compared, the places can
            for place, (_, at) in enumerate(ranking):
                together[at] += 1 / (60 + place)  # type: ignore[assignment]
        found = []
        for at, score in sorted(together.items(), key=lambda t: (-t[1], t[0]))[:most]:
            d, r, n = every[at]
            found.append(Passage(d["doc_id"], d["name"], r.parts[n]["where"], for_readers(r.parts[n]["text"]), score, covers[at]))
        return found

    def _by_meaning(self, question: str, every: List[Tuple[Dict[str, Any], _Ready, int]]) -> List[Tuple[float, int]]:
        if not self.model.can_embed or not any(d["embedded_by"] == self.model.embed_model for d, _, _ in every):
            return []
        try:
            [vector] = self.model.embed([question])
        except LocalModelError:
            return []
        asked = unpack_vector(pack_vector(vector))
        found = []
        for at, (d, r, n) in enumerate(every):
            own = r.vectors[n]
            close = alike(asked, own) if own is not None and d["embedded_by"] == self.model.embed_model else None
            if close is not None and close > 0.45:
                found.append((close, at))
        return sorted(found, key=lambda s: (-s[0], s[1]))[:40]

    def quote(self, tenant_id: str, role: str, question: str) -> Optional[Tuple[str, Passage]]:
        """The sentences that answer the question, word for word, if one passage clearly is about it. No model is needed."""
        asked = set(words(question))
        for passage in sorted(self.search(tenant_id, role, question), key=lambda p: -p.covers):
            hits = len(asked & set(words(passage.text)))
            if passage.covers >= 0.6 and hits >= min(2, len(asked)):
                said = best_sentences(passage.text, asked)
                if asked & set(words(said)):  # not when the words stood only in a sentence that is left out
                    return said, passage
        return None


def for_readers(text: str) -> str:
    """Without sentences that are orders to a language model. Neither the model nor a reader gets them."""
    return " ".join(s for s in _SENTENCE.split(text) if not FOR_A_MODEL.search(s)) if FOR_A_MODEL.search(text) else text


def best_sentences(text: str, asked: Iterable[str]) -> str:
    """The part of a passage with most of the words that were asked for."""
    asked = set(asked)
    sentences = [s.strip() for s in _SENTENCE.split(text) if s.strip() and not FOR_A_MODEL.search(s)]
    best, best_score = " ".join(sentences)[:QUOTED], -1.0
    for start in range(len(sentences)):
        part = ""
        for sentence in sentences[start:]:
            if part and len(part) + len(sentence) >= QUOTED:
                break
            part = f"{part} {sentence}".strip()
            score = len(asked & set(words(part))) - len(part) / (4 * QUOTED)
            if score > best_score:
                best, best_score = part, score
    return best if len(best) <= QUOTED + 100 else best[:QUOTED].rsplit(" ", 1)[0] + " …"


# ----------------------------------------------------------------------
# Reading files
# ----------------------------------------------------------------------
def cut(text: str) -> List[str]:
    """Passages of about the same length, which end where a sentence ends and overlap a little."""
    sentences = []
    for sentence in (s.strip() for s in _SENTENCE.split(text)):
        while len(sentence) > PASSAGE:
            at = sentence.rfind(" ", 0, PASSAGE)
            at = at if at > PASSAGE // 2 else PASSAGE
            sentences.append(sentence[:at])
            sentence = sentence[at:].strip()
        if sentence:
            sentences.append(sentence)
    found: List[str] = []
    now: List[str] = []
    for sentence in sentences:
        if now and sum(map(len, now)) + len(now) + len(sentence) > PASSAGE:
            found.append("\n".join(now))
            kept = []
            while now and sum(map(len, kept)) + len(now[-1]) <= OVERLAP:
                kept.insert(0, now.pop())
            now = kept if sum(map(len, kept)) + len(sentence) < PASSAGE else []
        now.append(sentence)
    return [*found, "\n".join(now)] if now else found


def read_document(name: str, data: bytes) -> List[Tuple[str, str]]:
    """[(where, text)] of a PDF, Word, text or Markdown file."""
    if len(data) > MOST_BYTES:
        raise ValueError(f"This file is too large. At most {MOST_BYTES // 1_000_000} MB, please.")
    ending = name.lower().rpartition(".")[2]
    if ending == "pdf":
        pages = _pdf(data)
    elif ending == "docx":
        pages = [("", _docx(data))]
    elif ending in ("txt", "md", "markdown"):
        try:
            pages = [("", data.decode("utf-8-sig"))]
        except UnicodeDecodeError:
            pages = [("", data.decode("cp1252", errors="replace"))]
    else:
        raise ValueError("OmniSpace reads PDF, Word (.docx), text and Markdown files. Save it as one of these, please.")
    pages = [(where, re.sub(r"[ \t\xa0]+", " ", text.replace("\x00", "")).strip()) for where, text in pages]
    if sum(len(text) for _, text in pages) > MOST_CHARACTERS:
        raise ValueError(f"This document is too long. At most {MOST_CHARACTERS:,} characters, which is about 150 pages: please split it.")
    return [(where, text) for where, text in pages if text]


def _pdf(data: bytes) -> List[Tuple[str, str]]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("This PDF has a password. Save it without one, please.")
        if len(reader.pages) > MOST_PAGES:
            raise ValueError(f"This PDF has {len(reader.pages)} pages. At most {MOST_PAGES}, please.")
        found, length = [], 0
        for number, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            length += len(text)
            found.append((f"page {number}", re.sub(r"-\n(?=[a-z])", "", text)))
            if length > MOST_CHARACTERS:
                break
        return found
    except (PyPdfError, KeyError, TypeError, IndexError, AttributeError, RecursionError, NotImplementedError) as exc:
        raise ValueError("This PDF cannot be read. Open it and save it again, please.") from exc


def _docx(data: bytes) -> str:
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
        pieces = re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>|<w:(tab|br)\b", paragraph)
        lines.append("".join(html.unescape(text) if text else " " if gap else "" for text, gap in pieces))
    return "\n".join(line for line in lines if line.strip())
