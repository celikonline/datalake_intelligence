"""Sentetik Infina verisi. Gerçek müşteri, kurum, fon veya piyasa verisi içermez.

Sermaye piyasası sektörüne özgü örüntüler taşır: ortak piyasa faktörü, sektör betaları,
seans içi emir yoğunluğu, T+2 takas, fon para girişleri, resmi tatiller. Kayıtlar
deterministiktir; tarih ilerledikçe yeni gün eklenir ve açık emirler sonuçlanır.
Kalite kurallarını göstermek için bilinçli hatalı kayıtlar vardır.
"""

import random
from datetime import date
from datetime import timedelta
from functools import lru_cache

EPOCH = date(2025, 7, 1)
CUSTOMERS = 240
NAMES = ["Deniz", "Umut", "Evren", "Toprak", "Güneş", "Ilgaz", "Yağmur", "Doğa"]
SURNAMES = ["Örnek", "Deneme", "Sınama", "Temsili", "Kurgu", "Taslak"]
# (sembol, ad, tür, para birimi, sektör, başlangıç fiyatı, beta, oynaklık, emir ağırlığı)
INSTRUMENTS = [
    ("DMOA", "Demo Sanayi A", "HISSE", "TRY", "Sanayi", 48, 1.0, 0.012, 6),
    ("DMOB", "Demo Enerji B", "HISSE", "TRY", "Enerji", 112, 1.1, 0.014, 8),
    ("DMOC", "Demo Gıda C", "HISSE", "TRY", "Gıda", 23, 0.6, 0.010, 4),
    ("DMOT", "Demo Teknoloji", "HISSE", "TRY", "Teknoloji", 305, 1.3, 0.018, 9),
    ("DBNK1", "Demo Banka 1", "HISSE", "TRY", "Bankacılık", 31, 1.4, 0.011, 14),
    ("DBNK2", "Demo Banka 2", "HISSE", "TRY", "Bankacılık", 67, 1.3, 0.012, 9),
    ("DHVA", "Demo Havacılık", "HISSE", "TRY", "Ulaştırma", 288, 1.2, 0.013, 12),
    ("DLOJ", "Demo Lojistik", "HISSE", "TRY", "Ulaştırma", 41, 0.9, 0.013, 3),
    ("DSAV", "Demo Savunma", "HISSE", "TRY", "Savunma", 154, 0.9, 0.016, 11),
    ("DCLK", "Demo Çelik", "HISSE", "TRY", "Metal", 27, 1.1, 0.013, 6),
    ("DOTO", "Demo Otomotiv", "HISSE", "TRY", "Otomotiv", 940, 1.0, 0.012, 6),
    ("DPRK", "Demo Perakende", "HISSE", "TRY", "Perakende", 512, 0.7, 0.010, 7),
    ("DTEL", "Demo Telekom", "HISSE", "TRY", "Telekom", 96, 0.8, 0.010, 5),
    ("DGYO", "Demo GYO", "HISSE", "TRY", "Gayrimenkul", 14, 0.9, 0.014, 4),
    ("DHOL", "Demo Holding", "HISSE", "TRY", "Holding", 178, 1.1, 0.009, 8),
    ("DTAH1", "Demo Devlet Tahvili 2028", "TAHVIL", "TRY", "Kamu", 96, 0.05, 0.002, 6),
    ("DTAH2", "Demo Özel Sektör Tahvili", "TAHVIL", "TRY", "Özel sektör", 101, 0.08, 0.002, 4),
    ("DEUR1", "Demo Eurobond 2031", "EUROBOND", "USD", "Kamu", 98, 0.1, 0.003, 4),
    ("DEUR2", "Demo Eurobond 2035", "EUROBOND", "USD", "Özel sektör", 94, 0.12, 0.004, 3),
    ("DALT", "Demo Altın Sertifikası", "EMTIA", "TRY", "Kıymetli maden", 62, -0.1, 0.009, 8),
    ("DGMS", "Demo Gümüş Sertifikası", "EMTIA", "TRY", "Kıymetli maden", 38, 0.0, 0.014, 3),
    ("DBYF", "Demo Endeks BYF", "BYF", "TRY", "Endeks", 55, 1.0, 0.002, 6),
    ("DVAR", "Demo Alım Varantı", "VARANT", "TRY", "Türev", 9, 2.2, 0.020, 4),
    ("DREP", "Demo Ters Repo", "REPO", "TRY", "Para piyasası", 100, 0.0, 0.0001, 0),
]
# (kod, ad, tür, risk, günlük getiri, beta, oynaklık, pay fiyatı, milyon pay, yatırımcı,
#  günlük pay büyümesi)
FUNDS = [
    ("DF1", "Demo Hisse Senedi Fonu", "HISSE", 6, 0.0004, 0.95, 0.004, 12, 240, 8200, 0.0009),
    ("DF2", "Demo Para Piyasası Fonu", "PARA_PIYASASI", 1, 0.0012, 0.0, 0.0001, 4, 1900, 21400, 0.0016),
    ("DF3", "Demo Borçlanma Araçları Fonu", "BORCLANMA", 3, 0.0009, 0.06, 0.0015, 6, 520, 6100, 0.0003),
    ("DF4", "Demo Değişken Fon", "DEGISKEN", 5, 0.0006, 0.5, 0.004, 9, 310, 5400, 0.0006),
    ("DF5", "Demo Katılım Fonu", "KATILIM", 6, 0.0005, 0.7, 0.005, 7, 260, 4300, 0.0014),
    ("DF6", "Demo Altın Fonu", "KIYMETLI_MADEN", 5, 0.0013, -0.1, 0.009, 11, 280, 9800, 0.0012),
    ("DF7", "Demo Serbest Fon", "SERBEST", 7, 0.0009, 0.6, 0.007, 18, 150, 640, 0.0004),
    ("DF8", "Demo Fon Sepeti Fonu", "FON_SEPETI", 4, 0.0007, 0.35, 0.003, 5, 330, 3700, -0.0003),
]
# Fon türüne göre hedef varlık dağılımı.
ALLOCATION = {
    "HISSE": {"HISSE": 0.92, "REPO": 0.08},
    "PARA_PIYASASI": {"REPO": 0.6, "TAHVIL": 0.4},
    "BORCLANMA": {"TAHVIL": 0.86, "REPO": 0.14},
    "DEGISKEN": {"HISSE": 0.42, "TAHVIL": 0.33, "EMTIA": 0.15, "REPO": 0.1},
    "KATILIM": {"HISSE": 0.72, "EMTIA": 0.28},
    "KIYMETLI_MADEN": {"EMTIA": 0.95, "REPO": 0.05},
    "SERBEST": {"HISSE": 0.5, "TAHVIL": 0.2, "VARANT": 0.08, "REPO": 0.22},
    "FON_SEPETI": {"BYF": 0.82, "REPO": 0.18},
}
# Tam gün kapalı seanslar: sabit resmi tatiller (ay, gün) ve 2026 dini bayramları.
FIXED_HOLIDAYS = {(1, 1), (4, 23), (5, 1), (5, 19), (7, 15), (8, 30), (10, 29)}
HOLIDAYS = {date(2026, 3, 20), *(date(2026, 5, d) for d in (27, 28, 29))}
# Kurgusal piyasa şokları: düşüş ve toparlanma dönemleri raporlarda görünür olsun.
SHOCKS = {
    date(2025, 9, 15): -0.038, date(2025, 9, 16): -0.021, date(2025, 11, 3): 0.031,
    date(2026, 2, 9): -0.044, date(2026, 2, 10): -0.029, date(2026, 2, 12): 0.024,
    date(2026, 6, 15): 0.035, date(2026, 9, 21): -0.033, date(2026, 11, 9): 0.028,
}
HOURS, HOUR_WEIGHTS = range(10, 18), [18, 13, 10, 7, 8, 11, 14, 19]
BRANCHES = ["Merkez", "Ankara", "İzmir", "Bursa", "Antalya", "Kocaeli", "Adana", "Gaziantep"]


def rng(*key) -> random.Random:
    return random.Random("|".join(map(str, key)))


def is_open(d: date) -> bool:
    return d.weekday() < 5 and (d.month, d.day) not in FIXED_HOLIDAYS and d not in HOLIDAYS


def days(until: date | None = None):
    end = until or date.today()
    for i in range((end - EPOCH).days + 1):
        d = EPOCH + timedelta(i)
        if is_open(d):
            yield d


def settlement(d: date) -> date:
    """T+2 iş günü."""
    left = 2
    while left:
        d += timedelta(1)
        left -= is_open(d)
    return d


@lru_cache(maxsize=4)
def _market(today: date) -> dict:
    r = rng("market")
    return {d: r.gauss(0.0008, 0.0095) + SHOCKS.get(d, 0) for d in days(today)}


@lru_cache(maxsize=4)
def _series(today: date) -> dict:
    market, out = _market(today), {}
    for code, start, drift, beta, vol in [
        *((s, p, 0.0003, b, v) for s, _, _, _, _, p, b, v, _ in INSTRUMENTS),
        *((f[0], f[7], f[4], f[5], f[6]) for f in FUNDS),
    ]:
        r, value = rng("series", code), float(start)
        for d, m in market.items():
            value *= max(0.5, 1 + drift + beta * m + r.gauss(0, vol))
            out[(code, d)] = f"{value:.4f}"
    return out


@lru_cache(maxsize=4)
def _fund_sizes(today: date) -> dict:
    """(fon, gün) -> (toplam değer, yatırımcı). Pay adedi para giriş/çıkışıyla değişir."""
    series, out = _series(today), {}
    for code, *_, units, investors, growth in FUNDS:
        r, units, holders = rng("units", code), units * 1e6, float(investors)
        for d in days(today):
            flow = r.gauss(growth, 0.004)
            units *= 1 + flow
            holders *= 1 + flow * 0.6 + 0.0003
            out[(code, d)] = (float(series[(code, d)]) * units, int(holders))
    return out


def customer():
    for i in range(1, CUSTOMERS + 1):
        r = rng("customer", i)
        corporate = i % 6 == 0
        yield {
            "customer_no": f"M{i:05}",
            "full_name": f"Demo Kurum {i} A.Ş."
            if corporate
            else f"{r.choice(NAMES)} {r.choice(SURNAMES)} {i}",
            "customer_type": "KURUMSAL" if corporate else "BIREYSEL",
            # 000 ile başlayan değer geçerli bir TCKN olamaz.
            "identity_no": f"000{r.randrange(10**8):08}",
            "email": f"musteri{i}@example.com",
            "phone": f"0500 000 {i // 100:02} {i % 100:02}",
            "segment": _segment(i),
            "risk_profile": "COK_YUKSEK"
            if i == 17
            else r.choices(["DUSUK", "ORTA", "YUKSEK"], [30, 45, 25])[0],
            "kyc_date": str(date(2024, 1, 1) + timedelta(r.randrange(900))),
            "status": _status(i),
        }


@lru_cache(maxsize=None)
def _status(i: int) -> str:
    return "AKTIF" if rng("status", i).random() < 0.93 else "PASIF"


@lru_cache(maxsize=None)
def _segment(i: int) -> str:
    if i % 6 == 0:
        return "KURUMSAL"
    return "OZEL" if rng("segment", i).random() < 0.3 else "STANDART"


@lru_cache(maxsize=None)
def _branch(i: int) -> str:
    return rng("branch", i).choices(BRANCHES, [30, 17, 15, 10, 8, 8, 6, 6])[0]


def account():
    for i in range(1, CUSTOMERS + 1):
        branch = _branch(i)
        for n, ccy in enumerate(["TRY", "USD"][: 1 + (i % 3 == 0)], 1):
            r = rng("account", i, n)
            yield {
                "account_no": f"H{i:05}-{n}",
                "customer_no": "M99999" if i == 23 and n == 1 else f"M{i:05}",
                "account_type": "YATIRIM",
                "currency": ccy,
                "status": "ACIK" if r.random() < 0.95 else "BLOKELI",
                "opened_at": str(date(2024, 1, 1) + timedelta(r.randrange(540))),
                "branch": branch,
            }


@lru_cache(maxsize=4)
def _orders(today: date) -> list[dict]:
    series, out = _series(today), []
    weights = [i[8] for i in INSTRUMENTS]
    for n, (day, move) in enumerate(_market(today).items()):
        # Hacim zamanla büyür, sert piyasa günlerinde sıçrar.
        count = max(4, round(rng("orders", day).gauss(9 + n * 0.018, 2.2) + abs(move) * 180))
        digital = min(0.62, 0.36 + n * 0.0007)
        for _ in range(count):
            i = len(out) + 1
            r = rng("order", i)
            symbol, _, _, ccy, *_ = r.choices(INSTRUMENTS, weights)[0]
            cust = 1 + int(CUSTOMERS * r.random() ** 1.7)  # yoğunlaşan müşteri tabanı
            step = 3 if ccy == "USD" else 1  # USD hesabı her üç müşteriden birinde
            cust = max(step, cust - cust % step)
            # Pasif müşteri işlem yapmaz; 17 ve 23 bilinçli hatalı müşteri/hesaptır.
            while cust in (17, 23) or _status(cust) == "PASIF":
                cust = cust + step if cust + step <= CUSTOMERS else step
            scale = {"KURUMSAL": 7, "OZEL": 2.5, "STANDART": 1}[_segment(cust)]
            target = min(r.lognormvariate(11.3, 0.9), 900_000) * scale
            price = series[(symbol, day)]
            quantity = max(1, round(target / (40 if ccy == "USD" else 1) / float(price)))
            out.append(
                {
                    "order_no": f"E{i:06}",
                    "account_no": f"H{cust:05}-{2 if ccy == 'USD' else 1}",
                    "symbol": symbol,
                    "side": "ALIS"
                    if r.random() < 0.52 + rng("bias", symbol).uniform(-0.16, 0.16)
                    else "SATIS",
                    "quantity": "-50" if i % 997 == 41 else str(quantity),
                    "price": price,
                    "currency": ccy,
                    "order_date": str(day),
                    "order_hour": r.choices(HOURS, HOUR_WEIGHTS)[0],
                    "status": "ACIK"
                    if day == today
                    else "GERCEKLESTI"
                    if r.random() < 0.92
                    else "IPTAL",
                    "channel": "D-Light"
                    if r.random() < digital
                    else r.choices(["Web", "Algo / FIX", "Şube", "Telefon"], [28, 26, 30, 16])[0],
                },
            )
    return out


def order():
    return _orders(date.today())


def transaction():
    today = date.today()
    for o in _orders(today):
        n = int(o["order_no"][1:])
        if o["status"] != "GERCEKLESTI" or n % 211 == 0:  # bilinçli eksik takas
            continue
        gross = float(o["quantity"]) * float(o["price"])
        if n % 263 == 0:  # bilinçli tutar farkı
            gross += 125
        settle = settlement(date.fromisoformat(o["order_date"]))
        yield {
            "transaction_no": f"T{n:06}",
            "account_no": o["account_no"],
            "order_no": o["order_no"],
            "transaction_type": "TAKAS",
            "amount": f"{-gross if o['side'] == 'ALIS' else gross:.2f}",
            "currency": o["currency"],
            "transaction_date": o["order_date"],
            "settlement_date": str(settle),
            "settlement_status": "TAMAMLANDI" if settle <= today else "BEKLIYOR",
        }
    for i in range(1, CUSTOMERS + 1):
        r = rng("cash", i)
        yield {
            "transaction_no": f"N{i:06}",
            "account_no": f"H{i:05}-1",
            "order_no": None,
            "transaction_type": "NAKIT_GIRIS",
            "amount": "on bin" if i == 9 else f"{r.randrange(50, 5000) * 1000}.00",
            "currency": "TRY",
            "transaction_date": str(EPOCH),
            "settlement_date": str(EPOCH),
            "settlement_status": "TAMAMLANDI",
        }


def ledger_entry():
    for t in transaction():
        if t["amount"] == "on bin":
            continue
        amount = float(t["amount"])
        for side, gl in (("B", "102"), ("A", "320")):
            debit = (side == "B") == (amount > 0)
            yield {
                "entry_no": f"{t['transaction_no']}-{side}",
                "voucher_no": t["transaction_no"],
                "gl_account": gl,
                "debit": f"{abs(amount) if debit else 0:.2f}",
                "credit": f"{0 if debit else abs(amount):.2f}",
                "currency": t["currency"],
                "entry_date": t["transaction_date"],
            }


def employee():
    for i in range(1, 9):
        r = rng("employee", i)
        yield {
            "employee_no": f"P{i:03}",
            "full_name": f"{r.choice(NAMES)} {r.choice(SURNAMES)} (demo)",
            "department": ["Operasyon", "Uyum", "Portföy Yönetimi", "Denetim"][i % 4],
            "title": "Uzman" if i % 3 else "Yönetici",
            "status": "AKTIF",
        }


def instrument():
    for symbol, name, kind, ccy, sector, *_ in INSTRUMENTS:
        yield {
            "symbol": symbol,
            "name": name,
            "instrument_type": kind,
            "sector": sector,
            "currency": ccy,
            "isin": f"XX{symbol:0>10}",
        }


def price():
    series = _series(date.today())
    for symbol, *_ in INSTRUMENTS:
        for d in days():
            yield {
                "symbol": symbol,
                "price_date": str(d),
                "close_price": series[(symbol, d)],
            }


def fund():
    for code, name, kind, risk, *_ in FUNDS:
        yield {
            "fund_code": code,
            "name": name,
            "fund_type": kind,
            "currency": "TRY",
            "risk_level": risk,
            "status": "AKTIF",
        }


def fund_valuation():
    today = date.today()
    series, sizes = _series(today), _fund_sizes(today)
    for code, *_ in FUNDS:
        for d in days(today):
            total, investors = sizes[(code, d)]
            yield {
                "fund_code": code,
                "valuation_date": str(d),
                "nav_per_share": series[(code, d)],
                "total_value": f"{total:.2f}",
                "investor_count": investors,
            }


def portfolio():
    for i, (code, name, *_) in enumerate(FUNDS):
        yield {
            "portfolio_code": f"PF-{code}",
            "fund_code": code,
            "name": f"{name} Portföyü",
            "manager_no": f"P{2 + 4 * (i % 2):03}",
        }


def position():
    """Haftalık (Cuma) ve son iş günü dağılımı; toplam, fon büyüklüğüyle tutarlıdır."""
    today = date.today()
    series, sizes, calendar = _series(today), _fund_sizes(today), list(days(today))
    for code, _, kind, *_ in FUNDS:
        shares = {}
        for group, weight in ALLOCATION[kind].items():
            members = [s for s, _, k, ccy, *_ in INSTRUMENTS if k == group and ccy == "TRY"]
            parts = {s: rng("position", code, s).uniform(0.4, 1.6) for s in members}
            shares |= {s: weight * p / sum(parts.values()) for s, p in parts.items()}
        for d in calendar:
            if d.weekday() != 4 and d != calendar[-1]:
                continue
            for symbol, share in shares.items():
                unit = float(series[(symbol, d)])
                qty = round(sizes[(code, d)][0] * share / unit)
                yield {
                    "portfolio_code": f"PF-{code}",
                    "symbol": symbol,
                    "position_date": str(d),
                    "quantity": str(qty),
                    "market_value": f"{qty * unit:.2f}",
                    "currency": "TRY",
                }


def _customer_no(r: random.Random) -> str:
    return f"M{r.randrange(1, CUSTOMERS + 1):05}"


def risk_event():
    today, i = date.today(), 0
    for d, move in _market(today).items():
        # Piyasa stresi limit aşımı ve teminat eksiklerini artırır.
        for _ in range(rng("risks", d).choices([0, 1, 2], [70, 24, 6])[0] + (abs(move) > 0.025)):
            i += 1
            r = rng("risk", i)
            closed = (today - d).days > r.randrange(5, 120)
            yield {
                "event_no": f"R{i:04}",
                "customer_no": _customer_no(r),
                "event_type": r.choices(
                    ["LIMIT_ASIMI", "TEMINAT_EKSIK", "PROFIL_UYUMSUZ", "SUPHELI_ISLEM", "KYC_SURESI"],
                    [30, 24, 18, 10, 18],
                )[0],
                "severity": r.choices(["DUSUK", "ORTA", "YUKSEK"], [45, 37, 18])[0],
                "event_date": str(d),
                "status": "KAPALI" if closed else "ACIK",
            }


def crm_activity():
    i = 0
    for n, d in enumerate(days()):
        for _ in range(max(1, round(rng("crms", d).gauss(4 + n * 0.006, 1.5)))):
            i += 1
            r = rng("crm", i)
            mobile = min(58, 36 + n * 0.06)
            yield {
                "activity_no": f"C{i:05}",
                "customer_no": _customer_no(r),
                "activity_type": r.choices(["GIRIS", "TALEP", "ARAMA", "SIKAYET"], [52, 24, 17, 7])[0],
                "channel": r.choices(
                    ["Mobil", "Web", "Çağrı Merkezi", "Şube"], [mobile, 26, 16, 10],
                )[0],
                "activity_date": str(d),
            }


def records(entity: str) -> list[dict]:
    return list(globals()[entity]())
