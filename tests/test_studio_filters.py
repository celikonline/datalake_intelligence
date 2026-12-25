"""Rapor filtresi, Excel dosyası ve eşik uyarıları."""

import io
import smtplib
import zipfile
from xml.etree import ElementTree

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from test_lake import env  # noqa: F401
from test_lake import run
from test_lake import user
from test_studio import one
from test_studio import total
from test_studio_extra import mail  # noqa: F401
from test_studio_extra import sql

from app import access
from app import alerts
from app import config
from app import delivery
from app import dms
from app import main
from app import meta
from app import query
from app import studio
from app import xlsx

NS = {"m": xlsx.MAIN}


def filtered(filters, *cards, who=None):
    d = studio.Definition(cards=list(cards), filters=filters)
    return studio.run(who or user(), d)["cards"]


def test_report_filter_narrows_every_card(env):
    run()
    volume = {"metric": "islem_hacmi"}
    by_branch = {r[0]: r[-1] for r in one(**volume, chart="bar", by=["branch"], limit=20)["rows"]}
    first, second = list(by_branch)[:2]
    kpi, donut, temas, text, own, clash = filtered(
        {"branch": [first]},
        {**volume, "chart": "kpi"}, {**volume, "chart": "donut", "by": ["channel"]},
        {"metric": "fon_buyuklugu", "chart": "kpi"}, sql("SELECT 1"),
        {**volume, "chart": "bar", "by": ["branch"], "filters": {"branch": [first, second]}},
        {**volume, "chart": "bar", "by": ["branch"], "filters": {"branch": [second]}},
    )
    assert kpi["rows"][0][-1] == pytest.approx(by_branch[first], abs=0.02)
    assert total(donut) == pytest.approx(by_branch[first], abs=1)
    assert kpi["unfiltered"] == []
    # Uygulanamayan kart süzülmez ama bunu bildirir.
    whole = one(metric="fon_buyuklugu", chart="kpi")
    assert temas["rows"] == whole["rows"] and temas["unfiltered"] == ["branch"]
    assert text["unfiltered"] == ["branch"]
    # Kartın kendi filtresi genişlemez; ortak değer yoksa sonuç boştur.
    assert [r[0] for r in own["rows"]] == [first]
    assert "error" not in clash and clash["rows"] == []
    # Temas kanalı ile emir kanalı aynı ad altında karışmaz.
    assert "channel" not in studio.shared(studio.METRICS["musteri_temasi"])
    for bad in ("status", "customer_no", "branch; DROP"):
        with pytest.raises(query.QueryError):
            filtered({bad: ["x"]}, {**volume, "chart": "kpi"})
    # Değer SQL'e metin olarak eklenmez.
    out = filtered({"branch": ["' OR 1=1 --"]}, {**volume, "chart": "bar", "by": ["branch"]})[0]
    assert out["rows"] == []


def test_report_filter_is_saved_and_versioned(env):
    run()
    who, cards = user(id=5), [{"metric": "emir_sayisi", "chart": "kpi"}]
    rid = studio.save(who, studio.Report(title="r", cards=cards, filters={"side": ["ALIS"]}))["id"]
    assert studio.load(who, rid)["filters"] == {"side": ["ALIS"]}
    studio.save(who, studio.Report(title="r", cards=cards, version=1), rid)
    assert studio.load(who, rid)["filters"] == {}
    assert studio.version(who, rid, 1)["filters"] == {"side": ["ALIS"]}
    studio.restore(who, rid, studio.Restore(version=1, current=2))
    assert studio.load(who, rid)["filters"] == {"side": ["ALIS"]}
    assert studio.load(who, studio.copy(who, rid)["id"])["filters"] == {"side": ["ALIS"]}
    with pytest.raises(query.QueryError):
        studio.save(who, studio.Report(title="r", cards=cards, filters={"status": ["x"]}))
    # Filtre alanı eklenmeden önce kaydedilmiş rapor açılır.
    meta.conn().execute(
        "UPDATE custom_report SET definition=json_remove(definition,'$.filters') WHERE id=?", (rid,))
    assert studio.load(who, rid)["filters"] == {}


def sheets(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        for name in z.namelist():
            ElementTree.fromstring(z.read(name))
        book = ElementTree.fromstring(z.read("xl/workbook.xml"))
        names = [s.get("name") for s in book.find("m:sheets", NS)]
        out = {}
        for i, name in enumerate(names, 1):
            tree = ElementTree.fromstring(z.read(f"xl/worksheets/sheet{i}.xml"))
            assert not list(tree.iter(f"{{{xlsx.MAIN}}}f"))  # formül hücresi yok
            out[name] = [["".join(c.itertext()) for c in row] for row in tree.iter(f"{{{xlsx.MAIN}}}row")]
        return out


def test_xlsx_writer():
    out = sheets(xlsx.write([
        ("a/b", [["=1+1", "<&>\x00", None, True], [1.5, -2, 10**20]]), ("A B", []), ("", []),
        ("x" * 40, []), ("X" * 40, []),
    ]))
    assert list(out) == ["a b", "A B 2", "Sayfa", "x" * 31, "X" * 27 + " 2"]
    assert out["a b"] == [["=1+1", "<&>", "", "Evet"], ["1.5", "-2", str(10**20)]]


def test_export_needs_permission_and_is_audited(env, monkeypatch):
    run()
    who = {"now": user()}
    c = TestClient(main.app, base_url="http://localhost", raise_server_exceptions=False)
    monkeypatch.setitem(main.app.dependency_overrides, access.resolve, lambda: who["now"])
    body = {"filters": {"branch": ["yok"]}, "cards": [
        {"metric": "islem_hacmi", "chart": "bar", "by": ["branch"], "title": "Şube: hacim"},
        sql("SELECT email FROM staging.customer ORDER BY customer_no LIMIT 2", "table"),
        sql("SELECT yok"),
    ]}
    r = c.post("/api/v1/custom-reports/export", json=body)
    assert r.status_code == 200 and "rapor.xlsx" in r.headers["content-disposition"]
    out = sheets(r.content)
    assert list(out)[:2] == ["Bilgi", "Şube  hacim"] and len(out) == 3  # hatalı kart yalnız Bilgi'de
    assert len(out["Şube  hacim"]) == 1  # filtre dosyaya da uygulanır
    assert all(row[0].endswith("***") for row in list(out.values())[2][1:])
    last = meta.one("SELECT * FROM audit ORDER BY id DESC LIMIT 1")
    assert (last["action"], last["target"]) == ("data.export", "taslak")
    assert "2 satır" in last["detail"] and "maskeli" in last["detail"]
    assert c.post("/api/v1/custom-reports/export?report=yok", json=body).status_code == 404
    who["now"] = access.SERVICE  # rapor ve sorgu yetkisi yok
    assert c.post("/api/v1/custom-reports/export", json=body).status_code == 403


def rule(**more):
    return alerts.Alert(**{"metric": "emir_sayisi", "op": "above", "threshold": 1e9, **more})


def test_alert_fires_once_per_crossing(mail, monkeypatch):
    box, people, who, _ = mail
    stamp = iter(f"s{i}" for i in range(99))
    a = alerts.create(who, rule(mail=True))
    assert a["state"] == "ok" and a["value"] > 0
    alerts.tick()
    assert box == []  # yeni yayın yok, yeniden hesap yok
    row = lambda: meta.one("SELECT * FROM custom_alert WHERE id=?", (a["id"],))  # noqa: E731

    def publish(threshold=None):
        if threshold is not None:
            meta.conn().execute("UPDATE custom_alert SET threshold=?", (threshold,))
        s = next(stamp)
        monkeypatch.setattr(alerts, "_stamp", lambda: s)
        alerts.tick()

    publish()
    assert row()["state"] == "ok" and box == []
    publish(0)
    assert row()["state"] == "breach" and len(box) == 1
    text = box[0].get_content()
    assert box[0]["To"] == "u@test" and "üstüne çıktı" in text and "son 30 gün" in text
    publish()
    alerts.tick()
    assert len(box) == 1  # aşım sürüyor, tekrar bildirilmez

    # Geçici hesap hatası aşımı "yeni" yapmaz.
    real = alerts._value

    def broken(*_):
        raise query.QueryError("Zaman aşımı")
    monkeypatch.setattr(alerts, "_value", broken)
    publish()
    assert (row()["state"], row()["error"]) == ("error", "Zaman aşımı")
    monkeypatch.setattr(alerts, "_value", real)
    publish()
    assert row()["state"] == "breach" and len(box) == 1

    # Normale dönüp yeniden aşınca bildirilir; sunucu hatasında en çok üç deneme.
    publish(1e9)

    def refuse(message):
        box.append("hata")
        raise smtplib.SMTPServerDisconnected
    monkeypatch.setattr(delivery, "_post", refuse)
    publish(0)
    for _ in range(4):
        alerts.tick()
    assert box[1:] == ["hata"] * alerts.MAIL_TRIES and row()["mail_left"] == 0

    # DMS'e erişilemezse durum değişmez, sonraki turda yeniden denenir.
    def down(name):
        raise dms.DmsError("kapalı")
    monkeypatch.setattr(dms, "user", down)
    before = row()
    publish(1e9)
    assert row()["stamp"] == before["stamp"] and row()["state"] == "breach"
    # Erişimi kalkan kişinin uyarısı hesaplanmaz.
    people["u"]["groups"] = []
    monkeypatch.setattr(dms, "user", people.get)
    publish(0)
    assert (row()["state"], row()["error"], row()["value"]) == ("error", "Erişiminiz yok", None)


def test_alert_rules_and_ownership(env, monkeypatch):
    run()
    who = {"now": user(id=5)}
    c = TestClient(main.app, base_url="http://localhost", raise_server_exceptions=False)
    monkeypatch.setitem(main.app.dependency_overrides, access.resolve, lambda: who["now"])
    good = {"metric": "islem_hacmi", "op": "below", "threshold": 1e15,
            "filters": {"side": ["ALIS"]}}
    made = c.post("/api/v1/alerts", json=good)
    assert made.status_code == 201, made.text
    a = made.json()
    assert (a["state"], a["currency"], a["filters"]) == ("breach", "TRY", {"side": ["ALIS"]})
    whole = one(metric="islem_hacmi", chart="kpi", days=30)["rows"][0][-1]
    assert 0 < a["value"] < whole
    for bad, status in (
        ({"metric": "yok"}, 400), ({"metric": "sql"}, 400), ({"days": 17}, 400),
        ({"filters": {"yok": ["x"]}}, 400), ({"op": "="}, 422), ({"threshold": "x"}, 422),
        ({"metric": "fon_getiri_30g", "filters": {}}, 400), ({"mail": True}, 503),
    ):
        assert c.post("/api/v1/alerts", json={**good, **bad}).status_code == status, bad
    monkeypatch.setattr(alerts, "MAX_ALERTS", 1)
    assert c.post("/api/v1/alerts", json=good).status_code == 409
    listed = c.get("/api/v1/alerts").json()
    assert len(listed["items"]) == 1 and listed["mail"] is False
    who["now"] = user(id=6)
    assert c.get("/api/v1/alerts").json()["items"] == []
    assert c.delete(f"/api/v1/alerts/{a['id']}").status_code == 404
    who["now"] = user(id=5)
    assert c.delete(f"/api/v1/alerts/{a['id']}").json() == {"ok": True}
    assert c.get("/api/v1/alerts").json()["items"] == []
    who["now"] = access.SERVICE  # rapor ve sorgu yetkisi yok
    assert c.get("/api/v1/alerts").status_code == 403


def test_notify_is_only_to_self(env, monkeypatch):
    monkeypatch.setattr(config, "SMTP_HOST", "")
    with pytest.raises(HTTPException) as e:
        delivery.notify(user(), "a", "b", "x")
    assert e.value.status_code == 503
