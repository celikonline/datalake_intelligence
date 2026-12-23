"""Belge arama (RAG): üst veri vektörleri + DMS tam metin araması → canlı metin parçaları.

Belge metni lake'e kopyalanmaz; soru anında DMS'ten okunur ve yetki DMS'in o anki
kaydına göre yeniden denetlenir. Kalıcı olan yalnız üst veri vektörleridir.
"""

import array
import math

import httpx

from . import config
from . import dms
from . import ingest
from . import meta
from . import query
from .access import User

DOCS, CHUNKS, CHUNK_SIZE, MAX_CHUNKS = 4, 4, 900, 24


class RagError(Exception):
    pass


def embed(texts: list[str]) -> list[array.array]:
    out = []
    try:
        with httpx.Client(timeout=180) as c:
            for i in range(0, len(texts), 32):
                r = c.post(
                    f"{config.OLLAMA_URL}/api/embed",
                    json={"model": config.EMBED_MODEL, "input": texts[i : i + 32]},
                )
                r.raise_for_status()
                out += [_unit(v) for v in r.json()["embeddings"]]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise RagError("Belge arama modeli yanıt vermedi") from exc
    return out


def _unit(v) -> array.array:
    norm = math.sqrt(sum(x * x for x in v)) or 1
    return array.array("f", (x / norm for x in v))


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _describe(d: dict) -> str:
    parts = [d["document_type"], d["correspondent"], d["fund_code"], *(d["tags"] or [])]
    return f"title: {d['title']} | text: {', '.join(p for p in parts if p)}"


def _index(docs: list[dict]) -> dict[str, array.array]:
    """Üst veri vektörleri; yalnız yeni veya değişen belgeler için hesaplanır."""
    keys = {d["document_id"]: ingest.digest(config.EMBED_MODEL, _describe(d)) for d in docs}
    have = {r["key"]: r["vector"] for r in meta.rows("SELECT key,vector FROM embeddings")}
    todo = [d for d in docs if keys[d["document_id"]] not in have]
    if todo:
        fresh = [
            (keys[d["document_id"]], v.tobytes())
            for d, v in zip(todo, embed([_describe(d) for d in todo]), strict=True)
        ]
        with meta.tx() as c:
            c.executemany("INSERT OR REPLACE INTO embeddings VALUES(?,?)", fresh)
        have.update(fresh)
    out = {}
    for doc_id, key in keys.items():
        v = array.array("f")
        v.frombytes(have[key])
        out[doc_id] = v
    return out


def _chunks(text: str) -> list[str]:
    text = " ".join(text.split())
    step = CHUNK_SIZE - 150
    return [text[i : i + CHUNK_SIZE] for i in range(0, max(1, len(text) - 150), step)]


def _permitted(user: User, d: dict) -> bool:
    """query._secure ile aynı DMS kuralı, canlı kayıt üzerinde."""
    if user.is_superuser:
        return True
    if not user.can_view_documents:
        return False
    view = (d.get("permissions") or {}).get("view") or {}
    return (
        d.get("owner") in (None, user.id)
        or user.id in (view.get("users") or [])
        or bool(set(user.group_ids) & set(view.get("groups") or []))
    )


def search(user: User, question: str) -> list[dict]:
    """Soruya en yakın, kullanıcının görebildiği belge parçaları."""
    if not config.OLLAMA_URL or not config.DMS_TOKEN:
        return []
    docs = query.secured(user, "staging.document").to_pylist()
    if not docs:
        return []
    [q] = embed([f"task: search result | query: {question}"])
    vectors = _index(docs)
    near = sorted(vectors, key=lambda i: -_dot(q, vectors[i]))[:DOCS]
    try:
        # Tam metin araması bütün belgelerde çalışır; yetkisizler burada elenir.
        hits = [i for i in dms.search(question) if i in vectors][:DOCS]
        ids = list(dict.fromkeys(x for pair in zip(near, hits) for x in pair))
        ids = list(dict.fromkeys([*ids, *near, *hits]))[:DOCS]
        live = [d for d in dms.contents(ids) if _permitted(user, d)]
    except dms.DmsError as exc:
        raise RagError(str(exc)) from exc
    parts = []
    share = MAX_CHUNKS // max(1, len(live))
    for d in live:
        pieces = _chunks(d.get("content") or "")
        # Uzun belgede soru sözcüklerini en çok içeren parçalar öne alınır.
        words = {w for w in config.fold(question).split() if len(w) > 3}
        pieces.sort(key=lambda p: -sum(w[:6] in config.fold(p) for w in words))
        parts += [(d, p) for p in pieces[:share] if p]
    if not parts:
        return []
    scored = sorted(
        (
            (_dot(q, v), d, p)
            for v, (d, p) in zip(
                embed([f"title: {d['title']} | text: {p}" for d, p in parts]), parts, strict=True,
            )
        ),
        key=lambda x: -x[0],
    )
    return [
        {"document_id": str(d["id"]), "title": d["title"], "text": p, "score": round(s, 3)}
        for s, d, p in scored[:CHUNKS] if s >= config.RAG_MIN_SCORE
    ]
