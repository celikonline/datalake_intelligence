"""HTTP API ve arayüz sunumu."""

import asyncio
import csv
import io
import json
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import APIRouter
from fastapi import Depends
from fastapi import FastAPI
from fastapi import HTTPException
from fastapi import Query
from fastapi import Request
from fastapi import Response
from fastapi import Path as UrlPath
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import access
from . import alerts
from . import bi
from . import config
from . import delivery
from . import datasets
from . import dms
from . import draft
from . import infina
from . import ingest
from . import insights
from . import lake
from . import mcp_gateway
from . import meta
from . import pipeline
from . import query
from . import reports
from . import studio
from .access import User
from .access import need
from .contracts import ENTITIES
from .models import HUBS
from .models import LINKS
from .models import METRICS
from .models import MODELS
from .models import SATS

logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel("WARNING")
STATIC = Path(__file__).parent / "static"
_mcp_app = mcp_gateway.server.streamable_http_app()


@asynccontextmanager
async def lifespan(_: FastAPI):
    meta.init()
    lake.migrate()
    lake.catalog()
    infina.sources()  # hatalı yapılandırma açılışta görünsün
    stop = threading.Event()
    threading.Thread(target=pipeline.scheduler, args=(stop,), daemon=True).start()
    threading.Thread(
        target=delivery.scheduler, args=(stop, (alerts.tick, delivery.tick)), daemon=True,
    ).start()
    consumer = infina.start_kafka(stop)
    async with mcp_gateway.server.session_manager.run():
        yield
    stop.set()
    if consumer:
        # Yarıda kesilen Iceberg commit'i Hive'da sahipsiz kilit bırakır.
        await asyncio.to_thread(consumer.join, 40)
    await asyncio.to_thread(pipeline.wait_idle, 60)
    if config.CATALOG == "hive":
        # libhdfs'in JVM'i süreç sonunda çökebiliyor; iş bittiği için doğrudan çıkılır.
        logging.shutdown()
        os._exit(0)


app = FastAPI(
    title="Biriksin Inteligence — Data Lake + BI Intelligence",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url="/api/openapi.json",
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.ALLOWED_HOSTS)
api = APIRouter(prefix="/api/v1")


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; "
        f"base-uri 'none'; form-action 'self'; frame-ancestors {config.FRAME_ANCESTORS}"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    else:
        # Yayından sonra eski ve yeni JS birlikte yüklenmesin; değişmeyen dosya 304 döner.
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(dms.DmsError)
async def dms_error(_: Request, exc: dms.DmsError):
    return JSONResponse({"detail": str(exc)}, 503)


@app.exception_handler(query.QueryError)
async def query_error(_: Request, exc: query.QueryError):
    return JSONResponse({"detail": str(exc)}, 400)


# --- Oturum -----------------------------------------------------------------


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=1, max_length=500)
    code: str | None = Field(None, max_length=10)


def me(user: User) -> dict:
    return {
        "username": user.username,
        "name": user.name,
        "roles": [access.ROLES[r][0] for r in user.roles],
        "permissions": sorted(user.permissions),
        "demo": config.DEMO,
        "dms_url": config.DMS_PUBLIC_URL,
        "tenant": config.TENANT,
    }


@api.post("/auth/login")
def login(body: Login, request: Request, response: Response):
    if request.headers.get("x-lake-request") != "1":
        raise HTTPException(403, "İstek doğrulanamadı")
    try:
        token = dms.obtain_token(body.username, body.password, body.code)
        username = dms.token_owner(token) if token else None
        # ui_settings yetkisi olmayan kullanıcıda DMS'in doğruladığı ad kullanılır.
        info = dms.user(username or body.username) if token else None
    except dms.DmsError as exc:
        raise HTTPException(503, str(exc)) from exc
    if info is None:
        meta.audit(body.username, "auth.login", outcome="denied")
        raise HTTPException(401, "Kullanıcı adı, parola veya doğrulama kodu hatalı")
    user = access.build_user(info)
    if user is None:
        meta.audit(info["username"], "auth.login", outcome="denied", detail="rol yok")
        raise HTTPException(
            403, "Data Lake erişiminiz yok. DMS'te bir DataLake grubuna eklenmelisiniz.",
        )
    response.set_cookie(
        access.COOKIE, access.serializer().dumps(user.username),
        max_age=access.SESSION_SECONDS, httponly=True, samesite="lax",
        secure=config.COOKIE_SECURE,
    )
    meta.audit(user.username, "auth.login")
    return me(user)


@api.post("/auth/logout")
def logout(response: Response, user: User = Depends(need("read"))):
    response.delete_cookie(access.COOKIE)
    meta.audit(user.username, "auth.logout")
    return {"ok": True}


@api.get("/me")
def whoami(user: User = Depends(need("read"))):
    return me(user)


# --- Genel bakış ve kaynaklar -----------------------------------------------


def source_list() -> list[dict]:
    status = {r["source"]: r for r in meta.rows("SELECT * FROM source_status")}
    items = [
        {
            "source": "dms",
            "label": "DMS (belge yönetimi)",
            "mode": "rest" if config.DMS_URL else "disabled",
            "entities": ["document", "approval"],
        },
    ]
    items += [
        {"source": n, "label": c["label"], "mode": c["mode"], "entities": c["entities"]}
        for n, c in infina.sources().items()
    ]
    for item in items:
        s = status.get(item["source"], {})
        off = item["mode"] == "disabled"
        item.update(
            health="disabled" if off else s.get("health", "never"),
            message="Bağlantı yapılandırılmadı" if off else s.get("message", "Henüz çalıştırılmadı"),
            last_success=s.get("last_success"),
            records=0 if off else s.get("records", 0),
            entity_labels=[ENTITIES[e].label for e in item["entities"]],
        )
    return items


@api.get("/overview")
def overview(user: User = Depends(need("read"))):
    layers = {
        r["layer"]: r
        for r in meta.rows(
            "SELECT substr(name,1,instr(name,'.')-1) layer, count(*) tables, "
            "sum(rows) rows FROM publication GROUP BY 1",
        )
    }
    scores = insights.quality_scores()
    return {
        "sources": source_list(),
        "layers": [
            {"layer": k, "label": label, "tables": layers.get(k, {}).get("tables", 0),
             "rows": layers.get(k, {}).get("rows", 0)}
            for k, label in lake.LAYERS.items() if k != "raw"
        ],
        "raw_keys": meta.one("SELECT count(*) n FROM state WHERE deleted=0")["n"],
        "last_run": meta.one("SELECT * FROM runs ORDER BY started_at DESC LIMIT 1"),
        "published_at": (meta.one("SELECT max(published_at) at FROM publication") or {})["at"],
        "failed_runs_7d": meta.one(
            "SELECT count(*) n FROM runs WHERE status IN ('failed','partial','interrupted') "
            "AND started_at > strftime('%Y-%m-%dT%H:%M:%S','now','-7 day')",
        )["n"],
        "quarantined": meta.one("SELECT count(*) n FROM quarantine")["n"],
        "quality": scores[:5],
        "kafka": infina.kafka_state,
        "ollama": insights.models(),
    }


@api.get("/sources")
def sources(user: User = Depends(need("read"))):
    return {"items": source_list()}


# --- Çalışmalar -------------------------------------------------------------


class RunRequest(BaseModel):
    source: str | None = None


def _page(sql: str, count: str, args: tuple, page: int, size: int) -> dict:
    return {
        "items": meta.rows(f"{sql} LIMIT ? OFFSET ?", (*args, size, (page - 1) * size)),
        "total": meta.one(count, args)["n"],
        "page": page,
        "pageSize": size,
    }


Page = Query(1, ge=1, le=1_000_000)
Size = Query(25, ge=1, le=100)


@api.get("/runs")
def runs(page: int = Page, pageSize: int = Size, user: User = Depends(need("read"))):
    out = _page(
        "SELECT * FROM runs ORDER BY started_at DESC", "SELECT count(*) n FROM runs",
        (), page, pageSize,
    )
    for r in out["items"]:
        r["stats"] = json.loads(r["stats"])
    return out


@api.post("/runs", status_code=202)
def start_run(
    body: RunRequest, wait: bool = False, user: User = Depends(need("pipeline.run")),
):
    """wait=true (Airflow): sırasını bekler ve çalışmanın sonucunu döndürür."""
    active = {s["source"] for s in source_list() if s["mode"] in ("rest", "file", "demo")}
    if body.source and body.source not in active:
        raise HTTPException(400, "Bu kaynak elle çalıştırılamaz")
    try:
        service = user.can("internal")
        run_id = pipeline.start(
            "schedule" if service else "manual", user.username, body.source,
            wait=wait and service, queue_seconds=600 if wait and service else 0,
        )
    except pipeline.Busy:
        raise HTTPException(409, "Bir çalışma zaten sürüyor") from None
    meta.audit(user.username, "pipeline.run", body.source or "tümü", detail=run_id)
    if wait and service:
        return meta.one("SELECT id,status,error,events FROM runs WHERE id=?", (run_id,))
    return {"id": run_id}


@api.post("/events")
async def events(request: Request):
    """Infina ürünlerinden imzalı olay alımı."""
    if int(request.headers.get("content-length") or 0) > 10 * 1024**2:
        raise HTTPException(413, "Gövde 10 MB sınırını aşıyor")
    body = await request.body()
    if len(body) > 10 * 1024**2:
        raise HTTPException(413, "Gövde 10 MB sınırını aşıyor")
    source = request.headers.get("x-lake-source", "")
    cfg = infina.verify(
        source,
        request.headers.get("x-lake-timestamp", ""),
        request.headers.get("x-lake-signature", ""),
        body,
    )
    if cfg is None:
        raise HTTPException(401, "İmza doğrulanamadı")
    try:
        envelopes = json.loads(body, parse_float=str)["events"]
        if not isinstance(envelopes, list) or len(envelopes) > 5000:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "Gövde {\"events\": [...]} olmalı (en çok 5000)") from None
    from starlette.concurrency import run_in_threadpool

    result = await run_in_threadpool(ingest.push, source, envelopes, cfg["entities"])
    await run_in_threadpool(meta.source_status, source, "healthy", "Olaylar alınıyor")
    return result


# --- Katalog ----------------------------------------------------------------

LABELS = {
    **{f"raw.{e.name}": f"{e.label} (ham olaylar)" for e in ENTITIES.values()},
    **{f"staging.{e.name}": e.label for e in ENTITIES.values()},
    **{f"vault.hub_{h}": f"Hub: {c[0]}" for h, c in HUBS.items()},
    **{f"vault.link_{n}": f"Link: {v[2]}" for n, v in LINKS.items()},
    **{f"vault.sat_{n}": f"Satellite: {v[2]}" for n, v in SATS.items()},
    **{m.name: m.label for m in MODELS},
    "mart.ml_islem_anomali": "Model: işlem anomalileri",
    "mart.ml_hacim_tahmin": "Model: günlük hacim tahmini",
}


@api.get("/catalog")
def catalog(user: User = Depends(need("catalog.read"))):
    pubs = {r["name"]: r for r in meta.rows("SELECT * FROM publication")}
    return {
        "layers": lake.LAYERS,
        "items": [
            {
                "name": n,
                "layer": n.split(".")[0],
                "label": LABELS.get(n, n),
                "rows": pubs.get(n, {}).get("rows"),
                "published_at": pubs.get(n, {}).get("published_at"),
            }
            for n in query.visible_tables(user)
        ],
    }


def _table(user: User, name: str) -> str:
    if name not in query.visible_tables(user):
        meta.audit(user.username, "data.view", name[:200], "denied")
        raise HTTPException(404, "Tablo bulunamadı veya yetkiniz yok")
    return name


def _audit_read(user: User, action: str, name: str, count: int, note: str = "") -> None:
    """Veri yanıttan önce kaydedilir: iz yazılamazsa veri de dönmez."""
    if name.startswith("raw."):
        pii = "ham veri"
    elif any(c["pii"] for c in query.schema_of(name)):
        pii = "kişisel veri açık" if user.can("pii.read") else "kişisel veri maskeli"
    else:
        pii = "kişisel veri yok"
    meta.audit(user.username, action, name,
               detail=" · ".join(p for p in (f"{count} satır", pii, note) if p))


@api.get("/catalog/{name}")
def table(name: str, user: User = Depends(need("catalog.read"))):
    _table(user, name)
    edges = pipeline.lineage()
    pub = meta.one("SELECT * FROM publication WHERE name=?", (name,)) or {}
    if pub:
        pub["snapshot_id"] = str(pub["snapshot_id"])  # JS tamsayı sınırı
    return {
        "name": name,
        "label": LABELS.get(name, name),
        "columns": query.schema_of(name),
        "publication": pub,
        "location": lake.location(name) if user.can("source.manage") else None,
        "snapshots": lake.snapshots(name),
        "upstream": [a for a, b in edges if b == name],
        "downstream": [b for a, b in edges if a == name],
    }


@api.get("/catalog/{name}/rows")
def table_rows(
    name: str, request: Request, page: int = Page, pageSize: int = Size,
    q: str = Query("", max_length=200), sort: str = Query("", max_length=100),
    user: User = Depends(need("catalog.read")),
):
    _table(user, name)
    filters = {k[2:]: v for k, v in request.query_params.items() if k.startswith("f.")}
    data = query.table_page(
        user, name, page=page, size=pageSize, q=q, sort=sort, filters=filters,
    )
    _audit_read(user, "data.view", name, len(data["items"]),
                f"sayfa {page}{_criteria(q, filters)}")
    return data


def _criteria(q: str, filters: dict) -> str:
    return (f" · arama: {q}" if q else "") + "".join(
        f" · {k}={v}" for k, v in filters.items()
    )


def _csv(columns: list[str], rows: list[list], filename: str) -> Response:
    def safe(v):
        if isinstance(v, str) and v[:1] in "=+-@\t\r" and v[:1]:
            try:
                float(v)
            except ValueError:
                return "'" + v
        return json.dumps(v, ensure_ascii=False) if isinstance(v, list | dict) else v

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(columns)
    writer.writerows([[safe(v) for v in row] for row in rows])
    return Response(
        "\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}.csv"'},
    )


@api.get("/catalog/{name}/export")
def export(
    name: str, request: Request, q: str = Query("", max_length=200),
    sort: str = Query("", max_length=100), user: User = Depends(need("query.execute")),
):
    _table(user, name)
    filters = {k[2:]: v for k, v in request.query_params.items() if k.startswith("f.")}
    data = query.table_page(
        user, name, size=config.QUERY_MAX_ROWS, q=q, sort=sort, filters=filters,
    )
    _audit_read(user, "data.export", name, len(data["items"]),
                _criteria(q, filters).removeprefix(" · "))
    return _csv([c["name"] for c in data["columns"]], data["items"], name)


@api.get("/vault")
def vault(user: User = Depends(need("catalog.read"))):
    counts = {r["name"]: r["rows"] for r in meta.rows("SELECT name,rows FROM publication")}
    return {
        "hubs": [
            {"name": h, "table": f"vault.hub_{h}", "key": k,
             "rows": counts.get(f"vault.hub_{h}")}
            for h, (k, _) in HUBS.items()
        ],
        "links": [
            {"name": n, "table": f"vault.link_{n}", "label": label, "hubs": list(ends),
             "rows": counts.get(f"vault.link_{n}")}
            for n, (_, ends, label) in LINKS.items()
        ],
        "satellites": [
            {"name": n, "table": f"vault.sat_{n}", "label": label, "hub": hub,
             "rows": counts.get(f"vault.sat_{n}")}
            for n, (_, hub, label) in SATS.items()
        ],
    }


# --- Kalite, sorgu, semantik, AI, denetim -----------------------------------


@api.get("/quality")
def quality(user: User = Depends(need("read"))):
    pub = meta.one("SELECT run_id, published_at FROM publication LIMIT 1")
    rules = meta.rows(
        "SELECT entity,rule,field,severity,checked,failed FROM quality WHERE run_id=? "
        "ORDER BY failed DESC, entity, rule",
        (pub["run_id"],),
    ) if pub else []
    return {
        "published_at": pub["published_at"] if pub else None,
        "datasets": [{**r, "label": ENTITIES[r["entity"]].label}
                     for r in insights.quality_scores()],
        "rules": rules,
    }


@api.get("/quarantine")
def quarantine(page: int = Page, pageSize: int = Size, user: User = Depends(need("read"))):
    out = _page(
        "SELECT * FROM quarantine ORDER BY created_at DESC, id",
        "SELECT count(*) n FROM quarantine", (), page, pageSize,
    )
    if not user.can_layer("raw"):
        for r in out["items"]:
            r["payload"] = None
    elif out["items"]:
        meta.audit(user.username, "data.view", "quarantine",
                   detail=f"{len(out['items'])} satır · ham veri · sayfa {page}")
    return out


class Sql(BaseModel):
    sql: str = Field(min_length=1, max_length=20000)


@api.post("/query")
def run_query(body: Sql, user: User = Depends(need("query.execute"))):
    try:
        out = query.run(user, body.sql)
    except query.QueryError as exc:
        meta.audit(user.username, "query.execute", outcome="error", detail=f"{exc} | {body.sql}")
        raise
    meta.audit(user.username, "query.execute", ",".join(out["tables"]), detail=body.sql)
    return out


@api.get("/semantic/metrics")
def metrics(user: User = Depends(need("read"))):
    return {
        "items": [
            {"name": m.name, "label": m.label, "unit": m.unit, "source": m.table,
             "dimensions": list(m.dims)}
            for m in METRICS.values()
        ],
    }


@api.get("/semantic/metrics/{name}")
def metric(name: str, by: list[str] = Query([]), user: User = Depends(need("read"))):
    return query.metric(user, name, by)


@api.get("/reports")
def report_list(user: User = Depends(need("catalog.read"))):
    return {"items": reports.listing(), "periods": reports.PERIODS}


@api.get("/reports/{name}")
def report(name: str, days: int = Query(90, ge=0), user: User = Depends(need("catalog.read"))):
    return reports.build(user, name, days)


@api.get("/bi/{name}")
def bi_screen(
    name: str, days: int = Query(90, ge=0), key: str = Query("", max_length=20),
    user: User = Depends(need("catalog.read")),
):
    out = bi.build(user, name, days, key)
    if name == "musteri" and out["data"]:
        meta.audit(user.username, "data.view", f"bi.musteri/{out['key']}",
                   detail="kişisel veri açık" if user.can("pii.read") else "kişisel veri maskeli")
    return out


# --- Kullanıcı raporları ------------------------------------------------------


@api.get("/custom-reports")
def custom_reports(user: User = Depends(need("report.write"))):
    return studio.listing(user)


@api.get("/custom-reports/options")
def custom_report_options(user: User = Depends(need("report.write"))):
    return studio.options(user)


@api.get("/custom-reports/values")
def custom_report_values(
    metric: str = Query(max_length=60), dim: str = Query(max_length=60),
    user: User = Depends(need("report.write")),
):
    return studio.values(user, metric, dim)


@api.post("/custom-reports/run")
def run_custom_report(
    body: studio.Definition, report: str = Query("", max_length=32),
    user: User = Depends(need("report.write")),
):
    """Kayıtlı raporu veya taslağı hesaplar; iz yazılamazsa veri dönmez."""
    if report:
        studio.load(user, report)  # ize başkasının rapor kimliği yazılamaz
    return studio.run_audited(user, body, report or "taslak")


@api.post("/custom-reports/calcs")
def custom_report_calcs(body: studio.Calcs, user: User = Depends(need("report.write"))):
    """Hesaplanan göstergeleri doğrular; kırılım ve grafik seçeneklerini döner, kaydetmez."""
    return {"items": studio.calc_options(user, body.calcs)}


@api.post("/custom-reports", status_code=201)
def create_custom_report(body: studio.Report, user: User = Depends(need("report.write"))):
    return studio.save(user, body)


@api.get("/custom-reports/templates")
def custom_report_templates(user: User = Depends(need("report.write"))):
    return {"items": studio.templates(user)}


@api.get("/custom-reports/groups")
def custom_report_groups(user: User = Depends(need("report.write"))):
    return {"items": studio.groups(user)}


@api.post("/custom-reports/export")
def export_custom_report(
    body: studio.Definition, report: str = Query("", max_length=32),
    user: User = Depends(need("query.execute")),
):
    """Ekrandaki dönem ve filtreyle Excel dosyası."""
    title = studio.load(user, report)["title"] if report else "Taslak rapor"
    return Response(
        studio.workbook(user, body, title, report or "taslak"),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="rapor.xlsx"'},
    )


# --- Yüklenen dosyalar ----------------------------------------------------------


@api.get("/datasets")
def my_datasets(user: User = Depends(need("report.write"))):
    return datasets.listing(user)


@api.post("/datasets/preview")
def preview_dataset(
    body: datasets.File, dataset: str = Query("", max_length=60),
    user: User = Depends(need("report.write")),
):
    """Dosyayı kaydetmeden okur; türleri ve örnekleri döner."""
    return datasets.preview(user, body, dataset)


@api.post("/datasets", status_code=201)
def create_dataset(body: datasets.Upload, user: User = Depends(need("report.write"))):
    return datasets.save(user, body)


@api.get("/datasets/{did}")
def dataset(did: str, user: User = Depends(need("report.write"))):
    return datasets.detail(user, did)


@api.put("/datasets/{did}")
def replace_dataset(did: str, body: datasets.Upload, user: User = Depends(need("report.write"))):
    return datasets.save(user, body, did)


@api.put("/datasets/{did}/share")
def share_dataset(did: str, body: studio.Share, user: User = Depends(need("report.write"))):
    return datasets.share(user, did, body.groups)


@api.delete("/datasets/{did}")
def delete_dataset(did: str, user: User = Depends(need("report.write"))):
    datasets.delete(user, did)
    return {"ok": True}


@api.get("/alerts")
def my_alerts(user: User = Depends(need("report.write"))):
    return alerts.listing(user)


@api.post("/alerts", status_code=201)
def create_alert(body: alerts.Alert, user: User = Depends(need("report.write"))):
    return alerts.create(user, body)


@api.delete("/alerts/{aid}")
def delete_alert(aid: str, user: User = Depends(need("report.write"))):
    alerts.delete(user, aid)
    return {"ok": True}


class DraftRequest(BaseModel):
    text: str = Field(min_length=3, max_length=500)
    model: str = Field(min_length=1, max_length=100)


@api.post("/custom-reports/draft")
def draft_custom_report(body: DraftRequest, user: User = Depends(need("report.write"))):
    """Kaydetmez; taslak düzenleme ekranında açılır."""
    try:
        out = draft.create(user, body.text, body.model)
    except HTTPException as exc:
        meta.audit(user.username, "report.draft", body.model, "error", f"{exc.detail} | {body.text}")
        raise
    meta.audit(user.username, "report.draft", body.model, detail=body.text)
    return out


@api.get("/custom-reports/{rid}")
def custom_report(rid: str, user: User = Depends(need("report.write"))):
    return studio.load(user, rid)


@api.put("/custom-reports/{rid}")
def update_custom_report(
    rid: str, body: studio.Report, user: User = Depends(need("report.write")),
):
    return studio.save(user, body, rid)


@api.post("/custom-reports/{rid}/copy", status_code=201)
def copy_custom_report(rid: str, user: User = Depends(need("report.write"))):
    return studio.copy(user, rid)


@api.put("/custom-reports/{rid}/share")
def share_custom_report(
    rid: str, body: studio.Share, user: User = Depends(need("report.write")),
):
    return studio.share(user, rid, body.groups)


@api.get("/custom-reports/{rid}/versions")
def custom_report_versions(rid: str, user: User = Depends(need("report.write"))):
    return {"items": studio.versions(user, rid)}


@api.get("/custom-reports/{rid}/versions/{number}")
def custom_report_version(
    rid: str, number: int, user: User = Depends(need("report.write")),
):
    return studio.version(user, rid, number)


@api.post("/custom-reports/{rid}/restore")
def restore_custom_report(
    rid: str, body: studio.Restore, user: User = Depends(need("report.write")),
):
    return studio.restore(user, rid, body)


@api.get("/custom-reports/{rid}/schedule")
def custom_report_schedule(rid: str, user: User = Depends(need("report.write"))):
    return delivery.status(user, rid)


@api.put("/custom-reports/{rid}/schedule")
def schedule_custom_report(
    rid: str, body: delivery.Plan, user: User = Depends(need("report.write")),
):
    return delivery.schedule(user, rid, body)


@api.delete("/custom-reports/{rid}/schedule")
def cancel_custom_report_schedule(rid: str, user: User = Depends(need("report.write"))):
    delivery.cancel(user, rid)
    return {"ok": True}


@api.post("/custom-reports/{rid}/send")
def send_custom_report(rid: str, user: User = Depends(need("report.write"))):
    """Raporu şimdi, yalnız isteyen kullanıcının kendi adresine gönderir."""
    try:
        return {"email": delivery.send(user, rid)}
    except delivery.DeliveryError as exc:
        raise HTTPException(502, str(exc)) from exc


@api.delete("/custom-reports/{rid}")
def delete_custom_report(rid: str, user: User = Depends(need("report.write"))):
    studio.delete(user, rid)
    return {"ok": True}


@api.get("/insights/models")
def insight_models(user: User = Depends(need("insights.ask"))):
    return insights.models()


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    model: str | None = Field(None, max_length=200)


@api.post("/insights/ask")
def ask(body: Question, user: User = Depends(need("insights.ask"))):
    out = insights.ask(user, body.question, body.model)
    meta.audit(user.username, "insights.ask", out["model"] or "", out["status"], body.question)
    return out


# --- Platform ve modeller -----------------------------------------------------


def _worker(method: str, path: str, timeout=30):
    if not config.WORKER_URL:
        raise HTTPException(503, "Tam yığın kurulu değil (docker-compose.full.yml)")
    try:
        r = httpx.request(
            method, config.WORKER_URL + path, timeout=timeout,
            headers={"Authorization": f"Bearer {config.SERVICE_KEY}"},
        )
    except httpx.HTTPError as exc:
        raise HTTPException(503, "İş yürütücüye erişilemedi") from exc
    if r.status_code >= 400:
        code = r.status_code if r.status_code in (404, 409) else 502
        detail = r.json().get("detail") if "json" in r.headers.get("content-type", "") else None
        raise HTTPException(code, detail if isinstance(detail, str) else "İşlem tamamlanamadı")
    return r.json()


@api.get("/platform")
def platform(user: User = Depends(need("read"))):
    own = [
        {"name": "Kafka", "role": "Olay akışı", **infina.kafka_state},
        {"name": "Ollama", "role": "Yerel model",
         **{k: v for k, v in insights.models().items() if k != "models"}},
    ]
    return {"items": (_worker("GET", "/platform")["items"] if config.WORKER_URL else []) + own}


@api.get("/ml/models")
def ml_models(user: User = Depends(need("read"))):
    return _worker("GET", "/models")


@api.post("/ml/models/{name}/{version}/promote")
def promote(
    name: str = UrlPath(pattern="^dinteligence-(anomaly|forecast)$"),
    version: int = UrlPath(ge=1), user: User = Depends(need("model.promote")),
):
    try:
        out = _worker("POST", f"/models/{name}/{version}/promote", timeout=420)
    except HTTPException as exc:
        meta.audit(user.username, "model.promote", f"{name} v{version}", "error", exc.detail)
        raise
    meta.audit(user.username, "model.promote", f"{name} v{version}")
    return out


@api.get("/internal/publication", include_in_schema=False)
def publication(user: User = Depends(need("internal"))):
    return {r["name"]: str(r["snapshot_id"])
            for r in meta.rows("SELECT name,snapshot_id FROM publication")}


class MlResults(BaseModel):
    anomalies: list[dict] = Field(max_length=100_000)
    forecast: list[dict] = Field(max_length=1000)


@api.post("/internal/ml-results", include_in_schema=False)
def ml_results(body: MlResults, user: User = Depends(need("internal"))):
    try:
        pipeline.publish_ml(body.anomalies, body.forecast)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    meta.audit(user.username, "ml.publish", detail=f"{len(body.anomalies)} anomali")
    return {"ok": True}


@api.get("/audit")
def audit(
    page: int = Page, pageSize: int = Size, q: str = Query("", max_length=200),
    user: User = Depends(need("audit.read")),
):
    where, args = "", ()
    if q:
        where = "WHERE actor LIKE ? OR action LIKE ? OR target LIKE ? OR detail LIKE ?"
        args = (f"%{q}%",) * 4
    return _page(
        f"SELECT * FROM audit {where} ORDER BY id DESC",
        f"SELECT count(*) n FROM audit {where}", args, page, pageSize,
    )


@app.get("/healthz")
def healthz():
    meta.one("SELECT 1 x")
    return {"status": "ok"}


app.include_router(api)
app.mount("/mcp", mcp_gateway.Auth(_mcp_app))
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Bulunamadı")
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
