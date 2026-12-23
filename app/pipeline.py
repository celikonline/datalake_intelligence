"""Çalıştırma: kaynak alma → staging + kalite → Data Vault → marts → atomik yayın."""

import json
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import duckdb
import pyarrow as pa

from . import config
from . import dms
from . import infina
from . import ingest
from . import lake
from . import meta
from .contracts import ENTITIES
from .contracts import SQL_TYPES
from .contracts import F
from .models import HUBS
from .models import LINKS
from .models import MODELS
from .models import SATS

log = logging.getLogger("lake.pipeline")
MODEL_VERSION = 2
_run_lock = threading.Lock()


class Busy(Exception):
    pass


# --- Staging ----------------------------------------------------------------


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _cast(f: F) -> str:
    if f.type in ("ints", "strs"):
        return f"TRY_CAST(json_extract(payload,'$.{f.name}') AS {SQL_TYPES[f.type]})"
    raw = f"nullif(trim(json_extract_string(payload,'$.{f.name}')),'')"
    return raw if f.type == "str" else f"TRY_CAST({raw} AS {SQL_TYPES[f.type]})"


def _row_rules(entity: str) -> list[tuple[str, str, str]]:
    """(kural, alan, hata koşulu). Koşul doğruysa satır reddedilir."""
    rules = []
    for f in ENTITIES[entity].fields:
        raw = f"nullif(trim(json_extract_string(payload,'$.{f.name}')),'')"
        col = _q(f.name)
        if f.required:
            rules.append(("zorunlu", f.name, f"{raw} IS NULL"))
        if f.type != "str":
            rules.append(("tip", f.name, f"{raw} IS NOT NULL AND {col} IS NULL"))
        if f.enum:
            values = ",".join(f"'{v}'" for v in f.enum)
            rules.append(("izinli_deger", f.name, f"{col} NOT IN ({values})"))
        if f.positive:
            rules.append(("pozitif", f.name, f"{col} <= 0"))
    return rules


def _build_staging(con, run_id: str) -> tuple[list[tuple], list[tuple]]:
    quality, rejected = [], []
    for entity, contract in ENTITIES.items():
        raw = lake.read(f"raw.{entity}")
        con.register("raw_in", raw if raw is not None else lake.RAW_SCHEMA.empty_table())
        cols = ",".join(f"{_cast(f)} AS {_q(f.name)}" for f in contract.fields)
        rules = _row_rules(entity)
        checks = ",".join(
            f"CASE WHEN operation<>'D' AND ({cond}) THEN '{rule}:{field}' END"
            for rule, field, cond in rules
        )
        demo = "" if config.DEMO else "WHERE NOT is_demo"
        con.execute(f"""
            CREATE TABLE ev_{entity} AS
            SELECT *, list_filter([{checks}], lambda x: x IS NOT NULL) AS _errors FROM (
              SELECT event_id, source, operation, business_key, occurred_at, seq,
                     ingested_at, is_demo, payload, {cols}
              FROM (SELECT * FROM raw_in {demo}
                    QUALIFY row_number() OVER (PARTITION BY event_id ORDER BY ingested_at)=1))
        """)
        con.unregister("raw_in")
        # Reddedilen sürüm yayımlanmaz; son geçerli sürüm yürürlükte kalır.
        names = ",".join(_q(f.name) for f in contract.fields)
        con.execute(f"""
            CREATE TABLE staging.{_q(entity)} AS
            SELECT {names}, source AS _source, occurred_at AS _occurred_at,
                   ingested_at AS _ingested_at, event_id AS _event_id, is_demo AS _is_demo
            FROM (SELECT * FROM ev_{entity} WHERE len(_errors)=0
                  QUALIFY row_number() OVER (PARTITION BY source,business_key
                    ORDER BY occurred_at DESC, seq DESC)=1)
            WHERE operation<>'D'
            QUALIFY row_number() OVER (PARTITION BY business_key
              ORDER BY occurred_at DESC, source)=1
        """)
        con.execute(f"""
            CREATE TEMP TABLE latest AS SELECT * FROM ev_{entity}
            QUALIFY row_number() OVER (PARTITION BY source,business_key
              ORDER BY occurred_at DESC, seq DESC)=1
        """)
        checked = con.execute("SELECT count(*) FROM latest WHERE operation<>'D'").fetchone()[0]
        failures = dict(
            con.execute(
                "SELECT e, count(*) FROM (SELECT unnest(_errors) e FROM latest) GROUP BY 1",
            ).fetchall(),
        )
        if checked:
            for rule, field, _ in rules:
                quality.append(
                    (run_id, entity, rule, field, "hata", checked,
                     failures.get(f"{rule}:{field}", 0)),
                )
        rejected += [
            (source, entity, key, ", ".join(errors), payload)
            for source, key, errors, payload in con.execute(
                "SELECT source,business_key,_errors,payload FROM latest WHERE len(_errors)>0",
            ).fetchall()
        ]
        con.execute("DROP TABLE latest")

    for entity, contract in ENTITIES.items():
        for f in contract.fields:
            if not f.ref:
                continue
            target = _q(ENTITIES[f.ref].key[0])
            checked, failed = con.execute(f"""
                SELECT count(*), count(*) FILTER (NOT EXISTS (
                  SELECT 1 FROM staging.{_q(f.ref)} t WHERE t.{target}=s.{_q(f.name)}))
                FROM staging.{_q(entity)} s WHERE s.{_q(f.name)} IS NOT NULL
            """).fetchone()
            if checked:
                quality.append(
                    (run_id, entity, "referans", f.name, "uyarı", checked, failed)
                )
    return quality, rejected


# --- Data Vault -------------------------------------------------------------


def _hk(*cols: str) -> str:
    parts = ",".join(f"upper(trim({c}::VARCHAR))" for c in cols)
    return f"md5(concat_ws('||','{config.TENANT}',{parts}))"


def _build_vault(con) -> None:
    for hub, (key, places) in HUBS.items():
        parts = " UNION ALL ".join(
            f"SELECT {_q(col)} k, ingested_at, source FROM ev_{entity} "
            f"WHERE len(_errors)=0 AND {_q(col)} IS NOT NULL"
            for entity, col in places
        )
        con.execute(f"""
            CREATE TABLE vault.hub_{hub} AS
            SELECT {_hk('k')} AS {hub}_hk, min(k) AS {key},
                   min(ingested_at) AS load_date, arg_min(source, ingested_at) AS record_source
            FROM ({parts}) GROUP BY 1
        """)
    for link, (entity, ends, _) in LINKS.items():
        hubs = list(ends)
        keys = ", ".join(f"{_hk(_q(ends[h]))} AS {h}_hk" for h in hubs)
        # Belge yetkisi link üzerinde de uygulanabilsin diye iş anahtarı taşınır.
        extra = ", document_id" if "document" in ends else ""
        present = " AND ".join(f"{_q(ends[h])} IS NOT NULL" for h in hubs)
        current = " AND ".join(f"s.{_q(c)}=e.{_q(c)}" for c in ends.values())
        con.execute(f"""
            CREATE TABLE vault.link_{link} AS
            SELECT {_hk(*(_q(ends[h]) for h in hubs))} AS {link}_hk, {keys}{extra},
                   min(ingested_at) AS load_date,
                   arg_min(source, ingested_at) AS record_source,
                   NOT EXISTS(SELECT 1 FROM staging.{_q(entity)} s WHERE {current})
                     AS is_deleted
            FROM ev_{entity} e WHERE len(_errors)=0 AND {present} GROUP BY ALL
        """)
    for sat, (entity, hub, _) in SATS.items():
        contract = ENTITIES[entity]
        cols = [f.name for f in contract.fields]
        names = ",".join(_q(c) for c in cols)
        hashed = ",".join(f"coalesce({_q(c)}::VARCHAR,'')" for c in cols)
        hub_col = _q(HUBS[hub][0])
        # Silme olayının gövdesi boştur; anahtar alanları son geçerli sürümden gelir.
        filled = ",".join(
            f"last_value({_q(c)} IGNORE NULLS) OVER h AS {_q(c)}"
            if c in contract.key
            else _q(c)
            for c in cols
        )
        con.execute(f"""
            CREATE TABLE vault.sat_{sat} AS
            WITH e AS (
              SELECT event_id, source, operation, business_key, occurred_at, seq,
                     ingested_at, is_demo, {filled}
              FROM ev_{entity} WHERE len(_errors)=0
              WINDOW h AS (PARTITION BY source,business_key ORDER BY occurred_at, seq)),
            x AS (
              SELECT *, operation='D' AS is_deleted,
                     md5(concat_ws('||',operation='D',{hashed})) AS hashdiff FROM e),
            y AS (
              SELECT * FROM x WHERE {hub_col} IS NOT NULL
              QUALIFY hashdiff IS DISTINCT FROM lag(hashdiff) OVER (
                PARTITION BY source,business_key ORDER BY occurred_at, seq))
            SELECT {_hk(hub_col)} AS {hub}_hk, business_key AS sat_key,
                   ingested_at AS load_date, occurred_at AS valid_from,
                   lead(occurred_at) OVER (PARTITION BY source,business_key
                     ORDER BY occurred_at, seq) AS valid_to,
                   source AS record_source, hashdiff, is_deleted, is_demo, {names}
            FROM y
        """)
        con.execute(f"""
            CREATE TEMP VIEW cur_{sat} AS
            SELECT * FROM vault.sat_{sat} WHERE valid_to IS NULL AND NOT is_deleted
            QUALIFY row_number() OVER (PARTITION BY sat_key
              ORDER BY valid_from DESC, record_source)=1
        """)


def _build(run_id: str) -> tuple[dict, list[tuple], list[tuple]]:
    con = duckdb.connect(":memory:")
    try:
        con.execute("SET TimeZone='UTC'")
        for schema in ("staging", "vault", "bv", "mart"):
            con.execute(f"CREATE SCHEMA {schema}")
        quality, rejected = _build_staging(con, run_id)
        _build_vault(con)
        for model in MODELS:
            con.execute(f"CREATE TABLE {model.name} AS {model.sql}")
        tables = {
            f"{schema}.{name}": con.execute(
                f"SELECT * FROM {schema}.{_q(name)}"
            ).fetch_arrow_table()
            for schema, name in con.execute(
                "SELECT schema_name, table_name FROM duckdb_tables() "
                "WHERE schema_name IN ('staging','vault','bv','mart')",
            ).fetchall()
        }
        return tables, quality, rejected
    finally:
        con.close()


def _publish(run_id: str) -> dict:
    # İşaret, okuma öncesi indirilir: bu sırada gelen olay yeni çalışma ister.
    meta.put("pending", False)
    tables, quality, rejected = _build(run_id)
    # Snapshot'lar yazılır ama yayın kaydı değişene kadar okuyucular eskiyi görür.
    # HDFS ve Hive gidiş gelişleri beklemeyle geçer; tablolar paralel yazılır.
    with ThreadPoolExecutor(6 if config.CATALOG == "hive" else 1) as pool:
        snapshots = pool.map(lake.write, tables, tables.values())
        done = {n: (sid, tables[n].num_rows) for n, sid in zip(tables, snapshots, strict=True)}
    keep_ml = meta.get("published_config") == _fingerprint()
    with meta.tx() as c:
        at = meta.now()
        # Model sonuçları ayrı akışla yayımlanır; yapılandırma değişirse geçersizdir.
        c.execute(
            "DELETE FROM publication WHERE name NOT IN (?,?) OR NOT ?", (*ML_SCHEMAS, keep_ml),
        )
        c.execute("UPDATE publication SET run_id=?", (run_id,))
        c.executemany(
            "INSERT INTO publication VALUES(?,?,?,?,?)",
            [(n, sid, run_id, count, at) for n, (sid, count) in done.items()],
        )
        c.executemany("INSERT INTO quality VALUES(?,?,?,?,?,?,?)", quality)
        c.execute("DELETE FROM quarantine WHERE origin='staging'")
        c.executemany(
            "INSERT OR REPLACE INTO quarantine VALUES(?,?,?,?,?,?,?,?,?)",
            [
                (ingest.digest("staging", s, e, k)[:32], "staging", run_id, s, e, k, why, p, at)
                for s, e, k, why, p in rejected
            ],
        )
        c.execute(
            "INSERT INTO kv VALUES('published_config',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps(_fingerprint()),),
        )
    return {
        "tables": len(done),
        "rows": sum(count for _, count in done.values()),
        "rejected": len(rejected),
    }


def _fingerprint() -> list:
    return [MODEL_VERSION, config.DEMO, config.TENANT]


ML_SCHEMAS = {
    "mart.ml_islem_anomali": pa.schema(
        [
            ("transaction_no", pa.string()), ("account_no", pa.string()),
            ("order_no", pa.string()), ("transaction_date", pa.date32()),
            ("amount", pa.decimal128(24, 2)), ("currency", pa.string()),
            ("anomaly_score", pa.float64()), ("reason", pa.string()),
            ("model_version", pa.int64()),
        ],
    ),
    "mart.ml_hacim_tahmin": pa.schema(
        [
            ("forecast_date", pa.date32()), ("volume", pa.decimal128(24, 2)),
            ("kind", pa.string()), ("currency", pa.string()), ("model_version", pa.int64()),
        ],
    ),
}


def publish_ml(anomalies: list[dict], forecast: list[dict]) -> None:
    done = {}
    for (name, schema), rows in zip(ML_SCHEMAS.items(), (anomalies, forecast), strict=True):
        names = [f.name for f in schema]
        table = pa.table({n: pa.array([r.get(n) for r in rows], pa.string())
                          if not pa.types.is_floating(schema.field(n).type)
                          and not pa.types.is_integer(schema.field(n).type)
                          else pa.array([r.get(n) for r in rows], schema.field(n).type)
                          for n in names}).cast(schema)
        done[name] = (lake.write(name, table), len(rows))
    with meta.tx() as c:
        current = c.execute("SELECT run_id FROM publication LIMIT 1").fetchone()
        if not current:
            raise ValueError("Önce veri yayını gerekir")
        c.executemany(
            "INSERT OR REPLACE INTO publication VALUES(?,?,?,?,?)",
            [(n, sid, current[0], count, meta.now()) for n, (sid, count) in done.items()],
        )


# --- Çalıştırma -------------------------------------------------------------


def _sync_dms(run_id: str) -> dict:
    known = [
        r["key"]
        for r in meta.rows(
            "SELECT key FROM state WHERE source='dms' AND entity='document' AND deleted=0",
        )
    ]
    data = dms.fetch(known)
    return {
        entity: ingest.pull("dms", entity, records, run_id, complete=True)
        for entity, records in data.items()
    }


def _execute(run_id: str, only: str | None) -> None:
    stats, errors, events = {"sources": {}}, [], 0
    try:
        jobs = {}
        if config.DMS_URL:
            jobs["dms"] = lambda: _sync_dms(run_id)
        for name, cfg in infina.sources().items():
            if cfg["mode"] in ("rest", "file", "demo"):
                jobs[name] = lambda name=name, cfg=cfg: infina.sync(name, cfg, run_id)
        for name, job in jobs.items():
            if only and name != only:
                continue
            try:
                result = job()
            except Exception as exc:
                known = isinstance(exc, (dms.DmsError, infina.SourceError))
                if not known:
                    log.exception("%s kaynağı alınamadı", name)
                message = str(exc) if known else f"Beklenmeyen hata: {type(exc).__name__}"
                errors.append(f"{name}: {message}")
                meta.source_status(name, "error", message)
                continue
            stats["sources"][name] = result
            events += sum(r[o] for r in result.values() for o in "IUD")
            meta.source_status(
                name, "healthy", "Son aktarım tamamlandı",
                sum(r["read"] for r in result.values()),
            )
        if (
            events
            or meta.get("pending", False)
            or meta.get("published_config") != _fingerprint()
        ):
            stats["publish"] = _publish(run_id)
        else:
            stats["publish"] = None  # değişiklik yok, mevcut yayın geçerli
        status = "partial" if errors else "success"
    except Exception as exc:
        log.exception("Çalışma başarısız")
        meta.put("pending", True)
        status = "failed"
        errors.append(f"Dönüşüm: {type(exc).__name__}")
    meta.conn().execute(
        "UPDATE runs SET status=?, finished_at=?, events=?, error=?, stats=? WHERE id=?",
        (status, meta.now(), events, "; ".join(errors) or None,
         json.dumps(stats, ensure_ascii=False), run_id),
    )


def start(
    trigger: str, actor: str, only: str | None = None, *, wait=False, queue_seconds=0,
) -> str:
    if not _run_lock.acquire(timeout=queue_seconds or -1, blocking=bool(queue_seconds)):
        raise Busy
    try:
        run_id = uuid.uuid4().hex[:12]
        meta.conn().execute(
            "INSERT INTO runs(id,trigger,actor,status,started_at) VALUES(?,?,?,'running',?)",
            (run_id, trigger, actor, meta.now()),
        )
    except BaseException:
        _run_lock.release()
        raise

    def work():
        try:
            _execute(run_id, only)
        finally:
            _run_lock.release()

    if wait:
        work()
    else:
        threading.Thread(target=work, name=f"run-{run_id}", daemon=True).start()
    return run_id


def wait_idle(seconds: float) -> None:
    if _run_lock.acquire(timeout=seconds):
        _run_lock.release()


def scheduler(stop: threading.Event) -> None:
    """Periyodik aktarım; push/Kafka ile gelen olaylar 30 sn içinde yayımlanır.
    Tam yığında (CDC) yayını Airflow başlatır; burada yalnız ilk yayın yapılır."""
    elapsed = config.SYNC_MINUTES * 60  # açılışta bir kez çalış
    while not stop.is_set():
        try:
            if config.SYNC_MINUTES and elapsed >= config.SYNC_MINUTES * 60:
                start("schedule", "system")
                elapsed = 0
            elif config.CDC:
                if not meta.one("SELECT 1 x FROM publication LIMIT 1"):
                    start("startup", "system")
            elif meta.get("pending", False):
                start("event", "system", only="-")
        except Busy:
            pass
        except Exception:
            log.exception("Zamanlayıcı hatası")
        stop.wait(30)
        elapsed += 30


# --- Lineage ----------------------------------------------------------------


def lineage() -> list[tuple[str, str]]:
    edges = {("dms", "raw.document"), ("dms", "raw.approval")}
    for name, cfg in infina.sources().items():
        edges |= {(name, f"raw.{e}") for e in cfg["entities"]}
    for e in ENTITIES:
        edges.add((f"raw.{e}", f"staging.{e}"))
    for hub, (_, places) in HUBS.items():
        edges |= {(f"staging.{e}", f"vault.hub_{hub}") for e, _ in places}
    for link, (e, _, _) in LINKS.items():
        edges.add((f"staging.{e}", f"vault.link_{link}"))
    for sat, (e, _, _) in SATS.items():
        edges.add((f"staging.{e}", f"vault.sat_{sat}"))
    for name in ML_SCHEMAS:
        edges |= {(f"staging.{e}", name) for e in ("transaction", "order", "price")}
    for m in MODELS:
        edges |= {(i, m.name) for i in m.inputs}
    return sorted(edges)
