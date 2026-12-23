"""Infina ürün bağlantıları: REST, dosya, imzalı olay (push), Kafka ve Debezium CDC."""

import csv
import hashlib
import hmac
import json
import logging
import threading
import time
from datetime import UTC
from datetime import date
from datetime import datetime
from datetime import timedelta

import httpx

from . import config
from . import demo
from . import ingest
from . import meta
from .contracts import ENTITIES

log = logging.getLogger("lake.infina")
MODES = {"disabled", "rest", "file", "push", "cdc"}


class SourceError(Exception):
    pass


def sources() -> dict[str, dict]:
    out = {}
    for name, cfg in config.load_yaml("infina.yaml")["sources"].items():
        mode = cfg.get("mode", "disabled")
        if mode not in MODES:
            raise SourceError(f"{name}: bilinmeyen mode {mode}")
        unknown = set(cfg["entities"]) - set(ENTITIES)
        if unknown:
            raise SourceError(f"{name}: bilinmeyen varlık {sorted(unknown)}")
        if mode == "disabled" and config.DEMO:
            # Tam yığında sentetik kaynak gerçek bir PostgreSQL'den CDC ile gelir.
            mode = "cdc" if config.CDC else "demo"
        out[name] = {**cfg, "mode": mode}
    return out


def _dig(obj, path: str):
    for part in filter(None, (path or "").split(".")):
        obj = obj.get(part) if isinstance(obj, dict) else None
    return obj


def _translate(record: dict, spec: dict) -> dict:
    mapping = spec.get("map")
    out = {k: _dig(record, v) for k, v in mapping.items()} if mapping else dict(record)
    for field, table in (spec.get("values") or {}).items():
        out[field] = table.get(str(out.get(field)), out.get(field))
    return out


def _rest(cfg: dict, entity: str) -> tuple[list[dict], bool]:
    rest = cfg["rest"]
    spec = rest["entities"].get(entity)
    if spec is None:
        raise SourceError(f"{entity} için REST tanımı yok")
    base = config.env(rest["base_url_env"])
    if not base:
        raise SourceError(f"{rest['base_url_env']} tanımlı değil")
    headers, auth, kind = {"Accept": "application/json"}, None, rest.get("auth")
    if kind:
        secret = config.env(kind["secret_env"])
        if not secret:
            raise SourceError(f"{kind['secret_env']} tanımlı değil")
        if kind["type"] == "bearer":
            headers["Authorization"] = f"Bearer {secret}"
        elif kind["type"] == "header":
            headers[kind["header"]] = secret
        elif kind["type"] == "basic":
            auth = (config.env(kind["username_env"]), secret)
        else:
            raise SourceError(f"Bilinmeyen auth türü {kind['type']}")
    items, page = [], int(spec.get("first_page", 1))
    size = int(spec.get("page_size", 500))
    with httpx.Client(base_url=base, headers=headers, auth=auth, timeout=60) as c:
        while True:
            params = dict(spec.get("params") or {})
            if spec.get("page_param"):
                params[spec["page_param"]] = page
                if spec.get("page_size_param"):
                    params[spec["page_size_param"]] = size
            try:
                r = c.get(spec["path"], params=params)
                r.raise_for_status()
                # Tutarlar float'a düşmeden metin olarak taşınır.
                body = json.loads(r.text, parse_float=str)
            except httpx.HTTPStatusError as exc:
                raise SourceError(f"{entity}: HTTP {exc.response.status_code}") from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise SourceError(f"{entity}: {type(exc).__name__}") from exc
            batch = _dig(body, spec.get("items", ""))
            if not isinstance(batch, list):
                raise SourceError(f"{entity}: yanıtta kayıt listesi bulunamadı")
            items += batch
            if not spec.get("page_param") or not batch:
                break
            page += 1
            if page > 100_000:
                raise SourceError(f"{entity}: sayfalama sonlanmıyor")
    return [_translate(i, spec) for i in items], bool(spec.get("complete", False))


def _file(source: str, cfg: dict, entity: str) -> tuple[list[dict], bool]:
    folder = config.DATA_DIR / "inbox" / source
    spec = ((cfg.get("file") or {}).get("entities") or {}).get(entity, {})
    for ext in ("csv", "json", "jsonl"):
        path = folder / f"{entity}.{ext}"
        if not path.exists():
            continue
        with path.open(encoding="utf-8-sig", newline="") as fh:
            if ext == "csv":
                delimiter = (cfg.get("file") or {}).get("delimiter", ",")
                data = [
                    {k: (v if v != "" else None) for k, v in row.items() if k}
                    for row in csv.DictReader(fh, delimiter=delimiter)
                ]
            elif ext == "json":
                data = json.load(fh, parse_float=str)
            else:
                data = [json.loads(line, parse_float=str) for line in fh if line.strip()]
        return [_translate(i, spec) for i in data], True
    raise SourceError(f"{entity}: inbox/{source} altında dosya yok")


def sync(source: str, cfg: dict, run_id: str) -> dict:
    stats = {}
    for entity in cfg["entities"]:
        if cfg["mode"] == "demo":
            records, complete = demo.records(entity), True
        elif cfg["mode"] == "rest":
            records, complete = _rest(cfg, entity)
        else:
            records, complete = _file(source, cfg, entity)
        # Boş dönen tam liste, veri kaybından çok kaynak arızasıdır.
        if complete and not records and meta.one(
            "SELECT 1 x FROM state WHERE source=? AND entity=? AND deleted=0 LIMIT 1",
            (source, entity),
        ):
            raise SourceError(f"{entity}: kaynak boş liste döndürdü, silme uygulanmadı")
        stats[entity] = ingest.pull(
            source, entity, records, run_id,
            complete=complete, demo=cfg["mode"] == "demo",
        )
    return stats


# --- Push -------------------------------------------------------------------


def verify(source: str, timestamp: str, signature: str, body: bytes) -> dict | None:
    """HMAC-SHA256(secret, "<timestamp>.<body>"); 5 dakikalık pencere."""
    cfg = sources().get(source)
    secret = config.env(cfg.get("event_secret_env", "")) if cfg else ""
    if not secret or cfg["mode"] != "push":
        return None
    try:
        if abs(time.time() - int(timestamp)) > 300:
            return None
    except ValueError:
        return None
    expected = hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    given = signature.removeprefix("sha256=")
    return cfg if hmac.compare_digest(expected.encode(), given.encode()) else None


# --- Kafka ------------------------------------------------------------------

kafka_state = {"status": "disabled", "message": "KAFKA_BOOTSTRAP tanımlı değil"}


def _debezium(value: dict, source: str, entity: str) -> dict:
    """Debezium değişiklik kaydını ortak olay zarfına çevirir."""
    op = {"r": "insert", "c": "insert", "u": "update", "d": "delete"}.get(value.get("op"))
    payload = dict(value.get("before" if op == "delete" else "after") or {})
    for f in ENTITIES[entity].fields:
        if f.type == "date" and isinstance(payload.get(f.name), int):
            payload[f.name] = str(date(1970, 1, 1) + timedelta(payload[f.name]))
    origin = value.get("source") or {}
    key = ENTITIES[entity].key_of(payload)
    return {
        "source": source,
        "entity": entity,
        "operation": op,
        # LSN + anahtar: bağlayıcı kaldığı yerden tekrar gönderirse kimlik aynı kalır.
        "eventId": f"{origin.get('lsn')}:{key}:{value.get('op')}",
        "occurredAt": datetime.fromtimestamp(int(origin["ts_ms"]) / 1000, UTC).isoformat(),
        "sourceOffset": str(origin.get("lsn")),
        "payload": payload,
    }


def _envelope(m, source: str, entity: str) -> dict:
    try:
        env = json.loads(m.value(), parse_float=str)
        if not isinstance(env, dict):
            raise ValueError("nesne değil")
        if m.topic().startswith("cdc."):
            return _debezium(env, source, entity)
    except (ValueError, TypeError, KeyError):
        return {"raw": repr(m.value())[:500]}
    env.setdefault("sourceOffset", f"{m.partition()}:{m.offset()}")
    # Konu ile zarf uyuşmuyorsa varlık boşaltılır, olay karantinaya düşer.
    return env if env.get("entity") == entity else {**env, "entity": ""}


def _kafka_loop(stop: threading.Event) -> None:
    from confluent_kafka import Consumer
    from confluent_kafka import KafkaError

    topics = {
        f"{'infina' if cfg['mode'] == 'push' else 'cdc'}.{s}.{e}": (s, e)
        for s, cfg in sources().items()
        if cfg["mode"] in ("push", "cdc")
        for e in cfg["entities"]
    }
    if not topics:
        kafka_state.update(status="idle", message="push veya cdc modunda kaynak yok")
        return
    consumer = Consumer(
        {
            "bootstrap.servers": config.KAFKA_BOOTSTRAP,
            "group.id": config.KAFKA_GROUP,
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
            "topic.metadata.refresh.interval.ms": 10000,
        },
    )
    consumer.subscribe(list(topics))
    kafka_state.update(status="healthy", message=f"{len(topics)} konu dinleniyor", offsets={})
    try:
        while not stop.is_set():
            batch: dict[str, list] = {}
            messages = consumer.consume(2000, timeout=1.0)
            offsets = {}
            for m in messages:
                if m.error():
                    if m.error().code() == KafkaError.UNKNOWN_TOPIC_OR_PART:
                        continue  # konu ilk olayla oluşur
                    kafka_state.update(message=m.error().str())
                    continue
                if m.value() is None:
                    continue  # tombstone
                source, entity = topics[m.topic()]
                batch.setdefault(source, []).append(_envelope(m, source, entity))
                offsets[f"{m.topic()}[{m.partition()}]"] = m.offset()
            for source, envelopes in batch.items():
                cfg = sources()[source]
                # Sentetik kaynak DB'den gelen satırlar sentetik olarak işaretlenir.
                ingest.push(
                    source, envelopes, cfg["entities"],
                    demo=cfg["mode"] == "cdc" and config.DEMO,
                )
                count = meta.one(
                    "SELECT count(*) n FROM state WHERE source=? AND deleted=0", (source,),
                )["n"]
                label = "Debezium CDC" if cfg["mode"] == "cdc" else "Kafka"
                meta.source_status(source, "healthy", f"{label} olayları alınıyor", count)
            if offsets:
                consumer.commit(asynchronous=False)  # Bronze yazıldıktan sonra
                kafka_state["offsets"].update(offsets)
                kafka_state.update(status="healthy", message=f"{len(topics)} konu dinleniyor")
    finally:
        consumer.close()


def start_kafka(stop: threading.Event) -> threading.Thread | None:
    if not config.KAFKA_BOOTSTRAP:
        return None

    def run():
        while not stop.is_set():
            try:
                return _kafka_loop(stop)
            except Exception as exc:
                log.exception("Kafka tüketicisi durdu")
                kafka_state.update(status="error", message=type(exc).__name__)
                stop.wait(10)

    thread = threading.Thread(target=run, name="kafka", daemon=True)
    thread.start()
    return thread
