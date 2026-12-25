"""Kullanıcının yüklediği Excel/CSV dosyaları.

Dosya Parquet'e çevrilip saklanır; özgün dosya tutulmaz. Tablo yalnız yükleyene ve
paylaştığı DMS gruplarına açıktır, veri kataloğunda görünmez. Sayı kolonları rapor
göstergesine, metin kolonları kırılıma dönüşür; SQL'de veri.<id> adıyla okunur.
"""

import base64
import binascii
import hashlib
import json
import threading
import uuid
from dataclasses import dataclass
from typing import Annotated
from typing import Literal

import pyarrow as pa
import pyarrow.parquet as pq
from fastapi import HTTPException
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import StringConstraints

from . import config
from . import dms
from . import meta
from . import tabular
from .access import User
from .models import METRICS
from .models import Metric
from .query import QueryError
from .query import ident
from .query import plain

MAX_BYTES, MAX_DATASETS = 10 * 1024 * 1024, 20
LAYER = "veri."
KINDS = {"text": pa.string(), "number": pa.float64(), "date": pa.date32()}
_parse = threading.Semaphore(2)  # büyük dosyalar belleği birlikte doldurmasın

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class File(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=MAX_BYTES * 4 // 3 + 8)  # base64
    sheet: str | None = Field(None, max_length=100)
    header: int | None = Field(None, ge=1, le=tabular.MAX_ROWS)
    types: dict[
        Annotated[str, StringConstraints(max_length=60)], Literal[tabular.TYPES],
    ] = Field({}, max_length=tabular.MAX_COLS)
    date_column: str | None = Field(None, max_length=60)  # None: ilk tarih kolonu, "": yok
    drop_total: bool | None = None


class Upload(File):
    title: Title


@dataclass(frozen=True)
class DataMetric(Metric):
    dataset: str = ""
    area: str = ""


# --- Okuma --------------------------------------------------------------------


def _visible(user: User, extra: str = "", args: tuple = ()) -> list[dict]:
    """Kullanıcının kendi dosyaları ve gruplarıyla paylaşılanlar."""
    marks = ",".join("?" * len(user.group_ids))
    return meta.rows(
        f"SELECT * FROM dataset d WHERE (owner_id=? OR EXISTS (SELECT 1 FROM dataset_share s "
        f"WHERE s.dataset_id=d.id AND s.group_id IN ({marks}))) {extra} ORDER BY updated_at DESC",
        (user.id, *user.group_ids, *args))


def _get(user: User, did: str) -> dict:
    found = _visible(user, "AND id=?", (did,))
    if not found:
        raise HTTPException(404, "Dosya bulunamadı")
    return found[0]


def _own(user: User, did: str) -> dict:
    row = meta.one("SELECT * FROM dataset WHERE id=? AND owner_id=?", (did, user.id))
    if row is None:
        raise HTTPException(404, "Dosya bulunamadı")
    return row


def _path(did: str, version: int):
    return config.DATA_DIR / "uploads" / f"{did}-{version}.parquet"


def table(user: User, name: str) -> pa.Table:
    """veri.<id> tablosu. Dosya yenilenirken eski sürüm silinmiş olabilir; bir kez yinelenir."""
    did = name.removeprefix(LAYER)
    for _ in range(2):
        found = _visible(user, "AND id=?", (did,))
        if not found:
            break
        try:
            return pq.read_table(_path(did, found[0]["version"]))
        except FileNotFoundError:
            continue
    raise QueryError(f"Dosya bulunamadı veya erişiminiz yok: {name}")


def _metrics(row: dict) -> list[DataMetric]:
    columns, title = json.loads(row["columns"]), row["title"]
    axis = row["date_column"] or ""
    common = {
        "table": LAYER + row["id"], "date": axis, "dataset": row["id"], "area": f"Dosya: {title}",
        "dims": tuple(c["name"] for c in columns if c["type"] != "number" and c["name"] != axis),
    }
    name = f"v_{row['id']}"
    out = [DataMetric(name=f"{name}_adet", label=f"{title}: Satır sayısı", expr="count(*)",
                      unit="adet", **common)]
    for c in columns:
        if c["type"] != "number":
            continue
        col, key = ident(c["name"]), f"{name}_{c['key']}"
        shape = {"unit": "sayi", "signed": c["signed"], "digits": 6, **common}
        out += [
            DataMetric(name=key, label=f"{title}: {c['name']}", expr=f"sum({col})", **shape),
            DataMetric(name=f"{key}_ort", label=f"{title}: {c['name']} (ortalama)",
                       expr=f"avg({col})", kind="ratio", **shape),
        ]
    return out


def metrics(user: User) -> dict[str, Metric]:
    """Hazır göstergeler ve kullanıcının görebildiği dosyaların göstergeleri."""
    return {**METRICS, **{m.name: m for r in _visible(user) for m in _metrics(r)}}


def extent(user: User, ids: set[str]) -> tuple[str, str] | None:
    """Dosyaların zaman kolonundaki ilk ve son gün."""
    rows = [r for r in _visible(user) if r["id"] in ids and r["first"]]
    return (min(r["first"] for r in rows), max(r["last"] for r in rows)) if rows else None


# --- Yükleme ------------------------------------------------------------------


def _read(body: File) -> tuple[dict, str | None]:
    try:
        raw = base64.b64decode(body.content, validate=True)
    except binascii.Error as exc:
        raise QueryError("Dosya içeriği okunamadı") from exc
    if len(raw) > MAX_BYTES:
        raise QueryError(f"Dosya en çok {MAX_BYTES // 1024 // 1024} MB olabilir")
    try:
        with _parse:
            out = tabular.read(raw, body.file_name, sheet=body.sheet, header=body.header,
                               types=body.types, drop_total=body.drop_total)
    except tabular.FileError as exc:
        raise QueryError(str(exc)) from exc
    dates = [c["name"] for c in out["columns"] if c["type"].startswith("date")]
    axis = body.date_column
    if axis is None or (axis and axis not in dates):
        axis = dates[0] if dates else None
    return out, axis or None


def preview(user: User, body: File, did: str = "") -> dict:
    """Kaydetmeden okur: tahmin edilen türler, örnek satırlar ve uyarılar."""
    old = json.loads(_own(user, did)["columns"]) if did else []
    if old:
        # Önceki yüklemede metin seçilen kolon yenisinde de metin kalsın.
        body = body.model_copy(update={"types": {
            **{c["name"]: "text" for c in old if c["type"] == "text"}, **body.types}})
    out, axis = _read(body)
    kept = [c for c in out["columns"] if c["type"] != "skip"]
    names = {c["name"] for c in kept}
    notes = list(out["notes"])
    for c in kept:
        if c["bad"]:
            notes.append(f"{c['name']}: {c['bad']} değer bu türe uymuyor, boş kaydedilecek.")
        if c["name"] == axis and (c["empty"] or c["bad"]):
            notes.append(f"{c['name']}: {c['empty'] + c['bad']} satırın tarihi yok; dönemli "
                         "raporlarda görünmez.")
    if missing := [c["name"] for c in old if c["name"] not in names]:
        notes.append(f"Yeni dosyada olmayan kolonlar: {', '.join(missing)}. "
                     "Bunları kullanan rapor kartları çalışmaz.")
    return {
        **{k: out[k] for k in ("sheets", "sheet", "header", "rows", "total", "dropped")},
        "columns": [{
            "name": c["name"], "type": c["type"], "empty": c["empty"], "bad": c["bad"],
            "sample": [plain(v) for v in [v for v in c["values"][:200] if v is not None][:3]],
        } for c in out["columns"]],
        "date_column": axis, "notes": notes,
    }


def save(user: User, body: Upload, did: str | None = None) -> dict:
    """Yeni dosya ekler veya var olanın verisini yeniler; göstergeler kolon adıyla eşleşir."""
    old = _own(user, did) if did else None
    out, axis = _read(body)
    kept = [c for c in out["columns"] if c["type"] != "skip"]
    if not kept:
        raise QueryError("En az bir kolon alın")
    columns, arrays = [], []
    for c in kept:
        kind = c["type"].split("_")[0]
        # Anahtar addan türer: kolon bir yüklemede çıkıp sonra dönse de raporlar onu bulur.
        key = hashlib.sha256(c["name"].encode()).hexdigest()[:10]
        columns.append({"name": c["name"], "type": kind, "key": key,
                        "signed": kind == "number" and any((v or 0) < 0 for v in c["values"])})
        arrays.append(pa.array(c["values"], KINDS[kind]))
    days = [v for c in kept if c["name"] == axis for v in c["values"] if v]
    if old is None:
        slug = config.fold(body.title).replace(" ", "_")[:24].strip("_") or "dosya"
        did = f"{slug if slug[0].isalpha() else 't_' + slug}_{uuid.uuid4().hex[:6]}"
    version, at = (old["version"] + 1 if old else 1), meta.now()
    path = _path(did, version)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{uuid.uuid4().hex}")
    pq.write_table(pa.Table.from_arrays(arrays, names=[c["name"] for c in columns]), part)
    values = (body.title, body.file_name, json.dumps(columns, ensure_ascii=False), axis,
              out["rows"], str(min(days)) if days else None, str(max(days)) if days else None,
              version, at)
    try:
        with meta.tx() as c:
            if _duplicate(c, user, body.title, did):
                raise HTTPException(409, "Bu adda bir dosyanız var. Başka bir ad verin")
            if old is None:
                n = c.execute("SELECT count(*) FROM dataset WHERE owner_id=?", (user.id,)).fetchone()[0]
                if n >= MAX_DATASETS:
                    raise HTTPException(409, f"En çok {MAX_DATASETS} dosya yükleyebilirsiniz")
                c.execute("INSERT INTO dataset(title,file_name,columns,date_column,rows,first,last,"
                          "version,updated_at,id,owner_id,owner_name,created_at) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (*values, did, user.id, user.name, at))
            elif not c.execute(
                "UPDATE dataset SET title=?,file_name=?,columns=?,date_column=?,rows=?,first=?,"
                "last=?,version=?,updated_at=? WHERE id=? AND owner_id=? AND version=?",
                (*values, did, user.id, old["version"])).rowcount:
                raise HTTPException(409, "Dosya bu sırada başka bir sekmede değişti. Yeniden deneyin")
            meta.audit(user.username, "dataset.save", did,
                       detail=f"{body.title} · {body.file_name} · {out['rows']} satır")
            part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    if old:
        _path(did, old["version"]).unlink(missing_ok=True)
    return detail(user, did)


def _duplicate(c, user: User, title: str, did: str) -> bool:
    mine = c.execute("SELECT title FROM dataset WHERE owner_id=? AND id<>?", (user.id, did))
    return config.fold(title) in {config.fold(r[0]) for r in mine}


# --- Liste, paylaşım, silme -----------------------------------------------------


def _groups_of(did: str) -> list[int]:
    return [r["group_id"] for r in meta.rows(
        "SELECT group_id FROM dataset_share WHERE dataset_id=? ORDER BY group_id", (did,))]


def _uses(did: str) -> int:
    """Dosyayı kullanan kayıtlı rapor sayısı; kimlik rastgele ek taşıdığı için metinde aranır."""
    return meta.one("SELECT count(*) n FROM custom_report WHERE instr(definition,?)>0", (did,))["n"]


def _item(user: User, row: dict) -> dict:
    owned = row["owner_id"] == user.id
    return {
        **{k: row[k] for k in ("id", "title", "file_name", "date_column", "rows", "first", "last",
                               "updated_at")},
        "table": LAYER + row["id"], "owned": owned,
        "owner": None if owned else row["owner_name"],
        "groups": _groups_of(row["id"]) if owned else [],
        "reports": _uses(row["id"]) if owned else None,
        "columns": [{"name": c["name"], "type": c["type"]} for c in json.loads(row["columns"])],
    }


def listing(user: User) -> dict:
    return {"items": [_item(user, r) for r in _visible(user)], "max_bytes": MAX_BYTES,
            "max_datasets": MAX_DATASETS}


def detail(user: User, did: str) -> dict:
    row = _get(user, did)
    data = table(user, LAYER + did).slice(0, 50)
    kinds = {"text": "VARCHAR", "number": "DOUBLE", "date": "DATE"}
    item = _item(user, row)
    return {**item, "sample": {
        "columns": [{"name": c["name"], "type": kinds[c["type"]]} for c in item["columns"]],
        "rows": [[plain(v) for v in r] for r in zip(*(c.to_pylist() for c in data.columns),
                                                    strict=True)]}}


def share(user: User, did: str, wanted: list[int]) -> dict:
    row, names = _own(user, did), dms.groups()
    chosen, before = set(wanted), set(_groups_of(did))
    allowed = set(names) if user.is_superuser else set(user.group_ids)
    if chosen - before - allowed:
        raise HTTPException(403, "Yalnız üyesi olduğunuz gruplarla paylaşabilirsiniz")
    with meta.tx() as c:
        c.execute("DELETE FROM dataset_share WHERE dataset_id=?", (did,))
        c.executemany("INSERT INTO dataset_share VALUES(?,?)", [(did, g) for g in sorted(chosen)])
        listed = ", ".join(names.get(g, str(g)) for g in sorted(chosen)) or "paylaşım yok"
        meta.audit(user.username, "dataset.share", did, detail=f"{row['title']} · {listed}")
    return _item(user, row)


def unshared(user: User, definition: str, groups: set[int]) -> list[str]:
    """Raporda kullanılıp bu gruplardan en az birine kapalı olan dosyaların adları."""
    return [r["title"] for r in _visible(user)
            if r["id"] in definition and groups - set(_groups_of(r["id"]))]


def delete(user: User, did: str) -> None:
    row = _own(user, did)
    with meta.tx() as c:
        c.execute("DELETE FROM dataset WHERE id=? AND owner_id=?", (did, user.id))
        c.execute("DELETE FROM dataset_share WHERE dataset_id=?", (did,))
        meta.audit(user.username, "dataset.delete", did, detail=row["title"])
    _path(did, row["version"]).unlink(missing_ok=True)
