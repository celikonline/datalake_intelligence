"""Ortam yapılandırması. Sırlar yalnız ortam değişkeni veya *_FILE ile gelir."""

import os
import re
import secrets
from pathlib import Path

import yaml

BASE = Path(__file__).resolve().parent.parent


def env(name: str, default: str = "") -> str:
    path = os.getenv(f"{name}_FILE")
    if path:
        return Path(path).read_text(encoding="utf-8").strip()
    return os.getenv(name, default).strip()


def flag(name: str, default: bool = False) -> bool:
    value = env(name)
    return value.lower() in {"1", "true", "yes", "on"} if value else default


DATA_DIR = Path(env("LAKE_DATA_DIR", "/data"))
CONFIG_DIR = Path(env("LAKE_CONFIG_DIR", str(BASE / "config")))
TENANT = env("LAKE_TENANT_ID", "default")
DEMO = flag("LAKE_DEMO")

DMS_URL = env("DMS_URL").rstrip("/")
DMS_PUBLIC_URL = env("DMS_PUBLIC_URL", DMS_URL).rstrip("/")
# DMS yalnız belirli adları kabul ediyorsa (ALLOWED_HOSTS) gönderilecek Host başlığı.
DMS_HOST = env("DMS_HOST")
DMS_TOKEN = env("DMS_TOKEN")

SYNC_MINUTES = int(env("LAKE_SYNC_MINUTES", "15"))
COOKIE_SECURE = flag("LAKE_COOKIE_SECURE")
ALLOWED_HOSTS = [
    h.strip()
    for h in env("LAKE_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if h.strip()
]
FRAME_ANCESTORS = env("LAKE_FRAME_ANCESTORS", "'none'")

KAFKA_BOOTSTRAP = env("KAFKA_BOOTSTRAP")
KAFKA_GROUP = env("KAFKA_GROUP", "dms-datalake")
OLLAMA_URL = env("OLLAMA_URL").rstrip("/")
EMBED_MODEL = env("LAKE_EMBED_MODEL", "embeddinggemma")
RAG_MIN_SCORE = float(env("LAKE_RAG_MIN_SCORE", "0.3"))

# Tam yığın (docker-compose.full.yml)
CATALOG = env("LAKE_CATALOG", "sql")  # sql: tek dosya | hive: Hive Metastore + HDFS
HIVE_URI = env("HIVE_URI")
HDFS_URI = env("HDFS_URI").rstrip("/")
CDC = flag("LAKE_CDC")  # Infina kaynakları Debezium üzerinden; yayını Airflow başlatır
WORKER_URL = env("WORKER_URL").rstrip("/")
SERVICE_KEY = env("LAKE_SERVICE_KEY")

# Zamanlanmış rapor e-postası; SMTP_HOST boşsa kapalıdır.
SMTP_HOST = env("LAKE_SMTP_HOST")
SMTP_PORT = int(env("LAKE_SMTP_PORT", "587"))
SMTP_TLS = env("LAKE_SMTP_TLS", "starttls")  # starttls | ssl | none
SMTP_USER = env("LAKE_SMTP_USER")
SMTP_PASSWORD = env("LAKE_SMTP_PASSWORD")
SMTP_FROM = env("LAKE_SMTP_FROM", SMTP_USER)
PUBLIC_URL = env("LAKE_PUBLIC_URL").rstrip("/")  # e-postadaki rapor bağlantısı

QUERY_TIMEOUT = int(env("LAKE_QUERY_TIMEOUT", "20"))
QUERY_MAX_ROWS = int(env("LAKE_QUERY_MAX_ROWS", "1000"))
QUERY_MEMORY = env("LAKE_QUERY_MEMORY", "1GB")


def session_secret() -> str:
    value = env("LAKE_SESSION_SECRET")
    if value:
        return value
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / ".session-secret"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(48), encoding="utf-8")
        path.chmod(0o600)
    return path.read_text(encoding="utf-8").strip()


def load_yaml(name: str) -> dict:
    with (CONFIG_DIR / name).open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def fold(text: str) -> str:
    """Türkçe harf ve aksana toleranslı karşılaştırma anahtarı."""
    table = str.maketrans("çğıİöşüâîûÇĞÖŞÜ", "cgiiosuaiucgosu")
    return re.sub(r"[^a-z0-9]+", " ", (text or "").translate(table).lower()).strip()
