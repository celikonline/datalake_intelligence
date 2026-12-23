"""Apache Iceberg depolama: Parquet dosyaları, SQL veya Hive katalog, snapshot okuma/yazma."""

import threading
from collections import OrderedDict
from collections import defaultdict
from functools import lru_cache

import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.exceptions import NoSuchTableError

from . import config
from . import meta

LAYERS = {
    "raw": "Raw Data Lake (Bronze)",
    "staging": "Staging / CDC (Silver)",
    "vault": "Data Vault 2.0",
    "bv": "Business Vault",
    "mart": "Data Marts (Gold)",
}

RAW_SCHEMA = pa.schema(
    [
        ("event_id", pa.string()),
        ("tenant_id", pa.string()),
        ("source", pa.string()),
        ("entity", pa.string()),
        ("operation", pa.string()),
        ("business_key", pa.string()),
        ("occurred_at", pa.timestamp("us", tz="UTC")),
        ("source_offset", pa.string()),
        ("schema_version", pa.int64()),
        ("seq", pa.int64()),
        ("payload", pa.string()),
        ("run_id", pa.string()),
        ("ingested_at", pa.timestamp("us", tz="UTC")),
        ("is_demo", pa.bool_()),
    ],
)

_write_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
_cache: OrderedDict[tuple[str, int], pa.Table] = OrderedDict()
_cache_lock = threading.Lock()


def catalog():
    return _hive_catalog() if config.CATALOG == "hive" else _sql_catalog()


_local = threading.local()


def _hive_catalog():
    # Thrift bağlantısı eşzamanlı kullanılamaz; her iş parçacığının kendi istemcisi olur.
    if not hasattr(_local, "hive"):
        from pyiceberg.catalog.hive import HiveCatalog

        cat = HiveCatalog(
            "lake",
            uri=config.HIVE_URI,
            warehouse=f"{config.HDFS_URI}/warehouse",
        )
        for layer in LAYERS:
            cat.create_namespace_if_not_exists(
                layer, {"location": f"{config.HDFS_URI}/warehouse/{layer}.db"},
            )
        _local.hive = cat
    return _local.hive


def migrate() -> None:
    """Tek dosyalı katalogdan Hive/HDFS'e bir kez geçer: Bronze taşınır, gerisi yeniden kurulur."""
    before = meta.get("catalog", "sql")
    if before == config.CATALOG:
        return
    if before == "hive":
        raise RuntimeError(
            "Bu kurulum Hive/HDFS kataloğunu kullanıyor; LAKE_CATALOG=sql ile açılırsa "
            "olay geçmişi eksik kalır. .env içindeki COMPOSE_FILE satırını geri ekleyin.",
        )
    if (config.DATA_DIR / "iceberg.db").exists():
        old = _sql_catalog()
        for _, table in old.list_tables("raw"):
            # Üzerine yazıldığı için yarıda kalırsa yeniden çalıştırmak güvenlidir.
            write(f"raw.{table}", old.load_table(f"raw.{table}").scan().to_arrow())
    with meta.tx() as c:
        c.execute("DELETE FROM publication")
    meta.put("pending", True)
    meta.put("catalog", config.CATALOG)


@lru_cache(maxsize=1)
def _sql_catalog() -> SqlCatalog:
    warehouse = config.DATA_DIR / "warehouse"
    warehouse.mkdir(parents=True, exist_ok=True)
    cat = SqlCatalog(
        "lake",
        uri=f"sqlite:///{config.DATA_DIR / 'iceberg.db'}",
        warehouse=f"file://{warehouse}",
    )
    for layer in LAYERS:
        cat.create_namespace_if_not_exists(layer)
    return cat


def _load(name: str):
    try:
        return catalog().load_table(name)
    except NoSuchTableError:
        return None


def write(name: str, data: pa.Table, *, append: bool = False) -> int:
    """Tek Iceberg commit'i yapar ve oluşan snapshot kimliğini döndürür."""
    with _write_locks[name if config.CATALOG == "hive" else ""]:
        table = _load(name)
        if table is None:
            table = catalog().create_table(name, schema=data.schema)
        elif not append:
            current = [(f.name, str(f.field_type)) for f in table.schema().fields]
            wanted = [
                (f.name, str(f.field_type))
                for f in _iceberg_schema(name, data).fields
            ]
            if current != wanted:
                with table.update_schema(allow_incompatible_changes=True) as upd:
                    for col in {c for c, _ in current} - {c for c, _ in wanted}:
                        upd.delete_column(col)
                    upd.union_by_name(data.schema)
                table = catalog().load_table(name)
                data = data.select([f.name for f in table.schema().fields])
        if append:
            table.append(data)
        else:
            table.overwrite(data)
        return table.current_snapshot().snapshot_id


def _iceberg_schema(name: str, data: pa.Table):
    from pyiceberg.io.pyarrow import _pyarrow_to_schema_without_ids

    return _pyarrow_to_schema_without_ids(data.schema)


def read(name: str, snapshot_id: int | None = None) -> pa.Table | None:
    def cached(sid):
        with _cache_lock:
            if (name, sid) in _cache:
                _cache.move_to_end((name, sid))
                return _cache[(name, sid)]
        return None

    if snapshot_id and (hit := cached(snapshot_id)) is not None:
        return hit
    table = _load(name)
    if table is None or table.current_snapshot() is None:
        return None
    sid = snapshot_id or table.current_snapshot().snapshot_id
    if (hit := cached(sid)) is not None:
        return hit
    data = table.scan(snapshot_id=sid).to_arrow()
    with _cache_lock:
        _cache[(name, sid)] = data
        while sum(t.nbytes for t in _cache.values()) > 512 * 1024**2 and len(_cache) > 1:
            _cache.popitem(last=False)
    return data


def published(name: str) -> pa.Table | None:
    """Yalnız başarıyla yayımlanmış snapshot'ı okur; yarım çalışma görünmez."""
    pub = meta.one("SELECT snapshot_id FROM publication WHERE name=?", (name,))
    return read(name, pub["snapshot_id"]) if pub else None


def snapshots(name: str) -> list[dict]:
    table = _load(name)
    if table is None:
        return []
    return [
        {
            "snapshot_id": str(s.snapshot_id),
            "committed_at": s.timestamp_ms,
            "operation": s.summary.operation.value if s.summary else None,
            "records": (s.summary or {}).get("total-records") if s.summary else None,
        }
        for s in sorted(table.metadata.snapshots, key=lambda s: -s.timestamp_ms)
    ][:50]


def location(name: str) -> str | None:
    table = _load(name)
    return table.location() if table else None
