"""Kimlik ve yetki. Kimlik DMS'ten, roller DMS grup adlarından gelir."""

import hmac
from dataclasses import dataclass
from dataclasses import field

from fastapi import Depends
from fastapi import HTTPException
from fastapi import Request
from itsdangerous import BadSignature
from itsdangerous import URLSafeTimedSerializer

from . import config
from . import dms

COOKIE = "lake_session"
SESSION_SECONDS = 8 * 3600

READER = {"read", "catalog.read", "query.execute", "insights.ask", "report.write"}
ROLES: dict[str, tuple[str, set[str]]] = {
    "admin": (
        "DataLake Admin",
        READER | {"source.manage", "pipeline.run", "model.promote", "audit.read", "pii.read",
                  "raw.read"},
    ),
    "engineer": ("DataLake Engineer", READER | {"source.manage", "pipeline.run", "model.promote"}),
    "compliance": ("DataLake Compliance", READER | {"pii.read", "audit.read"}),
    "analyst": ("DataLake Analyst", READER),
}


@dataclass(frozen=True)
class User:
    id: int
    username: str
    name: str
    is_superuser: bool
    group_ids: tuple[int, ...]
    can_view_documents: bool
    roles: tuple[str, ...]
    permissions: frozenset[str] = field(default_factory=frozenset)

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def can_layer(self, layer: str) -> bool:
        # Ham olay gövdesi maskelenemez ve satır yetkisi taşımaz; yalnız DMS
        # süper kullanıcısı raw.read ile görür.
        return self.can("raw.read") and self.is_superuser if layer == "raw" else True


def build_user(info: dict) -> User | None:
    names = {config.fold(g) for g in info["groups"]}
    roles = [r for r, (group, _) in ROLES.items() if config.fold(group) in names]
    if info["is_superuser"] and "admin" not in roles:
        roles.insert(0, "admin")
    if not roles:
        return None
    return User(
        id=info["id"],
        username=info["username"],
        name=info["name"],
        is_superuser=info["is_superuser"],
        group_ids=tuple(info["group_ids"]),
        can_view_documents=info["can_view_documents"],
        roles=tuple(roles),
        permissions=frozenset().union(*(ROLES[r][1] for r in roles)),
    )


def serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(config.session_secret(), salt="lake-session")


# Airflow ve iş yürütücü. Belge, kişisel veri veya sorgu yetkisi yoktur.
SERVICE = User(
    id=-1, username="service:airflow", name="Airflow", is_superuser=False, group_ids=(),
    can_view_documents=False, roles=(), permissions=frozenset({"pipeline.run", "internal"}),
)


def resolve(request: Request) -> User:
    header = request.headers.get("authorization", "")
    if config.SERVICE_KEY and hmac.compare_digest(
        header.encode(), f"Bearer {config.SERVICE_KEY}".encode(),
    ):
        return SERVICE
    try:
        if header.lower().startswith("bearer "):
            username = dms.token_owner(header[7:].strip())
        else:
            cookie = request.cookies.get(COOKIE)
            if not cookie:
                raise HTTPException(401, "Oturum açmanız gerekiyor")
            try:
                username = serializer().loads(cookie, max_age=SESSION_SECONDS)
            except BadSignature:
                raise HTTPException(401, "Oturum süresi doldu") from None
            # Çerezle gelen yazma isteği yalnız kendi arayüzümüzden kabul edilir.
            if request.method not in ("GET", "HEAD") and (
                request.headers.get("x-lake-request") != "1"
            ):
                raise HTTPException(403, "İstek doğrulanamadı")
        info = dms.user(username) if username else None
    except dms.DmsError as exc:
        raise HTTPException(503, f"Kimlik doğrulanamadı: {exc}") from exc
    if info is None:
        raise HTTPException(401, "Kimlik bilgisi geçersiz")
    user = build_user(info)
    if user is None:
        raise HTTPException(
            403, "Data Lake erişiminiz yok. DMS'te bir DataLake grubuna eklenmelisiniz.",
        )
    return user


def need(permission: str):
    def check(user: User = Depends(resolve)) -> User:
        if not user.can(permission):
            raise HTTPException(403, "Bu işlem için yetkiniz yok")
        return user

    return check
