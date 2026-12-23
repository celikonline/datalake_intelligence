"""K3s üzerinde çalışan model servisi. MLflow Registry'deki "champion" sürümleri sunar."""

import hmac
import os
from contextlib import asynccontextmanager
from datetime import date
from datetime import timedelta

import mlflow
import numpy as np
from fastapi import Depends
from fastapi import FastAPI
from fastapi import Header
from fastapi import HTTPException
from net import LAGS
from net import predict_next
from pydantic import BaseModel
from pydantic import Field

ANOMALY, FORECAST = "dinteligence-anomaly", "dinteligence-forecast"
state: dict[str, dict] = {}


def load(name: str) -> None:
    client = mlflow.MlflowClient()
    version = client.get_model_version_by_alias(name, "champion").version
    flavor = mlflow.sklearn if name == ANOMALY else mlflow.pytorch
    state[name] = {
        "version": int(version),
        "model": flavor.load_model(f"models:/{name}/{version}"),
    }


@asynccontextmanager
async def lifespan(_):
    for name in (ANOMALY, FORECAST):
        load(name)  # yüklenemezse pod hazır olmaz, eski pod hizmette kalır
    yield


app = FastAPI(title="dinteligence model servisi", lifespan=lifespan, docs_url=None, redoc_url=None)


def auth(x_serving_key: str = Header("")):
    if not hmac.compare_digest(x_serving_key.encode(), os.environ["SERVING_KEY"].encode()):
        raise HTTPException(401, "Kimlik doğrulanamadı")


@app.get("/readyz")
def ready():
    return {k: v["version"] for k, v in state.items()}


class Rows(BaseModel):
    rows: list[list[float]] = Field(max_length=100_000)


@app.post("/predict/anomaly", dependencies=[Depends(auth)])
def anomaly(body: Rows):
    m = state[ANOMALY]
    if not body.rows:
        return {"version": m["version"], "score": [], "is_anomaly": []}
    x = np.array(body.rows, dtype="float64")
    if x.ndim != 2 or x.shape[1] != m["model"].n_features_in_ or not np.isfinite(x).all():
        raise HTTPException(422, "Özellik matrisi geçersiz")
    score = -m["model"].decision_function(x)  # pozitif: anomali
    return {
        "version": m["version"],
        "score": score.round(6).tolist(),
        "is_anomaly": (score > 0).tolist(),
    }


class History(BaseModel):
    last_date: date
    values: list[float] = Field(min_length=LAGS, max_length=1000)
    horizon: int = Field(5, ge=1, le=20)


@app.post("/predict/forecast", dependencies=[Depends(auth)])
def forecast(body: History):
    m = state[FORECAST]
    values, day, out = list(body.values), body.last_date, []
    while len(out) < body.horizon:
        day += timedelta(1)
        if day.weekday() > 4:
            continue
        values.append(predict_next(m["model"], values, day.weekday()))
        out.append({"date": str(day), "value": round(values[-1], 2)})
    return {"version": m["version"], "forecast": out}
