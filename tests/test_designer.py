"""Rapor tasarımcısı: sayfalar, tuval konumu ve ek görseller."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_lake import ADMIN
from test_lake import env  # noqa: F401
from test_lake import run
from test_lake import user

from app import access
from app import config
from app import delivery
from app import dms
from app import main
from app import query
from app import studio

BOX = {"x": 0, "y": 0, "w": 32, "h": 15}
PAGE = {"title": "Bir", "texts": [{"box": BOX, "text": "Başlık", "style": "title"}],
        "slicers": [{"box": BOX, "dim": "branch"}]}


def card(metric="islem_hacmi", chart="kpi", **more):
    return {"metric": metric, "chart": chart, "box": BOX, **more}


def one(**c):
    out = studio.run(user(**ADMIN), studio.Definition(pages=[PAGE], cards=[card(**c)]))["cards"][0]
    assert "error" not in out, (c, out)
    return out


def test_every_canvas_visual(env):
    run()
    seen = set()
    for m in studio.options(user())["metrics"]:
        for chart in m["canvas"]:
            dims = [*m["needs"], *(d for d in m["dims"] if d not in m["needs"])]
            by = dims[:{"vbar": 1, "treemap": 1, "matrix": 2}.get(chart, 0)]
            assert one(metric=m["name"], chart=chart, by=by)["rows"], (m["name"], chart)
            seen.add(chart)
    assert seen == set(studio.CANVAS)


def test_canvas_numbers(env):
    run()
    volume = one()["rows"][0][-1]
    for c in ({"chart": "area", "by": ["branch"]}, {"chart": "treemap", "by": ["symbol"], "limit": 5},
              {"chart": "matrix", "by": ["branch", "channel"]}):
        assert sum(r[-1] for r in one(**c)["rows"]) == pytest.approx(volume, abs=5), c
    tree = one(chart="treemap", by=["symbol"], limit=5)["rows"]
    assert len(tree) == 6 and tree[-1][0] == query.REST
    assert one(chart="vbar", by=["branch"])["rows"] == one(chart="bar", by=["branch"])["rows"]
    gauge, kpi = (one(metric="gerceklesme_orani", chart=c) for c in ("gauge", "kpi"))
    assert (gauge["rows"], gauge["previous"]) == (kpi["rows"], kpi["previous"])


def test_layout_is_validated(env):
    bad = [
        {"cards": [card(page=1)], "pages": [PAGE]},
        {"cards": [{**card(), "box": None}], "pages": [PAGE]},
        {"cards": [card(box={**BOX, "x": 40})], "pages": [PAGE]},
        {"cards": [card(box={**BOX, "h": 2})], "pages": [PAGE]},
        {"cards": [card()] * 13, "pages": [PAGE]},
        {"cards": [card()], "pages": [PAGE] * 9},
        {"cards": [card()], "pages": [{**PAGE, "slicers": [{"box": BOX, "dim": "status"}]}]},
        # Tuval kartı sayfasız raporda kullanılamaz.
        {"cards": [card()]},
        {"cards": [{"metric": "islem_hacmi", "chart": "vbar", "by": ["branch"]}]},
    ]
    for d in bad:
        with pytest.raises(ValidationError):
            studio.Definition(**d)
    pages = [PAGE] * 3
    assert studio.Definition(cards=[card(page=i % 3) for i in range(36)], pages=pages)
    run()
    for c in (card(chart="matrix", by=["branch"]), card(chart="vbar"), card(chart="gauge"),
              card("net_fon_girisi", "area"), card("aktif_musteri", "area"),
              card("sql", "treemap", sql="SELECT 'a', 1")):
        with pytest.raises(query.QueryError):
            studio.save(user(), studio.Report(title="x", cards=[c], pages=[PAGE]))


def test_pages_survive_save_share_copy_restore_export_and_mail(env, monkeypatch):
    run()
    monkeypatch.setattr(dms, "groups", lambda: {3: "Satış"})
    current = {"user": user(group_ids=[3])}
    c = TestClient(main.app, base_url="http://localhost", raise_server_exceptions=False)
    monkeypatch.setitem(main.app.dependency_overrides, access.resolve, lambda: current["user"])
    base = "/api/v1/custom-reports"
    body = {"title": "Tasarım", "pages": [PAGE, {"title": "İki"}], "filters": {"side": ["ALIS"]},
            "cards": [card(), card(chart="matrix", by=["branch", "side"], page=1),
                      card("gerceklesme_orani", "gauge", page=1)]}
    made = c.post(base, json=body)
    assert made.status_code == 201
    saved = made.json()
    path = f"{base}/{saved['id']}"
    assert [p["title"] for p in saved["pages"]] == ["Bir", "İki"]
    assert saved["cards"][1]["box"] == BOX and saved["cards"][1]["page"] == 1
    assert c.get(base).json()["items"][0]["pages"] == 2

    # Görüntüleme yalnız açık sayfanın kartlarını hesaplar.
    part = {"days": 90, "pages": saved["pages"], "cards": saved["cards"][1:], "filters": body["filters"]}
    out = c.post(f"{base}/run?report={saved['id']}", json=part).json()["cards"]
    assert {r[1] for r in out[0]["rows"]} == {"ALIS"}

    assert c.put(path, json={**body, "pages": [PAGE], "cards": [card()], "version": 1}).status_code == 200
    back = c.post(f"{path}/restore", json={"version": 1, "current": 2}).json()
    assert (back["pages"], back["cards"]) == (saved["pages"], saved["cards"])
    assert c.put(f"{path}/share", json={"groups": [3]}).status_code == 200
    export = {k: saved[k] for k in ("days", "cards", "filters", "pages")}
    assert c.post(f"{base}/export?report={saved['id']}", json=export).status_code == 200

    current["user"] = user(id=6, group_ids=[3])
    copied = c.post(f"{path}/copy").json()
    assert copied["pages"] == saved["pages"]

    box = []
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(config, "SMTP_FROM", "lake@test")
    monkeypatch.setattr(dms, "user", lambda name: {"email": "u@test"})
    monkeypatch.setattr(delivery, "_post", box.append)
    assert delivery.send(current["user"], copied["id"]) == "u@test" and len(box) == 1


def test_old_reports_open_without_pages(env):
    run()
    made = studio.save(user(), studio.Report(
        title="Eski", cards=[{"metric": "emir_sayisi", "chart": "kpi"}]))
    old = '{"days": 90, "cards": [{"metric": "emir_sayisi", "chart": "kpi"}]}'
    main.meta.conn().execute("UPDATE custom_report SET definition=? WHERE id=?", (old, made["id"]))
    assert studio.load(user(), made["id"])["pages"] == []
    assert studio.listing(user())["items"][0]["pages"] == 0
    assert studio.copy(user(), made["id"])["pages"] == []
