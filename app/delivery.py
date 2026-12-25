"""Zamanlanmış rapor e-postası.

Kullanıcı yalnız kendisi için plan kurar; e-posta DMS'teki kendi adresine gider ve
gönderim anındaki yetkisiyle hesaplanır. E-posta sistem dışına çıktığı için kişisel
veri, görme yetkisi olsa bile her zaman maskelenir.
"""

import logging
import smtplib
import threading
from dataclasses import replace
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from email.message import EmailMessage
from html import escape
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from . import access
from . import config
from . import dms
from . import meta
from . import query
from . import studio
from .access import User

log = logging.getLogger(__name__)
TR = timezone(timedelta(hours=3))  # Türkiye'de yaz saati uygulanmaz
ATTEMPTS, RETRY, MAX_ROWS = 3, timedelta(minutes=15), 20


class DeliveryError(Exception):
    pass


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    every: Literal["day", "week", "month"]  # her gün | pazartesi | ayın 1'i
    hour: int = Field(ge=0, le=23)


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="seconds")


def following(every: str, hour: int, after: datetime) -> datetime:
    """after'dan sonraki ilk gönderim anı (Türkiye saati)."""
    at = after.astimezone(TR).replace(hour=hour, minute=0, second=0, microsecond=0)
    while at <= after or (every == "week" and at.weekday()) or (every == "month" and at.day != 1):
        at += timedelta(days=1)
    return at


# --- Plan -----------------------------------------------------------------------


def _address(username: str) -> str:
    return ((dms.user(username) or {}).get("email") or "").strip()


def _plan(user: User, rid: str) -> dict | None:
    return meta.one(
        "SELECT every,hour,next_at,last_at,last_status,last_error FROM custom_report_schedule "
        "WHERE report_id=? AND user_id=?", (rid, user.id))


def status(user: User, rid: str) -> dict:
    studio.load(user, rid)
    return {"configured": bool(config.SMTP_HOST), "email": _address(user.username),
            "plan": _plan(user, rid)}


def ready(user: User) -> str:
    if not config.SMTP_HOST:
        raise HTTPException(503, "E-posta sunucusu tanımlı değil (LAKE_SMTP_HOST)")
    address = _address(user.username)
    if not address:
        raise HTTPException(409, "DMS profilinizde e-posta adresi yok")
    return address


def schedule(user: User, rid: str, plan: Plan) -> dict:
    title = studio.load(user, rid)["title"]
    ready(user)
    with meta.tx() as c:
        c.execute(
            "INSERT INTO custom_report_schedule(report_id,user_id,username,every,hour,next_at) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(report_id,user_id) DO UPDATE SET "
            "username=excluded.username, every=excluded.every, hour=excluded.hour, "
            "next_at=excluded.next_at, attempts=0",
            (rid, user.id, user.username, plan.every, plan.hour,
             _iso(following(plan.every, plan.hour, datetime.now(UTC)))),
        )
        meta.audit(user.username, "report.schedule", rid,
                   detail=f"{title} · {plan.every} {plan.hour:02d}:00")
    return status(user, rid)


def cancel(user: User, rid: str) -> None:
    """Rapora erişim kalkmış olsa da kullanıcı kendi planını kapatabilir."""
    with meta.tx() as c:
        c.execute("DELETE FROM custom_report_schedule WHERE report_id=? AND user_id=?",
                  (rid, user.id))
        meta.audit(user.username, "report.schedule", rid, detail="kapatıldı")


# --- E-posta --------------------------------------------------------------------


def number(value, unit: str, currency: str | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool) or not isinstance(value, int | float):
        return str(value)
    digits = 0 if isinstance(value, int) or float(value).is_integer() else 2
    text = f"{value:,.{digits}f}".translate(str.maketrans(",.", ".,"))
    return f"%{text}" if unit == "%" else f"{text} {currency}" if currency else text


def _title(card: dict, out: dict) -> str:
    return card["title"] or out.get("label") or card["metric"]


def render(report: dict, out: dict) -> tuple[str, str]:
    """Düz metin ve HTML gövde. Bütün değerler kaçışlanır."""
    p = out["period"]
    span = " – ".join(".".join(reversed(p[k].split("-"))) for k in ("start", "end")) if p else ""
    notes = [n for n in (span, "Sentetik demo verisi" if out["demo"] else "") if n]
    plain, html = [report["title"], *notes, ""], []
    for card, r in zip(report["cards"], out["cards"], strict=True):
        title = _title(card, r)
        html.append(f"<h3 style='margin:20px 0 6px'>{escape(title)}</h3>")
        if "error" in r:
            plain += [f"{title}: {r['error']}", ""]
            html.append(f"<p>{escape(r['error'])}</p>")
            continue
        tail = r.get("values") or [r]  # değer kolonları sondadır
        kinds = [("", None)] * (len(r["columns"]) - len(tail))
        kinds += [(v["unit"], v["currency"]) for v in tail]
        rows = [[number(v, *k) for v, k in zip(row, kinds, strict=True)]
                for row in r["rows"][:MAX_ROWS]]
        if card["chart"] in ("kpi", "gauge"):
            value = rows[0][-1] if rows else "—"
            plain += [f"{title}: {value}", ""]
            html.append(f"<p style='font-size:22px;margin:0'><b>{escape(value)}</b></p>")
            continue
        names = ["Tarih" if c["name"] == "period" else c["name"] for c in r["columns"]]
        cell = "style='padding:4px 10px;border-bottom:1px solid #e0dfdf;text-align:left'"
        head = "".join(f"<th {cell}>{escape(n)}</th>" for n in names)
        body = "".join(
            "<tr>" + "".join(f"<td {cell}>{escape(v)}</td>" for v in row) + "</tr>" for row in rows)
        html.append(f"<table style='border-collapse:collapse'><tr>{head}</tr>{body}</table>")
        plain += [title, *("  " + " | ".join(row) for row in rows)]
        if len(r["rows"]) > MAX_ROWS or r["truncated"]:
            more = f"İlk {len(rows)} satır; devamı raporda."
            plain.append(more)
            html.append(f"<p>{more}</p>")
        plain.append("")
    foot = "Rakamlar sizin yetkinizle hesaplandı; kişisel veriler maskelidir."
    plain.append(foot)
    link = ""
    if config.PUBLIC_URL:
        url = f"{config.PUBLIC_URL}/raporlarim?id={report['id']}"
        plain.append(url)
        link = f"<p><a href='{escape(url)}'>Raporu aç</a></p>"
    page = (
        "<div style='font-family:Segoe UI,Arial,sans-serif;color:#393939'>"
        f"<h2 style='margin:0'>{escape(report['title'])}</h2><p>{escape(' · '.join(notes))}</p>"
        f"{''.join(html)}{link}<p style='color:#68686c;font-size:12px'>{foot}</p></div>"
    )
    return "\n".join(plain), page


def _post(message: EmailMessage) -> None:
    kind = smtplib.SMTP_SSL if config.SMTP_TLS == "ssl" else smtplib.SMTP
    with kind(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as s:
        if config.SMTP_TLS == "starttls":
            s.starttls()
        if config.SMTP_USER:
            s.login(config.SMTP_USER, config.SMTP_PASSWORD)
        s.send_message(message)


def send(user: User, rid: str) -> str:
    """Raporu hesaplar ve kullanıcının kendi adresine gönderir; adresi döndürür."""
    address = ready(user)
    safe = replace(user, permissions=user.permissions - {"pii.read", "raw.read"})
    report = studio.load(safe, rid)
    out = studio.run_audited(
        safe, studio.Definition(**{k: report[k] for k in studio.PARTS}), rid)
    if all("error" in c for c in out["cards"]):
        raise DeliveryError(out["cards"][0]["error"])
    text, html = render(report, out)
    message = EmailMessage()
    message["Subject"] = " ".join(report["title"].split())
    message["From"], message["To"] = config.SMTP_FROM, address
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    _dispatch(user, message, "report.send", rid)
    return address


def _dispatch(user: User, message: EmailMessage, action: str, target: str) -> None:
    # Önce iz: iz yazılamazsa veri dışarı çıkmaz.
    meta.audit(user.username, action, target, "started", f"{message['Subject']} · {message['To']}")
    try:
        _post(message)
    except (OSError, smtplib.SMTPException) as exc:
        meta.audit(user.username, action, target, "error", type(exc).__name__)
        raise DeliveryError(f"E-posta gönderilemedi ({type(exc).__name__})") from exc
    meta.audit(user.username, action, target, detail=message["To"])


def notify(user: User, subject: str, text: str, target: str) -> None:
    """Kısa bildirim; yine yalnız kullanıcının kendi adresine."""
    message = EmailMessage()
    message["To"], message["From"] = ready(user), config.SMTP_FROM
    message["Subject"] = " ".join(subject.split())
    message.set_content(text)
    _dispatch(user, message, "alert.send", target)


# --- Zamanlayıcı ----------------------------------------------------------------


def _deliver(row: dict) -> None:
    info = dms.user(row["username"])
    user = access.build_user(info) if info and info["id"] == row["user_id"] else None
    if user is None or not user.can("report.write"):
        raise HTTPException(403, "Kullanıcının erişimi yok")
    send(user, row["report_id"])


def tick(now: datetime | None = None) -> int:
    """Vakti gelen planları gönderir. Plan önce ileri alınır: süreç yarıda kalırsa
    kısa süre sonra yeniden denenir, aynı anda iki kez gönderilmez."""
    now = now or datetime.now(UTC)
    done = 0
    if not config.SMTP_HOST:
        return done
    for row in meta.rows(
        "SELECT * FROM custom_report_schedule WHERE next_at<=? ORDER BY next_at", (_iso(now),),
    ):
        lease, tries = _iso(now + RETRY), row["attempts"] + 1
        key = (row["report_id"], row["user_id"])
        claimed = meta.conn().execute(
            "UPDATE custom_report_schedule SET next_at=?, attempts=? "
            "WHERE report_id=? AND user_id=? AND next_at=?", (lease, tries, *key, row["next_at"]),
        ).rowcount
        if not claimed:
            continue
        error, retry = None, False
        try:
            _deliver(row)
            done += 1
        except HTTPException as exc:  # erişim, adres veya ayar eksik: yeniden denemek çözmez
            error = str(exc.detail)
        except (DeliveryError, dms.DmsError, query.QueryError) as exc:
            error, retry = str(exc), tries < ATTEMPTS
        except Exception as exc:
            log.exception("Rapor gönderilemedi: %s", row["report_id"])
            error, retry = type(exc).__name__, tries < ATTEMPTS
        upcoming = lease if retry else _iso(following(row["every"], row["hour"], now))
        # Kullanıcı bu arada planı değiştirdiyse yeni plan korunur.
        meta.conn().execute(
            "UPDATE custom_report_schedule SET next_at=?, attempts=?, last_at=?, last_status=?, "
            "last_error=? WHERE report_id=? AND user_id=? AND next_at=?",
            (upcoming, tries if retry else 0, _iso(now), "error" if error else "ok", error,
             *key, lease),
        )
    return done


def scheduler(stop: threading.Event, jobs: tuple) -> None:
    """Dakikada bir çalışır; bir işin hatası diğerini durdurmaz."""
    while not stop.wait(60):
        for job in jobs:
            try:
                job()
            except Exception:
                log.exception("Zamanlanmış iş hatası: %s", job.__module__)
