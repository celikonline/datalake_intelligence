"""dinteligence orkestrasyonu. Airflow işi kendisi yapmaz; servisleri sırayla çağırır."""

import os
from datetime import datetime
from datetime import timedelta

import requests
from airflow.exceptions import AirflowSkipException
from airflow.sdk import dag
from airflow.sdk import task

LAKE, WORKER = "http://lake:8000/api/v1", "http://worker:8000"
KEY = {"Authorization": f"Bearer {os.environ['LAKE_SERVICE_KEY']}"}
DEFAULTS = {"retries": 2, "retry_delay": timedelta(seconds=45)}
COMMON = {
    "start_date": datetime(2026, 12, 1),
    "catchup": False,
    "max_active_runs": 1,
    "default_args": DEFAULTS,
    "tags": ["dinteligence"],
}


def call(method: str, url: str, timeout=900, **kw) -> dict:
    r = requests.request(method, url, headers=KEY, timeout=timeout, **kw)
    if not r.ok:
        raise RuntimeError(f"{url}: {r.status_code} {r.text[:500]}")
    return r.json()


def job(name: str) -> dict:
    out = call("POST", f"{WORKER}/jobs/{name}")
    print(out)
    return out


@task
def ml_ready():
    if not call("GET", f"{WORKER}/ml-ready")["ready"]:
        raise AirflowSkipException("ML servisleri kapalı (scripts/stack.ps1 -Mod ml)")


@task
def simulate_source():
    """Sentetik kaynak DB'yi bugüne taşır. Gerçek Infina DB'si bağlanınca atlanır."""
    if os.environ.get("LAKE_DEMO", "").lower() != "true":
        raise AirflowSkipException("Sentetik kaynak kapalı")
    return job("simulate")


@task(trigger_rule="none_failed")
def wait_cdc():
    """Debezium ve lake tüketicisinin kaynaktaki son değişikliğe yetiştiğini doğrular."""
    return job("wait-cdc")


@task
def lake_run():
    out = call("POST", f"{LAKE}/runs?wait=true", json={})
    print(out)
    if out["status"] not in ("success", "partial"):
        raise RuntimeError(out.get("error"))
    if out["status"] == "partial":
        raise RuntimeError(f"Kaynaklardan biri alınamadı: {out['error']}")
    return out["id"]


@dag(dag_id="dinteligence_veri", schedule="*/15 * * * *", **COMMON)
def veri():
    simulate_source() >> wait_cdc() >> lake_run()


@dag(dag_id="dinteligence_ml", schedule="0 3 * * *", **COMMON)
def ml():
    steps = [
        task(task_id=t, execution_timeout=timedelta(minutes=20))(job)(n)
        for t, n in [
            ("spark_features", "features"),
            ("train_anomaly", "train-anomaly"),
            ("train_forecast", "train-forecast"),
            ("deploy_k3s", "deploy"),
            ("score", "score"),
        ]
    ]
    for a, b in zip([ml_ready(), *steps], steps):
        a >> b


@dag(dag_id="dinteligence_bakim", schedule="30 4 * * 0", **COMMON)
def bakim():
    ml_ready() >> task(task_id="iceberg_maintenance")(job)("maintenance")


veri()
ml()
bakim()
