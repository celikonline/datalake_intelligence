"""MCP Gateway: AI ajanları için salt okunur, amaca özel araçlar.

Çağıran, kendi DMS token'ıyla (Authorization: Bearer) tanınır; araçlar kiracı veya
kullanıcı parametresi almaz.
"""

from fastapi import HTTPException
from mcp.server.fastmcp import Context
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import access
from . import config
from . import insights
from . import meta
from . import query
from . import rag
from .models import METRICS

server = FastMCP(
    "Biriksin Inteligence",
    stateless_http=True,
    json_response=True,
    streamable_http_path="/",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[h + s for h in config.ALLOWED_HOSTS for s in ("", ":*")],
        allowed_origins=[
            f"{p}://{h}{s}"
            for h in config.ALLOWED_HOSTS
            for p in ("http", "https")
            for s in ("", ":*")
        ],
    ),
)


def _user(ctx: Context, permission: str, tool: str, target: str = "") -> access.User:
    user: access.User = ctx.request_context.request.state.user
    allowed = user.can(permission)
    meta.audit(user.username, f"mcp.{tool}", target, "ok" if allowed else "denied")
    if not allowed:
        raise ValueError("Bu araç için yetkiniz yok")
    return user


@server.tool()
def search_datasets(text: str, ctx: Context) -> list[dict]:
    """Yetkili veri kümelerini ad veya kolon adına göre arar."""
    user = _user(ctx, "catalog.read", "search_datasets", text)
    needle = config.fold(text)
    out = []
    for name in query.visible_tables(user):
        columns = [c["name"] for c in query.schema_of(name)]
        if needle in config.fold(" ".join([name, *columns])):
            out.append({"name": name, "columns": columns})
    return out[:20]


@server.tool()
def list_metrics(ctx: Context) -> list[dict]:
    """Semantik katmandaki göstergeleri ve kullanılabilir boyutları listeler."""
    _user(ctx, "catalog.read", "list_metrics")
    return [
        {"name": m.name, "label": m.label, "unit": m.unit, "dimensions": [*m.dims, *m.always]}
        for m in METRICS.values()
    ]


@server.tool()
def get_metric(name: str, ctx: Context, group_by: list[str] | None = None) -> dict:
    """Bir göstergeyi isteğe bağlı boyutlarla hesaplar."""
    user = _user(ctx, "query.execute", "get_metric", name)
    try:
        return query.metric(user, name, group_by or [])
    except query.QueryError as exc:
        raise ValueError(str(exc)) from exc


@server.tool()
def search_documents(question: str, ctx: Context) -> list[dict]:
    """Soruya en yakın, kullanıcının görebildiği DMS belge parçalarını getirir."""
    user = _user(ctx, "insights.ask", "search_documents", question[:200])
    try:
        return rag.search(user, question[:1000])
    except rag.RagError as exc:
        raise ValueError(str(exc)) from exc


@server.tool()
def data_quality(ctx: Context) -> list[dict]:
    """Yayındaki verinin veri kümesi bazında kalite puanları (düşükten yükseğe)."""
    _user(ctx, "read", "data_quality")
    return insights.quality_scores()


@server.tool()
def run_history(ctx: Context, limit: int = 10) -> list[dict]:
    """Son veri aktarım çalışmaları ve durumları."""
    _user(ctx, "read", "run_history")
    return meta.rows(
        "SELECT id,trigger,status,started_at,finished_at,events,error FROM runs "
        "ORDER BY started_at DESC LIMIT ?",
        (max(1, min(limit, 50)),),
    )


class Auth:
    """MCP uygulamasının önünde kimlik doğrulama."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            from starlette.concurrency import run_in_threadpool

            request = Request(scope)
            if not request.headers.get("authorization", "").lower().startswith("bearer "):
                return await JSONResponse(
                    {"detail": "Authorization: Bearer <DMS token> gerekli"}, 401,
                )(scope, receive, send)
            try:
                user = await run_in_threadpool(access.resolve, request)
            except HTTPException as exc:
                return await JSONResponse(
                    {"detail": exc.detail}, exc.status_code,
                )(scope, receive, send)
            scope.setdefault("state", {})["user"] = user
        return await self.app(scope, receive, send)
