"""Salt okunur, yetkili sorgu motoru.

Kullanıcı SQL'i dış erişimi kapalı, tek kullanımlık bir DuckDB'de çalışır. Bu
veritabanına yalnız sorgunun andığı tablolar, satır yetkisi ve maskeleme
uygulanmış olarak kopyalanır; kullanıcının göremeyeceği veri orada hiç bulunmaz.
"""

import re
import threading
from datetime import date
from datetime import datetime
from decimal import Decimal

import duckdb
import pyarrow as pa

from . import config
from . import lake
from . import meta
from .access import User
from .contracts import PII
from .models import METRICS

MASKS = {
    "name": "regexp_replace({c}, '(\\S)\\S*', '\\1***', 'g')",
    "id": "'*******' || right({c}, 2)",
    "contact": "left({c}, 2) || '***'",
}


class QueryError(Exception):
    pass


def ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _secure(user: User, name: str, data: pa.Table) -> pa.Table:
    """Satır yetkisi ve maskeleme. Güvenilir, ayrı bağlantıda çalışır."""
    con = duckdb.connect(":memory:")
    try:
        con.execute("SET TimeZone='UTC'")
        con.register("src", data)
        cols = []
        for col in data.schema.names:
            kind = PII.get(col)
            if kind and not user.can("pii.read"):
                c = ident(col)
                expr = MASKS[kind].format(c=c)
                cols.append(f"CASE WHEN {c} IS NULL THEN NULL ELSE {expr} END AS {c}")
            else:
                cols.append(ident(col))
        where = ""
        if "document_id" in data.schema.names and not user.is_superuser:
            if not user.can_view_documents:
                where = "WHERE false"
            else:
                docs = lake.published("staging.document")
                if docs is None:
                    where = "WHERE false"
                else:
                    con.register("docs", docs)
                    # DMS kuralı: sahipsiz belge herkese açık; diğerleri sahibi,
                    # paylaşılan kullanıcı veya paylaşılan grup.
                    where = f"""WHERE document_id IN (
                        SELECT document_id FROM docs WHERE owner_id IS NULL
                        OR owner_id={int(user.id)}
                        OR list_contains(view_users,{int(user.id)})
                        OR list_has_any(view_groups,{[int(g) for g in user.group_ids]}::BIGINT[]))"""
        return con.execute(f"SELECT {','.join(cols)} FROM src {where}").fetch_arrow_table()
    finally:
        con.close()


def visible_tables(user: User) -> list[str]:
    names = [r["name"] for r in meta.rows("SELECT name FROM publication ORDER BY name")]
    if user.can_layer("raw"):
        names += [f"raw.{n.split('.')[1]}" for n in names if n.startswith("staging.")]
    return names


def secured(user: User, name: str) -> pa.Table:
    if name not in visible_tables(user):
        raise QueryError(f"Tablo bulunamadı veya yetkiniz yok: {name}")
    data = lake.read(name) if name.startswith("raw.") else lake.published(name)
    if data is None:
        if name.startswith("raw."):
            return lake.RAW_SCHEMA.empty_table()
        raise QueryError(f"Tablo henüz yayımlanmadı: {name}")
    return _secure(user, name, data)


def plain(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, float) and (value != value or value in (float("inf"), -float("inf"))):
        return None
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


def run(
    user: User,
    sql: str,
    params: list | None = None,
    max_rows: int | None = None,
    tables: list[str] | None = None,
) -> dict:
    """tables: yalnız kendi ürettiğimiz parametreli SQL için; kullanıcı SQL'inde None."""
    limit = min(max_rows or config.QUERY_MAX_ROWS, config.QUERY_MAX_ROWS)
    con = duckdb.connect(
        ":memory:",
        config={
            "autoinstall_known_extensions": "false",
            "autoload_known_extensions": "false",
            "python_enable_replacements": "false",
            "memory_limit": config.QUERY_MEMORY,
            "threads": "2",
        },
    )
    timer = None
    try:
        try:
            statements = con.extract_statements(sql)
        except duckdb.Error as exc:
            raise QueryError(_message(exc)) from exc
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise QueryError("Yalnız tek bir SELECT sorgusu çalıştırılabilir")
        text = statements[0].query.strip().rstrip(";")
        try:
            names = tables or con.get_table_names(text, qualified=True)
        except duckdb.Error as exc:
            raise QueryError(_message(exc)) from exc
        con.execute("SET TimeZone='UTC'")
        for layer in lake.LAYERS:
            con.execute(f"CREATE SCHEMA {layer}")
        used = []
        for raw in sorted(names):
            name = raw.replace('"', "").lower()
            if not re.fullmatch(r"[a-z]+\.[a-z0-9_]+", name):
                raise QueryError(f"Tabloyu katman.tablo biçiminde yazın: {raw}")
            layer, table = name.split(".")
            con.register("incoming", secured(user, name))
            con.execute(f"CREATE TABLE {layer}.{ident(table)} AS SELECT * FROM incoming")
            con.unregister("incoming")
            used.append(name)
        con.execute("SET enable_external_access=false")
        con.execute("SET lock_configuration=true")
        timer = threading.Timer(config.QUERY_TIMEOUT, con.interrupt)
        timer.start()
        try:
            cur = con.execute(f"SELECT * FROM (\n{text}\n) LIMIT {limit + 1}", params or [])
            columns = [
                {"name": d[0], "type": str(d[1])} for d in cur.description
            ]
            data = cur.fetchall()
        except duckdb.InterruptException as exc:
            raise QueryError(f"Sorgu {config.QUERY_TIMEOUT} sn sınırını aştı") from exc
        except duckdb.Error as exc:
            raise QueryError(_message(exc)) from exc
        return {
            "columns": columns,
            "rows": [[plain(v) for v in row] for row in data[:limit]],
            "truncated": len(data) > limit,
            "tables": used,
        }
    finally:
        if timer:
            timer.cancel()
        con.close()


def _message(exc: Exception) -> str:
    return str(exc).split("\n\nLINE")[0].splitlines()[0][:300]


def table_page(user, name, *, page=1, size=25, q="", sort="", filters=None) -> dict:
    if name not in visible_tables(user):
        raise QueryError(f"Tablo bulunamadı veya yetkiniz yok: {name}")
    schema = schema_of(name)
    cols = [c["name"] for c in schema]
    target = f"{name.split('.')[0]}.{ident(name.split('.')[1])}"
    where, params = [], []
    if q:
        hay = " || ' ' || ".join(f"coalesce({ident(c)}::VARCHAR,'')" for c in cols)
        where.append(f"contains({_fold_sql(hay)}, {_fold_sql('?')})")
        params.append(q.strip())
    for col, value in (filters or {}).items():
        if col not in cols:
            raise QueryError(f"Bilinmeyen filtre: {col}")
        where.append(f"{ident(col)}::VARCHAR = ?")
        params.append(value)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    order = ""
    if sort:
        col = sort.lstrip("-")
        if col not in cols:
            raise QueryError(f"Bilinmeyen sıralama: {col}")
        order = f"ORDER BY {ident(col)} {'DESC' if sort[0] == '-' else 'ASC'} NULLS LAST, "
    else:
        order = "ORDER BY "
    order += ident(cols[0])  # eşit değerlerde kararlı sıra
    size = min(size, config.QUERY_MAX_ROWS)
    out = run(
        user,
        f"SELECT *, count(*) OVER () AS _total FROM {target} {clause} {order} "
        f"LIMIT {int(size)} OFFSET {(int(page) - 1) * int(size)}",
        params,
        size,
        [name],
    )
    total = out["rows"][0][-1] if out["rows"] else 0
    if not out["rows"] and page > 1:
        total = run(
            user, f"SELECT count(*) FROM {target} {clause}", params, tables=[name],
        )["rows"][0][0]
    return {
        "columns": out["columns"][:-1],
        "items": [r[:-1] for r in out["rows"]],
        "total": total,
        "page": page,
        "pageSize": size,
    }


def _fold_sql(expr: str) -> str:
    return f"translate(lower(translate({expr},'İI','iı')),'çğıöşüâîû','cgiosuaiu')"


def schema_of(name: str) -> list[dict]:
    if name.startswith("raw."):
        schema = lake.RAW_SCHEMA
    else:
        data = lake.published(name)
        schema = data.schema if data is not None else pa.schema([])
    return [
        {"name": f.name, "type": str(f.type), "pii": f.name in PII} for f in schema
    ]


def metric(user: User, name: str, by: list[str]) -> dict:
    m = METRICS.get(name)
    if m is None:
        raise QueryError(f"Bilinmeyen gösterge: {name}")
    bad = [d for d in by if d not in m.dims + m.always]
    if bad:
        raise QueryError(f"Bu göstergede kullanılamayan boyut: {', '.join(bad)}")
    dims = list(dict.fromkeys([*by, *m.always]))
    group = ",".join(ident(d) for d in dims)
    select = f"{group}, " if dims else ""
    tail = f" GROUP BY {group} ORDER BY {m.name} DESC NULLS LAST" if dims else ""
    out = run(user, f"SELECT {select}{m.expr} AS {m.name} FROM {m.table}{tail}")
    return {"metric": m.name, "label": m.label, "unit": m.unit, "source": m.table, **out}
