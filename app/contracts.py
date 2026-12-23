"""Kanonik varlık sözleşmeleri.

Her kaynak (DMS, Infina ürünleri) kendi alanlarını bu sözleşmeye eşler. Staging
tipleri, kalite kuralları, Data Vault ve maskeleme bu tanımdan türetilir.
"""

from dataclasses import dataclass

SQL_TYPES = {
    "str": "VARCHAR",
    "int": "BIGINT",
    "dec": "DECIMAL(24,6)",
    "date": "DATE",
    "ts": "TIMESTAMPTZ",
    "ints": "BIGINT[]",
    "strs": "VARCHAR[]",
}


@dataclass(frozen=True)
class F:
    name: str
    type: str = "str"
    required: bool = False
    pii: str | None = None  # name | id | contact
    enum: tuple[str, ...] | None = None
    positive: bool = False
    ref: str | None = None


@dataclass(frozen=True)
class Entity:
    name: str
    label: str
    key: tuple[str, ...]
    fields: tuple[F, ...]

    def key_of(self, payload: dict) -> str | None:
        parts = [payload.get(k) for k in self.key]
        if any(p is None or str(p).strip() == "" for p in parts):
            return None
        return "|".join(str(p).strip() for p in parts)


ENTITIES: dict[str, Entity] = {
    e.name: e
    for e in (
        Entity(
            "customer",
            "Müşteri bilgileri",
            ("customer_no",),
            (
                F("customer_no", required=True),
                F("full_name", required=True, pii="name"),
                F("customer_type", required=True, enum=("BIREYSEL", "KURUMSAL")),
                F("identity_no", pii="id"),
                F("email", pii="contact"),
                F("phone", pii="contact"),
                F("segment"),
                F("risk_profile", enum=("DUSUK", "ORTA", "YUKSEK")),
                F("kyc_date", "date"),
                F("status", required=True, enum=("AKTIF", "PASIF")),
            ),
        ),
        Entity(
            "account",
            "Hesaplar",
            ("account_no",),
            (
                F("account_no", required=True),
                F("customer_no", required=True, ref="customer"),
                F("account_type"),
                F("currency", required=True),
                F("status", required=True, enum=("ACIK", "KAPALI", "BLOKELI")),
                F("opened_at", "date"),
                F("branch"),
            ),
        ),
        Entity(
            "transaction",
            "Hesap hareketleri, takas ve saklama",
            ("transaction_no",),
            (
                F("transaction_no", required=True),
                F("account_no", required=True, ref="account"),
                F("order_no", ref="order"),
                F("transaction_type", required=True),
                F("amount", "dec", required=True),
                F("currency", required=True),
                F("transaction_date", "date", required=True),
                F("settlement_date", "date"),
                F("settlement_status", enum=("BEKLIYOR", "TAMAMLANDI", "BASARISIZ")),
            ),
        ),
        Entity(
            "instrument",
            "Finansal araçlar",
            ("symbol",),
            (
                F("symbol", required=True),
                F("name", required=True),
                F("instrument_type", required=True),
                F("sector"),
                F("currency", required=True),
                F("isin"),
            ),
        ),
        Entity(
            "price",
            "Piyasa fiyatları",
            ("symbol", "price_date"),
            (
                F("symbol", required=True, ref="instrument"),
                F("price_date", "date", required=True),
                F("close_price", "dec", required=True, positive=True),
            ),
        ),
        Entity(
            "order",
            "Emir ve işlem kayıtları",
            ("order_no",),
            (
                F("order_no", required=True),
                F("account_no", required=True, ref="account"),
                F("symbol", required=True, ref="instrument"),
                F("side", required=True, enum=("ALIS", "SATIS")),
                F("quantity", "dec", required=True, positive=True),
                F("price", "dec", required=True, positive=True),
                F("currency", required=True),
                F("order_date", "date", required=True),
                F("order_hour", "int"),
                F("status", required=True, enum=("ACIK", "GERCEKLESTI", "IPTAL")),
                F("channel"),
            ),
        ),
        Entity(
            "fund",
            "Fonlar",
            ("fund_code",),
            (
                F("fund_code", required=True),
                F("name", required=True),
                F("fund_type"),
                F("currency", required=True),
                F("risk_level", "int"),
                F("status", required=True, enum=("AKTIF", "PASIF")),
            ),
        ),
        Entity(
            "fund_valuation",
            "Fon performans verileri",
            ("fund_code", "valuation_date"),
            (
                F("fund_code", required=True, ref="fund"),
                F("valuation_date", "date", required=True),
                F("nav_per_share", "dec", required=True, positive=True),
                F("total_value", "dec", required=True, positive=True),
                F("investor_count", "int"),
            ),
        ),
        Entity(
            "portfolio",
            "Portföyler",
            ("portfolio_code",),
            (
                F("portfolio_code", required=True),
                F("fund_code", ref="fund"),
                F("name", required=True),
                F("manager_no", ref="employee"),
            ),
        ),
        Entity(
            "position",
            "Portföy dağılımları",
            ("portfolio_code", "symbol", "position_date"),
            (
                F("portfolio_code", required=True, ref="portfolio"),
                F("symbol", required=True, ref="instrument"),
                F("position_date", "date", required=True),
                F("quantity", "dec", required=True),
                F("market_value", "dec", required=True),
                F("currency", required=True),
            ),
        ),
        Entity(
            "employee",
            "Çalışanlar",
            ("employee_no",),
            (
                F("employee_no", required=True),
                F("full_name", required=True, pii="name"),
                F("department"),
                F("title"),
                F("status", required=True, enum=("AKTIF", "PASIF")),
            ),
        ),
        Entity(
            "risk_event",
            "Risk ve uyum verileri",
            ("event_no",),
            (
                F("event_no", required=True),
                F("customer_no", ref="customer"),
                F("event_type", required=True),
                F("severity", required=True, enum=("DUSUK", "ORTA", "YUKSEK")),
                F("event_date", "date", required=True),
                F("status", required=True, enum=("ACIK", "KAPALI")),
            ),
        ),
        Entity(
            "ledger_entry",
            "Muhasebe kayıtları",
            ("entry_no",),
            (
                F("entry_no", required=True),
                F("voucher_no", required=True),
                F("gl_account", required=True),
                F("debit", "dec", required=True),
                F("credit", "dec", required=True),
                F("currency", required=True),
                F("entry_date", "date", required=True),
            ),
        ),
        Entity(
            "crm_activity",
            "CRM ve ERP verileri",
            ("activity_no",),
            (
                F("activity_no", required=True),
                F("customer_no", required=True, ref="customer"),
                F("activity_type", required=True),
                F("channel"),
                F("activity_date", "date", required=True),
            ),
        ),
        Entity(
            "document",
            "DYS belgeleri (üst veri)",
            ("document_id",),
            (
                F("document_id", required=True),
                F("title"),
                F("document_class", required=True),
                F("document_type"),
                F("correspondent"),
                F("customer_no", ref="customer"),
                F("fund_code", ref="fund"),
                F("tags", "strs"),
                F("mime_type"),
                F("page_count", "int"),
                F("created", "date"),
                F("added", "ts"),
                F("modified", "ts"),
                F("version_id", "int"),
                F("version_count", "int"),
                F("version_label"),
                F("checksum"),
                # DMS görüntüleme yetkileri: satır bazlı erişim bundan uygulanır.
                F("owner_id", "int"),
                F("view_users", "ints"),
                F("view_groups", "ints"),
            ),
        ),
        Entity(
            "approval",
            "Belge onayları",
            ("approval_no",),
            (
                F("approval_no", required=True),
                F("document_id", required=True, ref="document"),
                F("employee_no", ref="employee"),
                F(
                    "approval_status",
                    required=True,
                    enum=("BEKLIYOR", "ONAYLANDI", "REDDEDILDI"),
                ),
                F("approval_date", "date"),
            ),
        ),
    )
}

PII = {f.name: f.pii for e in ENTITIES.values() for f in e.fields if f.pii}
