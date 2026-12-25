"""Görsel rapor tanımları.

Her rapor, adlandırılmış salt okunur sorgulardan oluşur ve kullanıcının yetkisiyle
çalışır (maskeleme ve satır yetkisi dahil). Sorgulardaki {s}, {e}, {p} ve {b} yalnız
bu dosyada üretilen tarih sabitleridir: dönem başı (hariç), dönem sonu (dahil), önceki
dönemin başı (hariç) ve zaman kırılımı. Farklı para birimleri toplanmaz; tutarlar TRY'dir,
USD ayrıca gösterilir.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from datetime import timedelta

from . import infina
from . import query
from .access import User

PERIODS = (30, 90, 180, 365, 0)  # 0: tüm dönem
_pool = ThreadPoolExecutor(3, thread_name_prefix="report")


@dataclass(frozen=True)
class Report:
    label: str
    subtitle: str
    sources: tuple[str, ...]
    queries: dict[str, str]


NOW = "order_date>{s} AND order_date<={e}"
PREV = "order_date>{p} AND order_date<={s}"
FILLED = "status='GERCEKLESTI' AND currency='TRY'"


def _at(day: str) -> str:
    """Verilen günde geçerli olan son değerleme günü."""
    return (
        "valuation_date=(SELECT max(valuation_date) FROM mart.pys_fon_akis "
        f"WHERE valuation_date<={day})"
    )


def _fund(expr: str, where: str) -> str:
    return f"(SELECT {expr} FROM mart.pys_fon_akis WHERE currency='TRY' AND {where})"


def _order(expr: str, where: str) -> str:
    return f"(SELECT {expr} FROM mart.araci_kurum_emir WHERE {where})"


_FILL = (
    "100.0*count(*) FILTER (status='GERCEKLESTI')"
    "/nullif(count(*) FILTER (status<>'ACIK'),0)"
)
_FLOW = "valuation_date>{s} AND valuation_date<={e}"
_LAST_IN_BUCKET = (
    "QUALIFY valuation_date=max(valuation_date) OVER "
    "(PARTITION BY date_trunc('{b}',valuation_date))"
)

REPORTS: dict[str, Report] = {
    "yonetim": Report(
        "Yönetici özeti",
        "Grup genelinde fon büyüklüğü, işlem hacmi ve müşteri akışı",
        ("pys", "trade", "infleks_operasyon", "bulletin"),
        {
            "kpi": f"""
                SELECT {_fund("sum(total_value)::DOUBLE", _at("{e}"))} aum,
                       {_fund("sum(total_value)::DOUBLE", _at("{s}"))} aum_prev,
                       {_fund("sum(net_flow)::DOUBLE", _FLOW)} net_flow,
                       {_order("sum(amount)::DOUBLE", f"{FILLED} AND {NOW}")} volume,
                       {_order("sum(amount)::DOUBLE", f"{FILLED} AND {PREV}")} volume_prev,
                       {_order("count(DISTINCT customer_no)", NOW)} traders,
                       {_order("count(DISTINCT customer_no)", PREV)} traders_prev,
                       {_fund("sum(investor_count)::BIGINT", _at("{e}"))} investors,
                       {_fund("sum(investor_count)::BIGINT", _at("{s}"))} investors_prev,
                       {_order(_FILL, NOW)} fill_rate,
                       {_order(_FILL, PREV)} fill_rate_prev""",
            "aum": f"""
                SELECT valuation_date, fund_type, sum(total_value)::DOUBLE total_value
                FROM (SELECT * FROM mart.pys_fon_akis WHERE currency='TRY' AND {_FLOW}
                      {_LAST_IN_BUCKET})
                GROUP BY ALL ORDER BY 1,2""",
            "hacim": f"""
                SELECT date_trunc('{{b}}',order_date)::DATE order_date,
                       sum(amount)::DOUBLE filled_volume
                FROM mart.araci_kurum_emir WHERE {FILLED} AND {NOW} GROUP BY 1 ORDER BY 1""",
            "akis": f"""
                SELECT coalesce(segment,'BELIRSIZ') segment, channel, instrument_type,
                       sum(amount)::DOUBLE filled_volume
                FROM mart.araci_kurum_emir WHERE {FILLED} AND {NOW}
                GROUP BY ALL ORDER BY 4 DESC""",
        },
    ),
    "araci": Report(
        "Aracı kurum",
        "Emir akışı, seans yoğunluğu ve pay piyasası ısı haritası",
        ("trade", "infleks_operasyon", "bulletin"),
        {
            "kpi": f"""
                SELECT {_order("sum(amount)::DOUBLE", f"{FILLED} AND {NOW}")} volume,
                       {_order("sum(amount)::DOUBLE", f"{FILLED} AND {PREV}")} volume_prev,
                       {_order("count(*)", NOW)} orders,
                       {_order("count(*)", PREV)} orders_prev,
                       {_order("median(amount)::DOUBLE", f"{FILLED} AND {NOW}")} ticket,
                       {_order("median(amount)::DOUBLE", f"{FILLED} AND {PREV}")} ticket_prev,
                       {_order(_FILL, NOW)} fill_rate,
                       {_order(_FILL, PREV)} fill_rate_prev,
                       {_order("sum(amount)::DOUBLE",
                               f"status='GERCEKLESTI' AND currency='USD' AND {NOW}")} volume_usd,
                       {_order("sum(amount)::DOUBLE",
                               f"status='GERCEKLESTI' AND currency='USD' AND {PREV}")}
                         volume_usd_prev""",
            "hacim": f"""
                SELECT date_trunc('{{b}}',order_date)::DATE order_date, side,
                       sum(amount)::DOUBLE filled_volume
                FROM mart.araci_kurum_emir WHERE {FILLED} AND {NOW} GROUP BY ALL ORDER BY 1,2""",
            "isi": f"""
                SELECT isodow(order_date)::BIGINT weekday, order_hour, count(*)::BIGINT order_count
                FROM mart.araci_kurum_emir WHERE {NOW} AND order_hour IS NOT NULL
                GROUP BY ALL ORDER BY 1,2""",
            "agac": f"""
                WITH v AS (
                  SELECT symbol, instrument_name, sector, sum(amount)::DOUBLE filled_volume
                  FROM mart.araci_kurum_emir
                  WHERE {FILLED} AND instrument_type='HISSE' AND {NOW} GROUP BY ALL),
                c AS (
                  SELECT symbol,
                         arg_max(close_price,price_date)::DOUBLE last_price,
                         coalesce(arg_max(close_price,price_date) FILTER (price_date<={{s}}),
                                  arg_min(close_price,price_date))::DOUBLE first_price
                  FROM staging.price WHERE price_date<={{e}} GROUP BY 1)
                SELECT v.*, round(100*(last_price/first_price-1),2) change_pct
                FROM v LEFT JOIN c USING(symbol) ORDER BY filled_volume DESC LIMIT 30""",
            "net": f"""
                SELECT symbol, instrument_name,
                       sum(CASE side WHEN 'ALIS' THEN amount ELSE -amount END)::DOUBLE net_volume
                FROM mart.araci_kurum_emir WHERE {FILLED} AND {NOW}
                GROUP BY ALL ORDER BY abs(net_volume) DESC LIMIT 10""",
            "sube": f"""
                SELECT coalesce(branch,'Belirsiz') branch, sum(amount)::DOUBLE filled_volume
                FROM mart.araci_kurum_emir WHERE {FILLED} AND {NOW}
                GROUP BY 1 ORDER BY 2 DESC LIMIT 10""",
            "kanal": f"""
                SELECT channel, count(*)::BIGINT order_count
                FROM mart.araci_kurum_emir WHERE {NOW} GROUP BY 1 ORDER BY 2 DESC""",
        },
    ),
    "pys": Report(
        "Portföy yönetimi",
        "Fon performansı, risk–getiri konumu ve para akışları",
        ("pys", "infleks_varlik", "bulletin"),
        {
            "kpi": f"""
                WITH r AS (
                  SELECT fund_code, arg_min(total_value,valuation_date)::DOUBLE w,
                         arg_max(nav_per_share,valuation_date)::DOUBLE
                           / arg_min(nav_per_share,valuation_date)::DOUBLE - 1 ret
                  FROM mart.pys_fon_akis
                  WHERE currency='TRY' AND valuation_date>={{s}} AND valuation_date<={{e}}
                  GROUP BY 1)
                SELECT {_fund("sum(total_value)::DOUBLE", _at("{e}"))} aum,
                       {_fund("sum(total_value)::DOUBLE", _at("{s}"))} aum_prev,
                       {_fund("sum(net_flow)::DOUBLE", _FLOW)} net_flow,
                       {_fund("sum(net_flow)::DOUBLE",
                              "valuation_date>{p} AND valuation_date<={s}")} net_flow_prev,
                       {_fund("sum(investor_count)::BIGINT", _at("{e}"))} investors,
                       {_fund("sum(investor_count)::BIGINT", _at("{s}"))} investors_prev,
                       (SELECT 100*sum(ret*w)/sum(w) FROM r) weighted_return,
                       {_fund("count(DISTINCT fund_code)", _at("{e}"))} funds""",
            "endeks": f"""
                SELECT valuation_date, fund_code, fund_name, nav_per_share::DOUBLE nav_per_share
                FROM (SELECT * FROM mart.pys_fon_akis
                      WHERE currency='TRY' AND valuation_date>={{s}} AND valuation_date<={{e}}
                      {_LAST_IN_BUCKET})
                ORDER BY 1,2""",
            "karne": """
                SELECT fund_code, fund_name, fund_type,
                       arg_max(total_value,valuation_date)::DOUBLE total_value,
                       round(100*(arg_max(nav_per_share,valuation_date)::DOUBLE
                         / arg_min(nav_per_share,valuation_date)::DOUBLE - 1),2) return_pct,
                       round(stddev_samp(daily_return_pct::DOUBLE)*sqrt(252),2) volatility_pct,
                       round(100*min(nav_per_share::DOUBLE/peak-1),2) max_drawdown_pct,
                       sum(net_flow) FILTER (valuation_date>{s})::DOUBLE net_flow
                FROM (SELECT *, max(nav_per_share::DOUBLE) OVER (PARTITION BY fund_code
                               ORDER BY valuation_date) peak
                      FROM mart.pys_fon_akis
                      WHERE currency='TRY' AND valuation_date>={s} AND valuation_date<={e})
                GROUP BY 1,2,3 ORDER BY total_value DESC LIMIT 20""",
            "aylik": """
                WITH m AS (
                  SELECT fund_code, fund_name, date_trunc('month',valuation_date)::DATE AS month,
                         arg_max(nav_per_share,valuation_date)::DOUBLE nav
                  FROM mart.pys_fon_akis WHERE currency='TRY' AND valuation_date<={e}
                  GROUP BY ALL)
                SELECT fund_code, fund_name, month,
                       round(100*(nav/lag(nav) OVER (PARTITION BY fund_code ORDER BY month)-1),2)
                         return_pct
                FROM m QUALIFY return_pct IS NOT NULL
                  AND month > date_trunc('month',{e}) - INTERVAL 12 MONTH
                ORDER BY fund_code, month""",
            "akis": f"""
                SELECT date_trunc('{{b}}',valuation_date)::DATE valuation_date,
                       sum(net_flow)::DOUBLE net_flow
                FROM mart.pys_fon_akis WHERE currency='TRY' AND {_FLOW}
                GROUP BY 1 ORDER BY 1""",
            "dagilim": """
                SELECT instrument_type, sum(market_value)::DOUBLE market_value
                FROM mart.pys_portfoy_dagilim WHERE currency='TRY' GROUP BY 1 ORDER BY 2 DESC""",
        },
    ),
    "risk": Report(
        "Risk ve uyum",
        "Risk olayları, takas mutabakatı ve KYC güncelliği",
        ("pys", "trade", "infleks_operasyon"),
        {
            "kpi": f"""
                SELECT (SELECT count(*) FROM staging.risk_event WHERE status='ACIK') open_events,
                       (SELECT count(*) FROM staging.risk_event
                        WHERE status='ACIK' AND severity='YUKSEK') open_high,
                       (SELECT count(*) FROM staging.risk_event
                        WHERE event_date>{{s}} AND event_date<={{e}}) events,
                       (SELECT count(*) FROM staging.risk_event
                        WHERE event_date>{{p}} AND event_date<={{s}}) events_prev,
                       (SELECT 100.0*count(*) FILTER (status='KAPALI')/nullif(count(*),0)
                        FROM staging.risk_event
                        WHERE event_date>{{s}} AND event_date<={{e}}) closed_rate,
                       (SELECT 100.0*count(*) FILTER (reconciliation_status='UYUMLU')
                                 /nullif(count(*),0)
                        FROM bv.order_settlement WHERE {NOW}) match_rate,
                       (SELECT 100.0*count(*) FILTER (reconciliation_status='UYUMLU')
                                 /nullif(count(*),0)
                        FROM bv.order_settlement WHERE {PREV}) match_rate_prev,
                       (SELECT 100.0*count(*) FILTER (kyc_date>{{e}}-INTERVAL 24 MONTH)
                                 /nullif(count(*),0)
                        FROM bv.customer_compliance) kyc_rate""",
            "trend": """
                SELECT date_trunc('{b}',event_date)::DATE event_date, severity,
                       count(*)::BIGINT event_count
                FROM staging.risk_event WHERE event_date>{s} AND event_date<={e}
                GROUP BY ALL ORDER BY 1,2""",
            "matris": """
                SELECT event_type, severity, count(*)::BIGINT event_count
                FROM staging.risk_event WHERE event_date>{s} AND event_date<={e}
                GROUP BY ALL ORDER BY 1,2""",
            "kyc": """
                SELECT CASE WHEN kyc_date IS NULL THEN 'Tarih yok'
                            WHEN kyc_date>{e}-INTERVAL 12 MONTH THEN '0–12 ay'
                            WHEN kyc_date>{e}-INTERVAL 18 MONTH THEN '12–18 ay'
                            WHEN kyc_date>{e}-INTERVAL 24 MONTH THEN '18–24 ay'
                            ELSE '24 ay üzeri' END kyc_age,
                       count(*)::BIGINT customer_count
                FROM bv.customer_compliance GROUP BY 1 ORDER BY 1""",
            "mutabakat": f"""
                SELECT date_trunc('{{b}}',order_date)::DATE order_date, reconciliation_status,
                       count(*)::BIGINT order_count
                FROM mart.araci_kurum_mutabakat WHERE {NOW} GROUP BY ALL ORDER BY 1,2""",
        },
    ),
    "musteri": Report(
        "Müşteri ve kanal",
        "Segment yapısı, gelir yoğunlaşması ve dijital temas",
        ("infleks_operasyon", "d_light", "trade"),
        {
            "kpi": f"""
                SELECT (SELECT count(*) FROM staging.customer WHERE status='AKTIF') customers,
                       {_order("count(DISTINCT customer_no)", NOW)} traders,
                       {_order("count(DISTINCT customer_no)", PREV)} traders_prev,
                       (SELECT count(*) FROM staging.crm_activity
                        WHERE activity_date>{{s}} AND activity_date<={{e}}) contacts,
                       (SELECT count(*) FROM staging.crm_activity
                        WHERE activity_date>{{p}} AND activity_date<={{s}}) contacts_prev,
                       (SELECT 100.0*count(*) FILTER (channel IN ('Mobil','Web'))
                                 /nullif(count(*),0) FROM staging.crm_activity
                        WHERE activity_date>{{s}} AND activity_date<={{e}}) digital_rate,
                       (SELECT 100.0*count(*) FILTER (channel IN ('Mobil','Web'))
                                 /nullif(count(*),0) FROM staging.crm_activity
                        WHERE activity_date>{{p}} AND activity_date<={{s}}) digital_rate_prev,
                       (SELECT 100.0*count(*) FILTER (activity_type='SIKAYET')
                                 /nullif(count(*),0) FROM staging.crm_activity
                        WHERE activity_date>{{s}} AND activity_date<={{e}}) complaint_rate,
                       (SELECT 100.0*count(*) FILTER (activity_type='SIKAYET')
                                 /nullif(count(*),0) FROM staging.crm_activity
                        WHERE activity_date>{{p}} AND activity_date<={{s}}) complaint_rate_prev""",
            "segment": """
                SELECT coalesce(segment,'BELIRSIZ') segment,
                       coalesce(risk_profile,'BELIRSIZ') risk_profile,
                       count(*)::BIGINT customer_count
                FROM staging.customer WHERE status='AKTIF' GROUP BY ALL ORDER BY 1,2""",
            "hacim": f"""
                SELECT coalesce(segment,'BELIRSIZ') segment, sum(amount)::DOUBLE filled_volume
                FROM mart.araci_kurum_emir WHERE {FILLED} AND {NOW} GROUP BY 1 ORDER BY 2 DESC""",
            "pareto": f"""
                WITH c AS (
                  SELECT customer_no, sum(amount)::DOUBLE v FROM mart.araci_kurum_emir
                  WHERE {FILLED} AND {NOW} AND customer_no IS NOT NULL GROUP BY 1),
                r AS (
                  SELECT row_number() OVER w rn, count(*) OVER () n,
                         sum(v) OVER w / sum(v) OVER () cum_share
                  FROM c WINDOW w AS (ORDER BY v DESC, customer_no
                                      ROWS UNBOUNDED PRECEDING))
                SELECT ceil(20.0*rn/n)::BIGINT*5 customer_pct, round(100*max(cum_share),2) volume_pct
                FROM r GROUP BY 1 ORDER BY 1""",
            "kanal": """
                SELECT date_trunc('{b}',activity_date)::DATE activity_date, channel,
                       count(*)::BIGINT activity_count
                FROM staging.crm_activity WHERE activity_date>{s} AND activity_date<={e}
                GROUP BY ALL ORDER BY 1,2""",
            "temas": """
                SELECT activity_type, channel, count(*)::BIGINT activity_count
                FROM staging.crm_activity WHERE activity_date>{s} AND activity_date<={e}
                GROUP BY ALL ORDER BY 1,2""",
        },
    ),
}


def listing() -> list[dict]:
    return [
        {"name": n, "label": r.label, "subtitle": r.subtitle} for n, r in REPORTS.items()
    ]


def _year_ago(d: date) -> date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29 Şubat
        return d.replace(year=d.year - 1, day=28)


def window(
    user: User, days: int, prepared: dict | None = None, span: tuple[date, date] | None = None,
    extent: tuple[str, str] | None = None, alone: bool = False,
) -> dict | None:
    """Dönem sınırları (start ve prev hariç, end dahil); yayında veri yoksa None.

    span: iki ucu dahil serbest aralık; verilirse days yerine geçer.
    extent: raporda kullanılan yüklenmiş dosyaların ilk ve son günü. alone: raporda dosyadan
    başka zamanlı veri yok; dönem o zaman dosyanın son gününden geriye sayılır.
    """
    if days not in PERIODS:
        raise query.QueryError("Geçersiz dönem")
    ends = []  # (ilk gün, dönemin dayanacağı son gün)
    if not (extent and alone):
        try:
            found = query.run(
                user,
                "SELECT min(d), max(d) FROM (SELECT order_date d FROM mart.araci_kurum_emir "
                "UNION ALL SELECT valuation_date FROM mart.pys_fon_akis)",
                prepared=prepared,
            )["rows"][0]
        except query.QueryError:
            if not extent:
                raise
            found = [None, None]
        if found[1]:
            ends.append((date.fromisoformat(found[0]),
                         min(date.fromisoformat(found[1]), date.today())))
    if extent:
        low, high = map(date.fromisoformat, extent)
        # Bütçe gibi ileri tarihli dosyada "son 30 gün" bugünden, "tümü" dosyanın sonundan sayılır.
        ahead = span or not days or low > date.today()
        ends.append((low, high if ahead else min(high, date.today())))
    if not ends:
        return None
    first, end = min(e[0] for e in ends), max(e[1] for e in ends)
    covered, last = max(e[0] for e in ends), end  # kıyas, en geç başlayan veriye göre
    if span:
        start = span[0] - timedelta(1)
        # Veriyle kesişen aralığın sonu son veri gününe çekilir; yoksa kıyas eksik günle yapılır.
        end = min(span[1], end) if start < end else span[1]
        size = (end - start).days
        bucket = "day" if size <= 31 else "week" if size <= 184 else "month"
    else:
        start = end - timedelta(days) if days else first - timedelta(1)
        size = days
        bucket = "day" if 0 < days <= 30 else "week" if 0 < days <= 180 else "month"
    prev = start - timedelta(size or 1)
    # Veriyle kesişmeyen (gelecekteki) aralık kıyaslanmaz.
    known = bool(size) and start < last
    return {
        "start": start, "end": end, "prev": prev,
        "period": {
            "start": str(max(start + timedelta(1), first) if first <= end else start + timedelta(1)),
            "end": str(end),
            "bucket": bucket,
            # Önceki dönem veriyle tam kapsanmıyorsa karşılaştırma yanıltıcı olur.
            "comparable": known and prev + timedelta(1) >= covered,
            "comparable_year": known and _year_ago(start + timedelta(1)) >= covered,
        },
    }


def build(user: User, name: str, days: int) -> dict:
    report = REPORTS.get(name)
    if report is None:
        raise query.QueryError(f"Bilinmeyen rapor: {name}")
    w = window(user, days)
    info = infina.sources()
    out = {
        "name": name,
        "label": report.label,
        "subtitle": report.subtitle,
        "sources": [
            {"label": info[s]["label"], "mode": info[s]["mode"]}
            for s in report.sources if s in info
        ],
        "days": days,
        "period": None,
        "data": {},
    }
    if w is None:
        return out
    values = {
        **{k: f"DATE '{w[v]}'" for k, v in (("s", "start"), ("e", "end"), ("p", "prev"))},
        "b": w["period"]["bucket"],
    }
    out["period"] = w["period"]
    results = _pool.map(lambda sql: query.run(user, sql.format(**values)), report.queries.values())
    for key, result in zip(report.queries, results, strict=True):
        out["data"][key] = {"columns": result["columns"], "rows": result["rows"]}
    return out
