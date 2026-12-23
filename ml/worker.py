"""İş yürütücü: kaynak simülasyonu, CDC, Spark özellikleri, eğitim, K3s dağıtımı.

Airflow bu uçları sırayla çağırır. Yalnız iç ağdan ve servis anahtarıyla erişilir.
"""

import hmac
import json
import logging
import math
import os
import socket
import threading
import time
from datetime import UTC
from datetime import datetime
from datetime import timedelta

import contracts
import demo
import httpx
import mlflow
import numpy as np
import pandas as pd
import psycopg
import torch
import yaml
from fastapi import Depends
from fastapi import FastAPI
from fastapi import Header
from fastapi import HTTPException
from fastapi import Path as UrlPath
from net import LAGS
from net import VolumeNet
from net import predict_next
from net import row
from psycopg import sql
from serve import ANOMALY
from serve import FORECAST
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score

log = logging.getLogger("uvicorn.error")
LAKE = os.getenv("LAKE_URL", "http://lake:8000/api/v1")
CONNECT = os.getenv("CONNECT_URL", "http://debezium:8083")
SPARK = os.getenv("SPARK_URL", "sc://spark:15002")
SERVING = os.getenv("SERVING_URL", "http://k3s:30080")
KAFKA = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
KEY = os.environ["LAKE_SERVICE_KEY"]
NAMESPACE = "dinteligence"
FEATURES = ["log_amount", "amount_ratio", "price_deviation", "settlement_lag"]
SOURCES = yaml.safe_load(open("infina.yaml", encoding="utf-8"))["sources"]
PG = {"string": "text", "str": "text", "int": "bigint", "dec": "numeric", "date": "date"}
busy = threading.Lock()


def auth(authorization: str = Header("")):
    if not hmac.compare_digest(authorization.encode(), f"Bearer {KEY}".encode()):
        raise HTTPException(401, "Kimlik doğrulanamadı")


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def lake(method: str, path: str, **kw) -> dict:
    r = httpx.request(
        method, LAKE + path, headers={"Authorization": f"Bearer {KEY}"}, timeout=120, **kw,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"lake {path}: {r.status_code} {r.text[:300]}")
    return r.json()


# --- Kaynak veritabanı ve Debezium -------------------------------------------


def connect(user="source", secret="SOURCE_PASSWORD"):
    return psycopg.connect(
        host="postgres", dbname="infina", user=user, password=os.environ[secret],
    )


def tables():
    for source, cfg in SOURCES.items():
        for entity in cfg["entities"]:
            yield source, contracts.ENTITIES[entity]


def simulate() -> dict:
    """Sentetik kaynağı bugünkü durumuna getirir; gerçek INSERT/UPDATE/DELETE üretir."""
    stats = {"insert": 0, "update": 0, "delete": 0, "skipped": 0}
    with connect() as c:
        for source, entity in tables():
            cols = [f.name for f in entity.fields]
            c.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(source)))
            c.execute(
                sql.SQL("CREATE TABLE IF NOT EXISTS {}.{} ({}, PRIMARY KEY ({}))").format(
                    sql.Identifier(source), sql.Identifier(entity.name),
                    sql.SQL(",").join(
                        sql.SQL("{} {}").format(sql.Identifier(f.name), sql.SQL(PG[f.type]))
                        for f in entity.fields
                    ),
                    sql.SQL(",").join(map(sql.Identifier, entity.key)),
                ),
            )
            rows = []
            for r in demo.records(entity.name):
                bad = False
                for f in entity.fields:
                    if f.type in ("dec", "int") and r.get(f.name) is not None:
                        try:
                            float(r[f.name])
                        except ValueError:
                            bad = True  # tipli bir veritabanına zaten giremez
                if bad:
                    stats["skipped"] += 1
                else:
                    rows.append([r.get(col) for col in cols])
            table = sql.SQL("{}.{}").format(sql.Identifier(source), sql.Identifier(entity.name))
            c.execute(sql.SQL("CREATE TEMP TABLE incoming (LIKE {}) ON COMMIT DROP").format(table))
            with c.cursor().copy(sql.SQL("COPY incoming FROM STDIN")) as copy:
                for r in rows:
                    copy.write_row(r)
            names = sql.SQL(",").join(map(sql.Identifier, cols))
            keys = sql.SQL(",").join(map(sql.Identifier, entity.key))
            match = sql.SQL(" AND ").join(
                sql.SQL("t.{0}=i.{0}").format(sql.Identifier(k)) for k in entity.key
            )
            others = [col for col in cols if col not in entity.key]
            stats["delete"] += c.execute(
                sql.SQL("DELETE FROM {} t WHERE NOT EXISTS (SELECT 1 FROM incoming i WHERE {})")
                .format(table, match),
            ).rowcount
            if others:
                left = sql.SQL(",").join(sql.SQL("t.{}").format(sql.Identifier(o)) for o in others)
                right = sql.SQL(",").join(sql.SQL("i.{}").format(sql.Identifier(o)) for o in others)
                stats["update"] += c.execute(
                    sql.SQL(
                        "UPDATE {} t SET {} FROM incoming i WHERE {} "
                        "AND ROW({}) IS DISTINCT FROM ROW({})",
                    ).format(
                        table,
                        sql.SQL(",").join(
                            sql.SQL("{0}=i.{0}").format(sql.Identifier(o)) for o in others
                        ),
                        match, left, right,
                    ),
                ).rowcount
            stats["insert"] += c.execute(
                sql.SQL("INSERT INTO {} ({}) SELECT {} FROM incoming ON CONFLICT ({}) DO NOTHING")
                .format(table, names, names, keys),
            ).rowcount
            c.execute("DROP TABLE incoming")
            c.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO debezium").format(sql.Identifier(source)))
            c.execute(sql.SQL("GRANT SELECT ON {} TO debezium").format(table))
        if not c.execute("SELECT 1 FROM pg_publication WHERE pubname='dinteligence'").fetchone():
            c.execute(
                sql.SQL("CREATE PUBLICATION dinteligence FOR TABLE {}").format(
                    sql.SQL(",").join(
                        sql.SQL("{}.{}").format(sql.Identifier(s), sql.Identifier(e.name))
                        for s, e in tables()
                    ),
                ),
            )
    register_connector()
    return stats


def register_connector() -> None:
    config = {
        "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
        "plugin.name": "pgoutput",
        "database.hostname": "postgres",
        "database.port": "5432",
        "database.dbname": "infina",
        "database.user": "debezium",
        "database.password": "${env:CDC_PASSWORD}",
        "topic.prefix": "cdc",
        "slot.name": "dinteligence",
        "publication.name": "dinteligence",
        "publication.autocreate.mode": "disabled",
        "table.include.list": ",".join(f"{s}.{e.name}" for s, e in tables()),
        "decimal.handling.mode": "string",
        "tombstones.on.delete": "false",
        "heartbeat.interval.ms": "10000",
        "key.converter": "org.apache.kafka.connect.json.JsonConverter",
        "key.converter.schemas.enable": "false",
        "value.converter": "org.apache.kafka.connect.json.JsonConverter",
        "value.converter.schemas.enable": "false",
    }
    r = httpx.put(f"{CONNECT}/connectors/infina/config", json=config, timeout=60)
    r.raise_for_status()


def connector() -> dict:
    try:
        r = httpx.get(f"{CONNECT}/connectors/infina/status", timeout=5)
    except httpx.HTTPError:
        return {"status": "unreachable", "message": "Kafka Connect'e erişilemedi"}
    if r.status_code == 404:
        return {"status": "never", "message": "Bağlayıcı henüz tanımlanmadı"}
    if r.status_code != 200:
        return {"status": "error", "message": f"Kafka Connect yanıtı {r.status_code}"}
    body = r.json()
    states = [body["connector"]["state"], *(t["state"] for t in body["tasks"])]
    ok = body["tasks"] and set(states) == {"RUNNING"}
    return {
        "status": "healthy" if ok else "error" if "FAILED" in states else "idle",
        "message": f"PostgreSQL bağlayıcısı {'çalışıyor' if ok else '/'.join(states)}",
    }


def wait_cdc() -> dict:
    """Kaynak LSN'i Debezium onayladı mı ve lake konu sonlarına ulaştı mı?"""
    from confluent_kafka import Consumer
    from confluent_kafka import TopicPartition

    if (state := connector())["status"] in ("never", "error", "unreachable"):
        raise RuntimeError(state["message"])
    with connect("postgres", "POSTGRES_PASSWORD") as c:
        target = c.execute("SELECT pg_current_wal_lsn()").fetchone()[0]
        c.commit()
        for _ in range(150):
            slot = c.execute(
                "SELECT confirmed_flush_lsn >= %s::pg_lsn FROM pg_replication_slots "
                "WHERE slot_name='dinteligence'", (target,),
            ).fetchone()
            c.commit()
            if slot and slot[0]:
                break
            # Kaynakta yeni değişiklik yoksa slot'u ilerletecek küçük bir WAL kaydı.
            c.execute("SELECT pg_logical_emit_message(true, 'heartbeat', 'x')")
            c.commit()
            time.sleep(1)
        else:
            raise RuntimeError(f"Debezium geride kaldı: {connector()['message']}")
    consumer = Consumer({"bootstrap.servers": KAFKA, "group.id": "dms-datalake"})
    try:
        for _ in range(120):
            topics = [
                t for t in consumer.list_topics(timeout=10).topics
                if t.count(".") == 2 and t.startswith("cdc.")
            ]
            parts = consumer.committed([TopicPartition(t, 0) for t in topics], timeout=10)
            ends = {t: consumer.get_watermark_offsets(TopicPartition(t, 0), timeout=10)[1]
                    for t in topics}
            lag = sum(ends[p.topic] - max(p.offset, 0) for p in parts)
            if topics and lag == 0:
                return {"topics": len(topics), "messages": sum(ends.values()), "lag": 0}
            time.sleep(1)
        raise RuntimeError(f"Lake tüketicisi geride: {lag} mesaj")
    finally:
        consumer.close()


# --- Spark --------------------------------------------------------------------


def spark():
    from pyspark.sql import SparkSession

    s = SparkSession.builder.remote(SPARK).getOrCreate()
    try:
        s.range(1).count()
    except Exception:  # Spark yeniden başladıysa eski oturum geçersizdir
        s = SparkSession.builder.remote(SPARK).create()
    return s


def _tables(published: dict) -> dict:
    def at(name):
        layer, table = name.split(".")
        return f"lake.{layer}.`{table}` VERSION AS OF {int(published[name])}"

    return {n: at(f"staging.{n}") for n in ("transaction", "order", "price")}


def features() -> dict:
    """Yayımlanmış snapshot'lardan özellik tablolarını Iceberg/HDFS üzerine yazar."""
    published = lake("GET", "/internal/publication")
    t, s = _tables(published), spark()
    s.sql("CREATE NAMESPACE IF NOT EXISTS lake.features")
    s.sql(f"""
        CREATE OR REPLACE TABLE lake.features.transaction_features USING iceberg AS
        WITH base AS (
          SELECT t.transaction_no, t.account_no, t.order_no, t.transaction_date, t.currency,
                 CAST(t.amount AS DOUBLE) amount, CAST(o.quantity AS DOUBLE) quantity,
                 CAST(p.close_price AS DOUBLE) close_price,
                 datediff(t.settlement_date, t.transaction_date) lag
          FROM {t['transaction']} t
          JOIN {t['order']} o ON o.order_no=t.order_no
          LEFT JOIN {t['price']} p ON p.symbol=o.symbol AND p.price_date=t.transaction_date
          WHERE t.transaction_type='TAKAS'),
        med AS (SELECT currency, percentile_approx(abs(amount),0.5) m FROM base GROUP BY 1)
        SELECT b.transaction_no, b.account_no, b.order_no, b.transaction_date, b.currency,
               b.amount, log1p(abs(b.amount)) log_amount,
               log1p(abs(b.amount)/m.m) amount_ratio,
               coalesce(log1p(10000*abs(abs(b.amount)/(b.quantity*b.close_price)-1)),0)
                 price_deviation,
               CAST(coalesce(b.lag,0) AS DOUBLE) settlement_lag
        FROM base b JOIN med m USING(currency)""")
    s.sql(f"""
        CREATE OR REPLACE TABLE lake.features.daily_volume USING iceberg AS
        SELECT transaction_date AS day, CAST(sum(abs(amount)) AS DOUBLE) volume
        FROM {t['transaction']}
        WHERE transaction_type='TAKAS' AND currency='TRY' GROUP BY 1""")
    return {
        n: int(s.table(f"lake.features.{n}").count()) for n in ("transaction_features", "daily_volume")
    }


def frame(name: str, order: str) -> tuple[pd.DataFrame, str]:
    s = spark()
    snapshot = s.sql(
        f"SELECT snapshot_id FROM lake.features.{name}.snapshots "
        "ORDER BY committed_at DESC LIMIT 1",
    ).collect()[0][0]
    return s.table(f"lake.features.{name}").orderBy(*order.split(", ")).toPandas(), str(snapshot)


def maintenance() -> dict:
    """Küçük dosyaları birleştirir, eski snapshot'ları temizler (son 20 kalır)."""
    s, out = spark(), {"tables": 0, "compacted_files": 0}
    cutoff = datetime.now(UTC) - timedelta(days=7)
    cutoff = f"{cutoff:%Y-%m-%d %H:%M:%S}"
    names = [n for n in lake("GET", "/internal/publication") if not n.startswith("_")]
    raw = {f"raw.{n.split('.')[1]}" for n in names if n.startswith("staging.")}
    existing = {
        f"{ns}.{r.tableName}"
        for ns in {n.split(".")[0] for n in names} | {"raw"}
        for r in s.sql(f"SHOW TABLES IN lake.{ns}").collect()
    }
    for name in sorted((raw | set(names)) & existing):
        layer, table = name.split(".")
        if layer == "raw":
            r = s.sql(
                f"CALL lake.system.rewrite_data_files(table => '{layer}.`{table}`')",
            ).collect()[0]
            out["compacted_files"] += r.rewritten_data_files_count
        s.sql(
            f"CALL lake.system.expire_snapshots(table => '{layer}.`{table}`', "
            f"older_than => TIMESTAMP '{cutoff}', retain_last => 20)",
        ).collect()
        out["tables"] += 1
    return out


# --- Eğitim -------------------------------------------------------------------


def _champion(client, name):
    try:
        return client.get_model_version_by_alias(name, "champion")
    except mlflow.exceptions.MlflowException:
        return None


def _register(run_id: str, name: str, better: bool, tags: dict) -> dict:
    client = mlflow.MlflowClient()
    version = max(
        client.search_model_versions(f"name='{name}'"), key=lambda v: int(v.version),
    ).version
    for k, v in tags.items():
        client.set_model_version_tag(name, version, k, str(v))
    if better:
        client.set_registered_model_alias(name, "champion", version)
    return {"model": name, "version": int(version), "promoted": better, "run_id": run_id, **tags}


def _corrupt(x: np.ndarray, seed: int) -> np.ndarray:
    """Değerlendirme için bilinen anomaliler üretir: tutar, fiyat veya takas gecikmesi."""
    r, out = np.random.default_rng(seed), x.copy()
    for i in range(len(out)):
        kind = i % 3
        if kind == 0:
            out[i, 0] += math.log(r.uniform(15, 60))
            out[i, 1] = math.log1p(math.expm1(out[i, 1]) * r.uniform(15, 60))
        elif kind == 1:
            out[i, 2] = math.log1p(10000 * r.uniform(0.05, 0.4))
        else:
            out[i, 3] = r.integers(12, 40)
    return out


def train_anomaly() -> dict:
    data, snapshot = frame("transaction_features", "transaction_date, transaction_no")
    if len(data) < 50:
        raise RuntimeError("Eğitim için yeterli hareket yok (en az 50)")
    x = data[FEATURES].to_numpy("float64")
    split = int(len(x) * 0.8)  # zamana göre: son %20 test
    test, bad = x[split:], _corrupt(x[split:], 7)

    def score(m):
        s = -m.decision_function(np.vstack([test, bad]))
        y = np.r_[np.zeros(len(test)), np.ones(len(bad))]
        return {
            "roc_auc_injected": float(roc_auc_score(y, s)),
            "recall_injected": float((s[len(test):] > 0).mean()),
            "flag_rate_normal": float((s[: len(test)] > 0).mean()),
        }

    params = {"n_estimators": 200, "contamination": 0.03, "random_state": 7}
    mlflow.set_experiment("islem-anomali")
    with mlflow.start_run() as run:
        model = IsolationForest(**params).fit(x[:split])
        metrics = score(model)
        mlflow.log_params({**params, "features": ",".join(FEATURES), "train_rows": split,
                           "test_rows": len(test), "snapshot_id": snapshot})
        mlflow.log_metrics(metrics)
        champion = _champion(mlflow.MlflowClient(), ANOMALY)
        old = score(mlflow.sklearn.load_model(f"models:/{ANOMALY}@champion")) if champion else None
        mlflow.sklearn.log_model(model, name="model", registered_model_name=ANOMALY,
                                 pip_requirements=["scikit-learn==1.5.2"])
    # Eşitlikte yeni sürüm tercih edilir: daha güncel veriyle eğitilmiştir.
    better = old is None or metrics["roc_auc_injected"] >= old["roc_auc_injected"] - 0.005
    return _register(run.info.run_id, ANOMALY, better, {
        **{k: round(v, 4) for k, v in metrics.items()}, "snapshot_id": snapshot,
        "evaluation": "Son %20 dönem; anomaliler yapay olarak eklendi",
    })


def _mae(model, values, days, start) -> float:
    return float(np.mean([
        abs(predict_next(model, values[:i], days[i].weekday()) - values[i])
        for i in range(start, len(values))
    ]))


def train_forecast() -> dict:
    data, snapshot = frame("daily_volume", "day")
    values = data["volume"].tolist()
    days = pd.to_datetime(data["day"]).tolist()
    if len(values) < 30:
        raise RuntimeError("Tahmin için yeterli gün yok (en az 30)")
    split = len(values) - max(8, len(values) // 5)
    logs = np.log1p(values[:split])
    mean, std = float(logs.mean()), float(logs.std() or 1)
    x = torch.from_numpy(np.stack(
        [row(values[:i], days[i].weekday(), mean, std) for i in range(LAGS, split)]))
    y = torch.tensor((logs[LAGS:] - mean) / std, dtype=torch.float32)[:, None]
    torch.manual_seed(7)
    model = VolumeNet(mean, std)
    opt = torch.optim.AdamW(model.parameters(), lr=0.02, weight_decay=0.3)
    mlflow.set_experiment("hacim-tahmin")
    with mlflow.start_run() as run:
        for epoch in range(200):
            opt.zero_grad()
            loss = torch.nn.functional.l1_loss(model(x), y)
            loss.backward()
            opt.step()
            if epoch % 25 == 0:
                mlflow.log_metric("train_loss", loss.item(), step=epoch)
        mae = _mae(model, values, days, split)
        baseline = float(np.mean([
            abs(np.mean(values[max(0, i - 20):i]) - values[i]) for i in range(split, len(values))
        ]))
        mlflow.log_params({"lags": LAGS, "epochs": 200, "train_days": split,
                           "test_days": len(values) - split, "snapshot_id": snapshot})
        mlflow.log_metrics({"mae": mae, "baseline_mae": baseline})
        champion = _champion(mlflow.MlflowClient(), FORECAST)
        old = _mae(mlflow.pytorch.load_model(f"models:/{FORECAST}@champion"),
                   values, days, split) if champion else None
        mlflow.pytorch.log_model(model, name="model", registered_model_name=FORECAST,
                                 pip_requirements=["torch==2.6.0"], code_paths=["net.py"])
    return _register(run.info.run_id, FORECAST, old is None or mae <= old * 1.02, {
        "mae": round(mae, 2), "baseline_mae": round(baseline, 2),
        "beats_baseline": mae < baseline, "snapshot_id": snapshot,
        "evaluation": f"Son {len(values) - split} iş günü; kıyas: 20 günlük ortalama",
    })


# --- K3s dağıtımı -------------------------------------------------------------


def _versions() -> dict[str, int]:
    client = mlflow.MlflowClient()
    out = {}
    for name in (ANOMALY, FORECAST):
        v = _champion(client, name)
        if v is None:
            raise RuntimeError(f"{name} için yayına uygun sürüm yok")
        out[name] = int(v.version)
    return out


def deploy() -> dict:
    from kubernetes import client
    from kubernetes import config

    versions = _versions()
    cfg = yaml.safe_load(open("/kube/kubeconfig.yaml", encoding="utf-8"))
    cfg["clusters"][0]["cluster"]["server"] = "https://k3s:6443"
    config.load_kube_config_from_dict(cfg)
    core, apps = client.CoreV1Api(), client.AppsV1Api()

    def apply(create, replace, name, body):
        try:
            create(NAMESPACE, body)
        except client.ApiException as exc:
            # Var olan NodePort servisinde K3s 409 yerine 422 (port dolu) döndürür.
            if exc.status not in (409, 422):
                raise
            replace(name, NAMESPACE, body)

    try:
        core.create_namespace({"metadata": {"name": NAMESPACE}})
    except client.ApiException as exc:
        if exc.status != 409:
            raise
    apply(core.create_namespaced_secret, core.patch_namespaced_secret, "serving", {
        "metadata": {"name": "serving"}, "stringData": {"key": os.environ["SERVING_KEY"]}})
    labels = {"app": "serving"}
    apply(core.create_namespaced_service, core.patch_namespaced_service, "serving", {
        "metadata": {"name": "serving"},
        "spec": {"type": "NodePort", "selector": labels,
                 "ports": [{"port": 8000, "targetPort": 8000, "nodePort": 30080}]}})
    apply(apps.create_namespaced_deployment, apps.patch_namespaced_deployment, "serving", {
        "metadata": {"name": "serving"},
        "spec": {
            "replicas": 1, "revisionHistoryLimit": 3, "selector": {"matchLabels": labels},
            "strategy": {"rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0}},
            "template": {
                "metadata": {"labels": labels, "annotations": {
                    "dinteligence/versions": json.dumps(versions, sort_keys=True)}},
                "spec": {
                    "automountServiceAccountToken": False,
                    "enableServiceLinks": False,
                    "containers": [{
                        "name": "serving",
                        "image": "docker.io/library/dinteligence-serve:latest",
                        "imagePullPolicy": "Never",
                        "ports": [{"containerPort": 8000}],
                        "env": [
                            {"name": "MLFLOW_TRACKING_URI", "value": os.environ["MLFLOW_POD_URI"]},
                            {"name": "SERVING_KEY", "valueFrom": {
                                "secretKeyRef": {"name": "serving", "key": "key"}}},
                        ],
                        "securityContext": {"runAsNonRoot": True, "runAsUser": 10001,
                                            "allowPrivilegeEscalation": False},
                        "readinessProbe": {"httpGet": {"path": "/readyz", "port": 8000},
                                           "periodSeconds": 3, "timeoutSeconds": 3},
                        "resources": {"requests": {"memory": "250Mi"},
                                      "limits": {"memory": "700Mi"}},
                    }],
                },
            },
        }})
    for _ in range(120):
        live = serving()
        if live.get("versions") == versions:
            return {"versions": versions, "verified": _verify(versions)}
        time.sleep(2)
    pods = core.list_namespaced_pod(NAMESPACE).items
    reasons = [
        (s.state.waiting.reason if s.state.waiting else p.status.phase)
        for p in pods for s in (p.status.container_statuses or [])
    ]
    raise RuntimeError(f"K3s dağıtımı hazır olmadı: {reasons}")


def serving() -> dict:
    if _off("k3s"):
        return {"status": "stopped"}
    try:
        r = httpx.get(f"{SERVING}/readyz", timeout=5)
        r.raise_for_status()
        return {"status": "healthy", "versions": r.json()}
    except httpx.HTTPError:
        return {"status": "unreachable"}


def predict(kind: str, body: dict) -> dict:
    r = httpx.post(f"{SERVING}/predict/{kind}", json=body, timeout=60,
                   headers={"X-Serving-Key": os.environ["SERVING_KEY"]})
    r.raise_for_status()
    return r.json()


def _verify(versions: dict) -> bool:
    """Yayındaki servisin çıktısı, kayıtlı modelin çıktısıyla aynı mı?"""
    data, _ = frame("transaction_features", "transaction_no")
    x = data[FEATURES].to_numpy("float64")[:20]
    live = predict("anomaly", {"rows": x.tolist()})
    local = mlflow.sklearn.load_model(f"models:/{ANOMALY}/{versions[ANOMALY]}")
    if live["version"] != versions[ANOMALY] or not np.allclose(
        live["score"], -local.decision_function(x), atol=1e-5,
    ):
        raise RuntimeError("Servis çıktısı kayıtlı modelle uyuşmuyor")
    return True


def score() -> dict:
    """K3s servisinden tahmin alır, sonucu lake'e mart olarak yayımlar."""
    data, snap = frame("transaction_features", "transaction_date, transaction_no")
    out = predict("anomaly", {"rows": data[FEATURES].astype("float64").to_numpy().tolist()})
    data["score"], data["flag"] = out["score"], out["is_anomaly"]
    flagged = data[data["flag"]].sort_values("score", ascending=False)
    limits = data[FEATURES].quantile(0.97)
    names = {"log_amount": "Yüksek tutar", "amount_ratio": "Yüksek tutar",
             "price_deviation": "Fiyat sapması", "settlement_lag": "Takas gecikmesi"}

    def why(r):
        found = [names[f] for f in FEATURES if r[f] > limits[f]]
        return ", ".join(dict.fromkeys(found)) or "Alışılmadık bileşim"

    anomalies = [
        {"transaction_no": r.transaction_no, "account_no": r.account_no, "order_no": r.order_no,
         "transaction_date": str(r.transaction_date), "amount": f"{r.amount:.2f}",
         "currency": r.currency, "anomaly_score": round(float(r.score), 4),
         "reason": why(r._asdict()), "model_version": out["version"]}
        for r in flagged.itertuples()
    ]
    daily, _ = frame("daily_volume", "day")
    fc = predict("forecast", {"last_date": str(daily["day"].iloc[-1]),
                              "values": daily["volume"].tolist(), "horizon": 5})
    forecast = [
        {"forecast_date": str(r.day), "volume": f"{r.volume:.2f}", "kind": "GERCEKLESEN",
         "currency": "TRY", "model_version": None}
        for r in daily.tail(20).itertuples()
    ] + [
        {"forecast_date": f["date"], "volume": f"{f['value']:.2f}", "kind": "TAHMIN",
         "currency": "TRY", "model_version": fc["version"]}
        for f in fc["forecast"]
    ]
    lake("POST", "/internal/ml-results", json={"anomalies": anomalies, "forecast": forecast})
    return {"scored": len(data), "anomalies": len(anomalies), "forecast_days": 5, "snapshot": snap}


# --- Uçlar --------------------------------------------------------------------

JOBS = {
    "simulate": simulate, "wait-cdc": wait_cdc, "features": features,
    "train-anomaly": train_anomaly, "train-forecast": train_forecast,
    "deploy": deploy, "score": score, "maintenance": maintenance,
}


@app.post("/jobs/{name}", dependencies=[Depends(auth)])
def run_job(name: str):
    if name not in JOBS:
        raise HTTPException(404, "Bilinmeyen iş")
    if not busy.acquire(timeout=600):
        raise HTTPException(409, "Başka bir iş sürüyor")
    try:
        return JOBS[name]()
    except Exception as exc:
        log.exception("%s başarısız", name)
        raise HTTPException(500, f"{name}: {type(exc).__name__}: {str(exc)[:400]}") from exc
    finally:
        busy.release()


@app.get("/models", dependencies=[Depends(auth)])
def models():
    if _off("mlflow"):
        raise HTTPException(409, "Model servisleri kapalı. scripts/stack.ps1 -Mod ml ile açın.")
    client, live = mlflow.MlflowClient(), serving()
    items = []
    for name in (ANOMALY, FORECAST):
        champion = _champion(client, name)
        for v in sorted(client.search_model_versions(f"name='{name}'"),
                        key=lambda v: -int(v.version))[:20]:
            items.append({
                "model": name, "version": int(v.version), "created_at": v.creation_timestamp,
                "run_id": v.run_id, "tags": dict(v.tags),
                "champion": bool(champion and champion.version == v.version),
                "serving": live.get("versions", {}).get(name) == int(v.version),
            })
    return {"items": items, "serving": live}


@app.post("/models/{name}/{version}/promote", dependencies=[Depends(auth)])
def promote(name: str = UrlPath(pattern=f"^({ANOMALY}|{FORECAST})$"), version: int = UrlPath(ge=1)):
    client = mlflow.MlflowClient()
    try:
        client.get_model_version(name, str(version))
    except mlflow.exceptions.MlflowException:
        raise HTTPException(404, "Sürüm bulunamadı") from None
    previous = _champion(client, name)
    if not busy.acquire(timeout=5):
        raise HTTPException(409, "Başka bir iş sürüyor")
    try:
        client.set_registered_model_alias(name, "champion", str(version))
        try:
            return deploy()
        except Exception as exc:
            log.exception("Yayına alma başarısız")
            if previous:
                client.set_registered_model_alias(name, "champion", previous.version)
            raise HTTPException(502, "Yayına alınamadı; önceki sürüm geçerli") from exc
    finally:
        busy.release()


@app.get("/health")
def health():
    return {"status": "ok"}


def _off(host: str) -> dict | None:
    """Kapalı servisin Docker DNS kaydı yoktur; arıza ile kapalı mod böyle ayrılır."""
    try:
        socket.gethostbyname(host)
        return None
    except OSError:
        return {"status": "stopped", "message": "Kapalı (ml modunda açılır)"}


def _probe(url: str, message: str) -> dict:
    if off := _off(httpx.URL(url).host):
        return off
    try:
        r = httpx.get(url, timeout=5, follow_redirects=True)
        r.raise_for_status()
        return {"status": "healthy", "message": message}
    except httpx.HTTPError:
        return {"status": "unreachable", "message": "Erişilemedi"}


def _port(host: str, port: int) -> dict:
    try:
        socket.create_connection((host, port), timeout=3).close()
        return {"status": "healthy", "message": "Bağlantı kabul ediyor"}
    except OSError:
        return {"status": "unreachable", "message": "Erişilemedi"}


def _spark_health() -> dict:
    out = _probe("http://spark:4040/api/v1/applications", "Spark Connect hazır")
    if out["status"] == "healthy":
        app_id = httpx.get("http://spark:4040/api/v1/applications", timeout=5).json()[0]["id"]
        jobs = httpx.get(f"http://spark:4040/api/v1/applications/{app_id}/jobs", timeout=5).json()
        out["message"] = f"{len(jobs)} iş kaydı, {sum(j['status'] == 'FAILED' for j in jobs)} başarısız"
    return out


@app.get("/ml-ready", dependencies=[Depends(auth)])
def ml_ready():
    return {"ready": not any(map(_off, ("spark", "mlflow", "k3s")))}


@app.get("/platform", dependencies=[Depends(auth)])
def platform():
    live = serving()
    text = ", ".join(f"{k.split('-')[1]} v{v}" for k, v in live.get("versions", {}).items())
    return {"items": [
        {"name": "Apache Airflow", "role": "Orkestrasyon",
         **_probe("http://airflow:8080/api/v2/monitor/health", "Zamanlayıcı ve API yanıt veriyor")},
        {"name": "Debezium", "role": "CDC", **connector()},
        {"name": "Hadoop HDFS", "role": "Dosya deposu",
         **_probe("http://namenode:9870/", "NameNode yanıt veriyor")},
        {"name": "Hive Metastore", "role": "Iceberg kataloğu", **_port("hive-metastore", 9083)},
        {"name": "Apache Spark", "role": "Özellik ve bakım işleri", **_spark_health()},
        {"name": "MLflow", "role": "Model kaydı", **_probe("http://mlflow:5000/health", "Hazır")},
        {"name": "K3s model servisi", "role": "Model sunumu", "status": live["status"],
         "message": text or ("Kapalı (ml modunda açılır)" if live["status"] == "stopped"
                             else "Henüz dağıtılmadı veya erişilemiyor")},
    ]}
