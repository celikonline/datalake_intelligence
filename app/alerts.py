"""Kişisel eşik uyarıları.

Kullanıcı bir göstergeye sınır koyar. Değer, her yeni yayından sonra kullanıcının o
andaki yetkisiyle yeniden hesaplanır. Bildirim yalnız sınır ilk aşıldığında verilir;
değer normale dönüp yeniden aşarsa tekrar bildirilir.
"""

import json
import logging
import uuid
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from . import access
from . import config
from . import delivery
from . import dms
from . import meta
from . import query
from . import reports
from . import studio
from .access import User
from .models import METRICS

log = logging.getLogger(__name__)
MAX_ALERTS, MAIL_TRIES = 20, 3


class Alert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: str = Field(max_length=60)
    days: int = 30
    currency: str = Field("TRY", pattern="^[A-Z]{3}$")
    filters: studio.Filters = {}
    op: Literal["above", "below"]
    threshold: float = Field(allow_inf_nan=False)
    mail: bool = False


def _card(a: dict) -> studio.Card:
    return studio.Card(metric=a["metric"], chart="kpi", currency=a["currency"],
                       filters=a["filters"])


def _value(user: User, a: dict) -> float:
    out = studio.run(user, studio.Definition(days=a["days"], cards=[_card(a)]))["cards"][0]
    if "error" in out:
        raise query.QueryError(out["error"])
    value = out["rows"][0][-1] if out["rows"] else None
    if value is None:
        raise query.QueryError("Bu dönemde veri yok")
    return float(value)


def _breached(a: dict, value: float) -> bool:
    return value > a["threshold"] if a["op"] == "above" else value < a["threshold"]


def _stamp() -> str:
    """Son yayını tanımlar; değişmedikçe değer yeniden hesaplanmaz."""
    return (meta.one("SELECT max(published_at) at FROM publication") or {}).get("at") or ""


def _item(r: dict) -> dict:
    m = METRICS.get(r["metric"])
    money = bool(m and "currency" in m.always)
    return {
        **{k: r[k] for k in ("id", "metric", "days", "op", "threshold", "state", "value",
                             "checked_at", "changed_at", "error")},
        "mail": bool(r["mail"]), "filters": json.loads(r["filters"]),
        "label": m.label if m else r["metric"], "unit": m.unit if m else "",
        "currency": r["currency"] if money else None, "dated": bool(m and m.date),
    }


def listing(user: User) -> dict:
    rows = meta.rows(
        "SELECT * FROM custom_alert WHERE user_id=? "
        "ORDER BY state='breach' DESC, changed_at DESC, id", (user.id,))
    return {"items": [_item(r) for r in rows], "mail": bool(config.SMTP_HOST)}


def create(user: User, body: Alert) -> dict:
    if body.days not in reports.PERIODS:
        raise query.QueryError("Geçersiz dönem")
    a = body.model_dump()
    if body.metric == studio.SQL:
        raise query.QueryError("Uyarı yalnız hazır göstergelerle kurulur")
    studio.check(_card(a))
    if body.mail:
        delivery.ready(user)
    stamp = _stamp()  # değerden önce: arada gelen yayın sonraki turda denetlenir
    value, at = _value(user, a), meta.now()
    aid = uuid.uuid4().hex
    with meta.tx() as c:
        count = c.execute(
            "SELECT count(*) FROM custom_alert WHERE user_id=?", (user.id,)).fetchone()[0]
        if count >= MAX_ALERTS:
            raise HTTPException(409, f"En çok {MAX_ALERTS} uyarı kurabilirsiniz")
        # Kurulurken aşılmış sınır ekranda görünür; e-posta yalnız sonraki aşımda gider.
        c.execute(
            "INSERT INTO custom_alert(id,user_id,username,metric,days,currency,filters,op,"
            "threshold,mail,state,value,stamp,checked_at,changed_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, user.id, user.username, body.metric, body.days, body.currency,
             json.dumps(body.filters, ensure_ascii=False), body.op, body.threshold,
             int(body.mail), "breach" if _breached(a, value) else "ok", value, stamp, at, at),
        )
        meta.audit(user.username, "alert.create", aid,
                   detail=f"{body.metric} {body.op} {body.threshold}")
    return _item(meta.one("SELECT * FROM custom_alert WHERE id=?", (aid,)))


def delete(user: User, aid: str) -> None:
    with meta.tx() as c:
        done = c.execute(
            "DELETE FROM custom_alert WHERE id=? AND user_id=?", (aid, user.id)).rowcount
        if not done:
            raise HTTPException(404, "Uyarı bulunamadı")
        meta.audit(user.username, "alert.delete", aid)


# --- Denetim --------------------------------------------------------------------


def _user(row: dict) -> User | None:
    info = dms.user(row["username"])
    user = access.build_user(info) if info and info["id"] == row["user_id"] else None
    return user if user and user.can("report.write") else None


def _check(row: dict, stamp: str) -> None:
    a, now = {**row, "filters": json.loads(row["filters"])}, meta.now()
    value, error, state = None, None, "error"
    user = _user(row)
    try:
        if user is None:
            raise query.QueryError("Erişiminiz yok")
        value = _value(user, a)
        state = "breach" if _breached(a, value) else "ok"
    except query.QueryError as exc:
        error = str(exc)
    # Geçici hata, süren aşımın yeniden bildirilmesine yol açmaz: last_state korunur.
    before = row["last_state"] or row["state"]
    crossed = state == "breach" and before != "breach"
    with meta.tx() as c:
        c.execute(
            "UPDATE custom_alert SET state=?, last_state=?, value=?, error=?, stamp=?, "
            "checked_at=?, changed_at=CASE WHEN state=? THEN changed_at ELSE ? END, "
            "mail_left=CASE WHEN ? THEN ? ELSE mail_left END WHERE id=?",
            (state, before if state == "error" else state, value, error, stamp, now, state, now,
             crossed and bool(row["mail"]), MAIL_TRIES, row["id"]),
        )
        if crossed:
            meta.audit(row["username"], "alert.breach", row["id"],
                       detail=f"{row['metric']} = {value} ({row['op']} {row['threshold']})")


def _mail(row: dict) -> None:
    item, user = _item(row), _user(row)
    left = row["mail_left"] - 1
    # Bu arada normale dönmüş ya da erişimi kalkmış uyarı için e-posta gönderilmez.
    if user is not None and row["state"] == "breach":
        unit = {"unit": item["unit"], "currency": item["currency"]}
        side = "üstüne çıktı" if row["op"] == "above" else "altına indi"
        lines = [
            f"{item['label']}, belirlediğiniz sınırın {side}.",
            f"Değer: {delivery.number(row['value'], **unit)}",
            f"Sınır: {delivery.number(row['threshold'], **unit)}",
        ]
        if item["dated"]:
            lines.append(f"Dönem: son {row['days']} gün" if row["days"] else "Dönem: tümü")
        lines += [f"Filtre: {', '.join(v)}" for v in item["filters"].values()]
        if config.PUBLIC_URL:
            lines += ["", f"{config.PUBLIC_URL}/uyarilar"]
        try:
            delivery.notify(user, f"Uyarı: {item['label']}", "\n".join(lines), row["id"])
            left = 0
        except HTTPException:
            left = 0  # adres veya sunucu tanımlı değil; yeniden denemek çözmez
        except delivery.DeliveryError:
            log.warning("Uyarı e-postası gönderilemedi: %s", row["id"])
    else:
        left = 0
    meta.conn().execute("UPDATE custom_alert SET mail_left=? WHERE id=?", (left, row["id"]))


def tick() -> None:
    stamp = _stamp()
    for row in meta.rows("SELECT * FROM custom_alert WHERE stamp<>?", (stamp,)) if stamp else []:
        try:
            _check(row, stamp)
        except dms.DmsError:
            return  # DMS'e erişilemiyor: durum değişmez, sonraki turda yeniden denenir
        except Exception:
            log.exception("Uyarı denetlenemedi: %s", row["id"])
    for row in meta.rows("SELECT * FROM custom_alert WHERE mail_left>0"):
        try:
            _mail(row)
        except dms.DmsError:
            return
