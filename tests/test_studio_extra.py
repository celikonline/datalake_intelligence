"""SQL kartı, yapay zekâ taslağı ve zamanlanmış gönderim."""

import json
import smtplib
from datetime import UTC
from datetime import datetime
from datetime import timedelta

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from test_lake import env  # noqa: F401
from test_lake import run
from test_lake import user
from test_studio import compute
from test_studio import one

from app import access
from app import config
from app import delivery
from app import dms
from app import draft
from app import insights
from app import main
from app import meta
from app import query
from app import studio

ORDERS = "mart.araci_kurum_emir"
RANGE = "order_date > $baslangic AND order_date <= $bitis"


def sql(text, chart="kpi", **more):
    return {"metric": "sql", "chart": chart, "sql": text, **more}


def test_sql_cards(env):
    run()
    # Aynı hesap hazır göstergeyle aynı sonucu ve önceki dönemi verir.
    want = one(metric="islem_yapan_musteri", chart="kpi")
    count = one(**sql(f"SELECT count(*) AS emir FROM {ORDERS} WHERE {RANGE}"))
    metric = one(metric="emir_sayisi", chart="kpi")
    assert want["rows"] and count["rows"] == [[metric["rows"][0][-1]]]
    assert count["previous"] == metric["previous"] and count["dated"]
    bar = one(**sql(f"SELECT channel kanal, count(*) n FROM {ORDERS} GROUP BY 1", "bar"))
    assert (bar["by"], bar["label"], bar["dated"]) == (["kanal"], "n", False)
    line = one(**sql(
        f"SELECT date_trunc('month', order_date) ay, side, sum(1.5) v FROM {ORDERS} "
        f"WHERE {RANGE} GROUP BY 1,2", "line"))
    assert line["columns"][0]["name"] == "period" and line["by"] == ["side"]
    assert all(len(r[0]) == 10 and isinstance(r[-1], float) for r in line["rows"])
    donut = one(**sql(f"SELECT symbol, count(*) n FROM {ORDERS} GROUP BY 1", "donut"))
    assert len(donut["rows"]) == studio.MAX_SERIES + 1 and donut["rows"][-1][0] == query.REST
    assert sum(r[-1] for r in donut["rows"]) == one(
        **sql(f"SELECT count(*) FROM {ORDERS}"))["rows"][0][0]
    assert one(**sql(f"SELECT * FROM {ORDERS}", "table"))["truncated"] in (True, False)


BAD = [
    ("DELETE FROM mart.araci_kurum_emir", "kpi"),
    ("SELECT 1; SELECT 2", "kpi"),
    ("SELECT * FROM read_csv('/etc/passwd')", "table"),
    ("SELECT payload FROM raw.customer", "table"),
    ("SELECT $yok", "kpi"),
    ("SELECT 'a'", "kpi"),
    ("SELECT 1, 2", "kpi"),
    ("SELECT * FROM (VALUES (1),(2))", "kpi"),
    ("SELECT 'a', 1", "line"),
    ("SELECT * FROM (VALUES (DATE '2026-01-01',1),(DATE '2026-01-01',2))", "line"),
    ("SELECT * FROM (VALUES (NULL::DATE,1))", "line"),
    ("SELECT DATE '2026-01-01', 'x', 1", "column"),
    ("SELECT 'a', -1", "donut"),
    ("  ", "kpi"),
]


def test_sql_cards_are_limited(env):
    run()
    for text, chart in BAD:
        assert "error" in compute(sql(text, chart))["cards"][0], text
    with pytest.raises(query.QueryError):
        studio.check(studio.Card(**sql("SELECT 1", by=["branch"])))
    with pytest.raises(query.QueryError):
        studio.check(studio.Card(metric="emir_sayisi", chart="kpi", sql="SELECT 1"))
    # Maskeleme açan kişiye göredir.
    text = "SELECT email FROM staging.customer ORDER BY customer_no LIMIT 1"
    masked = one(**sql(text, "table"))["rows"][0][0]
    clear = one(who=user(groups=["DataLake Compliance"]), **sql(text, "table"))["rows"][0][0]
    assert masked.endswith("***") and "@" in clear
    studio.run_audited(user(), studio.Definition(cards=[sql(text, "table")]), "taslak")
    seen = meta.rows("SELECT * FROM audit ORDER BY id DESC LIMIT 2")
    assert [r["action"] for r in seen] == ["report.run", "query.execute"]
    assert seen[1]["detail"] == text and seen[1]["target"] == "staging.customer"


def test_draft_is_validated(env, monkeypatch):
    run()
    metrics = studio.options(user())["metrics"]
    messy = {"days": 17, "cards": [
        {"metric": "yok", "chart": "kpi", "by": ""}, "bozuk", {"metric": None},
        {"metric": "islem_hacmi", "chart": "bar", "by": "uydurma"},
        {"metric": "gerceklesme_orani", "chart": "donut", "by": "branch"},
        {"metric": "gerceklesme_orani", "chart": "column", "by": "branch"},
        {"metric": "fon_getiri_30g", "chart": "kpi", "by": ""},
        {"metric": "aktif_musteri", "chart": "line", "by": ""},
        {"metric": "emir_sayisi", "chart": "kpi", "by": "branch"},
        {"metric": "emir_sayisi", "chart": "kpi", "by": ""},
    ]}
    out = draft.build(messy, metrics)
    assert (out["title"], out["days"], len(out["cards"])) == ("", 90, 6)
    assert out["cards"][0]["chart"] == "kpi"
    assert all("error" not in c for c in compute(*out["cards"])["cards"])
    # Her gösterge, tür ve kırılım bileşimi geçerli karta çevrilir.
    for m in metrics:
        for chart in draft.SIZES:
            for by in ("", "uydurma", *m["dims"]):
                studio.check(draft.fit({"chart": chart, "by": by}, m))
    for empty in ({}, {"cards": None}, {"cards": [{"metric": "yok"}]}):
        with pytest.raises(HTTPException) as e:
            draft.build(empty, metrics)
        assert e.value.status_code == 422

    # Açıkça istenen gösterge, kırılım ve dönem model ne derse desin uygulanır.
    ask = "şubelere göre işlem hacmi ve emir gerçekleşme oranı, son 6 ay"
    wrong = {"days": 30, "cards": [{"metric": "islem_hacmi", "chart": "bar", "by": "side"},
                                   {"metric": "belge_sayisi", "chart": "kpi", "by": ""},
                                   {"metric": "islem_hacmi", "chart": "kpi", "by": ""}]}
    out = draft.build(wrong, metrics, ask)
    assert (out["title"][0], out["days"]) == ("Ş", 180)
    assert [(c["metric"], c["chart"], c["by"]) for c in out["cards"]] == [
        ("islem_hacmi", "kpi", []), ("islem_hacmi", "bar", ["branch"]),
        ("gerceklesme_orani", "bar", ["branch"])]
    for text, days in (("son 45 gün", 90), ("bir yıl", 365), ("3 yıl", 0), ("12 haftalık", 90),
                       ("tüm zamanlar", 0), ("fonların 30 günlük getirisi", None), ("hacim", None)):
        assert draft.hints(text, metrics)["days"] == days, text
    assert set(draft.WORDS) == {m["name"] for m in metrics} | {"belge_sayisi", "islem_anomalisi"}
    for m in metrics:  # her göstergenin kendi adı tanınır
        assert m["name"] in draft.hints(m["label"], metrics)["metrics"] or (
            m["name"] == "bekleyen_onay"), m["label"]

    sent = {}

    def reply(request):
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": sent["answer"]}}
                              if "answer" in sent else {"message": {"content": "{bozuk"}})
    real = httpx.Client
    monkeypatch.setattr(config, "OLLAMA_URL", "http://ollama.test")
    monkeypatch.setattr(insights, "models", lambda: {"models": ["m"], "message": ""})
    monkeypatch.setattr(draft.httpx, "Client",
                        lambda **k: real(transport=httpx.MockTransport(reply)))
    with pytest.raises(HTTPException) as e:
        draft.create(user(), "şube hacmi", "m")
    assert e.value.status_code == 503
    prompt = sent["messages"][1]["content"]
    assert "islem_hacmi" in prompt and "M00001" not in prompt  # yalnız gösterge listesi
    with pytest.raises(HTTPException):
        draft.create(user(), "şube hacmi", "kurulu-degil")


@pytest.fixture
def mail(env, monkeypatch):
    """Sahip 5 raporu 3. grupla paylaşır; e-postalar kutuya düşer."""
    run()
    box, people = [], {
        "u": {"id": 5, "username": "u", "name": "u", "is_superuser": False, "group_ids": [3],
              "groups": ["DataLake Compliance"], "can_view_documents": True, "email": "u@test"},
    }
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(config, "SMTP_FROM", "lake@test")
    monkeypatch.setattr(config, "PUBLIC_URL", "http://lake.test")
    monkeypatch.setattr(dms, "user", people.get)
    monkeypatch.setattr(delivery, "_post", box.append)
    who = access.build_user(people["u"])
    cards = [
        {"metric": "emir_sayisi", "chart": "kpi", "title": "<b>Emir</b>"},
        sql("SELECT email FROM staging.customer ORDER BY customer_no LIMIT 30", "table"),
        sql("SELECT yok", "kpi"),
    ]
    rid = studio.save(who, studio.Report(title="Sabah\nraporu", cards=cards))["id"]
    return box, people, who, rid


def test_mail_goes_only_to_self_and_is_masked(mail, monkeypatch):
    box, people, who, rid = mail
    assert who.can("pii.read")
    assert delivery.send(who, rid) == "u@test"
    m = box[0]
    html = m.get_body(("html",)).get_content()
    text = m.get_body(("plain",)).get_content()
    assert (m["To"], m["Subject"]) == ("u@test", "Sabah raporu")
    assert "&lt;b&gt;Emir" in html and "<b>Emir" not in html
    assert "@example.com" not in html + text and "***" in text
    assert "devamı raporda" in text and f"http://lake.test/raporlarim?id={rid}" in text
    last = meta.one("SELECT * FROM audit ORDER BY id DESC LIMIT 1")
    assert (last["action"], last["outcome"], last["detail"]) == ("report.send", "ok", "u@test")

    people["u"]["email"] = ""
    for call in (lambda: delivery.send(who, rid),
                 lambda: delivery.schedule(who, rid, delivery.Plan(every="day", hour=9))):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 409
    monkeypatch.setattr(config, "SMTP_HOST", "")
    assert delivery.status(who, rid)["configured"] is False
    with pytest.raises(HTTPException) as e:
        delivery.send(who, rid)
    assert e.value.status_code == 503 and len(box) == 1


def test_following():
    at = datetime(2026, 12, 24, 7, 0, tzinfo=UTC)  # perşembe 10:00
    show = lambda every, hour: delivery.following(  # noqa: E731
        every, hour, at).strftime("%Y-%m-%d %H")
    assert show("day", 11) == "2026-12-24 11"
    assert show("day", 10) == "2026-12-25 10"  # tam saatinde bir sonrakine geçer
    assert show("week", 9) == "2026-12-28 09"
    assert show("month", 0) == "2027-01-01 00"


def test_scheduler_retries_and_never_doubles(mail, monkeypatch):
    box, people, who, rid = mail
    delivery.schedule(who, rid, delivery.Plan(every="day", hour=9))
    plan = lambda: meta.one("SELECT * FROM custom_report_schedule")  # noqa: E731
    due = datetime.fromisoformat(plan()["next_at"])
    assert delivery.tick(due - timedelta(minutes=1)) == 0
    assert delivery.tick(due) == 1 and delivery.tick(due) == 0 and len(box) == 1
    assert plan()["last_status"] == "ok"
    assert datetime.fromisoformat(plan()["next_at"]) == due + timedelta(days=1)

    # Sunucu hatasında üç deneme, sonra bir sonraki gün.
    def refuse(message):
        raise smtplib.SMTPServerDisconnected
    monkeypatch.setattr(delivery, "_post", refuse)
    at = due + timedelta(days=1)
    for n in (1, 2):
        assert delivery.tick(at) == 0
        assert (plan()["attempts"], plan()["last_status"]) == (n, "error")
        at += delivery.RETRY
        assert datetime.fromisoformat(plan()["next_at"]) == at
    delivery.tick(at)
    assert plan()["attempts"] == 0
    assert datetime.fromisoformat(plan()["next_at"]) == due + timedelta(days=2)

    # Erişimi kalkan kullanıcıya gönderilmez; yeniden de denenmez.
    monkeypatch.setattr(delivery, "_post", box.append)
    people["u"]["groups"] = []
    delivery.tick(due + timedelta(days=2))
    assert plan()["last_error"] == "Kullanıcının erişimi yok" and plan()["attempts"] == 0
    assert len(box) == 1
    delivery.cancel(who, rid)
    assert plan() is None


def test_shared_reader_schedule_ends_with_access(mail, monkeypatch):
    box, people, owner, rid = mail
    monkeypatch.setattr(dms, "groups", lambda: {3: "Satış"})
    people["r"] = {**people["u"], "id": 6, "username": "r", "email": "r@test",
                   "groups": ["DataLake Analyst"]}
    reader = access.build_user(people["r"])
    c = TestClient(main.app, base_url="http://localhost", raise_server_exceptions=False)
    monkeypatch.setitem(main.app.dependency_overrides, access.resolve, lambda: reader)
    path = f"/api/v1/custom-reports/{rid}"
    body = {"every": "week", "hour": 8}
    assert c.put(f"{path}/schedule", json=body).status_code == 404
    studio.share(owner, rid, [3])
    assert c.put(f"{path}/schedule", json={**body, "hour": 24}).status_code == 422
    assert c.put(f"{path}/schedule", json=body).json()["plan"]["every"] == "week"
    assert c.post(f"{path}/send").json() == {"email": "r@test"} and box[-1]["To"] == "r@test"
    studio.share(owner, rid, [])
    due = datetime.fromisoformat(
        meta.one("SELECT next_at FROM custom_report_schedule")["next_at"])
    assert delivery.tick(due) == 0 and len(box) == 1
    assert c.delete(f"{path}/schedule").json() == {"ok": True}
    studio.share(owner, rid, [3])
    c.put(f"{path}/schedule", json=body)
    studio.delete(owner, rid)
    assert meta.one("SELECT count(*) n FROM custom_report_schedule")["n"] == 0
