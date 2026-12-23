"""BI ekranlarının sentetik veri sağlayıcısı (geçici).

Ekran sözleşmesi reports.py ile aynıdır: her veri kümesi {columns, rows}. Gerçek motor
gelince buradaki fonksiyonların yerini mart sorguları alır; arayüz değişmez. Fon, müşteri,
emir ve fiyatlar demo.py'den türetilir, bu yüzden görsel raporlarla tutarlıdır. İstisna:
gelir ekranındaki komisyon ve kurumsal finansman, emir örnekleminden bağımsız üretilir.
"""

import re
from collections import Counter
from collections import defaultdict
from datetime import date
from datetime import timedelta
from functools import lru_cache
from statistics import fmean
from statistics import stdev

from . import config
from . import demo
from .access import User
from .query import QueryError
from .reports import PERIODS

FUNDS = {f[0]: {"name": f[1].removeprefix("Demo "), "type": f[2], "drift": f[4], "beta": f[5]}
         for f in demo.FUNDS}
INSTRUMENTS = {i[0]: {"name": i[1], "type": i[2], "ccy": i[3], "beta": i[6]}
               for i in demo.INSTRUMENTS}
SEGMENTS = ("KURUMSAL", "OZEL", "STANDART")


def _table(rows: list[dict], columns: list[str] | None = None) -> dict:
    names = columns or (list(rows[0]) if rows else [])

    def kind(name):
        value = next((r[name] for r in rows if r[name] is not None), "")
        for python, sql in ((bool, "BOOLEAN"), (int, "BIGINT"), (float, "DOUBLE"), (date, "DATE")):
            if isinstance(value, python):
                return sql
        return "VARCHAR"

    return {
        "columns": [{"name": n, "type": kind(n)} for n in names],
        "rows": [[str(r[n]) if isinstance(r[n], date) else r[n] for n in names] for r in rows],
    }


@lru_cache(maxsize=4)
def _calendar(today: date) -> list[date]:
    return list(demo.days(today))


@lru_cache(maxsize=4)
def _prices(today: date) -> dict:
    return {k: float(v) for k, v in demo._series(today).items()}


def _window(today: date, days: int) -> dict:
    calendar = _calendar(today)
    first, end = calendar[0], calendar[-1]
    start = end - timedelta(days) if days else first - timedelta(1)
    prev = start - timedelta(days or 1)
    bucket = "day" if 0 < days <= 30 else "week" if 0 < days <= 180 else "month"
    return {
        "s": start, "e": end, "p": prev, "bucket": bucket,
        "comparable": bool(days) and prev + timedelta(1) >= first,
        "now": [d for d in calendar if start < d <= end],
        "before": [d for d in calendar if prev < d <= start],
    }


def _floor(d: date, bucket: str) -> date:
    if bucket == "week":
        return d - timedelta(d.weekday())
    return d.replace(day=1) if bucket == "month" else d


def _pct(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 2) if whole else None


# --- Ortak türetilmiş veriler -------------------------------------------------


@lru_cache(maxsize=4)
def _customers(today: date) -> dict[int, dict]:
    """Kalite kuralından geçen aktif müşteriler (17 bilinçli hatalı kayıttır)."""
    out = {}
    for i, c in enumerate(demo.customer(), 1):
        if i == 17 or c["status"] != "AKTIF":
            continue
        branch = demo._branch(i)
        desks = 4 if branch == "Merkez" else 2
        out[i] = {**c, "branch": branch, "advisor": f"{branch} · Temsilci {1 + i % desks}"}
    return out


@lru_cache(maxsize=4)
def _trades(today: date) -> list[dict]:
    """Gerçekleşen TRY emirler; mart.araci_kurum_emir ile aynı kapsam."""
    out = []
    for o in demo._orders(today):
        amount = float(o["quantity"]) * float(o["price"])
        if o["status"] == "GERCEKLESTI" and o["currency"] == "TRY" and amount > 0:
            i = int(o["account_no"][1:6])
            out.append({
                "no": o["order_no"], "day": date.fromisoformat(o["order_date"]), "customer": i,
                "symbol": o["symbol"], "side": o["side"], "channel": o["channel"],
                "branch": demo._branch(i), "amount": amount,
            })
    return out


@lru_cache(maxsize=4)
def _weights(today: date) -> dict[str, dict[str, float]]:
    """Fonların son pozisyon ağırlıkları."""
    last, held = str(_calendar(today)[-1]), defaultdict(dict)
    for p in demo.position():
        if p["position_date"] == last:
            held[p["portfolio_code"][3:]][p["symbol"]] = float(p["market_value"])
    return {f: {s: v / sum(h.values()) for s, v in h.items()} for f, h in held.items()}


@lru_cache(maxsize=512)
def _wallet(today: date, i: int) -> dict[str, float]:
    """Müşterinin menkul kıymetleri: adet sabit, değer fiyatla değişir."""
    r, calendar, price = demo.rng("wallet", i), _calendar(today), _prices(today)
    ref = calendar[max(0, len(calendar) - 70)]
    scale = {"KURUMSAL": 7, "OZEL": 3, "STANDART": 1}[demo._segment(i)]
    size = r.lognormvariate(14.2, 0.7) * scale
    pool = [s for s, v in INSTRUMENTS.items() if v["ccy"] == "TRY" and v["type"] not in ("VARANT", "REPO")]
    parts = {s: r.uniform(0.3, 1.5) for s in r.sample(pool, r.randrange(4, 8))}
    total = sum(parts.values())
    return {s: size * p / total * price[(s, calendar[-1])] / price[(s, ref)]
            for s, p in parts.items()}


@lru_cache(maxsize=4)
def _loans(today: date) -> list[dict]:
    calendar, price, out = _calendar(today), _prices(today), []
    ref = calendar[max(0, len(calendar) - 70)]
    for i, c in _customers(today).items():
        r = demo.rng("loan", i)
        if r.random() > 0.38:
            continue
        wallet = _wallet(today, i)
        before = sum(v * price[(s, ref)] / price[(s, calendar[-1])] for s, v in wallet.items())
        loan, collateral = before * r.triangular(0.3, 0.9, 0.56), sum(wallet.values())
        out.append({"i": i, "customer_no": c["customer_no"], "segment": c["segment"],
                    "advisor": c["advisor"], "loan": loan, "collateral": collateral})
    return out


@lru_cache(maxsize=4)
def _loan_book(today: date) -> dict[date, float]:
    total, calendar = sum(x["loan"] for x in _loans(today)), _calendar(today)
    n = len(calendar)
    return {
        d: total * (0.68 + 0.32 * (k + 1) / n)
        * (1 if k == n - 1 else 1 + demo.rng("book", d).gauss(0, 0.012))
        for k, d in enumerate(calendar)
    }


def _returns(today: date, weights: dict[str, float]) -> list[float]:
    """Güncel ağırlıkların geçmiş fiyat hareketleriyle getirisi (tarihsel simülasyon)."""
    price, calendar = _prices(today), _calendar(today)
    return [
        sum(w * (price[(s, b)] / price[(s, a)] - 1) for s, w in weights.items())
        for a, b in zip(calendar, calendar[1:], strict=False)
    ]


def _var(returns: list[float], level: float = 0.99) -> float:
    ordered = sorted(returns)
    return max(0.0, -ordered[int((1 - level) * len(ordered))])


# --- Gelir ve kârlılık --------------------------------------------------------

LINES = ("Fon yönetim ücreti", "Aracılık komisyonu", "Kredi faiz geliri", "Kurumsal finansman",
         "Saklama ve diğer")
FEES = {"HISSE": 0.022, "PARA_PIYASASI": 0.009, "BORCLANMA": 0.012, "DEGISKEN": 0.018,
        "KATILIM": 0.019, "KIYMETLI_MADEN": 0.014, "SERBEST": 0.015, "FON_SEPETI": 0.012}
COSTS = dict(zip(LINES, (0.44, 0.63, 0.35, 0.48, 0.55), strict=True))
GROWTH = dict(zip(LINES, (0.62, 0.24, 0.40, 0.10, 0.55), strict=True))
MIX = dict(zip(LINES, ((0.34, 0.38, 0.28), (0.30, 0.33, 0.37), (0.42, 0.40, 0.18),
                       (1.0, 0.0, 0.0), (0.55, 0.27, 0.18)), strict=True))


@lru_cache(maxsize=4)
def _income(today: date) -> dict[date, dict[str, float]]:
    sizes, book, market, out = (demo._fund_sizes(today), _loan_book(today),
                                demo._market(today), {})
    for n, d in enumerate(_calendar(today)):
        r = demo.rng("income", d)
        aum = {f: sizes[(f, d)][0] for f in FUNDS}
        out[d] = dict(zip(LINES, (
            sum(v * FEES[FUNDS[f]["type"]] for f, v in aum.items()) / 252,
            480_000 * (1 + 0.0009 * n) * (1 + 9 * abs(market[d])) * r.gauss(1, 0.08),
            book[d] * 0.16 / 252,
            r.uniform(1.5e6, 5e6) if r.random() < 0.1 else 0.0,
            sum(aum.values()) * 0.0011 / 252,
        ), strict=True))
    return out


def gelir(today: date, days: int, key: str, user: User) -> dict:
    w, income = _window(today, days), _income(today)
    calendar = _calendar(today)

    def total(ds, line=None):
        return sum(income[d][x] for d in ds for x in ([line] if line else LINES))

    def profit(ds):
        return sum(total(ds, x) * (1 - COSTS[x]) for x in LINES)

    base = {x: fmean(income[d][x] for d in calendar[:60]) for x in LINES}
    order = {d: n for n, d in enumerate(calendar)}
    budget = {x: sum(base[x] * (1 + GROWTH[x] * order[d] / 252) for d in w["now"]) for x in LINES}
    series = defaultdict(float)
    for d in w["now"]:
        for x in LINES:
            series[(_floor(d, w["bucket"]), x)] += income[d][x]
    now, before = total(w["now"]), total(w["before"])
    aum = fmean(sum(demo._fund_sizes(today)[(f, d)][0] for f in FUNDS) for d in w["now"])
    flows = []
    for x in LINES:
        for segment, share in zip(SEGMENTS, MIX[x], strict=True):
            if share:
                amount = total(w["now"], x) * share
                flows += [
                    {"line": x, "segment": segment, "result": "Gider",
                     "revenue": round(amount * COSTS[x], 2)},
                    {"line": x, "segment": segment, "result": "Faaliyet kârı",
                     "revenue": round(amount * (1 - COSTS[x]), 2)},
                ]
    return {
        "kpi": _table([{
            "revenue": round(now, 2), "revenue_prev": round(before, 2),
            "profit": round(profit(w["now"]), 2), "profit_prev": round(profit(w["before"]), 2),
            "cost_income": _pct(now - profit(w["now"]), now),
            "cost_income_prev": _pct(before - profit(w["before"]), before),
            "budget_rate": _pct(now, sum(budget.values())),
            "fee_yield": _pct(total(w["now"], LINES[0]) / len(w["now"]) * 252, aum),
        }]),
        "seyir": _table([{"period": d, "line": x, "revenue": round(v, 2)}
                         for (d, x), v in sorted(series.items())]),
        "butce": _table([{
            "line": x, "revenue": round(total(w["now"], x), 2), "budget": round(budget[x], 2),
            "budget_rate": _pct(total(w["now"], x), budget[x]),
            "margin_pct": round(100 * (1 - COSTS[x]), 2),
        } for x in LINES]),
        "degisim": _table([{"line": x, "revenue_change": round(
            total(w["now"], x) - total(w["before"], x), 2)} for x in LINES]
            if w["comparable"] else [], ["line", "revenue_change"]),
        "akis": _table(flows),
    }


# --- Şube ve temsilci ---------------------------------------------------------


def _rest(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "name"}


def sube(today: date, days: int, key: str, user: User) -> dict:
    w, trades, customers = _window(today, days), _trades(today), _customers(today)
    now = [t for t in trades if w["s"] < t["day"] <= w["e"]]
    before = [t for t in trades if w["p"] < t["day"] <= w["s"]]
    calendar = _calendar(today)

    def grouped(rows, field):
        out = defaultdict(list)
        for t in rows:
            out[field(t)].append(t)
        return out

    def scores(field, owner):
        cur, old, every = (grouped(x, field) for x in (now, before, trades))
        owned = Counter(owner(c) for c in customers.values())
        rows = []
        for name, count in owned.items():
            mine = cur.get(name, [])
            volume = sum(t["amount"] for t in mine)
            # Hedef: tarihsel günlük ortalama × dönem günü × birime özgü zorluk katsayısı.
            target = (sum(t["amount"] for t in every.get(name, [])) / len(calendar)
                      * len(w["now"]) * demo.rng("target", name).uniform(1.02, 1.42))
            rows.append({
                "name": name, "customer_count": count,
                "active_count": len({t["customer"] for t in mine}),
                "order_count": len(mine), "filled_volume": round(volume, 2),
                "previous_volume": round(sum(t["amount"] for t in old.get(name, [])), 2),
                "target_volume": round(target, 2), "target_rate": _pct(volume, target) or 0.0,
                "digital_rate": _pct(sum(t["channel"] in ("D-Light", "Web") for t in mine),
                                     len(mine)) or 0.0,
            })
        return sorted(rows, key=lambda r: -r["filled_volume"])

    branches = scores(lambda t: t["branch"], lambda c: c["branch"])
    advisor = {i: c["advisor"] for i, c in customers.items()}
    advisors = scores(lambda t: advisor.get(t["customer"]), lambda c: c["advisor"])
    monthly = defaultdict(float)
    for t in trades:
        monthly[(t["branch"], t["day"].replace(day=1))] += t["amount"]
    months = sorted({m for _, m in monthly})[-12:]
    volume = sum(b["filled_volume"] for b in branches)
    active, active_prev = ({t["customer"] for t in x} for x in (now, before))
    return {
        "kpi": _table([{
            "volume": volume, "volume_prev": sum(b["previous_volume"] for b in branches),
            "target_rate": _pct(volume, sum(b["target_volume"] for b in branches)),
            "active": len(active), "active_prev": len(active_prev),
            "per_advisor": round(volume / len(advisors), 2),
            "on_target": sum(b["target_rate"] >= 100 for b in branches), "branches": len(branches),
        }]),
        "sube": _table([{"branch": b["name"], **_rest(b)} for b in branches]),
        "temsilci": _table([{"advisor": a["name"], **_rest(a)} for a in advisors]),
        "aylik": _table([{"branch": b["name"], "month": m,
                          "filled_volume": round(monthly.get((b["name"], m), 0.0), 2)}
                         for b in branches for m in months]),
    }


# --- Kredi ve teminat ---------------------------------------------------------

MAINTENANCE, WATCH = 35.0, 42.0  # özkaynak oranı eşikleri; kurum parametresi olacak


def _equity(loan: float, collateral: float) -> float:
    return 100 * (collateral - loan) / collateral


def _margin_state(ratio: float) -> str:
    return "CAGRI" if ratio < MAINTENANCE else "IZLEME" if ratio < WATCH else "NORMAL"


def kredi(today: date, days: int, key: str, user: User) -> dict:
    loans, book = _loans(today), _loan_book(today)
    rows = []
    for x in loans:
        ratio = _equity(x["loan"], x["collateral"])
        rows.append({
            "customer_no": x["customer_no"], "segment": x["segment"], "advisor": x["advisor"],
            "loan": round(x["loan"], 2), "collateral": round(x["collateral"], 2),
            "equity_ratio": round(ratio, 2), "margin_state": _margin_state(ratio),
            "margin_call": round(max(0.0, x["loan"] - (1 - MAINTENANCE / 100) * x["collateral"]), 2),
        })
    rows.sort(key=lambda r: r["equity_ratio"])
    bands = [("%35 altı", 0, 35), ("%35–42", 35, 42), ("%42–50", 42, 50), ("%50–60", 50, 60),
             ("%60 üzeri", 60, 101)]
    stress = []
    for shock in (0, -5, -10, -15, -20, -25):
        hit = [x for x in loans if _equity(
            x["loan"], _shocked(today, x["i"], shock / 100)) < MAINTENANCE]
        need = sum(x["loan"] - (1 - MAINTENANCE / 100) * _shocked(today, x["i"], shock / 100)
                   for x in hit)
        stress.append({"shock": "Bugün" if not shock else f"Pay endeksi −%{-shock}",
                       "call_count": len(hit), "margin_call": round(need, 2)})
    symbols = Counter()
    for x in loans:
        symbols.update(_wallet(today, x["i"]))
    calendar = _calendar(today)
    weekly = {_floor(d, "week"): book[d] for d in calendar}
    total, collateral = sum(r["loan"] for r in rows), sum(r["collateral"] for r in rows)
    calls = [r for r in rows if r["margin_state"] == "CAGRI"]
    return {
        "kpi": _table([{
            "loan": round(total, 2), "loan_prev": round(book[calendar[-22]], 2),
            "collateral": round(collateral, 2), "equity_ratio": round(_equity(total, collateral), 2),
            "borrowers": len(rows), "calls": len(calls),
            "call_amount": round(sum(r["margin_call"] for r in calls), 2),
            "watch": sum(r["margin_state"] == "IZLEME" for r in rows),
            "top10": _pct(sum(sorted((r["loan"] for r in rows), reverse=True)[:10]), total),
        }]),
        "seyir": _table([{"period": d, "loan": round(v, 2)} for d, v in weekly.items()][-52:]),
        "dagilim": _table([{"equity_band": name, "customer_count": sum(
            lo <= r["equity_ratio"] < hi or (lo == 0 and r["equity_ratio"] < 0) for r in rows)}
            for name, lo, hi in bands]),
        "stres": _table(stress),
        "teminat": _table([{"symbol": s, "instrument_name": INSTRUMENTS[s]["name"],
                            "collateral": round(v, 2), "weight_pct": _pct(v, collateral)}
                           for s, v in symbols.most_common(10)]),
        "liste": _table(rows[:25]),
    }


def _shocked(today: date, i: int, shock: float) -> float:
    """Pay endeksi şoku, beta üzerinden bütün kıymetlere yansıtılır."""
    return sum(v * max(0.0, 1 + INSTRUMENTS[s]["beta"] * shock)
               for s, v in _wallet(today, i).items())


# --- Fon 360 ------------------------------------------------------------------

LIQUIDITY = {"REPO": "Aynı gün", "HISSE": "2 iş günü", "BYF": "2 iş günü", "EMTIA": "2 iş günü",
             "VARANT": "2 iş günü", "TAHVIL": "3–7 gün"}


def fon(today: date, days: int, key: str, user: User) -> dict:
    code = key or "DF1"
    if code not in FUNDS:
        raise QueryError(f"Bilinmeyen fon: {code}")
    fund, w, price = FUNDS[code], _window(today, days), _prices(today)
    market, sizes, calendar = demo._market(today), demo._fund_sizes(today), _calendar(today)
    level, bench = 100.0, {}
    for d in calendar:
        level *= 1 + fund["drift"] * 0.85 + fund["beta"] * market[d]
        bench[d] = level
    start = max((d for d in calendar if d <= w["s"]), default=calendar[0])
    span = [d for d in calendar if d >= start]
    nav = {d: price[(code, d)] for d in span}
    index = {d: 100 * nav[d] / nav[start] for d in span}
    target = {d: 100 * bench[d] / bench[start] for d in span}
    daily = [nav[b] / nav[a] - 1 for a, b in zip(span, span[1:], strict=False)]
    ref = [bench[b] / bench[a] - 1 for a, b in zip(span, span[1:], strict=False)]
    cash = [price[("DF2", b)] / price[("DF2", a)] - 1 for a, b in zip(span, span[1:], strict=False)]
    peak, falls = 0.0, []
    for d in span:
        peak = max(peak, nav[d])
        falls.append({"period": d, "drawdown_pct": round(100 * (nav[d] / peak - 1), 2)})
    volatility = stdev(daily) * 252**0.5
    excess = (fmean(daily) - fmean(cash)) * 252
    track = stdev(a - b for a, b in zip(daily, ref, strict=True)) * 252**0.5
    flow = defaultdict(float)
    for a, b in zip(span, span[1:], strict=False):
        flow[_floor(b, w["bucket"])] += sizes[(code, b)][0] - sizes[(code, a)][0] * nav[b] / nav[a]
    ends = {d.replace(day=1): d for d in calendar}
    months = sorted(ends)
    monthly = [{
        "month": m,
        "return_pct": round(100 * (price[(code, ends[m])] / price[(code, ends[p])] - 1), 2),
        "benchmark_pct": round(100 * (bench[ends[m]] / bench[ends[p]] - 1), 2),
    } for p, m in zip(months, months[1:], strict=False)][-12:]
    held, last = _weights(today)[code], calendar[-1]
    kinds, liquid = Counter(), Counter()
    for s, share in held.items():
        kinds[INSTRUMENTS[s]["type"]] += share * sizes[(code, last)][0]
        liquid[LIQUIDITY[INSTRUMENTS[s]["type"]]] += 100 * share
    shown = {_floor(d, w["bucket"]) if days == 0 or days > 180 else d: d for d in span}
    return {
        "kpi": _table([{
            "fund_code": code, "fund_name": fund["name"], "fund_type": fund["type"],
            "aum": round(sizes[(code, last)][0], 2), "aum_prev": round(sizes[(code, start)][0], 2),
            "nav": round(nav[last], 4), "investors": sizes[(code, last)][1],
            "investors_prev": sizes[(code, start)][1], "net_flow": round(sum(flow.values()), 2),
            "return_pct": round(index[last] - 100, 2), "benchmark_pct": round(target[last] - 100, 2),
            "volatility_pct": round(100 * volatility, 2),
            "max_drawdown_pct": min(f["drawdown_pct"] for f in falls),
            "sharpe": None if code == "DF2" else round(excess / volatility, 2),
            "tracking_pct": round(100 * track, 2),
            "fee_pct": round(100 * FEES[fund["type"]], 2),
            "var_pct": round(100 * _var(_returns(today, held)[-250:]), 2),
        }]),
        "endeks": _table([{"period": d, "fund_index": round(index[d], 3),
                           "benchmark_index": round(target[d], 3)} for d in shown.values()]),
        "dusus": _table([f for f in falls if f["period"] in set(shown.values())]),
        "aylik": _table(monthly),
        "akis": _table([{"period": d, "net_flow": round(v, 2)} for d, v in sorted(flow.items())]),
        "varlik": _table([{"instrument_type": k, "market_value": round(v, 2)}
                          for k, v in kinds.most_common()]),
        "pozisyon": _table([{"symbol": s, "instrument_name": INSTRUMENTS[s]["name"],
                             "weight_pct": round(100 * v, 2)}
                            for s, v in sorted(held.items(), key=lambda x: -x[1])[:10]]),
        "likidite": _table([{"liquidity": k, "weight_pct": round(liquid[k], 2)}
                            for k in ("Aynı gün", "2 iş günü", "3–7 gün") if liquid[k]]),
    }


# --- Risk ve limitler ---------------------------------------------------------

# Yüzde. Kurum içi limit örnekleridir; gerçek limitler fon izahnamesinden gelecek.
VAR_LIMITS = {"HISSE": 3.2, "PARA_PIYASASI": 0.4, "BORCLANMA": 0.6, "DEGISKEN": 2.0,
              "KATILIM": 2.0, "KIYMETLI_MADEN": 1.9, "SERBEST": 3.5, "FON_SEPETI": 3.0}
STRESS_LIMIT, ISSUER_LIMIT = 20.0, 10.0
SCENARIOS = {
    "Pay −%15": {"equity": -0.15},
    "Faiz +500 bp": {"TAHVIL": -0.085, "equity": -0.04},
    "Maden −%10": {"EMTIA": -0.10},
    "Birleşik şok": {"equity": -0.15, "TAHVIL": -0.085, "EMTIA": -0.10},
}


def _stress(weights: dict[str, float], shock: dict[str, float]) -> float:
    loss = 0.0
    for s, w in weights.items():
        kind, beta = INSTRUMENTS[s]["type"], INSTRUMENTS[s]["beta"]
        move = (beta * shock.get("equity", 0) if kind in ("HISSE", "BYF", "VARANT")
                else shock.get(kind, 0))
        loss += w * max(-1.0, move)
    return 100 * loss


def _limit_state(usage: float) -> str:
    return "ASIM" if usage > 100 else "UYARI" if usage >= 85 else "NORMAL"


@lru_cache(maxsize=4)
def _limits(today: date) -> list[dict]:
    rows = []
    for code, weights in _weights(today).items():
        fund = FUNDS[code]
        worst = -min(_stress(weights, s) for s in SCENARIOS.values())
        shares = [w for s, w in weights.items() if INSTRUMENTS[s]["type"] == "HISSE"]
        checks = [
            ("RMD (%99, 1 gün)", 100 * _var(_returns(today, weights)[-250:]),
             VAR_LIMITS[fund["type"]]),
            ("En kötü stres kaybı", worst, STRESS_LIMIT),
        ]
        if shares:
            checks.append(("Tek ihraççı payı", 100 * max(shares), ISSUER_LIMIT))
        for name, value, limit in checks:
            usage = 100 * value / limit
            rows.append({"fund_code": code, "fund_name": fund["name"], "limit_name": name,
                         "value_pct": round(value, 2), "limit_pct": limit,
                         "usage_pct": round(usage, 1), "limit_state": _limit_state(usage)})
    return sorted(rows, key=lambda r: -r["usage_pct"])


def risk(today: date, days: int, key: str, user: User) -> dict:
    weights, sizes, last = _weights(today), demo._fund_sizes(today), _calendar(today)[-1]
    aum = {f: sizes[(f, last)][0] for f in weights}
    total, merged = sum(aum.values()), Counter()
    for f, held in weights.items():
        for s, w in held.items():
            merged[s] += w * aum[f] / total
    returns, calendar = _returns(today, merged), _calendar(today)[1:]
    window, history = 120, []
    for k in range(max(window, len(returns) - 120), len(returns)):
        limit = _var(returns[k - window:k])
        history.append({"period": calendar[k], "return_pct": round(100 * returns[k], 3),
                        "var_pct": round(-100 * limit, 3)})
    single = {f: _var(_returns(today, w)[-250:]) for f, w in weights.items()}
    var, tail = _var(returns[-250:]), sorted(returns[-250:])[:3]
    limits = _limits(today)
    return {
        "kpi": _table([{
            "var_amount": round(var * total, 2), "var_pct": round(100 * var, 2),
            "tail_amount": round(-fmean(tail) * total, 2),
            "diversification": _pct(sum(single[f] * aum[f] for f in aum) - var * total,
                                    sum(single[f] * aum[f] for f in aum)),
            "breaches": sum(x["limit_state"] == "ASIM" for x in limits),
            "warnings": sum(x["limit_state"] == "UYARI" for x in limits), "limits": len(limits),
            "exceptions": sum(h["return_pct"] < h["var_pct"] for h in history),
            "tested": len(history),
            "worst": round(min(_stress(merged, s) for s in SCENARIOS.values()) / 100 * total, 2),
        }]),
        "limit": _table(limits),
        "rmd": _table(sorted(({"fund_code": f, "fund_name": FUNDS[f]["name"],
                               "var_amount": round(single[f] * aum[f], 2),
                               "var_pct": round(100 * single[f], 2)} for f in weights),
                             key=lambda r: -r["var_amount"])),
        "stres": _table([{"fund_name": FUNDS[f]["name"], "scenario": name,
                          "impact_pct": round(_stress(weights[f], shock), 2)}
                         for f in weights for name, shock in SCENARIOS.items()]),
        "geriye": _table(history),
        "senaryo": _table([{"scenario": name,
                            "impact_amount": round(_stress(merged, shock) / 100 * total, 2)}
                           for name, shock in SCENARIOS.items()]),
    }


# --- Uyarı merkezi ------------------------------------------------------------

SLA = {"YUKSEK": 15, "ORTA": 45, "DUSUK": 90}  # gün; kurum parametresi olacak
TEAMS = {"LIMIT_ASIMI": "Risk Yönetimi", "TEMINAT_EKSIK": "Kredi ve Teminat",
         "PROFIL_UYUMSUZ": "Uyum", "SUPHELI_ISLEM": "Uyum", "KYC_SURESI": "Operasyon"}
SUBJECTS = {"LIMIT_ASIMI": "Limit aşımı", "TEMINAT_EKSIK": "Teminat eksiği",
            "PROFIL_UYUMSUZ": "Yatırımcı profili uyumsuz", "SUPHELI_ISLEM": "Şüpheli işlem incelemesi",
            "KYC_SURESI": "KYC süresi doldu"}


def uyari(today: date, days: int, key: str, user: User) -> dict:
    items = []

    def add(ref, source, subject, severity, team, opened, customer=None):
        age = (today - opened).days
        items.append({
            "alert_no": ref, "alert_source": source, "subject": subject, "severity": severity,
            "team": team, "customer_no": customer, "opened_at": opened, "age_days": age,
            "alert_state": "GECIKTI" if age > SLA[severity]
            else "YENI" if age <= 2 else "INCELEMEDE",
        })

    for e in demo.risk_event():
        if e["status"] == "ACIK":
            add(e["event_no"], "Risk olayı", SUBJECTS[e["event_type"]], e["severity"],
                TEAMS[e["event_type"]], date.fromisoformat(e["event_date"]), e["customer_no"])
    last = _calendar(today)[-1]
    for n, x in enumerate(_limits(today), 1):
        if x["limit_state"] != "NORMAL":
            add(f"L{n:03}", "Fon limiti", f"{x['fund_name']}: {x['limit_name']}",
                "YUKSEK" if x["limit_state"] == "ASIM" else "ORTA", "Risk Yönetimi", last)
    for x in _loans(today):
        if _equity(x["loan"], x["collateral"]) < MAINTENANCE:
            add(f"K{x['i']:04}", "Teminat çağrısı", "Özkaynak oranı sürdürme eşiğinin altında",
                "YUKSEK", "Kredi ve Teminat", last, x["customer_no"])
    for t in _trades(today):
        n = int(t["no"][1:])
        if (today - t["day"]).days <= 60 and (n % 211 == 0 or n % 263 == 0):
            add(t["no"], "Mutabakat", "Takas hareketi eksik" if n % 211 == 0 else "Takas tutarı farklı",
                "ORTA", "Operasyon", t["day"], f"M{t['customer']:05}")
    rank = {"YUKSEK": 0, "ORTA": 1, "DUSUK": 2}
    items.sort(key=lambda a: (rank[a["severity"]], -a["age_days"], a["alert_no"]))
    teams = Counter((a["team"], a["alert_state"]) for a in items)
    grid = Counter((a["alert_source"], a["severity"]) for a in items)
    weeks = Counter((_floor(a["opened_at"], "week"), a["severity"]) for a in items)
    return {
        "kpi": _table([{
            "open": len(items), "high": sum(a["severity"] == "YUKSEK" for a in items),
            "late": sum(a["alert_state"] == "GECIKTI" for a in items),
            "new": sum(a["alert_state"] == "YENI" for a in items),
            "age": round(fmean(a["age_days"] for a in items), 1) if items else 0.0,
        }]),
        "ekip": _table([{"team": t, "alert_state": s, "alert_count": n}
                        for (t, s), n in sorted(teams.items())]),
        "matris": _table([{"alert_source": s, "severity": v, "alert_count": n}
                          for (s, v), n in sorted(grid.items())]),
        "yas": _table([{"period": d, "severity": v, "alert_count": n}
                       for (d, v), n in sorted(weeks.items())]),
        "liste": _table(items),
    }


# --- Müşteri 360 --------------------------------------------------------------


def _name(customer: dict, user: User) -> str:
    name = customer["full_name"]
    return name if user.can("pii.read") else re.sub(r"(\S)\S*", r"\1***", name)


def _best_customer(today: date) -> str:
    volume = Counter()
    for t in _trades(today):
        volume[t["customer"]] += t["amount"]
    # Açılışta bütün kartları dolu bir müşteri gösterilir: kredisi olan, en yüksek hacimli.
    borrowers = {x["i"] for x in _loans(today)}
    return f"M{next(i for i, _ in volume.most_common() if i in borrowers):05}"


def musteri(today: date, days: int, key: str, user: User) -> dict:
    key = key or _best_customer(today)
    i = int(key[1:]) if re.fullmatch(r"M\d{5}", key) else 0
    c = _customers(today).get(i)
    if c is None:
        raise QueryError("Müşteri bulunamadı veya aktif değil")
    year = today - timedelta(365)
    trades = [t for t in _trades(today) if t["customer"] == i and t["day"] > year]
    wallet, kinds = _wallet(today, i), Counter()
    for s, v in wallet.items():
        kinds[INSTRUMENTS[s]["type"]] += v
    cash = sum(wallet.values()) * demo.rng("cash-share", i).uniform(0.02, 0.3)
    kinds["NAKIT"] = cash
    loan = next((x for x in _loans(today) if x["i"] == i), None)
    events = [e for e in demo.risk_event() if e["customer_no"] == key]
    touches = [a for a in demo.crm_activity() if a["customer_no"] == key]
    months = sorted({d.replace(day=1) for d in _calendar(today) if d > year})[-12:]
    monthly, channels = Counter(), Counter()
    for t in trades:
        monthly[t["day"].replace(day=1)] += t["amount"]
        channels[t["channel"]] += t["amount"]
    contact = {"GIRIS": "giriş", "TALEP": "talep", "ARAMA": "arama", "SIKAYET": "şikâyet"}
    line = [{"event_at": t["day"], "event_kind": "İşlem",
             "event_text": f"{INSTRUMENTS[t['symbol']]['name']} "
                           f"{'alış' if t['side'] == 'ALIS' else 'satış'} · {t['channel']}",
             "amount": round(t["amount"], 2)} for t in trades]
    line += [{"event_at": date.fromisoformat(a["activity_date"]), "event_kind": "Temas",
              "event_text": f"{a['channel']}: {contact[a['activity_type']]}", "amount": None}
             for a in touches]
    line += [{"event_at": date.fromisoformat(e["event_date"]), "event_kind": "Risk olayı",
              "event_text": f"{SUBJECTS[e['event_type']]} · "
                            f"{'açık' if e['status'] == 'ACIK' else 'kapalı'}", "amount": None}
             for e in events]
    line.sort(key=lambda x: x["event_at"], reverse=True)
    kyc = date.fromisoformat(c["kyc_date"])
    assets = sum(kinds.values())
    return {
        "kpi": _table([{
            "customer_no": key, "full_name": _name(c, user), "customer_type": c["customer_type"],
            "segment": c["segment"], "risk_profile": c["risk_profile"], "branch": c["branch"],
            "advisor": c["advisor"], "kyc_date": kyc, "kyc_age_days": (today - kyc).days,
            "assets": round(assets, 2), "cash_rate": _pct(cash, assets),
            "loan": round(loan["loan"], 2) if loan else 0.0,
            "equity_ratio": round(_equity(loan["loan"], loan["collateral"]), 2) if loan else None,
            "volume": round(sum(t["amount"] for t in trades), 2), "orders": len(trades),
            "last_trade": trades[-1]["day"] if trades else None,
            "open_events": sum(e["status"] == "ACIK" for e in events),
            "complaints": sum(a["activity_type"] == "SIKAYET" and
                              date.fromisoformat(a["activity_date"]) > year for a in touches),
        }]),
        "varlik": _table([{"instrument_type": k, "market_value": round(v, 2)}
                          for k, v in kinds.most_common()]),
        "pozisyon": _table([{"symbol": s, "instrument_name": INSTRUMENTS[s]["name"],
                             "market_value": round(v, 2)}
                            for s, v in sorted(wallet.items(), key=lambda x: -x[1])]),
        "hacim": _table([{"month": m, "filled_volume": round(float(monthly[m]), 2)}
                         for m in months]),
        "kanal": _table([{"channel": k, "filled_volume": round(v, 2)}
                         for k, v in channels.most_common()], ["channel", "filled_volume"]),
        "akis": _table(line[:14]),
    }


# --- Sunum --------------------------------------------------------------------

SCREENS = {
    "gelir": ("Gelir ve kârlılık", "Gelir türü, bütçe gerçekleşmesi ve faaliyet kârı", gelir),
    "sube": ("Şube ve temsilci", "Hedef gerçekleşme, müşteri aktivasyonu ve dijital pay", sube),
    "kredi": ("Kredi ve teminat", "Kredili işlemler, özkaynak oranı ve teminat çağrıları", kredi),
    "fon": ("Fon 360", "Tek fonun performansı, riski, pozisyonları ve para akışı", fon),
    "risk": ("Risk ve limitler", "Riske maruz değer, stres testi ve limit kullanımı", risk),
    "uyari": ("Uyarı merkezi", "Risk, limit, teminat ve mutabakat uyarıları tek listede", uyari),
    "musteri": ("Müşteri 360", "Varlık, işlem, temas ve risk bilgisi tek ekranda", musteri),
}


def build(user: User, name: str, days: int = 90, key: str = "") -> dict:
    if name not in SCREENS:
        raise QueryError(f"Bilinmeyen ekran: {name}")
    if days not in PERIODS:
        raise QueryError("Geçersiz dönem")
    label, subtitle, provider = SCREENS[name]
    out = {"name": name, "label": label, "subtitle": subtitle, "days": days, "period": None,
           "sources": [{"label": "Sentetik veri", "mode": "demo"}], "options": [], "data": {}}
    if not config.DEMO:
        return {**out, "message": "Bu ekran şimdilik yalnız sentetik demo verisiyle çalışır."}
    today = date.today()
    if name == "fon":
        out["options"] = [{"value": c, "label": f"{c} · {f['name']}"} for c, f in FUNDS.items()]
        key = key or "DF1"
    elif name == "musteri":
        key = key or _best_customer(today)
        out["options"] = [{"value": c["customer_no"],
                           "label": f"{c['customer_no']} · {_name(c, user)}"}
                          for c in _customers(today).values()]
    w = _window(today, days)
    out["key"] = key
    out["period"] = {"start": str(w["now"][0]), "end": str(w["e"]), "bucket": w["bucket"],
                     "comparable": w["comparable"]}
    out["data"] = provider(today, days, key, user)
    return out
