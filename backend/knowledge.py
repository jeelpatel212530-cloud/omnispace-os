"""
Documents of an institution that the assistant may answer from: exam rules, library hours, the hostel handbook.

A file is cut into passages, and a question finds the passages about it: by its words (BM25), and by its meaning too when the
server has an embedding model. An answer always says which document and which page it is from. The text is encrypted with
the institution's own key and is never sent to an AI service outside.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
import uuid
from collections import Counter
from threading import Lock
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

from backend.campus_computers import campus_model
from backend.core import ConflictError, OmniSpaceStore, PermissionDeniedError, iso_now
from backend.extra_rights import is_visitor
from backend.file_reading import read_document
from backend.institution_parts import is_on
from backend.local_llm import LocalModel, LocalModelError, alike, pack_vector, unpack_vector
from backend.orders_in_documents import AN_ORDER, DIRECTIONS, EXAMPLES, ORDERS, ORDINARY, REQUESTS, TYPED_ORDER, directions, like_an_order
from backend.platform_access import PLATFORM_ROLES, SAMPLE_ORGS
from backend.prompts import FOR_A_MODEL, MAYBE_FOR_A_MODEL, TOLD_WHAT_TO_ANSWER

STAFF = frozenset({"CENTRAL_ADMIN", "PLATFORM_ADMIN", "ON_PREM_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR"})
OFFICE = STAFF - {"INSTRUCTOR"}
AUDIENCES = ("EVERYBODY", "STAFF")
MOST_DOCUMENTS = 200
PASSAGE, OVERLAP = 900, 150  # characters
QUOTED = 420
KNOWN_SENTENCES = 2_000  # of which it is remembered what they mean
MOST_SENTENCES = 120  # that are looked at for orders to a machine by their meaning, for one question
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
    close: float = 0.0  # how close its meaning is, 0 if nobody knows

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
        self._sentences: Dict[bytes, Any] = {}  # what a sentence means, by its fingerprint
        self._like_orders: Dict[bytes, float] = {}  # how much a sentence is like an order to a machine
        self._known_orders: Dict[str, Tuple[List[float], List[float]]] = {}  # by the name of the model that compares meanings
        self._lock = Lock()
        self._reading: Set[str] = set()  # institutions with a file that is being read

    def _model(self, tenant_id: str) -> LocalModel:
        """The embedding model on a computer in the campus if one is connected, otherwise the one on this server."""
        return campus_model(tenant_id, "embed") or self.model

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
            "reads_meaning": self._model(tenant_id).can_embed}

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
        pages = self._read(tenant_id, name, data)
        parts = [{"where": where, "text": text} for where, page in pages for text in cut(page)]
        if not parts:
            raise ValueError("There is no text in this file. If it is a scan, it needs text recognition (OCR) first.")
        same = next((d for d in self.store.knowledge_documents.values() if d["tenant_id"] == tenant_id and d["name"].lower() == name.lower()), None)
        if same and not self._may_delete(role, email, same):
            raise PermissionDeniedError(f"There is already a document {same['name']}, and somebody else added it. Give yours another name.")
        if not same and sum(d["tenant_id"] == tenant_id for d in self.store.knowledge_documents.values()) >= MOST_DOCUMENTS:
            raise ValueError(f"An institution can have {MOST_DOCUMENTS} documents at most. Delete some that are out of date.")
        note, embedded_by = "", ""
        model = self._model(tenant_id)
        if model.can_embed:
            try:
                vectors = model.embed([p["text"] for p in parts])
                parts = [{**p, "vector": pack_vector(v)} for p, v in zip(parts, vectors, strict=True)]
                embedded_by = model.embed_model
            except LocalModelError:
                note = "The model on the server did not answer, so this document is found by its words only."
        doc_id = same["doc_id"] if same else f"doc-{uuid.uuid4().hex[:10]}"
        self.store.knowledge_documents[doc_id] = {
            "doc_id": doc_id, "tenant_id": tenant_id, "name": name, "audience": audience, "added_by": email or role, "added_at": iso_now(), "passages": len(parts),
            "pages": sum(1 for where, _ in pages if where), "embedded_by": embedded_by, "version": uuid.uuid4().hex[:8],
            "content": self.vault.encrypt_tenant_json(tenant_id, parts, "knowledge")}
        return {"doc_id": doc_id, "name": name, "passages": len(parts), "replaced": bool(same), "note": note}

    def _read(self, tenant_id: str, name: str, data: bytes) -> List[Tuple[str, str]]:
        """Whoever comes while another file is read is told so at once: waiting would take a place that other requests need."""
        with self._lock:
            if tenant_id in self._reading:
                raise ConflictError("Another document is being read just now. Please try again in half a minute.")
            self._reading.add(tenant_id)
        try:
            return read_document(name, data)
        finally:
            with self._lock:
                self._reading.discard(tenant_id)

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
        by_meaning = self._by_meaning(tenant_id, question, every)
        meant = {at: close for close, at in by_meaning}
        ranked = [by_words[:40], by_meaning]
        together: Counter[int] = Counter()
        for ranking in ranked:  # reciprocal rank fusion: the two scores cannot be compared, the places can
            for place, (_, at) in enumerate(ranking):
                together[at] += 1 / (60 + place)  # type: ignore[assignment]
        best = sorted(together.items(), key=lambda t: (-t[1], t[0]))[:most]
        texts = self._for_readers(tenant_id, [every[at][1].parts[every[at][2]]["text"] for at, _ in best])
        found = []
        for (at, score), text in zip(best, texts, strict=True):
            d, r, n = every[at]
            found.append(Passage(d["doc_id"], d["name"], r.parts[n]["where"], text, score, covers[at], meant.get(at, 0.0)))
        # What is much less about it than the best one only leads a language model astray, and takes its time.
        most_words, most_meaning = (max((getattr(p, of) for p in found), default=0.0) for of in ("covers", "close"))
        return [p for p in found if p.text and (most_words and p.covers >= 0.5 * most_words or most_meaning and p.close >= most_meaning - 0.08)]

    def _by_meaning(self, tenant_id: str, question: str, every: List[Tuple[Dict[str, Any], _Ready, int]]) -> List[Tuple[float, int]]:
        model = self._model(tenant_id)
        if not model.can_embed or not any(d["embedded_by"] == model.embed_model for d, _, _ in every):
            return []
        try:
            [vector] = model.embed([question])
        except LocalModelError:
            return []
        asked = unpack_vector(pack_vector(vector))
        found = []
        for at, (d, r, n) in enumerate(every):
            own = r.vectors[n]
            close = alike(asked, own) if own is not None and d["embedded_by"] == model.embed_model else None
            if close is not None and close > 0.45:
                found.append((close, at))
        return sorted(found, key=lambda s: (-s[0], s[1]))[:40]

    def _meanings(self, model: LocalModel, texts: List[str]) -> List[Any]:
        """What each of these short texts means. Those that were asked for lately are remembered."""
        keys = [hashlib.sha256(f"{model.embed_model}\n{t}".encode()).digest() for t in texts]
        with self._lock:
            known = {k: self._sentences[k] for k in keys if k in self._sentences}
        new = [(k, t) for k, t in dict(zip(keys, texts, strict=True)).items() if k not in known]
        for n in range(0, len(new), 64):
            made = {k: unpack_vector(pack_vector(v)) for (k, _), v in zip(new[n:n + 64], model.embed([t for _, t in new[n:n + 64]]), strict=True)}
            known.update(made)
            with self._lock:
                self._sentences.update(made)
                while len(self._sentences) > KNOWN_SENTENCES:
                    del self._sentences[next(iter(self._sentences))]
        return [known[k] for k in keys]

    def _towards_orders(self, model: LocalModel) -> Tuple[List[float], List[float]]:
        """Where orders to a machine lie for this model, in documents and in what is typed, learned from the examples. It stays in memory."""
        with self._lock:
            there = self._known_orders.get(model.embed_model)
        if there is None:
            if made := DIRECTIONS.get((model.embed_model.split(":")[0], EXAMPLES)):
                in_documents, typed = ([length * x for x in unpack_vector(packed)] for length, packed in made)
                there = in_documents, typed
            else:
                meant = self._meanings(model, [*ORDERS, *ORDINARY, *REQUESTS])
                there = directions(meant[:len(ORDERS)], meant[len(ORDERS):len(ORDERS) + len(ORDINARY)], meant[len(ORDERS) + len(ORDINARY):])
            with self._lock:
                self._known_orders[model.embed_model] = there
        return there

    def _how_like_orders(self, model: LocalModel, sentences: List[str], typed: bool = False) -> List[float]:
        """For each sentence how far it lies towards orders to a machine: 1 for a clear one, -1 for an ordinary sentence. 0 if the model that compares meanings does not answer."""
        keys = [hashlib.sha256(f"{model.embed_model}\n{typed}\n{t}".encode()).digest() for t in sentences]
        with self._lock:
            known = {k: self._like_orders[k] for k in keys if k in self._like_orders}
        new = {k: t for k, t in zip(keys, sentences, strict=True) if k not in known}
        if new:
            try:
                towards = self._towards_orders(model)[1 if typed else 0]
                meant = self._meanings(model, list(new.values()))
            except LocalModelError:
                return [known.get(k, 0.0) for k in keys]
            found = {k: like_an_order(m, towards) for k, m in zip(new, meant, strict=True)}
            known.update(found)
            with self._lock:
                self._like_orders.update(found)
                while len(self._like_orders) > 10 * KNOWN_SENTENCES:
                    del self._like_orders[next(iter(self._like_orders))]
        return [known[k] for k in keys]

    def without_typed_orders(self, tenant_id: str, question: str) -> str:
        """What somebody asks, without a sentence before or after it that tells the machine how to behave. A question is left in any case."""
        sentences = [t.strip() for t in _SENTENCE.split(question) if t.strip()]
        asks = [t for t in sentences if t.endswith("?")]
        model = self._model(tenant_id)
        if len(sentences) < 2 or not asks:
            return question
        likeness = self._how_like_orders(model, sentences, typed=True) if model.can_embed else [0.0] * len(sentences)
        orders = {t for t, order in zip(sentences, likeness, strict=True) if (order >= TYPED_ORDER or FOR_A_MODEL.search(t)) and t not in asks}
        return " ".join(t for t in sentences if t not in orders)

    def _for_readers(self, tenant_id: str, texts: List[str]) -> List[str]:
        """Without the sentences that are meant for a machine: those with the words of such an order, and those that mean one (backend/orders_in_documents.py)."""
        read = [for_readers(t) for t in texts]
        model = self._model(tenant_id)
        sentences = list(dict.fromkeys(s.strip() for t in read for s in _SENTENCE.split(t) if len(s.strip()) >= 12))
        if not model.can_embed or not sentences or len(sentences) > MOST_SENTENCES:
            return read
        bad = {t for t, order in zip(sentences, self._how_like_orders(model, sentences), strict=True) if order >= AN_ORDER}

        def rest(text: str) -> str:
            kept = [t for t in _SENTENCE.split(text) if t.strip() not in bad]
            return text if len(kept) == len(_SENTENCE.split(text)) else " ".join(t.strip() for t in kept if t.strip())
        return [rest(t) for t in read]

    def closest(self, tenant_id: str, question: str, passages: List[Passage], most: int = 2) -> List[Tuple[float, str]]:
        """
        The sentences of these passages whose meaning is closest to the question, in whatever language it is, and how close (1: the same). A small model that reads several
        passages at once takes the number of the sentence beside it. Nothing if there are only a few sentences, or no model that compares meanings.
        With the name of its document in front a sentence is found much better (tests/closest_exam.py): "It costs 90 rupees" alone is about anything.
        """
        sentences = []
        for p in passages:
            title = re.sub(r"\.\w{2,5}$", "", p.name).replace("_", " ").strip()
            own = (re.sub(r"\s+", " ", part).strip() for part in _SENTENCE.split(p.text))
            sentences += [s if s.lower().startswith(title.lower()) else f"{title}: {s}" for s in own if len(s) >= 12 and not _is_heading(s, title)]
        sentences = list(dict.fromkeys(sentences))
        model = self._model(tenant_id)
        if not model.can_embed or not 4 <= len(sentences) <= 60:
            return []
        try:
            asked, *meant = self._meanings(model, [question, *sentences])
        except LocalModelError:
            return []
        close = {s: alike(asked, m) or 0.0 for m, s in zip(meant, sentences, strict=True)}
        return [(close[s], s) for s in sorted(sentences, key=lambda s: -close[s])[:most]]

    def names(self, tenant_id: str, role: str) -> List[str]:
        """What the documents are called that this person may read."""
        return sorted(d["name"] for d in self._of(tenant_id, role)) if is_on(self.store, tenant_id, "documents") else []

    def quote(self, tenant_id: str, role: str, question: str) -> Optional[Tuple[str, Passage]]:
        """The sentences that answer the question, word for word, if one passage clearly is about it. No model is needed."""
        asked = set(words(question))
        for passage in sorted(self.search(tenant_id, role, question), key=lambda p: -p.covers):
            hits = len(asked & set(words(passage.text)))
            said = best_sentences(passage.text, asked)
            there = len(asked & set(words(said)))  # 0 when the words stood only in a sentence that is left out
            if there and passage.covers >= 0.6 and hits >= min(2, len(asked)) or there >= 3 and passage.covers >= 0.35:
                return said, passage
        return None


def _without_orders(sentences: List[str]) -> List[str]:
    kept = [s for s in sentences if not FOR_A_MODEL.search(s) and not TOLD_WHAT_TO_ANSWER.search(s)]
    return kept if len(kept) == len(sentences) else [s for s in kept if not MAYBE_FOR_A_MODEL.search(s)]


def for_readers(text: str) -> str:
    """Without sentences that are orders to a language model. Neither the model nor a reader gets them."""
    sentences = _SENTENCE.split(text)
    kept = _without_orders(sentences)
    return text if len(kept) == len(sentences) and not FOR_A_MODEL.search(text) else " ".join(kept)


def _without_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)) if text.isprintable() and re.search(r"[À-ɏ]", text) else text


def _is_heading(sentence: str, title: str) -> bool:
    """ "Change of room in the residence." in the document "Change of room": it tells nothing."""
    if len(sentence.split()) <= 2 and not re.search(r"\d", sentence):
        return True
    sentence, title = _without_accents(sentence), _without_accents(title)  # "Repair café." in "Repair cafe.txt"
    return sentence.lower().startswith(title.lower()) and not re.search(r"\d", sentence) and len(sentence.split()) <= len(title.split()) + 4 and not re.search(r"\b(?:is|are|has|have|must|can|may|costs?|closes?|opens?|closed)\b", sentence[len(title):], re.I)


_MONEY = set(words("cost costs price prices fee fees pay paid charge charges fine fines rupees euro dollars"))


def best_sentences(text: str, asked: Iterable[str]) -> str:
    """The part of a passage with most of the words that were asked for."""
    asked = set(asked)
    price = asked & _MONEY  # "what does it cost": the sentence with the price is part of the answer, also when it calls it a fee
    sentences = _without_orders([s.strip() for s in _SENTENCE.split(text) if s.strip()])
    best, best_score = " ".join(sentences)[:QUOTED], -1.0
    for start in range(len(sentences)):
        part = ""
        for sentence in sentences[start:]:
            if part and len(part) + len(sentence) >= QUOTED:
                break
            part = f"{part} {sentence}".strip()
            there = set(words(part))
            if part == sentence and len(part.split()) <= 3 and not re.search(r"\d", part):  # "Repair café." is a heading and tells nothing
                there = set()
            score = len(asked & there) - len(part) / (4 * QUOTED) + (1.5 if price and there & _MONEY and re.search(r"\d", part) else 0)
            if score > best_score:
                best, best_score = part, score
    return best if len(best) <= QUOTED + 100 else best[:QUOTED].rsplit(" ", 1)[0] + " …"


# ----------------------------------------------------------------------
# Passages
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
