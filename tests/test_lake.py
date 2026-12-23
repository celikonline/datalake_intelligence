import hashlib
import hmac
import json
import time
from datetime import UTC
from datetime import datetime
from datetime import timedelta

import pytest

from app import access
from app import bi
from app import config
from app import demo
from app import dms
from app import infina
from app import ingest
from app import insights
from app import lake
from app import meta
from app import pipeline
from app import query
from app import reports


def doc(i, **over):
    return {
        "document_id": str(i), "title": f"Belge {i}", "document_class": "SOZLESME",
        "document_type": "Sözleşme", "customer_no": "M00001", "version_id": i,
        "version_count": 1, "owner_id": None, "view_users": [], "view_groups": [],
        "tags": ["a"], "created": "2026-12-01", **over,
    }


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DEMO", True)
    monkeypatch.setattr(config, "DMS_URL", "http://dms.test")
    lake._sql_catalog.cache_clear()
    lake._cache.clear()
    meta.init()
    docs = {"document": [doc(1), doc(2, owner_id=7, title="Gizli")], "approval": [
        {"approval_no": "ONY-2", "document_id": "2", "approval_status": "BEKLIYOR"},
    ]}
    monkeypatch.setattr(dms, "fetch", lambda known=(): docs)
    yield docs
    lake._sql_catalog.cache_clear()


def run():
    rid = pipeline.start("test", "t", wait=True)
    r = meta.one("SELECT * FROM runs WHERE id=?", (rid,))
    return r, json.loads(r["stats"])


def user(**over):
    info = {"id": 5, "username": "u", "name": "u", "is_superuser": False, "group_ids": [],
            "groups": ["DataLake Analyst"], "can_view_documents": True, **over}
    return access.build_user(info)


ADMIN = {"is_superuser": True, "groups": []}


def scalar(sql, u=None):
    return query.run(u or user(**ADMIN), sql)["rows"][0][0]


def test_full_pipeline_and_idempotency(env):
    r, stats = run()
    assert (r["status"], r["error"]) == ("success", None)
    assert stats["publish"]["tables"] > 40
    before = meta.rows("SELECT name,snapshot_id FROM publication ORDER BY name")
    r2, stats2 = run()
    assert r2["events"] == 0 and stats2["publish"] is None
    assert meta.rows("SELECT name,snapshot_id FROM publication ORDER BY name") == before


def test_cdc_update_permission_delete_restore(env):
    run()
    env["document"][0]["title"] = "Yeni ad"
    r, stats = run()
    assert stats["sources"]["dms"]["document"]["U"] == 1
    assert scalar("SELECT count(*) FROM vault.sat_document_version WHERE document_id='1'") == 2

    # modified değişmeden gelen yetki kısıtı da yakalanır.
    assert scalar("SELECT count(*) FROM staging.document", user()) == 1
    env["document"][0]["owner_id"] = 7
    run()
    assert scalar("SELECT count(*) FROM staging.document", user()) == 0

    removed = env["document"].pop(0)
    _, stats = run()
    assert stats["sources"]["dms"]["document"]["D"] == 1
    assert scalar("SELECT count(*) FROM staging.document WHERE document_id='1'") == 0
    assert scalar(
        "SELECT count(*) FROM vault.sat_document_version WHERE document_id='1' AND is_deleted"
    ) == 1
    assert scalar(
        "SELECT count(*) FROM vault.link_customer_document WHERE document_id='1' AND is_deleted"
    ) == 1
    env["document"].append(removed)
    run()
    assert scalar("SELECT count(*) FROM staging.document WHERE document_id='1'") == 1


def test_document_row_permissions_everywhere(env):
    run()
    tables = [
        n for n in query.visible_tables(user())
        if any(c["name"] == "document_id" for c in query.schema_of(n))
    ]
    assert {"staging.approval", "vault.hub_document", "vault.link_document_approval",
            "mart.uyum_belge_onay"} <= set(tables)
    for t in tables:
        assert scalar(f"SELECT count(*) FROM {t} WHERE document_id='2'", user()) == 0, t
        assert scalar(f"SELECT count(*) FROM {t} WHERE document_id='2'") > 0, t
        assert scalar(f"SELECT count(*) FROM {t} WHERE document_id='2'", user(id=7)) > 0, t
        assert scalar(f"SELECT count(*) FROM {t}", user(can_view_documents=False)) == 0, t
    env["document"][1]["view_groups"] = [3]
    run()
    assert scalar("SELECT count(*) FROM staging.document", user(group_ids=[3])) == 2


def test_masking_and_raw_access(env):
    run()
    sql = "SELECT identity_no, email, full_name FROM staging.customer WHERE customer_no='M00001'"
    masked = query.run(user(), sql)["rows"][0]
    clear = query.run(user(groups=["DataLake Compliance"]), sql)["rows"][0]
    assert masked[0].startswith("*******") and "@" not in masked[1] and "***" in masked[2]
    assert clear[1] == "musteri1@example.com"
    for groups in (["DataLake Analyst"], ["DataLake Admin"]):
        with pytest.raises(query.QueryError):
            query.run(user(groups=groups), "SELECT * FROM raw.customer")
    assert user(groups=["Baska"]) is None


@pytest.mark.parametrize("sql", [
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM read_text('/data/meta.db')",
    "SELECT * FROM '/etc/passwd'",
    "COPY (SELECT 1) TO '/tmp/x'",
    "SELECT 1; SELECT 2",
    "DROP TABLE staging.customer",
    "ATTACH '/data/meta.db' AS m",
    "SET enable_external_access=true",
    "INSTALL httpfs",
    "SELECT * FROM staging.yok",
    "SELECT 1) UNION SELECT (2",
])
def test_query_sandbox(env, sql):
    run()
    with pytest.raises(query.QueryError):
        query.run(user(**ADMIN), sql)


def test_query_cte_limit_timeout(env, monkeypatch):
    run()
    assert scalar("WITH c AS (SELECT * FROM staging.customer) SELECT count(*) FROM c") > 0
    monkeypatch.setattr(config, "QUERY_MAX_ROWS", 5)
    out = query.run(user(), "SELECT * FROM staging.customer -- yorum")
    assert len(out["rows"]) == 5 and out["truncated"]
    monkeypatch.setattr(config, "QUERY_TIMEOUT", 1)
    with pytest.raises(query.QueryError, match="sınırını"):
        query.run(user(), "SELECT count(*) FROM range(100000000000) a, range(1000) b")


def test_quality_and_quarantine(env):
    run()
    bad = {(r["entity"], r["key"]): r["reason"]
           for r in meta.rows("SELECT * FROM quarantine")}
    assert bad[("customer", "M00017")] == "izinli_deger:risk_profile"
    assert "pozitif:quantity" in [v for (e, _), v in bad.items() if e == "order"]
    assert bad[("transaction", "N000009")] == "tip:amount"
    assert scalar("SELECT count(*) FROM staging.\"order\" WHERE quantity<=0") == 0
    orphan = meta.one("SELECT failed FROM quality WHERE entity='account' AND rule='referans'")
    assert orphan["failed"] == 2  # bilinmeyen M99999 ve reddedilen M00017


def test_marts_reconcile_with_source(env):
    run()
    a = scalar("SELECT sum(filled_volume) FROM mart.araci_kurum_islem WHERE currency='TRY'")
    b = scalar("SELECT sum(quantity*price)::DECIMAL(24,2) FROM staging.\"order\" "
               "WHERE status='GERCEKLESTI' AND currency='TRY'")
    assert abs(float(a) - float(b)) < 1
    kinds = {r[0] for r in query.run(
        user(), "SELECT DISTINCT reconciliation_status FROM mart.araci_kurum_mutabakat")["rows"]}
    assert kinds == {"EKSIK", "FARK"}
    weights = query.run(user(), "SELECT sum(weight_pct) FROM mart.pys_portfoy_dagilim "
                                "GROUP BY portfolio_code")["rows"]
    assert all(abs(float(w[0]) - 100) < 0.01 for w in weights)


def test_failed_run_keeps_last_publication(env, monkeypatch):
    run()
    before = scalar("SELECT count(*) FROM staging.document")
    env["document"].append(doc(3))
    real, calls = lake.write, []

    def broken(name, data, *, append=False):
        if not append:
            calls.append(name)
            if len(calls) > 5:
                raise OSError("disk dolu")
        return real(name, data, append=append)

    monkeypatch.setattr(lake, "write", broken)
    r, _ = run()
    assert r["status"] == "failed"
    assert scalar("SELECT count(*) FROM staging.document") == before
    monkeypatch.setattr(lake, "write", real)
    r, _ = run()  # yeni olay yok ama bekleyen yayın tamamlanır
    assert r["status"] == "success"
    assert scalar("SELECT count(*) FROM staging.document") == before + 1


def test_source_failure_is_partial_and_never_deletes(env, monkeypatch):
    run()

    def down(known=()):
        raise dms.DmsError("DMS'e erişilemedi")

    monkeypatch.setattr(dms, "fetch", down)
    r, _ = run()
    assert r["status"] == "partial" and "DMS" in r["error"]
    assert scalar("SELECT count(*) FROM staging.document") == 2


def test_disabling_demo_removes_synthetic_rows(env, monkeypatch):
    run()
    monkeypatch.setattr(config, "DEMO", False)
    r, _ = run()
    assert r["status"] == "success"
    assert scalar("SELECT count(*) FROM staging.customer") == 0
    assert scalar("SELECT count(*) FROM staging.document") == 2


def env_event(eid, op="insert", at=None, **payload):
    return {"source": "trade", "entity": "order", "operation": op, "eventId": eid,
            "tenant": "default", "schemaVersion": 1,
            "occurredAt": (at or datetime.now(UTC)).isoformat(),
            "payload": {"order_no": "X1", "account_no": "H00001-1", "symbol": "DMOA",
                        "side": "ALIS", "quantity": 1, "price": "2.5", "currency": "TRY",
                        "order_date": "2026-12-01", "status": "ACIK", **payload}}


def test_push_events(env):
    now = datetime.now(UTC)
    late = env_event("e0", at=now - timedelta(hours=1), status="IPTAL")
    out = ingest.push("trade", [
        env_event("e1", at=now), env_event("e1", at=now), late,
        env_event("e2", entity="x") | {"entity": "customer"},
        {**env_event("e3"), "tenant": "baska"}, "bozuk",
        {**env_event("e4"), "occurredAt": "2026-12-01T10:00:00"},
    ], ["order"])
    assert out == {"accepted": 2, "duplicate": 1, "rejected": 4}
    assert ingest.push("trade", [env_event("e1", at=now)], ["order"])["duplicate"] == 1
    pipeline.start("event", "t", only="-", wait=True)
    # Geç gelen eski olay güncel durumu ezmez.
    assert scalar("SELECT status FROM staging.\"order\" WHERE order_no='X1'") == "ACIK"
    ingest.push("trade", [env_event("e5", "delete", now + timedelta(seconds=1))], ["order"])
    pipeline.start("event", "t", only="-", wait=True)
    assert scalar("SELECT count(*) FROM staging.\"order\" WHERE order_no='X1'") == 0


def test_event_signature(env, monkeypatch):
    monkeypatch.setenv("TRADE_EVENT_SECRET", "test-secret")
    real = infina.sources()
    real["trade"]["mode"] = "push"
    monkeypatch.setattr(infina, "sources", lambda: real)
    body, ts = b'{"events":[]}', str(int(time.time()))

    def sign(t, b=body):
        return "sha256=" + hmac.new(b"test-secret", t.encode() + b"." + b, hashlib.sha256).hexdigest()

    assert infina.verify("trade", ts, sign(ts), body)
    assert infina.verify("trade", ts, sign(ts), body + b" ") is None
    old = str(int(time.time()) - 900)
    assert infina.verify("trade", old, sign(old), body) is None
    assert infina.verify("bulletin", ts, sign(ts), body) is None


def test_file_source(env, tmp_path, monkeypatch):
    folder = tmp_path / "inbox" / "trade"
    folder.mkdir(parents=True)
    head = "order_no,account_no,symbol,side,quantity,price,currency,order_date,status\n"
    (folder / "order.csv").write_text(
        head + "F1,H00001-1,DMOA,B,10,3.25,TRY,2026-12-01,ACIK\n", encoding="utf-8")
    cfg = {"mode": "file", "entities": ["order"],
           "file": {"entities": {"order": {"values": {"side": {"B": "ALIS"}}}}}}
    assert infina.sync("trade", cfg, "r1")["order"]["I"] == 1
    (folder / "order.csv").write_text(head, encoding="utf-8")
    with pytest.raises(infina.SourceError, match="boş liste"):
        infina.sync("trade", cfg, "r2")


def test_rest_mapping(env, monkeypatch):
    import httpx

    pages = {"1": [{"id": 1, "acc": {"no": "H1"}, "px": 1.10}], "2": []}

    def handler(request):
        assert request.headers["authorization"] == "Bearer s"
        return httpx.Response(200, json={"data": {"items": pages[request.url.params["page"]]}})

    real = httpx.Client
    monkeypatch.setattr(infina.httpx, "Client",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setenv("U", "http://infina.test")
    monkeypatch.setenv("S", "s")
    rows, complete = infina._rest({"rest": {
        "base_url_env": "U", "auth": {"type": "bearer", "secret_env": "S"},
        "entities": {"order": {"path": "/o", "items": "data.items", "page_param": "page",
                               "complete": True,
                               "map": {"order_no": "id", "account_no": "acc.no", "price": "px"}}},
    }}, "order")
    assert rows == [{"order_no": 1, "account_no": "H1", "price": "1.1"}] and complete


def test_table_page_search_sort(env):
    run()
    assert query.table_page(user(**ADMIN), "raw.customer", page=9, size=100)["total"] == demo.CUSTOMERS
    out = query.table_page(user(**ADMIN), "staging.fund", q="PIYASASI", sort="-fund_code")
    assert out["total"] == 1 and "Para Piyasası" in str(out["items"])
    out = query.table_page(user(), "staging.customer", page=2, size=10, sort="customer_no")
    assert len(out["items"]) == 10 and out["total"] == demo.CUSTOMERS - 1
    with pytest.raises(query.QueryError):
        query.table_page(user(), "staging.fund", sort='x"; DROP')


def publish_ml():
    pipeline.publish_ml(
        [{"transaction_no": "T1", "account_no": "H1", "transaction_date": "2026-12-01", "amount": "5.25",
          "currency": "TRY", "anomaly_score": 0.2, "reason": "Yüksek tutar", "model_version": 1}],
        [{"forecast_date": "2026-12-24", "volume": "10.00", "kind": "TAHMIN", "currency": "TRY", "model_version": 1}],
    )


def test_all_metrics_and_insights(env, monkeypatch):
    run()
    publish_ml()
    for m in query.METRICS.values():
        assert query.metric(user(**ADMIN), m.name, list(m.dims))["rows"], m.name
    out = insights.ask(user(), "Veri kalitesi en düşük üç dataset hangisi?", None)
    assert out["status"] == "evidence_only" and out["evidence"][0]["source"] == "quality"
    assert insights.ask(user(), "bugün hava nasıl", None)["status"] == "no_evidence"
    assert insights.ask(user(), "kalite", "yok:1b")["status"] == "model_unavailable"

def test_local_model_answer_and_citation_check(env, monkeypatch):
    import httpx

    run()
    reply = {"text": "En düşük puan hesaplarda [K1]."}
    sent = {}

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "m:1b"}, {"name": "embed:1"}]})
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"model": "m:1b", "message": {"content": reply["text"]}})

    real = httpx.Client
    monkeypatch.setattr(insights.httpx, "Client",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(config, "OLLAMA_URL", "http://ollama.test")
    assert insights.models()["models"] == ["m:1b"]
    out = insights.ask(user(), "Veri kalitesi nasıl?", "m:1b")
    assert out["status"] == "answered" and out["citations_valid"] and out["model"] == "m:1b"
    assert "KANIT" in sent["messages"][1]["content"]
    reply["text"] = "Uydurma [K9]."
    assert not insights.ask(user(), "Veri kalitesi nasıl?", "m:1b")["citations_valid"]


def test_reports(env):
    run()
    for name, spec in reports.REPORTS.items():
        for days in reports.PERIODS:
            out = reports.build(user(), name, days)
            assert set(out["data"]) == set(spec.queries)
            for key, d in out["data"].items():
                assert 0 < len(d["rows"]) < config.QUERY_MAX_ROWS, (name, days, key)
    with pytest.raises(query.QueryError):
        reports.build(user(), "yonetim", 7)

    def table(out, key):
        d = out["data"][key]
        return [dict(zip([c["name"] for c in d["columns"]], r, strict=True)) for r in d["rows"]]

    out = reports.build(user(), "yonetim", 90)
    volume = table(out, "kpi")[0]["volume"]
    # Aynı hacim üç ayrı kırılımda da aynı toplamı vermeli.
    for key in ("hacim", "akis"):
        assert sum(r["filled_volume"] for r in table(out, key)) == pytest.approx(volume)
    s, e = out["period"]["start"], out["period"]["end"]
    direct = scalar("SELECT sum(quantity*price) FROM staging.\"order\" WHERE status='GERCEKLESTI' "
                    f"AND currency='TRY' AND order_date BETWEEN '{s}' AND '{e}'")
    assert volume == pytest.approx(float(direct), abs=100)
    # Büyüklük değişimi = net giriş + getiri; portföy toplamı fon büyüklüğüyle örtüşür.
    aum = table(out, "kpi")[0]["aum"]
    held = sum(r["market_value"] for r in table(reports.build(user(), "pys", 90), "dagilim"))
    assert held == pytest.approx(aum, rel=1e-3)
    assert not reports.build(user(), "araci", 0)["period"]["comparable"]


def test_reports_without_data(env, monkeypatch):
    monkeypatch.setattr(config, "DEMO", False)
    run()
    assert reports.build(user(), "pys", 30)["period"] is None

def test_ml_results_survive_rebuild_but_not_source_switch(env, monkeypatch):
    run()
    publish_ml()
    env["document"].append(doc(3))
    r, _ = run()
    assert scalar("SELECT amount FROM mart.ml_islem_anomali") == "5.25"
    assert meta.rows("SELECT DISTINCT run_id FROM publication") == [{"run_id": r["id"]}]
    monkeypatch.setattr(config, "DEMO", False)
    run()
    assert "mart.ml_islem_anomali" not in query.visible_tables(user(**ADMIN))


def test_debezium_events(env):
    def change(op, lsn, ms, before=None, after=None):
        return infina._debezium(
            {"op": op, "before": before, "after": after, "source": {"lsn": lsn, "ts_ms": ms}},
            "bulletin", "price")

    row = {"symbol": "ZZZ", "price_date": 20789, "close_price": "10.5"}
    ms = int(time.time() * 1000)
    events = [change("r", 1, ms, after=row), change("u", 2, ms, after={**row, "close_price": "11"})]
    assert events[0]["payload"]["price_date"] == "2026-12-02"
    assert ingest.push("bulletin", events, ["price"], demo=True)["accepted"] == 2
    assert ingest.push("bulletin", events, ["price"], demo=True)["duplicate"] == 2
    pipeline.start("event", "t", only="-", wait=True)
    # Aynı andaki iki değişiklikte sıra korunur; silmede yalnız anahtar gelir.
    assert float(scalar("SELECT close_price FROM staging.price WHERE symbol='ZZZ'")) == 11
    gone = change("d", 3, ms + 1, before={**row, "close_price": None})
    assert ingest.push("bulletin", [gone], ["price"], demo=True)["accepted"] == 1
    pipeline.start("event", "t", only="-", wait=True)
    assert scalar("SELECT count(*) FROM staging.price WHERE symbol='ZZZ'") == 0
    assert ingest.push("bulletin", [change("t", 4, ms)], ["price"])["rejected"] == 1


def test_service_key_is_limited(env, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setattr(config, "SERVICE_KEY", "k" * 40)
    monkeypatch.setattr(dms, "token_owner", lambda t: None)
    c = TestClient(main.app, base_url="http://localhost")  # lifespan başlatılmaz
    key = {"Authorization": "Bearer " + "k" * 40}
    out = c.post("/api/v1/runs?wait=true", json={}, headers=key)
    assert out.status_code == 202 and out.json()["status"] == "success"
    assert "staging.order" in c.get("/api/v1/internal/publication", headers=key).json()
    for path in ("/catalog", "/audit", "/semantic/metrics", "/runs"):
        assert c.get("/api/v1" + path, headers=key).status_code == 403, path
    bad = {"Authorization": "Bearer x"}
    assert c.get("/api/v1/internal/publication", headers=bad).status_code == 401
    monkeypatch.setattr(config, "SERVICE_KEY", "")
    assert c.get("/api/v1/internal/publication", headers={"Authorization": "Bearer "}).status_code == 401


def test_data_reads_are_audited(env, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    run()
    c = TestClient(main.app, base_url="http://localhost", raise_server_exceptions=False)
    current = {}
    monkeypatch.setitem(main.app.dependency_overrides, access.resolve, lambda: current["user"])

    def get(who, path, status=200):
        current["user"] = who
        assert c.get("/api/v1" + path).status_code == status, path
        return meta.one("SELECT * FROM audit ORDER BY id DESC LIMIT 1")

    rows = "/catalog/staging.customer/rows?pageSize=10"
    a = get(user(), rows + "&q=M00001&f.status=AKTIF")
    assert (a["actor"], a["action"], a["target"], a["outcome"]) == (
        "u", "data.view", "staging.customer", "ok")
    assert a["detail"] == "1 satır · kişisel veri maskeli · sayfa 1 · arama: M00001 · status=AKTIF"
    a = get(user(groups=["DataLake Compliance"]), rows)
    assert a["detail"] == "10 satır · kişisel veri açık · sayfa 1"
    assert "kişisel veri yok" in get(user(), "/catalog/staging.fund/rows")["detail"]
    a = get(user(), "/catalog/staging.customer/export")
    assert a["action"] == "data.export" and "maskeli" in a["detail"]
    a = get(user(), "/catalog/raw.customer/rows", 404)
    assert (a["target"], a["outcome"]) == ("raw.customer", "denied")
    assert "ham veri" in get(user(**ADMIN), "/catalog/raw.customer/rows")["detail"]
    assert get(user(**ADMIN), "/quarantine")["target"] == "quarantine"

    # İz yazılamıyorsa veri de verilmez.
    def broken(*args, **kw):
        raise OSError("disk dolu")

    monkeypatch.setattr(meta, "audit", broken)
    get(user(), rows, 500)


def rows_of(data):
    return [dict(zip([c["name"] for c in data["columns"]], r, strict=True)) for r in data["rows"]]


def test_bi_screens_build_and_add_up(monkeypatch):
    monkeypatch.setattr(config, "DEMO", True)
    for name in bi.SCREENS:
        for days in reports.PERIODS:
            out = bi.build(user(), name, days)
            json.dumps(out, allow_nan=False)
            assert out["period"] and out["data"]["kpi"]["rows"], (name, days)
    for code in bi.FUNDS:
        bi.build(user(), "fon", 365, code)

    d = bi.build(user(), "gelir", 90)["data"]
    revenue = rows_of(d["kpi"])[0]["revenue"]
    for part in ("seyir", "butce", "akis"):
        assert sum(r["revenue"] for r in rows_of(d[part])) == pytest.approx(revenue, abs=1)
    d = bi.build(user(), "kredi")["data"]
    k = rows_of(d["kpi"])[0]
    assert sum(r["customer_count"] for r in rows_of(d["dagilim"])) == k["borrowers"]
    calls = [r["call_count"] for r in rows_of(d["stres"])]
    assert calls[0] == k["calls"] and calls == sorted(calls)
    d = bi.build(user(), "uyari")["data"]
    assert len(d["liste"]["rows"]) == rows_of(d["kpi"])[0]["open"]
    with pytest.raises(query.QueryError):
        bi.build(user(), "yok")
    with pytest.raises(query.QueryError):
        bi.build(user(), "musteri", 90, "M99999")


def test_bi_volume_matches_reports(env):
    run()
    volume = rows_of(reports.build(user(), "yonetim", 90)["data"]["kpi"])[0]["volume"]
    branch = rows_of(bi.build(user(), "sube", 90)["data"]["kpi"])[0]["volume"]
    assert branch == pytest.approx(volume, rel=1e-6)


def test_bi_customer_is_masked_audited_and_demo_only(env, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    c = TestClient(main.app, base_url="http://localhost")
    current = {}
    monkeypatch.setitem(main.app.dependency_overrides, access.resolve, lambda: current["user"])
    for groups, masked in ((["DataLake Analyst"], True), (["DataLake Compliance"], False)):
        current["user"] = user(groups=groups)
        out = c.get("/api/v1/bi/musteri?key=M00001").json()
        assert ("***" in rows_of(out["data"]["kpi"])[0]["full_name"]) is masked
        assert ("***" in out["options"][0]["label"]) is masked
        a = meta.one("SELECT * FROM audit ORDER BY id DESC LIMIT 1")
        assert (a["action"], a["target"]) == ("data.view", "bi.musteri/M00001")
        assert ("maskeli" in a["detail"]) is masked
    assert c.get("/api/v1/bi/fon?key=yok").status_code == 400
    monkeypatch.setattr(config, "DEMO", False)
    out = c.get("/api/v1/bi/gelir").json()
    assert out["period"] is None and out["data"] == {} and out["message"]


def test_rag_respects_live_permissions(env, monkeypatch):
    from app import rag

    run()
    monkeypatch.setattr(config, "OLLAMA_URL", "http://o")
    monkeypatch.setattr(config, "DMS_TOKEN", "x")
    calls = []

    def embed(texts):
        calls.append(len(texts))
        return [rag._unit([1.0, float("Gizli" in t)]) for t in texts]

    monkeypatch.setattr(rag, "embed", embed)
    monkeypatch.setattr(dms, "search", lambda q: ["2", "1"])
    asked = []

    def contents(ids):
        asked.append(ids)
        return [{"id": int(i), "title": f"B{i}", "content": "metin " * 400,
                 "owner": {"1": None, "2": 7}[i], "permissions": {}} for i in ids]

    monkeypatch.setattr(dms, "contents", contents)
    assert {p["document_id"] for p in rag.search(user(), "belge")} == {"1"}
    assert asked[-1] == ["1"]  # yetkisiz belgenin metni istenmez bile
    assert {p["document_id"] for p in rag.search(user(id=7), "belge")} == {"1", "2"}
    before = len(calls)
    rag.search(user(id=7), "belge")
    assert len(calls) - before == 2  # üst veri vektörleri yeniden hesaplanmaz
    # Yayından sonra DMS'te kısıtlanan belge anında gizlenir.
    monkeypatch.setattr(dms, "contents", lambda ids: [
        {"id": 1, "title": "B1", "content": "metin", "owner": 9, "permissions": {}}])
    assert rag.search(user(), "belge") == []
    assert rag.search(user(can_view_documents=False), "belge") == []
