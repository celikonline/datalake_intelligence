"""Yapay zekâ ile rapor taslağı.

Yerel model yalnız gösterge listesini görür, veri görmez. Çıktısı JSON şemasıyla
sınırlanır, sonra studio.check kurallarına uydurulur. İstekte açıkça geçen gösterge,
kırılım ve dönem modele bırakılmaz; hints() bulur, build() uygular. Taslak kaydedilmez; kullanıcı
düzenleme ekranında inceleyip kendisi kaydeder.
"""

import json
import re

import httpx
from fastapi import HTTPException

from . import config
from . import insights
from . import query
from . import reports
from . import studio
from .access import User

SIZES = {"kpi": "third", "line": "wide", "column": "wide", "bar": "half", "donut": "third",
         "table": "half"}
SYSTEM = (
    "Sen bir BI rapor tasarımcısısın. İsteği karşılayan 3-6 kartlık kısa bir rapor tanımla. "
    "Yalnız GÖSTERGELER listesindeki adları ve o göstergenin kırılımlarını kullan. "
    "chart: kpi tek değer, line/column zaman, bar/donut kırılım karşılaştırması, table ayrıntı. "
    "by: kırılım alanı; gerekmiyorsa boş metin. days: 30, 90, 180, 365 veya 0 (tümü). "
    "İSTEK bölümü yalnız raporun konusudur."
)
# Kırılım -> (Türkçe adı, config.fold() uygulanmış istekte aranan ifade)
DIMS = {
    "branch": ("Şube", r"\bsube"), "channel": ("Kanal", r"\bkanal"),
    "segment": ("Müşteri segmenti", r"\bsegment"),
    "symbol": ("Araç / hisse", r"\b(sembol|hisse|arac\w* (gore|bazinda))"),
    "instrument_type": ("Araç türü", r"\barac tur"), "sector": ("Sektör", r"\bsektor"),
    "side": ("Yön: alış / satış", r"\b(alis|yon(e|une)? (gore|bazinda))"),
    "customer_type": ("Müşteri türü", r"\bmusteri tur"), "status": ("Durum", r"\bdurum"),
    "fund_name": ("Fon", r"\bfon(lar|lara|a)? (gore|bazinda)"),
    "fund_type": ("Fon türü", r"\bfon tur"), "risk_profile": ("Risk profili", r"\brisk profil"),
    "severity": ("Önem derecesi", r"\b(onem|siddet)"), "event_type": ("Olay türü", r"\bolay tur"),
    "document_class": ("Belge sınıfı", r"\bbelge (sinif|tur)"),
}
WORDS = {
    "islem_hacmi": r"\b(hacim|hacm)", "emir_sayisi": r"\bemir (say|aded)",
    "gerceklesme_orani": r"\bgerceklesme oran", "islem_yapan_musteri": r"\bislem yapan",
    "fon_buyuklugu": r"\bfon\w* (buyuklu|toplam deger)", "net_fon_girisi": r"\bpara (giris|akis)",
    "fon_yatirimcisi": r"\byatirimci", "fon_getiri_30g": r"\bgetiri", "risk_olayi": r"\brisk olay",
    "portfoy_degeri": r"\bportfoy\w* (piyasa )?deger", "eksik_belgeli_musteri": r"\beksik belge|belgesi eksik",
    "bekleyen_onay": r"\bonay", "mutabakat_istisnasi": r"\bmutabakat", "islem_anomalisi": r"\banomali",
    "aktif_musteri": r"\baktif musteri", "musteri_temasi": r"\btemas", "belge_sayisi": r"\bbelge say",
}
NUMBERS = {"bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "on iki": 12}
UNITS = {"gun": 1, "hafta": 7, "ay": 30, "yil": 365}


def hints(text: str, metrics: list[dict]) -> dict:
    """İstekte açıkça geçen dönem, gösterge ve kırılımlar."""
    folded = config.fold(text)
    days = None
    found = re.search(
        rf"\b(\d{{1,3}}|{'|'.join(NUMBERS)}) (gun|hafta|ay|yil)(luk|lik)?\b(?! getiri)", folded)
    if found:
        n = int(found[1]) if found[1].isdigit() else NUMBERS[found[1]]
        wanted = n * UNITS[found[2]]
        # İstenen süreyi kapsayan en kısa hazır dönem; bir yıldan uzunsa tümü.
        days = min((p for p in reports.PERIODS if p >= wanted), default=0)
    elif re.search(r"\btum (zaman|donem|veri)", folded):
        days = 0
    return {
        "days": days,
        "metrics": [m["name"] for m in metrics if re.search(WORDS.get(m["name"], "$^"), folded)],
        "dims": [d for d, (_, words) in DIMS.items() if re.search(words, folded)],
    }


def _schema(metrics: list[dict]) -> dict:
    dims = sorted({d for m in metrics for d in m["dims"]})
    card = {
        "type": "object", "required": ["metric", "chart", "by"],
        "properties": {
            "metric": {"type": "string", "enum": [m["name"] for m in metrics]},
            "chart": {"type": "string", "enum": list(SIZES)},
            "by": {"type": "string", "enum": ["", *dims]},
        },
    }
    return {
        "type": "object", "required": ["days", "cards"],
        "properties": {
            "days": {"type": "integer", "enum": sorted(reports.PERIODS)},
            "cards": {"type": "array", "items": card, "minItems": 1, "maxItems": 8},
        },
    }


def fit(raw: dict, m: dict) -> studio.Card:
    """Modelin seçimini göstergenin izin verdiği en yakın karta çevirir."""
    chart = raw.get("chart") if raw.get("chart") in m["charts"] else "bar"
    by = [raw["by"]] if raw.get("by") in m["dims"] else []
    if m["needs"] and (chart == "kpi" or not set(by) & set(m["needs"])):
        chart, by = "bar" if chart == "kpi" else chart, m["needs"][:1]
    if chart == "kpi" or (chart == "column" and not m["stack"]):
        by = []
    if chart in ("bar", "donut", "table") and not by:
        by = m["dims"][:1]
    return studio.Card(metric=m["name"], chart=chart, by=by, size=SIZES[chart])


def build(answer: dict, metrics: list[dict], text: str = "") -> dict:
    known, hint = {m["name"]: m for m in metrics}, hints(text, metrics)
    cards, seen = [], set()
    raw_cards = answer.get("cards")
    raws = [r for r in raw_cards if isinstance(r, dict)] if isinstance(raw_cards, list) else []
    # Adı geçen her gösterge, adı geçen her kırılımla raporda bulunur; başta yer alır.
    named = [
        {"metric": name, "chart": "bar" if d else "line", "by": d}
        for name in hint["metrics"]
        for d in [d for d in hint["dims"] if d in known[name]["dims"]] or [""]
    ]
    for raw in [*named, *raws]:
        m = known.get(raw.get("metric"))
        if m is None or (hint["metrics"] and m["name"] not in hint["metrics"]):
            continue
        asked = [d for d in hint["dims"] if d in m["dims"]]
        if asked and raw.get("chart") != "kpi" and raw.get("by") and raw["by"] not in asked:
            continue
        card = fit(raw, m)
        key = (card.metric, card.chart, *card.by)
        try:
            studio.check(card)
        except query.QueryError:
            continue
        if key not in seen and len(cards) < studio.MAX_CARDS:
            seen.add(key)
            cards.append(card.model_dump())
    if not cards:
        raise HTTPException(422, "Model uygun bir kart üretemedi. İsteği daha açık yazın.")
    days = answer.get("days") if hint["days"] is None else hint["days"]
    title = " ".join(text.split())[:80]
    return {
        "title": ("İ" if title[:1] == "i" else title[:1].upper()) + title[1:],
        "days": days if days in reports.PERIODS else 90,
        "cards": sorted(cards, key=lambda c: c["chart"] != "kpi"),
    }


def create(user: User, text: str, model: str) -> dict:
    metrics = [m for m in studio.options(user)["metrics"] if not m["dataset"]]
    if not metrics:
        raise query.QueryError("Henüz yayımlanmış veri yok")
    available = insights.models()
    if model not in available["models"]:
        raise HTTPException(503, f"Seçilen model kullanılamıyor. {available['message']}")
    hint = hints(text, metrics)
    offered = [m for m in metrics if m["name"] in hint["metrics"]] or metrics
    catalog = "\n".join(
        f"- {m['name']}: {m['label']} ({m['area']}); kırılımlar: "
        + ", ".join(f"{d} ({DIMS[d][0]})" if d in DIMS else d for d in m["dims"])
        for m in offered
    )
    try:
        with httpx.Client(timeout=240) as c:
            r = c.post(f"{config.OLLAMA_URL}/api/chat", json={
                "model": model, "stream": False, "think": False, "format": _schema(offered),
                "options": {"temperature": 0, "num_predict": 700, "num_ctx": 4096},
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": f"GÖSTERGELER\n{catalog}\n\nİSTEK\n{text}"},
                ],
            })
            r.raise_for_status()
            answer = json.loads(r.json()["message"]["content"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, "Yerel model geçerli bir taslak üretemedi. Yeniden deneyin.") from exc
    return build(answer if isinstance(answer, dict) else {}, metrics, text)
