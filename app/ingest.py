"""Olay alımı: değişiklik tespiti, idempotency, Bronze'a ekleme, karantina."""

import hashlib
import json
import threading
import uuid
from collections.abc import Iterable
from datetime import UTC
from datetime import datetime

import pyarrow as pa

from . import config
from . import lake
from . import meta
from .contracts import ENTITIES

SCHEMA_VERSION = 1
_lock = threading.RLock()


def canonical(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)


def digest(*parts) -> str:
    return hashlib.sha256("\x1f".join(map(str, parts)).encode()).hexdigest()


def _append(events: list[dict]) -> None:
    by_entity: dict[str, list[dict]] = {}
    for e in events:
        by_entity.setdefault(e["entity"], []).append(e)
    for entity, batch in by_entity.items():
        lake.write(
            f"raw.{entity}",
            pa.Table.from_pylist(batch, schema=lake.RAW_SCHEMA),
            append=True,
        )


def _event(source, entity, op, key, payload, seq, run_id, demo, **over) -> dict:
    ts = datetime.now(UTC)
    body = canonical(payload)
    return {
        "event_id": digest(config.TENANT, source, entity, key, op, seq, body),
        "tenant_id": config.TENANT,
        "source": source,
        "entity": entity,
        "operation": op,
        "business_key": key,
        "occurred_at": ts,
        "source_offset": str(seq),
        "schema_version": SCHEMA_VERSION,
        "seq": seq,
        "payload": body,
        "run_id": run_id,
        "ingested_at": ts,
        "is_demo": demo,
        **over,
    }


def _commit(events: list[dict], seen: Iterable[tuple[str, str]] = ()) -> None:
    """Önce Bronze, sonra durum. Araya kesinti girerse aynı event_id yeniden
    üretilir ve staging tekrarı eler."""
    if events:
        _append(events)
    with meta.tx() as c:
        c.executemany(
            "INSERT INTO state VALUES(?,?,?,?,?,?,?) ON CONFLICT(source,entity,key) "
            "DO UPDATE SET hash=excluded.hash, seq=excluded.seq, "
            "deleted=excluded.deleted, occurred_at=excluded.occurred_at "
            "WHERE excluded.occurred_at >= state.occurred_at",
            [
                (
                    e["source"],
                    e["entity"],
                    e["business_key"],
                    digest(e["payload"]),
                    e["seq"],
                    int(e["operation"] == "D"),
                    e["occurred_at"].isoformat(timespec="microseconds"),
                )
                for e in events
            ],
        )
        c.executemany("INSERT OR IGNORE INTO seen_events VALUES(?,?)", list(seen))
        if events:
            c.execute(
                "INSERT INTO kv VALUES('pending','true') "
                "ON CONFLICT(key) DO UPDATE SET value='true'",
            )


def quarantine(origin, source, entity, key, reason, payload, run_id="") -> None:
    body = payload if isinstance(payload, str) else canonical(payload)
    qid = digest(origin, source, entity, key, reason, body)[:32]
    meta.conn().execute(
        "INSERT OR IGNORE INTO quarantine VALUES(?,?,?,?,?,?,?,?,?)",
        (qid, origin, run_id, source, entity, key, reason, body[:20000], meta.now()),
    )


def pull(
    source: str,
    entity: str,
    records: list[dict],
    run_id: str,
    *,
    complete: bool,
    demo: bool = False,
) -> dict[str, int]:
    """Kaynaktan okunan listeyi son bilinen durumla karşılaştırıp I/U/D üretir."""
    contract = ENTITIES[entity]
    with _lock:
        known = {
            r["key"]: r
            for r in meta.rows(
                "SELECT key,hash,seq,deleted FROM state WHERE source=? AND entity=?",
                (source, entity),
            )
        }
        events, seen, rejected = [], set(), 0
        for payload in records:
            key = contract.key_of(payload)
            if key is None:
                rejected += 1
                quarantine(
                    "ingest", source, entity, "", "İş anahtarı boş", payload, run_id
                )
                continue
            if key in seen:
                rejected += 1
                quarantine(
                    "ingest", source, entity, key, "Kaynakta tekrar eden anahtar",
                    payload, run_id,
                )
                continue
            seen.add(key)
            prev = known.get(key)
            if prev and not prev["deleted"] and prev["hash"] == digest(canonical(payload)):
                continue
            op = "U" if prev and not prev["deleted"] else "I"
            seq = (prev["seq"] if prev else 0) + 1
            events.append(_event(source, entity, op, key, payload, seq, run_id, demo))
        if complete:
            missing = [k for k, r in known.items() if not r["deleted"] and k not in seen]
            events += [
                _event(source, entity, "D", k, {}, known[k]["seq"] + 1, run_id, demo)
                for k in missing
            ]
        _commit(events)
    counts = {"read": len(records), "rejected": rejected, "I": 0, "U": 0, "D": 0}
    for e in events:
        counts[e["operation"]] += 1
    return counts


def _parse_time(value) -> datetime:
    ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if ts.tzinfo is None:
        raise ValueError("occurredAt saat dilimi içermeli")
    return ts.astimezone(UTC)


def push(
    source: str, envelopes: list, allowed: Iterable[str], *, demo: bool = False,
) -> dict[str, int]:
    """Zarf: source, entity, operation, eventId, tenant, occurredAt,
    schemaVersion, sourceOffset, payload."""
    allowed = set(allowed)
    result = {"accepted": 0, "duplicate": 0, "rejected": 0}
    with _lock:
        events, seen, batch_ids, seqs = [], [], set(), {}
        for env in envelopes:
            if not isinstance(env, dict):
                result["rejected"] += 1
                quarantine("event", source, "", "", "Zarf nesne değil", {"raw": env})
                continue
            entity = str(env.get("entity") or "")
            event_id = str(env.get("eventId") or "")
            payload = env.get("payload")
            key = ""
            try:
                if env.get("source") != source:
                    raise ValueError("source kimliği doğrulanan kaynakla uyuşmuyor")
                if env.get("tenant", config.TENANT) != config.TENANT:
                    raise ValueError("tenant bu kuruluma ait değil")
                if entity not in allowed:
                    raise ValueError("Varlık bu kaynak için izinli değil")
                if not event_id:
                    raise ValueError("eventId zorunlu")
                op = {"insert": "I", "update": "U", "delete": "D"}.get(
                    str(env.get("operation")).lower(),
                )
                if op is None:
                    raise ValueError("operation insert/update/delete olmalı")
                if int(env.get("schemaVersion", SCHEMA_VERSION)) != SCHEMA_VERSION:
                    raise ValueError("Desteklenmeyen schemaVersion")
                if not isinstance(payload, dict):
                    raise ValueError("payload nesne olmalı")
                key = ENTITIES[entity].key_of(payload)
                if key is None:
                    raise ValueError("payload iş anahtarını içermiyor")
                occurred = _parse_time(env.get("occurredAt"))
            except (ValueError, TypeError) as exc:
                result["rejected"] += 1
                quarantine("event", source, entity, key or "", str(exc), env)
                continue
            if event_id in batch_ids or meta.one(
                "SELECT 1 x FROM seen_events WHERE source=? AND event_id=?",
                (source, event_id),
            ):
                result["duplicate"] += 1
                continue
            batch_ids.add(event_id)
            if (entity, key) not in seqs:
                prev = meta.one(
                    "SELECT seq FROM state WHERE source=? AND entity=? AND key=?",
                    (source, entity, key),
                )
                seqs[(entity, key)] = prev["seq"] if prev else 0
            seqs[(entity, key)] += 1
            events.append(
                _event(
                    source, entity, op, key, {} if op == "D" else payload,
                    seqs[(entity, key)], f"push-{uuid.uuid4().hex[:8]}", demo,
                    event_id=digest(config.TENANT, source, event_id),
                    occurred_at=occurred,
                    source_offset=str(env.get("sourceOffset") or ""),
                ),
            )
            seen.append((source, event_id))
            result["accepted"] += 1
        _commit(events, seen)
    return result
