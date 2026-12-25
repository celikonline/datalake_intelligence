import json

import pytest
from fastapi.testclient import TestClient
from test_lake import ADMIN
from test_lake import env  # noqa: F401
from test_lake import rows_of
from test_lake import run
from test_lake import scalar
from test_lake import user

from app import access
from app import config
from app import dms
from app import main
from app import meta
from app import query
from app import reports
from app import studio


def compute(*cards, days=90, who=None):
    return studio.run(who or user(), studio.Definition(days=days, cards=list(cards)))


def one(days=90, who=None, **card):
    out = compute(card, days=days, who=who)["cards"][0]
    assert "error" not in out, out
    return out


def total(out):
    return sum(r[-1] or 0 for r in out["rows"])


def test_every_metric_chart_and_dimension(env):
    run()
    items = studio.options(user())["metrics"]
    assert len(items) >= 14 and "hacim_tahmini" not in [m["name"] for m in items]
    cards = []
    for m in items:
        for chart in m["charts"]:
            by = m["needs"][:1] or m["dims"][:1]
            if chart == "kpi":
                if m["needs"]:
                    continue
                by = []
            elif chart == "column" and not m["stack"]:
                by = []
            cards.append({"metric": m["name"], "chart": chart, "by": by})
        cards += [{"metric": m["name"], "chart": "table", "by": [d]} for d in m["dims"]
                  if not m["needs"] or d in m["needs"]]
    for days in (30, 0):
        for i in range(0, len(cards), studio.MAX_CARDS):
            part = cards[i:i + studio.MAX_CARDS]
            out = compute(*part, days=days, who=user(**ADMIN))
            json.dumps(out, allow_nan=False)
            for c, r in zip(part, out["cards"], strict=True):
                assert "error" not in r, (c, r)
                assert r["rows"], c


def test_numbers_match_builtin_reports(env):
    run()
    exec_ = reports.build(user(), "yonetim", 90)["data"]
    kpi = rows_of(exec_["kpi"])[0]
    pys = rows_of(reports.build(user(), "pys", 90)["data"]["kpi"])[0]
    for metric, now, before in (
        ("islem_hacmi", kpi["volume"], kpi["volume_prev"]),
        ("islem_yapan_musteri", kpi["traders"], kpi["traders_prev"]),
        ("gerceklesme_orani", kpi["fill_rate"], kpi["fill_rate_prev"]),
        ("fon_buyuklugu", kpi["aum"], kpi["aum_prev"]),
        ("fon_yatirimcisi", kpi["investors"], kpi["investors_prev"]),
        ("net_fon_girisi", pys["net_flow"], pys["net_flow_prev"]),
    ):
        out = one(metric=metric, chart="kpi")
        assert out["rows"][0][-1] == pytest.approx(now, abs=0.01), metric
        assert out["previous"] == pytest.approx(before, abs=0.01), metric
    # Büyüklük dilim içinde toplanmaz: her haftanın son değeri alınır.
    weekly = {}
    for r in rows_of(exec_["aum"]):
        weekly[r["valuation_date"]] = weekly.get(r["valuation_date"], 0) + r["total_value"]
    out = one(metric="fon_buyuklugu", chart="line")
    assert [r[-1] for r in out["rows"]] == pytest.approx(list(weekly.values()), abs=0.02)
    assert one(metric="islem_hacmi", chart="kpi", days=0)["previous"] is None


def test_breakdowns_keep_the_total(env):
    run()
    volume = one(metric="islem_hacmi", chart="kpi")["rows"][0][-1]
    for card in (
        {"chart": "line"}, {"chart": "column", "by": ["branch"]},
        {"chart": "column", "by": ["symbol"]}, {"chart": "donut", "by": ["symbol"]},
        {"chart": "table", "by": ["segment", "channel"], "grain": "month"},
    ):
        assert total(one(metric="islem_hacmi", **card)) == pytest.approx(volume, abs=5), card
    donut = one(metric="islem_hacmi", chart="donut", by=["symbol"])
    assert donut["rows"][-1][0] == query.REST and len(donut["rows"]) == studio.MAX_SERIES + 1
    assert donut["groups"] > len(donut["rows"])
    bar = one(metric="islem_hacmi", chart="bar", by=["symbol"], limit=5)
    assert len(bar["rows"]) == 5 and bar["groups"] == donut["groups"]
    named = one(metric="islem_hacmi", chart="bar", by=["symbol"], limit=5, sort="label")
    assert sorted(r[0] for r in bar["rows"]) == [r[0] for r in named["rows"]]
    # Kalanlar satırında tekil müşteri yeniden sayılır, grup sayıları toplanmaz.
    lines = one(metric="islem_yapan_musteri", chart="line", by=["symbol"])
    everyone = one(metric="islem_yapan_musteri", chart="line")
    most = {r[0]: r[-1] for r in everyone["rows"]}
    assert all(r[-1] <= most[r[0]] for r in lines["rows"])


def test_filters_and_currency(env):
    run()
    by = dict(one(metric="emir_sayisi", chart="bar", by=["channel"])["rows"])
    picked = one(metric="emir_sayisi", chart="kpi", filters={"channel": ["Web", "Telefon"]})
    assert picked["rows"][0][-1] == by["Web"] + by["Telefon"]
    usd = one(metric="islem_hacmi", chart="kpi", currency="USD")
    direct = scalar("SELECT sum(quantity*price)::DOUBLE FROM staging.\"order\" "
                    "WHERE status='GERCEKLESTI' AND currency='USD'")
    assert usd["currency"] == "USD"
    assert one(metric="islem_hacmi", chart="kpi", currency="USD", days=0)["rows"][0][-1] == (
        pytest.approx(direct, abs=1))
    evil = "x') OR 1=1 --"
    assert one(metric="emir_sayisi", chart="kpi", filters={"channel": [evil]})["rows"][0][-1] == 0
    assert studio.values(user(), "islem_hacmi", "currency")["values"] == ["TRY", "USD"]
    assert "Web" in studio.values(user(), "emir_sayisi", "channel")["values"]


INVALID = [
    {"metric": "yok", "chart": "kpi"},
    {"metric": "hacim_tahmini", "chart": "kpi"},
    {"metric": "islem_hacmi", "chart": "bar"},
    {"metric": "islem_hacmi", "chart": "kpi", "by": ["branch"]},
    {"metric": "islem_hacmi", "chart": "bar", "by": ["customer_no"]},
    {"metric": "islem_hacmi", "chart": "bar", "by": ["currency"]},
    {"metric": "islem_hacmi", "chart": "kpi", "filters": {"1=1 --": ["x"]}},
    {"metric": "gerceklesme_orani", "chart": "donut", "by": ["branch"]},
    {"metric": "gerceklesme_orani", "chart": "column", "by": ["branch"]},
    {"metric": "net_fon_girisi", "chart": "donut", "by": ["fund_name"]},
    {"metric": "fon_getiri_30g", "chart": "kpi"},
    {"metric": "aktif_musteri", "chart": "line"},
]


def test_invalid_cards_are_refused(env):
    run()
    for card in INVALID:
        out = compute(card, {"metric": "emir_sayisi", "chart": "kpi"})["cards"]
        assert "error" in out[0] and "error" not in out[1], card
        with pytest.raises(query.QueryError):
            studio.save(user(), studio.Report(title="x", cards=[card]))
    assert not studio.listing(user())["items"]


def test_too_many_points_are_never_cut_silently(env, monkeypatch):
    run()
    monkeypatch.setattr(config, "QUERY_MAX_ROWS", 20)
    card = {"metric": "islem_hacmi", "chart": "line", "grain": "day"}
    assert "zaman dilimi" in compute(card)["cards"][0]["error"]
    assert one(metric="islem_hacmi", chart="table", by=["symbol"], grain="day")["truncated"]


def test_document_permissions_apply(env):
    run()
    card = {"metric": "belge_sayisi", "chart": "kpi"}
    assert one(**card)["rows"][0][-1] == 1
    assert one(**card, who=user(**ADMIN))["rows"][0][-1] == 2
    assert one(**card, who=user(can_view_documents=False))["rows"][0][-1] == 0


def test_without_publication(env):
    out = compute({"metric": "islem_hacmi", "chart": "kpi"}, {"metric": "aktif_musteri", "chart": "kpi"})
    assert out["period"] is None and all(c["error"] for c in out["cards"])
    assert studio.options(user())["metrics"] == []


def test_saved_reports_are_private_versioned_and_audited(env, monkeypatch):
    run()
    c = TestClient(main.app, base_url="http://localhost", raise_server_exceptions=False)
    current = {"user": user()}
    monkeypatch.setitem(main.app.dependency_overrides, access.resolve, lambda: current["user"])
    base = "/api/v1/custom-reports"
    body = {"title": " Şube hacmi ", "days": 180,
            "cards": [{"metric": "islem_hacmi", "chart": "bar", "by": ["branch"]}]}

    def last():
        return meta.one("SELECT * FROM audit ORDER BY id DESC LIMIT 1")

    made = c.post(base, json=body)
    assert made.status_code == 201
    saved = made.json()
    path = f"{base}/{saved['id']}"
    assert (saved["title"], saved["version"], saved["days"]) == ("Şube hacmi", 1, 180)
    assert (last()["action"], last()["target"]) == ("report.save", saved["id"])
    assert c.get(path).json() == saved
    assert c.get(base).json()["items"][0]["cards"] == 1

    data = {k: saved[k] for k in ("days", "cards")}
    out = c.post(f"{base}/run?report={saved['id']}", json=data)
    assert out.status_code == 200 and out.json()["cards"][0]["rows"]
    assert (last()["action"], last()["target"]) == ("report.run", saved["id"])
    assert "islem_hacmi" in last()["detail"]

    assert c.put(path, json={**body, "title": "Yeni", "version": 1}).json()["version"] == 2
    assert c.put(path, json={**body, "version": 1}).status_code == 409
    assert c.get(path).json()["title"] == "Yeni"

    # Yönetici dahil başkası göremez, değiştiremez, silemez.
    current["user"] = user(id=9, **ADMIN)
    assert c.get(base).json()["items"] == []
    assert c.get(path).status_code == c.delete(path).status_code == 404
    assert c.put(path, json={**body, "version": 2}).status_code == 404
    assert c.post(f"{base}/run?report={saved['id']}", json=data).status_code == 404
    current["user"] = access.SERVICE
    assert c.get(base).status_code == 403

    current["user"] = user()
    assert c.post(base, json={**body, "title": "  "}).status_code == 422
    assert c.post(base, json={**body, "cards": body["cards"] * 13}).status_code == 422
    monkeypatch.setattr(studio, "MAX_REPORTS", 1)
    assert c.post(base, json=body).status_code == 409

    # İz yazılamazsa ne kayıt oluşur ne veri döner.
    with monkeypatch.context() as broken:
        def fail(*a, **k):
            raise OSError("disk dolu")
        broken.setattr(meta, "audit", fail)
        assert c.post(f"{base}/run", json=data).status_code == 500
        assert c.delete(path).status_code == 500
    assert c.get(path).status_code == 200
    assert c.delete(path).json() == {"ok": True}
    assert c.get(path).status_code == 404 and last()["action"] == "report.delete"


def test_templates_compute(env):
    assert studio.templates(user()) == []  # yayın yokken şablon da yok
    run()
    items = studio.templates(user())
    assert {t["key"] for t in items} == set(studio.TEMPLATES)
    for t in items:
        studio._definition(studio.Report(title=t["title"], days=t["days"], cards=t["cards"]))
        for c, r in zip(t["cards"], compute(*t["cards"], days=t["days"])["cards"], strict=True):
            assert "error" not in r, (t["key"], c, r)
    found = studio.values(user(), "risk_olayi", "status")["values"]
    assert "ACIK" in found


@pytest.fixture
def shared(env, monkeypatch):
    """Sahip 5 (grup 3), okur 6 (grup 3), yabancı 7 (grup 4)."""
    monkeypatch.setattr(dms, "groups", lambda: {3: "Satış", 4: "Risk"})
    owner = user(name="Sahip", group_ids=[3])
    card = {"metric": "emir_sayisi", "chart": "kpi"}
    made = studio.save(owner, studio.Report(title="İlk", cards=[card]))
    return owner, user(id=6, group_ids=[3]), user(id=7, group_ids=[4]), made["id"], card


def status(call, *args):
    with pytest.raises(main.HTTPException) as e:
        call(*args)
    return e.value.status_code


def test_sharing_is_read_only_and_revocable(shared):
    owner, reader, stranger, rid, card = shared
    body = studio.Report(title="Ele geçirildi", cards=[card], version=1)
    assert status(studio.load, reader, rid) == 404
    assert [g["id"] for g in studio.groups(owner)] == [3]
    assert [g["id"] for g in studio.groups(user(**ADMIN))] == [4, 3]
    assert status(studio.share, owner, rid, [3, 4]) == 403
    assert status(studio.share, reader, rid, [3]) == 404

    assert studio.share(owner, rid, [3])["groups"] == [3]
    last = meta.one("SELECT * FROM audit ORDER BY id DESC LIMIT 1")
    assert last["action"] == "report.share" and "Satış" in last["detail"]
    seen = studio.load(reader, rid)
    assert (seen["owned"], seen["owner"], seen["groups"]) == (False, "Sahip", [])
    assert [r["owner"] for r in studio.listing(reader)["shared"]] == ["Sahip"]
    assert studio.listing(reader)["items"] == studio.listing(owner)["shared"] == []
    assert studio.listing(owner)["items"][0]["groups"] == 1

    for who in (reader, stranger):
        assert status(studio.save, who, body, rid) == 404
        assert status(studio.delete, who, rid) == status(studio.versions, who, rid) == 404
        assert status(studio.version, who, rid, 1) == 404
        assert status(studio.restore, who, rid, studio.Restore(version=1, current=1)) == 404
    assert status(studio.load, stranger, rid) == status(studio.copy, stranger, rid) == 404
    assert studio.listing(stranger) == {"items": [], "shared": []}
    assert studio.listing(user(id=8))["shared"] == []  # hiç grubu yok

    # Kopya kişiseldir; kaynağın paylaşımı kapansa da kalır.
    mine = studio.copy(reader, rid)
    assert (mine["owned"], mine["title"], mine["groups"]) == (True, "İlk (kopya)", [])
    # Ayrılınan gruptaki paylaşım korunur, kaldırılabilir, yeniden eklenemez.
    left = user(name="Sahip", group_ids=[])
    assert studio.share(left, rid, [3])["groups"] == [3]
    assert studio.share(left, rid, [])["groups"] == []
    assert status(studio.share, left, rid, [3]) == 403
    assert status(studio.load, reader, rid) == 404
    assert studio.load(reader, mine["id"])["title"] == "İlk (kopya)"


def test_versions_restore_and_delete(shared, monkeypatch):
    owner, _, _, rid, card = shared
    save = lambda title, v: studio.save(  # noqa: E731
        owner, studio.Report(title=title, days=30, cards=[card, card], version=v), rid)
    assert studio.versions(owner, rid) == []
    save("İkinci", 1)
    assert status(save, "Geç kalan", 1) == 409
    assert [(v["version"], v["title"], v["cards"]) for v in studio.versions(owner, rid)] == [
        (1, "İlk", 1)]
    assert studio.version(owner, rid, 1)["days"] == 90
    assert status(studio.version, owner, rid, 9) == 404
    assert status(studio.restore, owner, rid, studio.Restore(version=1, current=1)) == 409

    now = studio.restore(owner, rid, studio.Restore(version=1, current=2))
    assert (now["title"], now["version"], now["days"], len(now["cards"])) == ("İlk", 3, 90, 1)
    assert [v["title"] for v in studio.versions(owner, rid)] == ["İkinci", "İlk"]
    assert "sürüm 1" in meta.one("SELECT * FROM audit ORDER BY id DESC LIMIT 1")["detail"]

    monkeypatch.setattr(studio, "MAX_VERSIONS", 2)
    save("Dört", 3)
    assert [v["version"] for v in studio.versions(owner, rid)] == [3, 2]
    studio.share(owner, rid, [3])
    studio.delete(owner, rid)
    for name in ("custom_report", "custom_report_share", "custom_report_version"):
        assert meta.one(f"SELECT count(*) n FROM {name}")["n"] == 0


def test_sharing_endpoints(shared, monkeypatch):
    owner, reader, _, rid, card = shared
    run()
    c = TestClient(main.app, base_url="http://localhost", raise_server_exceptions=False)
    current = {"user": owner}
    monkeypatch.setitem(main.app.dependency_overrides, access.resolve, lambda: current["user"])
    base = "/api/v1/custom-reports"
    assert c.get(f"{base}/groups").json()["items"] == [{"id": 3, "name": "Satış"}]
    assert len(c.get(f"{base}/templates").json()["items"]) == len(studio.TEMPLATES)
    assert c.put(f"{base}/{rid}/share", json={"groups": [3]}).status_code == 200
    body = {"title": "V2", "cards": [card], "version": 1}
    assert c.put(f"{base}/{rid}", json=body).status_code == 200
    assert c.get(f"{base}/{rid}/versions").json()["items"][0]["title"] == "İlk"
    assert c.get(f"{base}/{rid}/versions/1").json()["title"] == "İlk"
    back = c.post(f"{base}/{rid}/restore", json={"version": 1, "current": 2})
    assert back.json()["version"] == 3

    current["user"] = reader
    assert c.get(f"{base}/{rid}").json()["owned"] is False
    assert c.post(f"{base}/run?report={rid}", json={"cards": [card]}).status_code == 200
    assert c.post(f"{base}/{rid}/copy").status_code == 201

    def down():
        raise dms.DmsError("DMS'e erişilemedi")
    monkeypatch.setattr(dms, "groups", down)
    assert c.get(f"{base}/groups").status_code == 503
    assert c.get(base).status_code == 200  # liste DMS'e bağlı değildir
