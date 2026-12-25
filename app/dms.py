"""DMS (paperless tabanlı Sense DMS) istemcisi: kimlik, belge üst verisi, silmeler."""

import hashlib
import time

import httpx

from . import config

ACCEPT = "application/json; version=10"
FIELDS = (
    "id,title,correspondent,document_type,tags,created,added,modified,mime_type,"
    "page_count,versions,custom_fields,owner,permissions"
)


class DmsError(Exception):
    pass


def client(token: str | None = None) -> httpx.Client:
    if not config.DMS_URL:
        raise DmsError("DMS_URL tanımlı değil")
    headers = {"Accept": ACCEPT}
    if config.DMS_HOST:
        headers["Host"] = config.DMS_HOST
    if token:
        headers["Authorization"] = f"Token {token}"
    return httpx.Client(base_url=config.DMS_URL, headers=headers, timeout=60)


def _get(c: httpx.Client, path: str, **params):
    try:
        r = c.get(path, params=params)
    except httpx.HTTPError as exc:
        raise DmsError(f"DMS'e erişilemedi ({type(exc).__name__})") from exc
    if r.status_code in (401, 403):
        raise DmsError(f"DMS erişimi reddedildi ({r.status_code}): token veya yetki")
    if r.status_code != 200:
        raise DmsError(f"DMS {path} yanıtı {r.status_code}")
    return r.json()


def _all(c: httpx.Client, path: str, **params) -> list[dict]:
    items, page = [], 1
    while True:
        data = _get(c, path, page=page, page_size=500, **params)
        items += data["results"]
        if not data.get("next"):
            return items
        page += 1


def service_client() -> httpx.Client:
    if not config.DMS_TOKEN:
        raise DmsError("DMS_TOKEN tanımlı değil")
    return client(config.DMS_TOKEN)


def _match(text: str | None, table: dict[str, list[str]], *, exact=False) -> str | None:
    folded = config.fold(text or "")
    for code, words in table.items():
        for word in map(config.fold, words):
            if folded and (folded == word if exact else word in folded):
                return code
    return None


def _custom_values(doc: dict, fields: dict[int, dict]) -> dict[str, object]:
    out = {}
    for item in doc.get("custom_fields") or []:
        field, value = fields.get(item["field"]), item.get("value")
        if not field:
            continue
        if field["data_type"] == "select" and value is not None:
            options = (field.get("extra_data") or {}).get("select_options") or []
            value = next((o["label"] for o in options if o.get("id") == value), None)
        out[config.fold(field["name"])] = value
    return out


def fetch(known: list[str] = ()) -> dict[str, list[dict]]:
    """Belgelerin yalnız üst verisini alır; OCR metni ve dosya içeriği alınmaz."""
    cfg = config.load_yaml("dms.yaml")
    names = {k: config.fold(v) for k, v in cfg["custom_fields"].items()}
    with service_client() as c:
        me = _get(c, "/api/ui_settings/")["user"]
        if not me["is_superuser"]:
            # Kısmi görünürlük, görünmeyen belgeleri silinmiş sanmamıza yol açardı.
            raise DmsError(
                "Servis hesabı DMS'te süper kullanıcı değil; belge listesi eksik olur",
            )
        types = {t["id"]: t["name"] for t in _all(c, "/api/document_types/")}
        people = {t["id"]: t["name"] for t in _all(c, "/api/correspondents/")}
        tags = {t["id"]: t["name"] for t in _all(c, "/api/tags/")}
        fields = {f["id"]: f for f in _all(c, "/api/custom_fields/")}
        query = {"ordering": "id", "full_perms": "true", "fields": FIELDS}
        docs = {d["id"]: d for d in _all(c, "/api/documents/", **query)}
        # Sayfalama sırasında silme olursa sonraki kayıtlar kayıp atlanabilir.
        # Listede görünmeyen bilinen belgeler silinmiş sayılmadan önce tek tek sorulur.
        missing = [i for i in known if int(i) not in docs]
        for i in range(0, len(missing), 100):
            chunk = ",".join(missing[i : i + 100])
            docs |= {
                d["id"]: d for d in _all(c, "/api/documents/", id__in=chunk, **query)
            }

    documents, approvals = [], []
    for d in docs.values():
        custom = _custom_values(d, fields)
        versions = d.get("versions") or []
        newest = versions[0] if versions else {}
        view = (d.get("permissions") or {}).get("view") or {}
        doc_type = types.get(d.get("document_type"))

        def text(field, custom=custom):
            value = custom.get(names[field])
            return str(value).strip() or None if value is not None else None

        documents.append(
            {
                "document_id": str(d["id"]),
                "title": d.get("title"),
                "document_class": _match(doc_type, cfg["document_classes"]) or "DIGER",
                "document_type": doc_type,
                "correspondent": people.get(d.get("correspondent")),
                "customer_no": text("customer_no"),
                "fund_code": text("fund_code"),
                "tags": sorted(tags[t] for t in d.get("tags") or [] if t in tags),
                "mime_type": d.get("mime_type"),
                "page_count": d.get("page_count"),
                "created": (d.get("created") or "")[:10] or None,
                "added": d.get("added"),
                "modified": d.get("modified"),
                "version_id": newest.get("id"),
                "version_count": len(versions) or 1,
                "version_label": newest.get("version_label"),
                "checksum": newest.get("checksum"),
                "owner_id": d.get("owner"),
                "view_users": sorted(view.get("users") or []),
                "view_groups": sorted(view.get("groups") or []),
            },
        )
        status = text("approval_status")
        if status:
            approvals.append(
                {
                    "approval_no": f"ONY-{d['id']}",
                    "document_id": str(d["id"]),
                    "employee_no": text("approver"),
                    # Tanınmayan durum olduğu gibi geçer; kalite kuralı yakalar.
                    "approval_status": _match(
                        status, cfg["approval_statuses"], exact=True
                    )
                    or status,
                    "approval_date": text("approval_date"),
                },
            )
    return {"document": documents, "approval": approvals}


def search(text: str) -> list[str]:
    """DMS tam metin araması. Sonuç yetki süzgecinden geçirilmeden kullanılmaz."""
    words = [w for w in config.fold(text).split() if len(w) > 3][:12]
    if not words:
        return []
    with service_client() as c:
        found = _get(c, "/api/documents/", query=" OR ".join(words), page_size=20, fields="id")
    return [str(d["id"]) for d in found["results"]]


def contents(ids: list[str]) -> list[dict]:
    """Seçilen belgelerin metni ve güncel yetkisi; saklanmaz."""
    if not ids:
        return []
    with service_client() as c:
        return _all(
            c, "/api/documents/", id__in=",".join(ids), full_perms="true",
            fields="id,title,content,owner,permissions",
        )


# --- Kimlik -----------------------------------------------------------------

_users: dict[str, tuple[float, dict]] = {}
USER_TTL = 120


def obtain_token(username: str, password: str, code: str | None) -> str | None:
    """Parola lake'te saklanmaz; DMS doğrular. None: kimlik bilgisi hatalı."""
    body = {"username": username, "password": password}
    if code:
        body["code"] = code
    with client() as c:
        try:
            r = c.post("/api/token/", json=body)
        except httpx.HTTPError as exc:
            raise DmsError("DMS'e erişilemedi") from exc
    if r.status_code == 429:
        raise DmsError("Çok fazla deneme; biraz sonra yeniden deneyin")
    if r.status_code == 400:
        return None
    if r.status_code != 200:
        raise DmsError(f"DMS kimlik doğrulama yanıtı {r.status_code}")
    return r.json()["token"]


def token_owner(token: str) -> str | None:
    """Kullanıcının kendi DMS token'ını kullanıcı adına çözer (API ve MCP)."""
    key = "t:" + hashlib.sha256(token.encode()).hexdigest()
    hit = _users.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]["username"]
    with client(token) as c:
        try:
            r = c.get("/api/ui_settings/")
        except httpx.HTTPError as exc:
            raise DmsError("DMS'e erişilemedi") from exc
    if r.status_code != 200:
        return None
    name = r.json()["user"]["username"]
    _users[key] = (time.monotonic() + USER_TTL, {"username": name})
    return name


_groups: tuple[float, dict[int, str]] = (0.0, {})


def groups() -> dict[int, str]:
    """DMS grupları (kimlik → ad); kısa süre önbelleklenir."""
    global _groups
    if _groups[0] <= time.monotonic():
        with service_client() as c:
            found = {g["id"]: g["name"] for g in _all(c, "/api/groups/")}
        _groups = (time.monotonic() + USER_TTL, found)
    return _groups[1]


def user(username: str) -> dict | None:
    """Güncel grup/yetki; kısa süre önbelleklenir, DMS'teki iptal gecikmez."""
    hit = _users.get("u:" + username)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    with service_client() as c:
        found = [
            u
            for u in _all(c, "/api/users/", username__iexact=username)
            if u["username"] == username
        ]
        if not found or not found[0]["is_active"]:
            _users.pop("u:" + username, None)
            return None
        u = found[0]
        groups = {g["id"]: g["name"] for g in _all(c, "/api/groups/")}
    perms = {p.split(".")[-1] for p in u["user_permissions"] + list(u["inherited_permissions"])}
    info = {
        "id": u["id"],
        "username": u["username"],
        "name": " ".join(filter(None, [u["first_name"], u["last_name"]])) or username,
        "email": u.get("email") or "",
        "is_superuser": u["is_superuser"],
        "group_ids": u["groups"],
        "groups": [groups[g] for g in u["groups"] if g in groups],
        "can_view_documents": u["is_superuser"] or "view_document" in perms,
    }
    _users["u:" + username] = (time.monotonic() + USER_TTL, info)
    return info
