"""Data Vault 2.0, Business Vault, Data Mart ve semantik katman tanımları."""

from dataclasses import dataclass

# --- Data Vault -------------------------------------------------------------

# hub -> (iş anahtarı kolonu, [(varlık, kolon) ...] anahtarın geçtiği yerler)
HUBS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "customer": (
        "customer_no",
        [("customer", "customer_no"), ("account", "customer_no"), ("document", "customer_no")],
    ),
    "account": (
        "account_no",
        [("account", "account_no"), ("transaction", "account_no"), ("order", "account_no")],
    ),
    "fund": (
        "fund_code",
        [
            ("fund", "fund_code"),
            ("fund_valuation", "fund_code"),
            ("portfolio", "fund_code"),
            ("document", "fund_code"),
        ],
    ),
    "document": ("document_id", [("document", "document_id"), ("approval", "document_id")]),
    "order": ("order_no", [("order", "order_no"), ("transaction", "order_no")]),
    "instrument": (
        "symbol",
        [
            ("instrument", "symbol"),
            ("order", "symbol"),
            ("position", "symbol"),
            ("price", "symbol"),
        ],
    ),
    "employee": (
        "employee_no",
        [("employee", "employee_no"), ("approval", "employee_no"), ("portfolio", "manager_no")],
    ),
    # Link'lerin karşı ucu olan yardımcı hub'lar.
    "transaction": ("transaction_no", [("transaction", "transaction_no")]),
    "portfolio": ("portfolio_code", [("portfolio", "portfolio_code"), ("position", "portfolio_code")]),
    "approval": ("approval_no", [("approval", "approval_no")]),
}

# link -> (varlık, {hub: varlıktaki kolon}, açıklama)
LINKS: dict[str, tuple[str, dict[str, str], str]] = {
    "customer_account": (
        "account",
        {"customer": "customer_no", "account": "account_no"},
        "Customer–Account",
    ),
    "account_transaction": (
        "transaction",
        {"account": "account_no", "transaction": "transaction_no"},
        "Account–Transaction",
    ),
    "fund_portfolio": (
        "portfolio",
        {"fund": "fund_code", "portfolio": "portfolio_code"},
        "Fund–Portfolio",
    ),
    "customer_document": (
        "document",
        {"customer": "customer_no", "document": "document_id"},
        "Customer–Document",
    ),
    "order_transaction": (
        "transaction",
        {"order": "order_no", "transaction": "transaction_no"},
        "Order–Transaction",
    ),
    "portfolio_instrument": (
        "position",
        {"portfolio": "portfolio_code", "instrument": "symbol"},
        "Portfolio–Instrument",
    ),
    "document_approval": (
        "approval",
        {"document": "document_id", "approval": "approval_no"},
        "Document–Approval",
    ),
}

# satellite -> (varlık, üst hub, açıklama)
SATS: dict[str, tuple[str, str, str]] = {
    "customer_info": ("customer", "customer", "Müşteri bilgi geçmişi"),
    "account_status": ("account", "account", "Hesap durum geçmişi"),
    "fund_valuation": ("fund_valuation", "fund", "Fon değerleme geçmişi"),
    "document_version": ("document", "document", "Belge versiyon geçmişi"),
    "order_status": ("order", "order", "Emir durum geçmişi"),
    "instrument_info": ("instrument", "instrument", "Finansal araç geçmişi"),
    "approval_status": ("approval", "approval", "Onay geçmişi"),
    "fund_info": ("fund", "fund", "Fon bilgi geçmişi"),
    "employee_info": ("employee", "employee", "Çalışan bilgi geçmişi"),
    "transaction_detail": ("transaction", "transaction", "Hareket ve takas geçmişi"),
    "portfolio_info": ("portfolio", "portfolio", "Portföy bilgi geçmişi"),
    "portfolio_position": ("position", "portfolio", "Portföy dağılım geçmişi"),
}


# --- Business Vault ve Data Mart --------------------------------------------


@dataclass(frozen=True)
class Model:
    name: str
    label: str
    inputs: tuple[str, ...]
    sql: str


# {placeholders} yalnız bu dosyadaki sabitlerdir. cur_* görünümleri ilgili
# satellite'ın güncel, silinmemiş kayıtlarıdır.
MODELS: list[Model] = [
    Model(
        "bv.customer_compliance",
        "Müşteri belge uyumu",
        ("vault.sat_customer_info", "vault.sat_document_version", "vault.sat_approval_status"),
        """
        WITH docs AS (
          SELECT customer_no,
                 bool_or(document_class='SOZLESME') has_contract,
                 bool_or(document_class='KIMLIK') has_identity,
                 max(created) FILTER (document_class='KIMLIK') identity_date,
                 count(*) document_count
          FROM cur_document_version WHERE customer_no IS NOT NULL GROUP BY 1)
        SELECT c.customer_no, c.full_name, c.customer_type, c.segment,
               c.risk_profile, c.kyc_date,
               coalesce(d.has_contract,false) has_contract,
               coalesce(d.has_identity,false) has_identity,
               d.identity_date,
               coalesce(d.document_count,0)::BIGINT document_count,
               ((NOT coalesce(d.has_contract,false))::INT
                 + (NOT coalesce(d.has_identity,false))::INT)::BIGINT missing_count,
               coalesce(d.has_contract AND d.has_identity,false) is_compliant
        FROM cur_customer_info c LEFT JOIN docs d USING(customer_no)
        WHERE c.status='AKTIF'
        """,
    ),
    Model(
        "bv.order_settlement",
        "Emir – takas mutabakatı",
        (
            "vault.sat_order_status",
            "vault.sat_transaction_detail",
            "vault.link_order_transaction",
        ),
        """
        WITH t AS (
          SELECT ho.order_no, sum(abs(td.amount)) settled, count(*) n,
                 bool_and(td.settlement_status='TAMAMLANDI') completed
          FROM vault.link_order_transaction l
          JOIN vault.hub_order ho USING(order_hk)
          JOIN cur_transaction_detail td USING(transaction_hk)
          WHERE NOT l.is_deleted GROUP BY 1)
        SELECT o.order_no, o.account_no, o.symbol, o.side, o.order_date, o.currency,
               (o.quantity*o.price)::DECIMAL(24,2) expected_amount,
               t.settled::DECIMAL(24,2) settled_amount,
               (coalesce(t.settled,0)-o.quantity*o.price)::DECIMAL(24,2) difference,
               CASE WHEN t.n IS NULL THEN 'EKSIK'
                    WHEN abs(t.settled-o.quantity*o.price)>0.01 THEN 'FARK'
                    ELSE 'UYUMLU' END reconciliation_status,
               coalesce(t.completed,false) settlement_completed
        FROM cur_order_status o LEFT JOIN t USING(order_no)
        WHERE o.status='GERCEKLESTI'
        """,
    ),
    Model(
        "bv.fund_performance",
        "Fon performansı",
        ("vault.sat_fund_valuation", "vault.sat_fund_info"),
        """
        SELECT v.fund_code, f.name fund_name, f.fund_type, f.currency, v.valuation_date,
               v.nav_per_share, v.total_value, v.investor_count,
               ((v.nav_per_share::DOUBLE / lag(v.nav_per_share::DOUBLE) OVER w - 1)*100)
                 ::DECIMAL(12,4) daily_return_pct,
               ((v.nav_per_share::DOUBLE / p.nav_per_share::DOUBLE - 1)*100)
                 ::DECIMAL(12,4) return_30d_pct
        FROM cur_fund_valuation v
        LEFT JOIN cur_fund_info f USING(fund_code)
        ASOF LEFT JOIN (SELECT fund_code, nav_per_share,
                          valuation_date + INTERVAL 30 DAY AS due
                        FROM cur_fund_valuation) p
          ON v.fund_code=p.fund_code AND v.valuation_date>=p.due
        WINDOW w AS (PARTITION BY v.fund_code ORDER BY v.valuation_date)
        """,
    ),
    Model(
        "bv.portfolio_allocation",
        "Güncel portföy dağılımı",
        ("vault.sat_portfolio_position", "vault.sat_portfolio_info", "vault.sat_instrument_info"),
        """
        SELECT p.portfolio_code, i.fund_code, p.symbol, n.name instrument_name,
               n.instrument_type, p.position_date, p.quantity, p.market_value, p.currency,
               (100*p.market_value::DOUBLE / nullif(sum(p.market_value::DOUBLE)
                  OVER (PARTITION BY p.portfolio_code, p.currency),0))
                 ::DECIMAL(9,4) weight_pct
        FROM (SELECT * FROM cur_portfolio_position
              QUALIFY position_date = max(position_date) OVER (PARTITION BY portfolio_code)) p
        LEFT JOIN cur_portfolio_info i USING(portfolio_code)
        LEFT JOIN cur_instrument_info n USING(symbol)
        """,
    ),
    Model(
        "mart.araci_kurum_islem",
        "Aracı Kurum: günlük emir ve işlem",
        ("vault.sat_order_status", "vault.sat_instrument_info"),
        """
        SELECT o.order_date, o.symbol, i.instrument_type, o.side, o.channel, o.currency,
               count(*)::BIGINT order_count,
               count(*) FILTER (o.status='GERCEKLESTI')::BIGINT filled_count,
               count(*) FILTER (o.status='IPTAL')::BIGINT cancelled_count,
               coalesce(sum(o.quantity*o.price) FILTER (o.status='GERCEKLESTI'),0)
                 ::DECIMAL(24,2) filled_volume
        FROM cur_order_status o LEFT JOIN cur_instrument_info i USING(symbol)
        GROUP BY ALL
        """,
    ),
    Model(
        "mart.araci_kurum_mutabakat",
        "Aracı Kurum: mutabakat istisnaları",
        ("bv.order_settlement",),
        "SELECT * FROM bv.order_settlement WHERE reconciliation_status<>'UYUMLU'",
    ),
    Model(
        "mart.pys_fon_ozet",
        "PYŞ: fon özeti",
        ("bv.fund_performance", "vault.sat_document_version"),
        """
        SELECT f.fund_code, f.fund_name, f.fund_type, f.currency, f.valuation_date,
               f.nav_per_share, f.total_value, f.investor_count, f.daily_return_pct,
               f.return_30d_pct,
               EXISTS(SELECT 1 FROM cur_document_version d
                      WHERE d.fund_code=f.fund_code AND d.document_class='IZAHNAME')
                 has_prospectus
        FROM bv.fund_performance f
        QUALIFY row_number() OVER (PARTITION BY f.fund_code
                                   ORDER BY f.valuation_date DESC)=1
        """,
    ),
    Model(
        "mart.pys_fon_akis",
        "PYŞ: günlük fon büyüklüğü ve net para girişi",
        ("bv.fund_performance",),
        """
        SELECT fund_code, fund_name, fund_type, currency, valuation_date, nav_per_share,
               total_value, investor_count, daily_return_pct,
               (total_value::DOUBLE - lag(total_value::DOUBLE) OVER w
                 * nav_per_share::DOUBLE / lag(nav_per_share::DOUBLE) OVER w)
                 ::DECIMAL(24,2) net_flow
        FROM bv.fund_performance
        WINDOW w AS (PARTITION BY fund_code ORDER BY valuation_date)
        """,
    ),
    Model(
        "mart.araci_kurum_emir",
        "Aracı Kurum: emir ayrıntısı",
        (
            "vault.sat_order_status",
            "vault.sat_instrument_info",
            "vault.sat_account_status",
            "vault.sat_customer_info",
        ),
        """
        SELECT o.order_no, o.order_date, o.order_hour, o.symbol, i.name instrument_name,
               i.instrument_type, i.sector, o.side, o.channel, o.status, o.currency,
               (o.quantity*o.price)::DECIMAL(24,2) amount,
               a.branch, a.customer_no, c.segment, c.customer_type
        FROM cur_order_status o
        LEFT JOIN cur_instrument_info i USING(symbol)
        LEFT JOIN cur_account_status a USING(account_no)
        LEFT JOIN cur_customer_info c ON c.customer_no=a.customer_no
        """,
    ),
    Model(
        "mart.pys_portfoy_dagilim",
        "PYŞ: portföy dağılımı",
        ("bv.portfolio_allocation",),
        "SELECT * FROM bv.portfolio_allocation",
    ),
    Model(
        "mart.uyum_eksik_belge",
        "Uyum: belgesi eksik müşteriler",
        ("bv.customer_compliance", "staging.risk_event"),
        """
        SELECT c.customer_no, c.full_name, c.customer_type, c.risk_profile,
               c.has_contract, c.has_identity, c.missing_count,
               count(r.event_no)::BIGINT open_risk_events
        FROM bv.customer_compliance c
        LEFT JOIN staging.risk_event r
          ON r.customer_no=c.customer_no AND r.status='ACIK'
        WHERE NOT c.is_compliant GROUP BY ALL
        """,
    ),
    Model(
        "mart.uyum_belge_onay",
        "Uyum: belge onay durumu",
        ("vault.sat_document_version", "vault.sat_approval_status", "vault.link_document_approval"),
        """
        SELECT d.document_id, d.title, d.document_class, d.customer_no, d.fund_code,
               d.version_count, a.approval_status, a.employee_no approver_no,
               a.approval_date, d.added
        FROM cur_approval_status a JOIN cur_document_version d USING(document_id)
        """,
    ),
    Model(
        "mart.yonetim_kpi",
        "Yönetim: temel göstergeler",
        (
            "vault.sat_customer_info",
            "vault.sat_document_version",
            "bv.customer_compliance",
            "bv.order_settlement",
            "mart.pys_fon_ozet",
            "mart.araci_kurum_islem",
            "staging.risk_event",
        ),
        """
        SELECT * FROM (
          SELECT 1::BIGINT sort_no, 'Aktif müşteri' kpi, count(*)::DECIMAL(24,2) AS "value",
                 'adet' unit
            FROM cur_customer_info WHERE status='AKTIF' HAVING count(*)>0
          UNION ALL SELECT 2, 'Belgesi tam müşteri oranı',
                 (100.0*count(*) FILTER (is_compliant)/count(*))::DECIMAL(24,2), '%'
            FROM bv.customer_compliance HAVING count(*)>0
          UNION ALL SELECT 3, 'Belge sayısı', count(*), 'adet' FROM cur_document_version
          UNION ALL SELECT 4, 'Toplam fon büyüklüğü', sum(total_value), currency
            FROM mart.pys_fon_ozet GROUP BY currency
          UNION ALL SELECT 5, 'Gerçekleşen işlem hacmi', sum(filled_volume), currency
            FROM mart.araci_kurum_islem GROUP BY currency
          UNION ALL SELECT 6, 'Mutabakat istisnası',
                 count(*) FILTER (reconciliation_status<>'UYUMLU'), 'adet'
            FROM bv.order_settlement HAVING count(*)>0
          UNION ALL SELECT 7, 'Açık risk olayı', count(*) FILTER (status='ACIK'), 'adet'
            FROM staging.risk_event HAVING count(*)>0
        ) ORDER BY sort_no, unit
        """,
    ),
]


# --- Semantik katman --------------------------------------------------------


@dataclass(frozen=True)
class Metric:
    name: str
    label: str
    table: str
    expr: str
    unit: str
    dims: tuple[str, ...]
    # Tutarlar farklı para birimlerinde toplanmaz; bu boyut her sorguya eklenir.
    always: tuple[str, ...] = ()
    words: tuple[str, ...] = ()
    date: str = ""  # zaman ekseni; boşsa gösterge güncel durumu verir
    # sum: toplanır | last: günler arasında toplanmaz, dilimin son değeri alınır |
    # ratio: hiçbir yönde toplanmaz, her kırılımda yeniden hesaplanır
    kind: str = "sum"
    entity: tuple[str, ...] = ()  # last: son değeri ayrı ayrı aranan varlık
    needs: tuple[str, ...] = ()  # en az biri kırılım veya tek değerli filtre olmalı
    signed: bool = False  # eksi değer alabilir; pay ve yığın olarak gösterilemez
    custom: bool = True  # kullanıcı raporlarında seçilebilir
    digits: int = 2  # sonucun ondalık hanesi


METRICS: dict[str, Metric] = {
    m.name: m
    for m in (
        Metric(
            "islem_hacmi", "Gerçekleşen işlem hacmi", "mart.araci_kurum_emir",
            "coalesce(sum(amount) FILTER (status='GERCEKLESTI'),0)", "tutar",
            ("order_date", "symbol", "instrument_type", "sector", "side", "branch", "segment",
             "customer_type", "channel"),
            ("currency",), ("hacim", "islem", "emir"), date="order_date",
        ),
        Metric(
            "emir_sayisi", "Emir sayısı", "mart.araci_kurum_emir",
            "count(*)", "adet",
            ("order_date", "symbol", "instrument_type", "sector", "side", "branch", "segment",
             "customer_type", "status", "channel", "currency"),
            (), ("emir", "kanal"), date="order_date",
        ),
        Metric(
            "gerceklesme_orani", "Emir gerçekleşme oranı", "mart.araci_kurum_emir",
            "100.0*count(*) FILTER (status='GERCEKLESTI')"
            "/nullif(count(*) FILTER (status<>'ACIK'),0)", "%",
            ("symbol", "instrument_type", "sector", "side", "branch", "segment", "customer_type",
             "channel"),
            date="order_date", kind="ratio",
        ),
        Metric(
            "islem_yapan_musteri", "İşlem yapan müşteri", "mart.araci_kurum_emir",
            "count(DISTINCT customer_no)", "adet",
            ("symbol", "instrument_type", "sector", "side", "branch", "segment", "customer_type",
             "channel"),
            date="order_date", kind="ratio",
        ),
        Metric(
            "fon_buyuklugu", "Fon toplam değeri", "mart.pys_fon_akis",
            "sum(total_value)", "tutar", ("fund_code", "fund_name", "fund_type"),
            ("currency",), ("fon", "buyukluk"),
            date="valuation_date", kind="last", entity=("fund_code",),
        ),
        Metric(
            "net_fon_girisi", "Fonlara net para girişi", "mart.pys_fon_akis",
            "sum(net_flow)", "tutar", ("fund_code", "fund_name", "fund_type"),
            ("currency",), date="valuation_date", signed=True,
        ),
        Metric(
            "fon_yatirimcisi", "Fon yatırımcısı (fon bazında toplam)", "mart.pys_fon_akis",
            "sum(investor_count)::BIGINT", "adet", ("fund_code", "fund_name", "fund_type"),
            date="valuation_date", kind="last", entity=("fund_code",),
        ),
        Metric(
            "fon_getiri_30g", "Fon 30 günlük getirisi", "mart.pys_fon_ozet",
            "max(return_30d_pct)", "%", ("fund_name",),
            ("fund_code",), ("fon", "getiri", "performans"),
            kind="ratio", needs=("fund_name", "fund_code"), signed=True,
        ),
        Metric(
            "portfoy_degeri", "Portföy piyasa değeri", "mart.pys_portfoy_dagilim",
            "sum(market_value)", "tutar",
            ("portfolio_code", "fund_code", "symbol", "instrument_type"),
            ("currency",), ("portfoy", "dagilim"),
        ),
        Metric(
            "eksik_belgeli_musteri", "Belgesi eksik müşteri", "mart.uyum_eksik_belge",
            "count(*)", "adet", ("customer_type", "risk_profile"),
            (), ("eksik", "belge", "uyum", "musteri", "sozlesme", "kimlik"),
        ),
        Metric(
            "bekleyen_onay", "Onay durumuna göre belge", "mart.uyum_belge_onay",
            "count(*)", "adet", ("document_class",),
            ("approval_status",), ("onay", "bekleyen"),
        ),
        Metric(
            "mutabakat_istisnasi", "Mutabakat istisnası", "mart.araci_kurum_mutabakat",
            "count(*)", "adet", ("order_date", "symbol"),
            ("reconciliation_status",), ("mutabakat", "takas", "fark"), date="order_date",
        ),
        Metric(
            "islem_anomalisi", "Anomali olarak işaretlenen işlem", "mart.ml_islem_anomali",
            "count(*)", "adet", ("transaction_date", "currency"),
            ("reason",), ("anomali", "supheli", "olagandisi"), date="transaction_date",
        ),
        Metric(
            "hacim_tahmini", "Günlük TRY hacmi: gerçekleşen ve tahmin", "mart.ml_hacim_tahmin",
            "sum(volume)", "tutar", (),
            ("kind", "forecast_date"), ("tahmin", "ongoru"), custom=False,
        ),
        Metric(
            "aktif_musteri", "Aktif müşteri", "staging.customer",
            "count(*) FILTER (status='AKTIF')", "adet",
            ("segment", "risk_profile", "customer_type"),
        ),
        Metric(
            "risk_olayi", "Risk olayı", "staging.risk_event",
            "count(*)", "adet", ("event_type", "severity", "status"), date="event_date",
        ),
        Metric(
            "musteri_temasi", "Müşteri teması", "staging.crm_activity",
            "count(*)", "adet", ("activity_type", "channel"), date="activity_date",
        ),
        Metric(
            "belge_sayisi", "Belge sayısı", "staging.document",
            "count(*)", "adet", ("document_class", "document_type", "mime_type"),
            (), ("belge", "dokuman"),
        ),
    )
}
