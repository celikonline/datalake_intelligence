"""Kullanıcının oluşturduğu raporlar.

Rapor yalnız tanım olarak saklanır; veri her açılışta açan kullanıcının yetkisiyle
yeniden hesaplanır. Kartlar models.METRICS göstergelerini veya salt okunur SQL kullanır;
SQL de sorgu ekranıyla aynı yetki, maskeleme ve sınırlardan geçer.
Rapor sahibine aittir; DMS gruplarıyla salt okunur paylaşılabilir.
"""

import json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Annotated
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import StringConstraints
from pydantic import model_validator

from . import config
from . import datasets
from . import dms
from . import formula
from . import infina
from . import meta
from . import query
from . import reports
from . import xlsx
from .access import User
from .datasets import DataMetric
from .formula import Formula
from .models import METRICS
from .models import Metric

MAX_CARDS, MAX_REPORTS, MAX_VALUES, MAX_SERIES, MAX_VERSIONS = 12, 100, 200, 7, 50
MAX_CALCS = 20
AREAS = {
    "mart.araci": "Aracı kurum", "mart.pys": "Portföy yönetimi", "mart.uyum": "Uyum ve risk",
    "mart.ml": "Uyum ve risk", "staging.risk": "Uyum ve risk", "staging.customer": "Müşteri",
    "staging.crm": "Müşteri", "staging.document": "Belge",
}
SQL = "sql"  # SQL kartının gösterge adı
# Tasarımcı sayfası 64 x 36 hücrelik (16:9) bir tuvaldir.
COLS, ROWS, MAX_PAGES, MAX_CANVAS_CARDS = 64, 36, 8, 40
CANVAS = ("area", "vbar", "treemap", "matrix", "gauge")  # yalnız tasarımcı sayfalarında
TIMED = ("line", "column", "area")
MULTI = ("line", "column", "bar", "vbar", "table")  # ek gösterge alabilen görseller
COMPARED = {"previous": "Önceki dönem", "year": "Geçen yıl"}
# Rapor genelinde anlamı aynı olan alanlar. "Durum" gibi göstergeye göre değişenler yoktur.
SHARED = ("branch", "channel", "segment", "customer_type", "risk_profile", "symbol",
          "instrument_type", "sector", "side", "fund_name", "fund_code", "fund_type")
SEPARATE = {("staging.crm_activity", "channel")}  # temas kanalı, emir kanalı değildir
_NUMERIC = re.compile(r"U?(TINY|SMALL|BIG|HUGE)?INT(EGER)?|DOUBLE|FLOAT|DECIMAL.*|NUMBER")
_pool = ThreadPoolExecutor(3, thread_name_prefix="studio")

Column = Annotated[str, StringConstraints(max_length=60)]
Value = Annotated[str, StringConstraints(max_length=200)]
Filters = Annotated[
    dict[Column, Annotated[list[Value], Field(min_length=1, max_length=50)]], Field(max_length=6)]


class Range(BaseModel):
    """Serbest tarih aralığı; iki uç da dahildir."""

    model_config = ConfigDict(extra="forbid")

    start: date = Field(ge=date(2000, 1, 1))
    end: date = Field(le=date(2100, 12, 31))

    @model_validator(mode="after")
    def ordered(self):
        if self.start > self.end:
            raise ValueError("başlangıç tarihi bitişten sonra olamaz")
        return self


class Box(BaseModel):
    """Tuvaldeki yer, hücre olarak."""

    model_config = ConfigDict(extra="forbid")

    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=4)
    h: int = Field(ge=3)

    @model_validator(mode="after")
    def inside(self):
        if self.x + self.w > COLS or self.y + self.h > ROWS:
            raise ValueError("öğe sayfanın dışına taşıyor")
        return self


class Text(BaseModel):
    model_config = ConfigDict(extra="forbid")

    box: Box
    text: str = Field("", max_length=500)
    style: Literal["title", "body"] = "body"


class Slicer(BaseModel):
    """Rapor filtresinin tuvaldeki denetimi; seçimi Definition.filters taşır."""

    model_config = ConfigDict(extra="forbid")

    box: Box
    dim: Literal[SHARED]


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field("", max_length=60)
    texts: list[Text] = Field([], max_length=12)
    slicers: list[Slicer] = Field([], max_length=6)


class Card(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field("", max_length=120)
    metric: str = Field(max_length=60)
    more: list[Column] = Field([], max_length=3)  # aynı görseldeki ek göstergeler
    compare: Literal["previous", "year"] | None = None  # tek değerde None önceki dönemdir
    chart: Literal["kpi", "line", "column", "bar", "donut", "table",
                   "area", "vbar", "treemap", "matrix", "gauge"]
    size: Literal["third", "half", "wide", "full"] = "half"
    by: list[Column] = Field([], max_length=3)
    # Tabloda None zaman kolonu yok demektir; çizgi ve sütunda auto sayılır.
    grain: Literal["auto", "day", "week", "month"] | None = None
    currency: str = Field("TRY", pattern="^[A-Z]{3}$")
    filters: Filters = {}
    sort: Literal["desc", "asc", "label"] = "desc"
    limit: int = Field(10, ge=3, le=20)
    sql: str = Field("", max_length=4000)
    format: Literal["sayi", "tutar", "yuzde"] = "sayi"  # yalnız SQL kartında
    page: int = Field(0, ge=0)
    box: Box | None = None  # yalnız tasarımcı raporunda


class Calc(BaseModel):
    """Rapora ait hesaplanan gösterge; kartlar onu calc:<id> adıyla kullanır."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern="^[a-z0-9]{1,16}$")
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    formula: str = Field(min_length=1, max_length=300)
    unit: Literal["sayi", "tutar", "%"] = "sayi"


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: int = 90
    range: Range | None = None  # doluysa days yerine geçer
    cards: list[Card] = Field(min_length=1, max_length=MAX_CANVAS_CARDS)
    calcs: list[Calc] = Field([], max_length=MAX_CALCS)
    filters: Filters = {}  # bu alanı taşıyan bütün kartlara uygulanır
    pages: list[Page] = Field([], max_length=MAX_PAGES)  # doluysa rapor tasarımcıda yapılmıştır

    @model_validator(mode="after")
    def placed(self):
        used = [c.page for c in self.cards]
        if any(used.count(p) > MAX_CARDS for p in set(used)):
            raise ValueError(f"bir sayfada en çok {MAX_CARDS} görsel olabilir")
        if self.pages:
            if any(c.box is None or c.page >= len(self.pages) for c in self.cards):
                raise ValueError("görselin sayfası veya yeri eksik")
        elif any(c.box or c.page or c.chart in CANVAS for c in self.cards):
            raise ValueError("bu kart yalnız tasarımcı sayfasında kullanılabilir")
        return self


class Report(Definition):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    version: int = 0  # güncellemede okunan sürüm


# --- Göstergeler ve doğrulama ---------------------------------------------------


def dimensions(m: Metric) -> list[str]:
    """Kırılım ve filtre alanları. Tarih ile tutarın para birimi ayrı seçilir."""
    money = "currency" in m.always
    return [d for d in dict.fromkeys(m.dims + m.always)
            if d != m.date and not (money and d == "currency")]


def shared(m: Metric) -> list[str]:
    """Rapor filtresinin bu göstergeye uygulanabildiği alanlar."""
    if isinstance(m, DataMetric):  # dosyadaki aynı adlı kolonun anlamı bilinmez
        return []
    return [d for d in dimensions(m) if d in SHARED and (m.table, d) not in SEPARATE]


def narrow(card: Card, filters: dict[str, list[str]], known: dict = METRICS) -> tuple[dict, list[str]]:
    """Kart ve rapor filtresinin kesişimi; ikinci değer uygulanamayan alanlardır."""
    m = known.get(card.metric)
    usable = shared(m) if m else []
    out = dict(card.filters)
    for d, wanted in filters.items():
        if d in usable:
            out[d] = [v for v in out[d] if v in wanted] if d in out else wanted
    return out, [d for d in filters if d not in usable]


def charts(m: Metric) -> list[str]:
    parts = m.kind != "ratio" and not m.signed  # payları toplamı veren gösterge
    return ["kpi", *(["line", "column"] if m.date else []), "bar",
            *(["donut"] if parts else []), "table"]


def canvas_charts(m: Metric) -> list[str]:
    """Tasarımcının ek görselleri."""
    parts = m.kind != "ratio" and not m.signed
    return [*(["area"] if parts and m.date else []), "vbar", *(["treemap"] if parts else []),
            *(["matrix"] if len(dimensions(m)) > 1 else []),
            *(["gauge"] if m.unit == "%" and not m.signed else [])]


def _parts(m: Metric) -> tuple[Metric, ...]:
    return m.parts if isinstance(m, Formula) else (m,)


def _timely(m: Metric) -> bool:
    """Dönem seçiminden etkilenir mi? Formülde göstergelerden birinin tarihli olması yeter."""
    return any(p.date for p in _parts(m))


def _stale(m: Metric) -> list[str]:
    """Dönemli formülün içinde güncel durumu gösteren göstergeler."""
    return [p.label for p in _parts(m) if not p.date] if _timely(m) else []


def _formula(c: Calc, base: dict) -> Formula:
    return formula.build(f"calc:{c.id}", c.label, c.formula, c.unit, dimensions, shared, base)


def known(calcs: list[Calc], strict: bool = False, base: dict = METRICS) -> dict[str, Metric]:
    """Hazır göstergeler ve raporun hesapları. strict değilse hatalı hesap atlanır."""
    out, labels = dict(base), {m.label for m in base.values()} | {*COMPARED.values(), "Tarih"}
    for c in calcs:
        try:
            if f"calc:{c.id}" in out or c.label in labels:
                raise query.QueryError("bu ad zaten kullanılıyor")
            out[f"calc:{c.id}"] = _formula(c, base)
            labels.add(c.label)
        except query.QueryError as exc:
            if strict:
                raise query.QueryError(f"{c.label}: {exc}") from exc
    return out


def _metric(name: str, known: dict = METRICS) -> Metric:
    m = known.get(name)
    if m is None and name.startswith("v_"):
        raise query.QueryError("Bu göstergenin dosyası silinmiş, değişmiş veya sizinle paylaşılmamış")
    if m is None or not m.custom:
        raise query.QueryError(f"Bilinmeyen gösterge: {name}")
    return m


def _check_sql(card: Card) -> None:
    if not card.sql.strip():
        raise query.QueryError("SQL kartı: sorgu yazın")
    if card.by or card.filters or card.grain:
        raise query.QueryError("SQL kartı: kırılım ve filtreyi sorgunun içinde yazın")
    if card.chart in CANVAS:
        raise query.QueryError("SQL kartı: bu görünüm kullanılamaz")
    if card.more or card.compare:
        raise query.QueryError("SQL kartı: ek gösterge ve kıyas kullanılamaz")


def check(card: Card, known: dict = METRICS) -> Metric | None:
    if card.metric == SQL:
        return _check_sql(card)
    if card.sql:
        raise query.QueryError("Sorgu yalnız SQL kartında kullanılır")
    m = _metric(card.metric, known)
    allowed = dimensions(m)
    bad = [d for d in [*card.by, *card.filters] if d not in allowed]
    if bad:
        raise query.QueryError(f"{m.label}: kullanılamayan alan: {', '.join(bad)}")
    if len(set(card.by)) != len(card.by):
        raise query.QueryError(f"{m.label}: aynı kırılım iki kez seçilmiş")
    if card.chart not in [*charts(m), *canvas_charts(m)]:
        raise query.QueryError(f"{m.label}: bu grafik türü bu göstergeyle kullanılamaz")
    count = len(card.by)
    if card.chart in ("kpi", "gauge") and count:
        raise query.QueryError(f"{m.label}: tek değer kartında kırılım olmaz")
    if card.chart in ("bar", "donut", "vbar", "treemap") and count != 1:
        raise query.QueryError(f"{m.label}: bir kırılım seçin")
    if card.chart == "matrix" and count != 2:
        raise query.QueryError(f"{m.label}: matris için satır ve sütun alanı seçin")
    if card.chart in TIMED and count > 1:
        raise query.QueryError(f"{m.label}: zaman grafiğinde en çok bir kırılım olur")
    if card.chart == "column" and count and (m.kind == "ratio" or m.signed):
        raise query.QueryError(f"{m.label}: yığılamaz; kırılım için çizgi grafik seçin")
    if card.grain and card.chart == "table" and not m.date:
        raise query.QueryError(f"{m.label}: bu göstergenin zaman ekseni yok")
    if m.needs and not any(
        d in card.by or len(card.filters.get(d, [])) == 1 for d in m.needs
    ):
        raise query.QueryError(f"{m.label}: fon kırılımı veya tek fon filtresi seçin")
    _check_more(card, m, known)
    return m


def _check_more(card: Card, m: Metric, known: dict) -> None:
    if not card.more and not card.compare:
        return
    if card.chart in TIMED and card.by:
        raise query.QueryError(f"{m.label}: seri varken ek gösterge veya kıyas kullanılamaz")
    if card.compare:
        if card.more:
            raise query.QueryError(f"{m.label}: kıyas tek göstergeli görselde kullanılır")
        if card.chart not in ("kpi", *MULTI):
            raise query.QueryError(f"{m.label}: bu grafik türünde kıyas yapılamaz")
        if not m.date:
            raise query.QueryError(f"{m.label}: güncel durumu gösterir, geçmişle kıyaslanamaz")
        return
    if card.chart not in MULTI:
        raise query.QueryError(f"{m.label}: bu grafik türü tek gösterge taşır")
    if len({m.name, *card.more}) <= len(card.more):
        raise query.QueryError(f"{m.label}: aynı gösterge iki kez seçilmiş")
    for name in card.more:
        other = _metric(name, known)
        check(card.model_copy(update={"metric": name, "more": []}), known)
        if card.chart != "table" and _scale(other) != _scale(m):
            raise query.QueryError(
                f"{m.label} ile {other.label} farklı birimde; aynı eksende gösterilemez. "
                "Tablo seçin")


def _scale(m: Metric) -> tuple:
    return m.unit, "currency" in m.always


def _option(m: Metric) -> dict:
    return {
        "name": m.name, "label": m.label, "unit": m.unit, "kind": m.kind,
        "area": m.area if isinstance(m, DataMetric) else next(
            (a for p, a in AREAS.items() if m.table.startswith(p)), "Diğer"),
        "dataset": m.dataset if isinstance(m, DataMetric) else None,
        "dims": dimensions(m), "shared": shared(m), "charts": charts(m), "dated": bool(m.date),
        "canvas": canvas_charts(m),
        "money": "currency" in m.always, "needs": list(m.needs),
        "stack": m.kind != "ratio" and not m.signed,
    }


class Calcs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calcs: list[Calc] = Field(max_length=MAX_CALCS)


def _readable(user: User, base: dict) -> set[str]:
    """Kullanıcının okuyabildiği tablolar; yüklenen dosyalar dahil."""
    return {*query.visible_tables(user), *(m.table for m in base.values()
                                           if isinstance(m, DataMetric))}


def calc_options(user: User, calcs: list[Calc]) -> list[dict]:
    """Hesapların seçim listesindeki karşılığı; hatalı olanda yalnız name ve error vardır."""
    base, out = datasets.metrics(user), []
    tables = _readable(user, base)
    for i, c in enumerate(calcs):
        try:
            if any(c.id == x.id or c.label == x.label for x in calcs[:i]):
                raise query.QueryError(f"{c.label}: bu ad zaten kullanılıyor")
            m = known([c], strict=True, base=base)[f"calc:{c.id}"]
            if gone := [p.label for p in m.parts if p.table not in tables]:
                raise query.QueryError(f"{c.label}: yayında olmayan gösterge: {', '.join(gone)}")
        except query.QueryError as exc:
            out.append({"name": f"calc:{c.id}", "error": str(exc)})
            continue
        money = [p.name for p in m.parts if "currency" in p.always]
        # Filtre değerleri formüldeki göstergelerden okunur.
        out.append({**_option(m), "area": "Hesaplanan", "calc": c.id, "source": m.parts[0].name,
                    "money_source": money[0] if money else None})
    return out


def options(user: User) -> dict:
    """Kullanıcının seçebileceği göstergeler; tablosu yayında olmayan listelenmez."""
    base = datasets.metrics(user)
    tables = _readable(user, base)
    return {
        "periods": reports.PERIODS,
        "max_cards": MAX_CARDS,
        "metrics": [
            _option(m) for m in base.values() if m.custom and m.table in tables
        ],
    }


def values(user: User, name: str, dim: str) -> dict:
    """Filtre seçenekleri; kullanıcının görebildiği satırlardan."""
    m = _metric(name, datasets.metrics(user))
    if dim not in [*dimensions(m), *(["currency"] if "currency" in m.always else [])]:
        raise query.QueryError(f"{m.label}: kullanılamayan alan: {dim}")
    out = query.run(
        user, f"SELECT DISTINCT {query._key(dim)} v FROM {m.table} ORDER BY 1",
        max_rows=MAX_VALUES, tables=[m.table],
    )
    return {"values": [r[0] for r in out["rows"]], "truncated": out["truncated"]}


# --- Hesaplama ------------------------------------------------------------------


def _compute_sql(user: User, card: Card, win: dict | None, prepared: dict) -> dict:
    """Son kolon değerdir. Çizgi ve sütunda ilk kolon tarih, ortadaki seri adıdır."""
    def fetch(start, end) -> dict:
        named = {"baslangic": start, "bitis": end} if win else {}
        return query.run(user, card.sql, prepared=prepared, named=named)

    out = fetch(win["start"], win["end"]) if win else fetch(None, None)
    columns, rows = out["columns"], out["rows"]
    names, last = [c["name"] for c in columns], len(columns) - 1
    dated = bool(re.search(r"\$(baslangic|bitis)\b", card.sql))
    timed = card.chart in ("line", "column")
    wanted = {"kpi": (1,), "bar": (2,), "donut": (2,), "line": (2, 3), "column": (2,)}.get(card.chart)
    if wanted and len(columns) not in wanted:
        shape = {"kpi": "tek sayı", "line": "tarih, (isteğe bağlı seri adı) ve sayı",
                 "column": "tarih ve sayı"}.get(card.chart, "ad ve sayı")
        raise query.QueryError(f"SQL kartı: bu görünüm için sorgu {shape} döndürmeli")
    if wanted and not _NUMERIC.fullmatch(columns[last]["type"]):
        raise query.QueryError(f"SQL kartı: son kolon ({names[last]}) sayı olmalı")
    if timed and not columns[0]["type"].startswith(("DATE", "TIMESTAMP")):
        raise query.QueryError(f"SQL kartı: ilk kolon ({names[0]}) tarih olmalı")
    if card.chart == "kpi" and len(rows) > 1:
        raise query.QueryError("SQL kartı: tek değer için sorgu tek satır döndürmeli")
    if timed and out["truncated"]:
        raise query.QueryError("SQL kartı: çok fazla nokta var; sorguda tarihleri gruplayın")
    if wanted:  # DECIMAL metin gelir; grafikte sayı gerekir
        rows = [[*(str(v)[:10] if i == 0 and timed else v for i, v in enumerate(r[:-1])),
                 None if r[-1] is None else float(r[-1])] for r in rows]
    by, groups = names[:last] if card.chart in ("bar", "donut") else [], len(rows)
    if timed:
        if any(r[0] == "None" for r in rows):
            raise query.QueryError("SQL kartı: tarih kolonu boş olamaz")
        rows.sort(key=lambda r: r[0])
        by = names[1:last]
        if len({(*r[:-1],) for r in rows}) < len(rows):
            raise query.QueryError("SQL kartı: aynı tarih birden çok kez geliyor; GROUP BY ekleyin")
        if by and len({r[1] for r in rows}) > MAX_SERIES + 1:
            raise query.QueryError(f"SQL kartı: en çok {MAX_SERIES + 1} seri çizilebilir")
        columns = [{**columns[0], "name": "period"}, *columns[1:]]
    if card.chart == "bar":
        rows = rows[:20]
    if card.chart == "donut":
        if any((r[-1] or 0) < 0 for r in rows):
            raise query.QueryError("SQL kartı: halka grafikte negatif değer gösterilemez")
        if out["truncated"]:
            raise query.QueryError("SQL kartı: halka için sorgudaki grup sayısını azaltın")
        rows.sort(key=lambda r: -(r[-1] or 0))
        if len(rows) > MAX_SERIES + 1:
            rest = sum(r[-1] or 0 for r in rows[MAX_SERIES:])
            rows = [*rows[:MAX_SERIES], [query.REST, rest]]
    previous = None
    if card.chart == "kpi" and dated and win and win["period"]["comparable"]:
        before = fetch(win["prev"], win["start"])["rows"]
        previous = float(before[0][-1]) if before and before[0][-1] is not None else None
    return {
        "metric": SQL, "label": names[last], "sql": True, "by": by,
        "unit": {"yuzde": "%"}.get(card.format, card.format), "kind": "ratio",
        "signed": card.chart in ("bar", "column") and any((r[-1] or 0) < 0 for r in rows),
        "currency": card.currency if card.format == "tutar" else None, "dated": dated,
        "grain": "day" if timed else None, "previous": previous,
        "source": ",".join(out["tables"]), "columns": columns, "rows": rows,
        "truncated": out["truncated"], "groups": groups,
    }


def _breakdown(user: User, m: Metric, by: list[str], *, period=None, grain=None, filters=None,
               sort="desc", limit=None, fold=False, prepared=None, shift=None) -> dict:
    """query.breakdown'ın hesaplanan göstergeyi de bilen hâli.

    Formülde "Kalanlar" satırı yoktur: seri ve grup sınırında yalnız ilk N grup döner.
    """
    if not isinstance(m, Formula):
        return query.breakdown(
            user, m, by, period=period, grain=grain, filters=filters, sort=sort, limit=limit,
            fold=fold, prepared=prepared, shift=shift)
    filters = dict(filters or {})
    chosen = filters.pop("currency", None) if "currency" in m.always else None
    coined = {p.table for p in m.parts if "currency" in p.always}

    def compute(grain: str | None, only: dict) -> tuple[list, dict]:
        found, columns = [], []
        for p in m.parts:
            own = {**filters, **only}
            # TRY tutar, aynı tablodaki yalnız TRY kayıtların sayısına bölünür.
            if chosen and (p.table in coined or "currency" in p.dims):
                own["currency"] = chosen
            out = query.breakdown(user, p, by, period=period if p.date else None, grain=grain,
                                  filters=own, prepared=prepared, shift=shift)
            if out["truncated"]:
                raise query.QueryError(
                    "Bu seçim çok fazla satır üretiyor. Filtre ekleyin veya kırılımı azaltın.")
            found.append({tuple(r[:-1]): r[-1] for r in out["rows"]})
            columns = out["columns"][:-1]
        rows = {}
        for key in dict.fromkeys(k for f in found for k in f):
            got = {p.name: f.get(key, 0 if p.kind == "sum" else None)
                   for p, f in zip(m.parts, found, strict=True)}
            v = formula.value(m.tree, {k: None if x is None else float(x) for k, x in got.items()})
            rows[key] = None if v is None else round(v, 4)
        return columns, rows

    sign = 1 if sort == "asc" else -1

    def ordered(rows: dict) -> list:
        return sorted(rows.items(), key=lambda r: (r[1] is None, sign * (r[1] or 0), r[0]))

    groups, only = 0, {}
    if grain and limit and len(by) == 1:
        totals = ordered(compute(None, {})[1])
        groups, best = len(totals), [k[0] for k, _ in totals[:limit]]
        only = {by[0]: best}
    columns, rows = compute(grain, only)
    items = ordered(rows)
    if limit and not grain and len(by) == 1:
        groups, items = len(items), items[:limit]
    if sort == "label":
        items.sort(key=lambda r: r[0])
    if grain:
        items.sort(key=lambda r: r[0][0])
    top = config.QUERY_MAX_ROWS
    return {"columns": [*columns, {"name": m.label, "type": "DOUBLE"}],
            "rows": [[*k, v] for k, v in items[:top]], "truncated": len(items) > top,
            "groups": groups}


def _currency(m: Metric, card: Card) -> str | None:
    return card.currency if "currency" in m.always else None


def _value(m: Metric, card: Card, label: str | None = None) -> dict:
    """Sonuçtaki bir değer kolonunun tanımı."""
    return {"label": label or m.label, "unit": m.unit,
            "currency": _currency(m, card) if m.unit == "tutar" else None,
            "kind": m.kind, "signed": m.signed, "dated": _timely(m), "compare": bool(label)}


def _join(base: dict, card: Card, parts: list[tuple[Metric, dict]], m: Metric) -> None:
    """Ek değer kolonlarını kırılım anahtarına göre ana sonuca ekler."""
    n = len(base["columns"]) - 1
    empty = [0 if x.kind == "sum" else None for x in (m, *(p for p, _ in parts))]
    found = [{tuple(r[:n]): r[-1] for r in out["rows"]} for _, out in parts]
    keys = {tuple(r[:n]): r[-1] for r in base["rows"]}
    # Ana göstergede hiç satırı olmayan grup da görünür; ilk N dışında kalanlar eklenmez.
    whole = not base["truncated"] and (card.chart not in ("bar", "vbar")
                                       or (base["groups"] or 0) <= len(keys))
    extra = [k for k in dict.fromkeys(k for f in found for k in f) if k not in keys] if whole else []
    keys |= dict.fromkeys(extra, empty[0])
    rows = [[*k, v, *(f.get(k, e) for f, e in zip(found, empty[1:], strict=True))]
            for k, v in keys.items()]
    if extra:
        sign = 1 if card.sort == "asc" else -1
        rows.sort(key=(lambda r: r[:n]) if card.sort == "label" else
                  (lambda r: (r[n] is None, sign * (r[n] or 0))))
        if base["grain"]:
            rows.sort(key=lambda r: r[0])
        if card.chart in ("bar", "vbar"):
            base["groups"] = len(rows)
            rows = rows[:card.limit]
    base["rows"] = rows


def _extend(user: User, card: Card, base: dict, win: dict | None, prepared: dict,
            narrowed: dict[str, dict], known: dict) -> None:
    """Ek göstergeleri veya geçmiş dönemi aynı kırılımla hesaplayıp sonuca ekler."""
    m = _metric(card.metric, known)
    if card.compare:
        # Gün ve haftada 364 gün geriye bakılır: pazartesi pazartesiyle kıyaslansın.
        yearly = 364 if base["grain"] in ("day", "week") else "year"
        shift = yearly if card.compare == "year" else (win["start"] - win["prev"]).days
        wanted = [(m, shift, COMPARED[card.compare])]
    else:
        wanted = [(_metric(name, known), None, None) for name in card.more]
    parts = []
    for x, shift, _ in wanted:
        if _timely(x) and win is None:
            raise query.QueryError("Bu gösterge için henüz veri yok")
        filters = dict(narrowed[x.name])
        if "currency" in x.always:
            filters["currency"] = [card.currency]
        if card.chart in ("bar", "vbar") and (base["groups"] or 0) > len(base["rows"]):
            d = card.by[0]
            filters[d] = [r[0] for r in base["rows"] if d not in filters or r[0] in filters[d]]
        out = _breakdown(
            user, x, card.by, period=(win["start"], win["end"]) if _timely(x) else None,
            grain=base["grain"], filters=filters, prepared=prepared, shift=shift)
        if out["truncated"]:
            raise query.QueryError(
                "Bu seçim çok fazla satır üretiyor. Filtre ekleyin veya kırılımı azaltın.")
        parts.append((x, out))
    _join(base, card, parts, m)
    base["values"] += [_value(x, card, label) for x, _, label in wanted]
    base["columns"] = [*base["columns"], *(
        {**out["columns"][-1], "name": label or x.label}
        for (x, out), (_, _, label) in zip(parts, wanted, strict=True))]


def _compute(user: User, card: Card, win: dict | None, prepared: dict, known: dict) -> dict:
    if card.metric == SQL:
        return _compute_sql(user, card, win, prepared)
    m = _metric(card.metric, known)
    if _timely(m) and win is None:
        raise query.QueryError("Bu gösterge için henüz veri yok")
    filters = dict(card.filters)
    money = "currency" in m.always
    if money:
        filters["currency"] = [card.currency]
    timed = card.chart in TIMED
    grain = (card.grain or "auto") if timed else card.grain if card.chart == "table" else None
    if grain == "auto":
        grain = win["period"]["bucket"]
    common = {"filters": filters, "prepared": prepared}
    period = (win["start"], win["end"]) if _timely(m) else None
    shape = {"sort": card.sort}
    if timed:
        # Oranlar toplanmaz ama kalan satırlardan doğru biçimde yeniden hesaplanır.
        shape = {"limit": MAX_SERIES if card.by else None, "fold": True}
    elif card.chart == "donut":
        shape = {"limit": MAX_SERIES, "fold": True}
    elif card.chart == "treemap":
        shape = {"limit": card.limit, "fold": True}
    elif card.chart in ("bar", "vbar"):
        # Etikete göre sıralamada da en yüksek N grup seçilir.
        shape["limit"] = card.limit
    out = _breakdown(user, m, card.by, period=period, grain=grain, **common, **shape)
    if timed and out["truncated"]:
        raise query.QueryError(
            "Bu seçim çok fazla nokta üretiyor. Daha geniş bir zaman dilimi seçin.")
    previous = None
    yearly = card.compare == "year"
    comparable = bool(m.date) and win["period"]["comparable_year" if yearly else "comparable"]
    if card.chart in ("kpi", "gauge") and comparable:
        before = _breakdown(
            user, m, [], period=period if yearly else (win["prev"], win["start"]),
            shift="year" if yearly else None, **common)
        previous = before["rows"][0][-1] if before["rows"] else None
    return {
        "metric": m.name, "label": m.label, "unit": m.unit, "kind": m.kind, "signed": m.signed,
        "currency": _currency(m, card), "dated": _timely(m), "grain": grain,
        "stale": _stale(m), "previous": previous,
        "source": ", ".join(dict.fromkeys(p.table for p in _parts(m))), "values": [_value(m, card)],
        "compared": comparable if card.compare else None,
        **{k: out[k] for k in ("columns", "rows", "truncated", "groups")},
    }


def _check_filters(filters: dict) -> None:
    if bad := [f for f in filters if f not in SHARED]:
        raise query.QueryError(f"Rapor filtresinde kullanılamayan alan: {', '.join(bad)}")


def run(user: User, d: Definition) -> dict:
    """Kartları birlikte hesaplar. Tek kartın hatası diğerlerini engellemez."""
    if d.days not in reports.PERIODS:
        raise query.QueryError("Geçersiz dönem")
    _check_filters(d.filters)
    # Yetki süzgecinden geçmiş tablolar istek boyunca bir kez hazırlanır.
    prepared, tables = {}, {"mart.araci_kurum_emir", "mart.pys_fon_akis"}
    base = datasets.metrics(user)
    every = known(d.calcs, base=base)
    tables |= {p.table for c in d.cards for x in (c.metric, *c.more) if x in every
               for p in _parts(every[x])}
    for name in tables & _readable(user, base):
        try:
            prepared[name] = query.secured(user, name)
        except query.QueryError:  # hata o tabloyu kullanan kartta görünür
            continue
    used = [p for c in d.cards for x in (c.metric, *c.more) if x in every
            for p in _parts(every[x]) if p.date]
    files = {p.dataset for p in used if isinstance(p, DataMetric)}
    alone = len(files) > 0 and all(isinstance(p, DataMetric) for p in used) and not any(
        c.metric == SQL for c in d.cards)
    try:
        win = reports.window(
            user, d.days, prepared, (d.range.start, d.range.end) if d.range else None,
            datasets.extent(user, files) if files else None, alone)
    except query.QueryError:  # hiç yayın yok
        win = None

    def one(card: Card) -> dict:
        try:
            check(card, every)
            # Rapor filtresi her göstergeye kendi taşıdığı alanlarla uygulanır.
            each = {x: narrow(card.model_copy(update={"metric": x}), d.filters, every)
                    for x in (card.metric, *card.more)}
            # Kesişim boş kalabilir; doğrulama kullanıcının yazdığı kartta yapıldı.
            narrowed = card.model_copy(update={"filters": each[card.metric][0]})
            out = _compute(user, narrowed, win, prepared, every)
            if card.more or (card.compare and card.chart != "kpi" and out["compared"]):
                _extend(user, narrowed, out, win, prepared,
                        {k: v[0] for k, v in each.items()}, every)
            return {**out, "unfiltered": list(dict.fromkeys(f for _, s in each.values() for f in s))}
        except query.QueryError as exc:
            return {"error": str(exc)}

    return {
        "period": win and win["period"],
        # Yalnız kullanıcının dosyasını gösteren rapor demo verisi içermez.
        "demo": any(s["mode"] == "demo" for s in infina.sources().values()) and any(
            not isinstance(p, DataMetric) for c in d.cards for x in (c.metric, *c.more)
            for p in (_parts(every[x]) if x in every else (None,))),
        "cards": list(_pool.map(one, d.cards)),
    }


def run_audited(user: User, d: Definition, target: str) -> dict:
    """Hesaplar ve ize yazar; iz yazılamazsa veri dönmez. SQL metni sorgu ekranındaki
    gibi ayrıca kaydedilir."""
    out = run(user, d)
    for card, r in zip(d.cards, out["cards"], strict=True):
        if card.metric == SQL:
            bad = r.get("error")
            meta.audit(user.username, "query.execute", r.get("source", ""),
                       "error" if bad else "ok", f"{bad} | {card.sql}" if bad else card.sql)
    failed = sum("error" in c for c in out["cards"])
    named = {f"calc:{c.id}": f"{c.label} = {c.formula}" for c in d.calcs}
    meta.audit(
        user.username, "report.run", target, "error" if failed == len(out["cards"]) else "ok",
        (f"{d.range.start} – {d.range.end}" if d.range else f"{d.days or 'tüm'} gün") + " · "
        + ", ".join(dict.fromkeys(named.get(x, x) for c in d.cards for x in (c.metric, *c.more))),
    )
    return out


def workbook(user: User, d: Definition, title: str, target: str) -> bytes:
    """Raporun Excel dosyası: ilk sayfa bilgi, sonra kart başına bir sayfa."""
    out = run_audited(user, d, target)
    p, base = out["period"], datasets.metrics(user)
    info = [["Rapor", title], ["Dönem", f"{p['start']} – {p['end']}" if p else "—"],
            ["Hazırlayan", user.name], ["Hazırlandı (UTC)", meta.now()[:16].replace("T", " ")],
            *([["Uyarı", "Sentetik demo verisi"]] if out["demo"] else []),
            *([f"Filtre: {k}", ", ".join(v)] for k, v in d.filters.items()),
            *([f"Hesap: {c.label}", re.sub(
                r"\[(\w+)\]", lambda x: f"[{base[x[1]].label if x[1] in base else x[1]}]",
                c.formula)] for c in d.calcs),
            [], ["Kart", "Satır", "Not"]]
    sheets, count = [], 0
    for card, r in zip(d.cards, out["cards"], strict=True):
        name = card.title or r.get("label") or card.metric
        if "error" in r:
            info.append([name, 0, r["error"]])
            continue
        notes = [r["currency"] or "", "yalnız ilk satırlar" if r["truncated"] else "",
                 f"ilk {len(r['rows'])} / {r['groups']} grup"
                 if card.chart in ("bar", "vbar") and (r["groups"] or 0) > len(r["rows"]) else "",
                 "geçmiş veri yetmediği için kıyas yok" if r.get("compared") is False else "",
                 "rapor filtresi uygulanmadı" if r["unfiltered"] else ""]
        info.append([name, len(r["rows"]), " · ".join(n for n in notes if n)])
        sheets.append((name, [[c["name"] for c in r["columns"]], *r["rows"]]))
        count += len(r["rows"])
    data = xlsx.write([("Bilgi", info), *sheets])
    meta.audit(user.username, "data.export", target,
               detail=f"{count} satır · Excel · kişisel veri "
                      + ("açık" if user.can("pii.read") else "maskeli"))
    return data


# --- Hazır şablonlar ------------------------------------------------------------


def _card(metric: str, chart: str, size: str, *by: str, **more) -> dict:
    return Card(metric=metric, chart=chart, size=size, by=list(by), **more).model_dump()


TEMPLATES = {
    "islem": ("Günlük işlem takibi", "Hacim, emir ve gerçekleşme; kanal, şube ve araç kırılımı", 30, [
        _card("islem_hacmi", "kpi", "third"),
        _card("emir_sayisi", "kpi", "third"),
        _card("gerceklesme_orani", "kpi", "third"),
        _card("islem_hacmi", "column", "wide", "side"),
        _card("emir_sayisi", "donut", "third", "channel"),
        _card("islem_hacmi", "bar", "half", "branch"),
        _card("islem_hacmi", "bar", "half", "symbol"),
    ]),
    "fon": ("Fon izleme", "Büyüklük, para girişi, yatırımcı ve getiri", 90, [
        _card("fon_buyuklugu", "kpi", "third"),
        _card("net_fon_girisi", "kpi", "third"),
        _card("fon_yatirimcisi", "kpi", "third"),
        _card("fon_buyuklugu", "line", "wide", "fund_name"),
        _card("fon_buyuklugu", "donut", "third", "fund_type"),
        _card("fon_getiri_30g", "bar", "half", "fund_name"),
        _card("net_fon_girisi", "column", "half"),
    ]),
    "musteri": ("Müşteri ve kanal", "Aktif müşteri, temas ve segment bazında hacim", 90, [
        _card("aktif_musteri", "kpi", "third"),
        _card("islem_yapan_musteri", "kpi", "third"),
        _card("musteri_temasi", "kpi", "third"),
        _card("musteri_temasi", "column", "wide", "channel"),
        _card("aktif_musteri", "donut", "third", "segment"),
        _card("islem_hacmi", "table", "full", "segment", "channel"),
    ]),
    "uyum": ("Uyum takibi", "Risk olayları, mutabakat istisnaları ve eksik belgeler", 90, [
        _card("risk_olayi", "kpi", "third", title="Dönemde açılan, hâlâ açık risk olayı",
              filters={"status": ["ACIK"]}),
        _card("mutabakat_istisnasi", "kpi", "third"),
        _card("eksik_belgeli_musteri", "kpi", "third"),
        _card("risk_olayi", "column", "wide", "severity"),
        _card("eksik_belgeli_musteri", "donut", "third", "risk_profile"),
        _card("risk_olayi", "bar", "half", "event_type"),
        _card("mutabakat_istisnasi", "column", "half", "reconciliation_status"),
    ]),
}


def templates(user: User) -> list[dict]:
    """Yalnız bütün göstergeleri yayında olan şablonlar."""
    ready = {m["name"] for m in options(user)["metrics"]}
    return [
        {"key": k, "title": title, "text": text, "days": days, "cards": cards}
        for k, (title, text, days, cards) in TEMPLATES.items()
        if {c["metric"] for c in cards} <= ready
    ]


# --- Kayıt ve paylaşım ----------------------------------------------------------
# Raporu yalnız sahibi değiştirir. Paylaşım DMS gruplarıyladır ve yalnız tanımı açar:
# gruptaki kullanıcı veriyi kendi yetkisiyle hesaplar, kendi göremediğini görmez.


class Share(BaseModel):
    model_config = ConfigDict(extra="forbid")

    groups: list[int] = Field(max_length=50)


class Restore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int  # geri dönülecek sürüm
    current: int  # ekranda okunan güncel sürüm


def _row(user: User, rid: str) -> dict:
    """Yazma işlemleri için: yalnız sahibinin raporu."""
    row = meta.one(
        "SELECT * FROM custom_report WHERE id=? AND owner_id=?", (rid, user.id),
    )
    if row is None:
        raise HTTPException(404, "Rapor bulunamadı")
    return row


def _shared(user: User, extra: str = "", args: tuple = ()) -> list[dict]:
    """Kullanıcının gruplarıyla paylaşılan, başkasına ait raporlar."""
    marks = ",".join("?" * len(user.group_ids))
    return meta.rows(
        "SELECT r.*, min(s.owner_name) owner_name FROM custom_report r "
        "JOIN custom_report_share s ON s.report_id=r.id "
        f"WHERE r.owner_id<>? AND s.group_id IN ({marks}) {extra} "
        "GROUP BY r.id ORDER BY r.updated_at DESC",
        (user.id, *user.group_ids, *args),
    )


def _groups_of(rid: str) -> list[int]:
    return [r["group_id"] for r in meta.rows(
        "SELECT group_id FROM custom_report_share WHERE report_id=? ORDER BY group_id", (rid,))]


def listing(user: User) -> dict:
    def item(r: dict, **more) -> dict:
        d = json.loads(r["definition"])
        return {"id": r["id"], "title": r["title"], "updated_at": r["updated_at"],
                "cards": len(d["cards"]), "pages": len(d.get("pages", [])), **more}

    return {
        "items": [
            item(r, groups=r["groups"]) for r in meta.rows(
                "SELECT r.*, (SELECT count(*) FROM custom_report_share s WHERE s.report_id=r.id) "
                "groups FROM custom_report r WHERE owner_id=? ORDER BY updated_at DESC", (user.id,))
        ],
        "shared": [item(r, owner=r["owner_name"]) for r in _shared(user)],
    }


def load(user: User, rid: str) -> dict:
    row = meta.one("SELECT * FROM custom_report WHERE id=? AND owner_id=?", (rid, user.id))
    owned = row is not None
    if not owned:
        found = _shared(user, "AND r.id=?", (rid,))
        if not found:
            raise HTTPException(404, "Rapor bulunamadı")
        row = found[0]
    return {
        "id": row["id"], "title": row["title"], "version": row["version"],
        "updated_at": row["updated_at"], "owned": owned,
        "owner": None if owned else row["owner_name"],
        "groups": _groups_of(rid) if owned else [],
        "range": None, "calcs": [], "filters": {}, "pages": [], **json.loads(row["definition"]),
    }


PARTS = ("days", "range", "calcs", "cards", "filters", "pages")  # kayıtlı tanımın alanları


def _definition(body: Report, base: dict = METRICS) -> str:
    if body.days not in reports.PERIODS:
        raise query.QueryError("Geçersiz dönem")
    _check_filters(body.filters)
    every = known(body.calcs, strict=True, base=base)
    for card in body.cards:
        check(card, every)
    return json.dumps(body.model_dump(mode="json", include=set(PARTS)), ensure_ascii=False)


def _create(user: User, title: str, definition: str, action: str, note: str = "") -> dict:
    rid, at = uuid.uuid4().hex, meta.now()
    with meta.tx() as c:
        count = c.execute(
            "SELECT count(*) FROM custom_report WHERE owner_id=?", (user.id,)).fetchone()[0]
        if count >= MAX_REPORTS:
            raise HTTPException(409, f"En çok {MAX_REPORTS} rapor kaydedebilirsiniz")
        c.execute(
            "INSERT INTO custom_report(id,owner_id,title,definition,version,created_at,updated_at) "
            "VALUES(?,?,?,?,1,?,?)", (rid, user.id, title, definition, at, at),
        )
        meta.audit(user.username, action, rid, detail=title + note)
    return load(user, rid)


def save(user: User, body: Report, rid: str | None = None, note: str = "") -> dict:
    """Kaydı, önceki sürümü ve denetim izini aynı işlemde yazar."""
    definition = _definition(body, datasets.metrics(user))
    if rid is None:
        return _create(user, body.title, definition, "report.save")
    _row(user, rid)
    with meta.tx() as c:
        # Kaydedilmek üzere olan değişiklikten önceki hâl geçmişe alınır.
        kept = c.execute(
            "INSERT INTO custom_report_version "
            "SELECT id,version,title,definition,updated_at FROM custom_report "
            "WHERE id=? AND owner_id=? AND version=?", (rid, user.id, body.version),
        ).rowcount
        if not kept:
            raise HTTPException(
                409, "Rapor başka bir sekmede değiştirilmiş. Güncel sürümü açmak için "
                     "Vazgeç’i seçin; buradaki değişiklikler silinir.")
        c.execute(
            "UPDATE custom_report SET title=?, definition=?, version=version+1, updated_at=? "
            "WHERE id=?", (body.title, definition, meta.now(), rid),
        )
        c.execute(
            "DELETE FROM custom_report_version WHERE report_id=? AND version<=?",
            (rid, body.version - MAX_VERSIONS),
        )
        meta.audit(user.username, "report.save", rid, detail=body.title + note)
    return load(user, rid)


def copy(user: User, rid: str) -> dict:
    """Görülebilen raporun kişisel kopyası; paylaşım ve geçmiş taşınmaz."""
    source = load(user, rid)
    definition = json.dumps(
        {k: source[k] for k in PARTS}, ensure_ascii=False)
    return _create(user, source["title"][:112] + " (kopya)", definition, "report.copy",
                   f" · kaynak {rid}")


def delete(user: User, rid: str) -> None:
    row = _row(user, rid)
    with meta.tx() as c:
        c.execute("DELETE FROM custom_report WHERE id=? AND owner_id=?", (rid, user.id))
        c.execute("DELETE FROM custom_report_share WHERE report_id=?", (rid,))
        c.execute("DELETE FROM custom_report_version WHERE report_id=?", (rid,))
        c.execute("DELETE FROM custom_report_schedule WHERE report_id=?", (rid,))
        meta.audit(user.username, "report.delete", rid, detail=row["title"])


def groups(user: User) -> list[dict]:
    """Paylaşılabilecek gruplar: kullanıcının kendi grupları; süper kullanıcıda hepsi."""
    return [
        {"id": i, "name": name}
        for i, name in sorted(dms.groups().items(), key=lambda g: g[1])
        if user.is_superuser or i in user.group_ids
    ]


def share(user: User, rid: str, wanted: list[int]) -> dict:
    row, names = _row(user, rid), dms.groups()
    wanted, before = set(wanted), set(_groups_of(rid))
    # Sonradan ayrılınan bir gruptaki paylaşım korunabilir, yenisi eklenemez.
    if wanted - before - {g["id"] for g in groups(user)}:
        raise HTTPException(403, "Yalnız üyesi olduğunuz gruplarla paylaşabilirsiniz")
    with meta.tx() as c:
        c.execute("DELETE FROM custom_report_share WHERE report_id=?", (rid,))
        c.executemany(
            "INSERT INTO custom_report_share VALUES(?,?,?)",
            [(rid, g, user.name) for g in sorted(wanted)],
        )
        listed = ", ".join(names.get(g, str(g)) for g in sorted(wanted)) or "paylaşım yok"
        meta.audit(user.username, "report.share", rid, detail=f"{row['title']} · {listed}")
    # Rapor açılsa da dosyası paylaşılmamış kartlar gruba boş görünür.
    return {**load(user, rid), "unshared": datasets.unshared(user, row["definition"], wanted)}


def versions(user: User, rid: str) -> list[dict]:
    _row(user, rid)
    return [
        {"version": r["version"], "title": r["title"], "saved_at": r["saved_at"],
         "cards": len(json.loads(r["definition"])["cards"])}
        for r in meta.rows(
            "SELECT * FROM custom_report_version WHERE report_id=? ORDER BY version DESC", (rid,))
    ]


def version(user: User, rid: str, number: int) -> dict:
    _row(user, rid)
    r = meta.one(
        "SELECT * FROM custom_report_version WHERE report_id=? AND version=?", (rid, number))
    if r is None:
        raise HTTPException(404, "Sürüm bulunamadı")
    return {"version": r["version"], "title": r["title"], "saved_at": r["saved_at"],
            "range": None, "calcs": [], "filters": {}, "pages": [], **json.loads(r["definition"])}


def restore(user: User, rid: str, body: Restore) -> dict:
    """Eski hâli yeni sürüm olarak kaydeder; aradaki sürümler silinmez."""
    old = version(user, rid, body.version)
    report = Report(title=old["title"], version=body.current, **{k: old[k] for k in PARTS})
    return save(user, report, rid, f" · sürüm {body.version} geri yüklendi")
