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
from .models import Metric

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
    if name.startswith("veri."):
        # Kullanıcının yüklediği dosya; erişim sahiplik ve paylaşımla belirlenir.
        from . import datasets

        return datasets.table(user, name)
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
    prepared: dict[str, pa.Table] | None = None,
    named: dict | None = None,
) -> dict:
    """tables: yalnız kendi ürettiğimiz parametreli SQL için; kullanıcı SQL'inde None.

    prepared: aynı kullanıcı için secured() çıktısı; bir isteğin sorguları paylaşır.
    named: SQL'in $ad biçiminde kullanabileceği değerler; kullanılmayan yok sayılır.
    """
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
        if named is not None:
            wanted = statements[0].named_parameters
            if unknown := sorted(set(wanted) - set(named)):
                raise QueryError(f"Bilinmeyen parametre: {', '.join(unknown)}")
            params = {k: named[k] for k in wanted}
        try:
            # get_table_names parametre kabul etmez; yer tutucu yalnız ad çözümündedir.
            lookup = re.sub(r"\$[A-Za-z_]\w*", "NULL::DATE", text) if named else text
            names = tables or con.get_table_names(lookup, qualified=True)
        except duckdb.Error as exc:
            raise QueryError(_message(exc)) from exc
        con.execute("SET TimeZone='UTC'")
        for layer in (*lake.LAYERS, "veri"):
            con.execute(f"CREATE SCHEMA {layer}")
        used = []
        for raw in sorted(names):
            name = raw.replace('"', "").lower()
            if not re.fullmatch(r"[a-z]+\.[a-z0-9_]+", name):
                raise QueryError(f"Tabloyu katman.tablo biçiminde yazın: {raw}")
            layer, table = name.split(".")
            data = (prepared or {}).get(name)
            con.register("incoming", secured(user, name) if data is None else data)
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
    scope, _ = _scope(m)
    out = run(user, f"SELECT {select}{m.expr} AS {m.name} FROM ({scope}){tail}")
    return {"metric": m.name, "label": m.label, "unit": m.unit, "source": m.table, **out}


REST = "Kalanlar"  # ilk N dışındaki grupların toplandığı satır


def _key(col: str) -> str:
    return f"coalesce({ident(col)}::VARCHAR,'BELIRSIZ')"


def _shifted(m: Metric, shift: str | int) -> str:
    """Tabloyu tarihleri ileri alınmış olarak verir: "year" bir yıl, sayı o kadar gün.

    Geçmiş satırlar böylece bugünkü dönemin dilimlerine birebir oturur.
    """
    d = ident(m.date)
    step = "INTERVAL 1 YEAR" if shift == "year" else f"INTERVAL ({int(shift)}) DAY"
    # 29 Şubat da 28 Şubat'a düşer; "son değer" göstergesinde aynı gün iki kez sayılmamalı.
    leap = (f" WHERE NOT (month({d})=2 AND day({d})=29)"
            if shift == "year" and m.kind == "last" else "")
    return f"(SELECT * REPLACE ({d}+{step} AS {d}) FROM {m.table}{leap})"


def _scope(m: Metric, period=None, grain=None, filters=None, shift=None) -> tuple[str, list]:
    """Göstergenin satırları. Kolon adları tanımdan gelir, değerler parametredir."""
    where, params = [], []
    if period:
        where.append(f"{ident(m.date)}>? AND {ident(m.date)}<=?")
        params += period
    for col, values in (filters or {}).items():
        if not values:  # kart ve rapor filtresinin ortak değeri yok
            where.append("false")
            continue
        where.append(f"{_key(col)} IN ({','.join('?' * len(values))})")
        params += values
    source = _shifted(m, shift) if shift else m.table
    sql = f"SELECT * FROM {source}" + (f" WHERE {' AND '.join(where)}" if where else "")
    if m.kind == "last":
        parts = [ident(c) for c in m.entity]
        if grain:
            parts.append(f"date_trunc('{grain}',{ident(m.date)})")
        sql += (f" QUALIFY {ident(m.date)}=max({ident(m.date)}) "
                f"OVER (PARTITION BY {','.join(parts)})")
    return sql, params


def breakdown(
    user: User, m: Metric, by: list[str], *, period=None, grain: str | None = None,
    filters: dict[str, list[str]] | None = None, sort: str = "desc", limit: int | None = None,
    fold: bool = False, prepared: dict[str, pa.Table] | None = None,
    shift: str | int | None = None,
) -> dict:
    """Göstergeyi dönem, zaman dilimi, kırılım ve filtreyle hesaplar.

    period: (başlangıç hariç, bitiş dahil). limit tek kırılımda ilk N grubu seçer; fold
    kalan grupları silmek yerine tek satırda yeniden hesaplar. groups toplam grup sayısıdır.
    shift: geçmişi bugünkü döneme taşır (bkz. _shifted); period yine bugünkü dönemdir.
    Kolon adları ve grain çağıranca Metric tanımına göre doğrulanmış olmalıdır.
    """
    scope, params = _scope(m, period, grain, filters, shift)
    value = f"round(({m.expr})::DOUBLE,{m.digits})"
    way = "ASC" if sort == "asc" else "DESC"
    ctes, source, keys, groups = [f"src AS ({scope})"], "src", [_key(c) for c in by], "NULL"
    if limit and len(by) == 1:
        k = keys[0]
        ctes += [
            f"ranked AS (SELECT {k} k, {value} v FROM src GROUP BY 1)",
            f"best AS (SELECT k FROM ranked ORDER BY v {way} NULLS LAST, k LIMIT {int(limit)})",
            f"cut AS (SELECT *, CASE WHEN {k} IN (SELECT k FROM best) THEN {k} "
            f"ELSE '{REST}' END _k FROM src)" if fold else
            f"cut AS (SELECT *, {k} _k FROM src WHERE {k} IN (SELECT k FROM best))",
        ]
        source, keys, groups = "cut", ["_k"], "(SELECT count(*) FROM ranked)"
    cols = [f"date_trunc('{grain}',{ident(m.date)})::DATE AS period"] if grain else []
    cols += [f"{k} AS {ident(c)}" for k, c in zip(keys, by, strict=True)]
    n = len(cols)
    group = f" GROUP BY {','.join(str(i + 1) for i in range(n))}" if n else ""
    labels = [str(i + 1) for i in range(bool(grain), n)]
    order = ["1"] if grain else []
    if fold and source == "cut":
        order.append(f"_k='{REST}'")
    order += labels if sort == "label" else [f"{n + 1} {way} NULLS LAST", *labels]
    out = run(
        user,
        f"WITH {', '.join(ctes)} SELECT "
        f"{', '.join([*cols, f'{value} AS {ident(m.label)}', f'{groups} AS _groups'])} "
        f"FROM {source}{group} ORDER BY {','.join(order)}",
        params, tables=[m.table], prepared=prepared,
    )
    rows = out["rows"]
    return {
        **out,
        "columns": out["columns"][:-1],
        "rows": [r[:-1] for r in rows],
        "groups": rows[0][-1] if rows else 0,
    }
