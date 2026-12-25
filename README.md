# Biriksin Inteligence — Data Lake + BI Intelligence

DMS (Sense DMS) belgelerini ve Infina ürün verilerini tek bir yönetilen veri
platformunda birleştirir. DMS'ten bağımsız çalışır; DMS'i yalnız API üzerinden okur.

```
DMS (API)  ─┐                                            ┌─ Aracı Kurum
Infina     ─┼─ Raw ─ Staging ─ Data Vault ─ Business ─ Marts ─ PYŞ
(API/dosya/ │  (Iceberg/Parquet)  2.0        Vault       ├─ Uyum / Denetim
 olay/Kafka)┘        kalite + karantina                  └─ Yönetim / BI
             Katalog · Lineage · RBAC · Maskeleme · Audit · Semantik katman
                    MCP Gateway · AI Insights (yerel Ollama)
```

## Kurulum

1. `.env.example` dosyasını `.env` olarak kopyalayın.
2. `DMS_TOKEN` alanına bir DMS **süper kullanıcısının** API token'ını yazın
   (DMS > Profilim). Süper kullanıcı gerekir: kısmi görünürlükte lake, göremediği
   belgeyi silinmiş sanardı. Lake DMS'e yazmaz.
3. `docker compose up -d --build`
4. <http://localhost:8020> adresinde DMS kullanıcı adınızla oturum açın.

Testler: `docker build --target test -t dinteligence:test . ; docker run --rm dinteligence:test`

Bu adımlar hafif sürümü (DuckDB + yerel Iceberg) kurar.

## Tam yığın

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

Eksik parolaları `.env` içine üretir, imajları ve yerel modelleri kurar, günlük modu açar.
Yaklaşık 40 GB boş disk ister.

```
PostgreSQL (Infina örneği) ─ Debezium ─ Kafka ─ Raw ─ … ─ Marts   (Iceberg · Hive · HDFS)
                                                  │
        Spark özellikleri ─ Isolation Forest / PyTorch ─ MLflow ─ K3s model servisi
        DMS belgeleri ─ embeddinggemma ─ LangGraph ─ qwen3 (Ollama) ─ AI Insights / MCP
```

Servislerin hepsi birden 8 GB'lık Docker belleğine sığmaz. Mod seçin; veri silinmez:

| `scripts\stack.ps1 -Mod` | Açık olan |
|---|---|
| `gunluk` | Veri hattı, Airflow, Ollama |
| `ml` | Veri hattı, Airflow, Spark, MLflow, K3s |
| `tam` | Hepsi; Docker'a en az 12 GB bellek ayrılmalı |
| `kapat` | Hiçbiri |

| Airflow akışı | Zaman | İş |
|---|---|---|
| `dinteligence_veri` | 15 dakikada bir | Örnek kaynağı değiştirir, CDC'yi bekler, lake'i yayımlar |
| `dinteligence_ml` | Her gece 03:00 | Özellik, eğitim, dağıtım, puanlama |
| `dinteligence_bakim` | Pazar 04:30 | Iceberg sıkıştırma, 7 günden eski snapshot temizliği |

Son iki akış yalnız `ml` veya `tam` modunda çalışır, diğer modlarda atlanır.

Yönetim ekranları yalnız bu bilgisayardan açılır: Airflow <http://localhost:8081> (`admin`,
parola `.env` içindeki `AIRFLOW_ADMIN_PASSWORD`), MLflow :5000, Spark :4040, HDFS :9870.
Servis durumu **Platform**, model sürümleri ve geri alma **Modeller** ekranındadır.

Hive kataloğuna geçiş tek yönlüdür: ilk açılışta tablolar HDFS'e taşınır, sonra hafif
sürüme dönülemez.

## Yetki

DMS süper kullanıcısı yöneticidir. Diğer kullanıcılar için DMS'te şu adlarla grup açın:

| DMS grubu | Yetki |
|---|---|
| `DataLake Analyst` | Katalog, sorgu, mart'lar, AI Insights; kişisel veri maskeli |
| `DataLake Compliance` | Analyst + maskesiz kişisel veri + denetim kaydı |
| `DataLake Engineer` | Analyst + aktarım çalıştırma |
| `DataLake Admin` | Hepsi (ham katman yalnız süper kullanıcıya açıktır) |

Hiçbir gruba üye olmayan kullanıcı giremez. DMS'teki belge görüntüleme izinleri,
`document_id` taşıyan her tabloda satır bazında uygulanır (sorgu, dışa aktarım, AI ve
MCP dahil). DMS'te yapılan izin değişikliği **bir sonraki aktarımda** yansır
(`LAKE_SYNC_MINUTES`). Müşteri düzeyindeki özetler (ör. "sözleşmesi var mı", belge
sayısı KPI'ı) belge izninden bağımsız olarak bütün Data Lake kullanıcılarına görünür.

Denetim kaydı; oturumları, sorguları, dışa aktarımları, katalogda satır görüntülemeyi
(`data.view`: satır sayısı, kişisel verinin açık mı maskeli mi olduğu, arama ölçütü),
ham karantina kayıtlarını ve reddedilen tablo erişimini tutar. Kayıt yazılamazsa
veri de gösterilmez. Kayıtlar otomatik silinmez.

## DMS eşlemesi

[config/dms.yaml](config/dms.yaml) belge türü adlarını belge sınıflarına, özel alanları
(`Müşteri No`, `Fon Kodu`, `Onay Durumu`, `Onaylayan Sicil`, `Onay Tarihi`) sözleşmeye
eşler. Bu özel alanlar DMS'te yoksa belge–müşteri ilişkisi kurulamaz. Yalnız üst veri
alınır; OCR metni ve dosya içeriği lake'e kopyalanmaz. AI Insights belge metnini soru anında
DMS'ten, kullanıcının iznini yeniden denetleyerek okur.

## Infina bağlantıları

[config/infina.yaml](config/infina.yaml) altı ürünü tanımlar. **Ürün–varlık eşlemesi
varsayımdır**; Infina'nın API sözleşmesiyle doğrulanmalıdır. Bağlantı yolları:

- **rest:** adres, kimlik, sayfalama ve alan eşlemesi YAML'da; örnek dosyanın başında.
- **file:** `/data/inbox/<kaynak>/<varlık>.csv|json|jsonl` tam dökümü.
- **push:** `POST /api/v1/events` veya Kafka konusu `infina.<kaynak>.<varlık>`.

Alan adları ve kurallar [app/contracts.py](app/contracts.py) dosyasındadır. Olay zarfı:

```json
{"source": "trade", "entity": "order", "operation": "update", "eventId": "tekil-id",
 "tenant": "default", "schemaVersion": 1, "occurredAt": "2026-12-23T09:00:00Z",
 "payload": {"order_no": "E1", "...": "..."}}
```

HTTP gövdesi `{"events": [...]}`; başlıklar `X-Lake-Source`, `X-Lake-Timestamp` (Unix sn)
ve `X-Lake-Signature: sha256=HMAC_SHA256(secret, "<timestamp>." + gövde)`. Aynı `eventId`
ikinci kez işlenmez.

`LAKE_DEMO=true` iken bağlanmamış ürünler için sentetik veri üretilir; ana sayfa ve
raporlarda "Sentetik demo verisi" etiketi görünür. `false` yapılınca sentetik kayıtlar bir sonraki yayında çıkar.

## Görsel raporlar

Uygulama iki bölümdür: **BI Intelligence** (iş kollarına göre ekranlar) ve **Data Lake** (veri
hattı, katalog, kalite, denetim). Ana sayfa (`/`) ikisini tek veri akışında gösterir.
Beş rapor gerçek mart sorgularıyla çalışır: Yönetici özeti (`/yonetici`), İşlem ve emir, Fon
performansı, Müşteri ve kanal, Uyum ve mutabakat. `/raporlar` adresi hepsini tek sayfada
sunmaya devam eder.

Yedi BI ekranı **şimdilik yalnız sentetik veriyle** çalışır: Gelir ve kârlılık, Uyarı merkezi,
Şube ve temsilci, Kredi ve teminat, Fon 360, Müşteri 360, Risk ve limitler. Veri
[app/bi.py](app/bi.py) içinde üretilir ve `/api/v1/bi/<ekran>` ile raporlarla aynı biçimde
(`columns`, `rows`) sunulur; gerçek motor geldiğinde yalnız bu dosya değişir. Limitler,
özkaynak eşikleri, hedefler ve bütçe örnektir. `LAKE_DEMO=false` iken bu ekranlar veri göstermez.

Rapor sorguları [app/reports.py](app/reports.py) dosyasındadır ve
kullanıcının yetkisiyle çalışır. **Sunum** tam ekran açar, **Yazdır / PDF** yatay A4 üretir,
her grafiğin **Tablo** görünümü vardır. Bağlantı: `/raporlar?r=pys&d=90`.

Demo verisi ([app/demo.py](app/demo.py)) Temmuz 2025'ten bugüne sermaye piyasası örüntüleri
taşır; bütün kurum, fon ve araç adları kurgusaldır. Gerçek kaynak bağlanınca aynı raporlar o
veriyle çalışır; `sector` ve `order_hour` alanları gelmezse sektör adı ve seans haritası boş kalır.

**Arayüz standardı:** Ekranlar [Carbon Design System](https://carbondesignsystem.com) kurallarını izler: rol adlı renk
değişkenleri (açıkta Gray 10, koyuda Gray 100), 2-4-8-16 boşluk ölçeği, 400/600 yazı ağırlığı, düz köşe, 48 piksellik siyah üst
bant ve ikon menüsü. Etkileşim rengi Carbon Blue 60’tır (`#0f62fe`). Yazı tipi IBM Plex Sans’tır; dosyaları ve OFL 1.1 lisansı `app/static/fonts` klasöründedir. Değişkenlerin hepsi `app/static/app.css` başındadır; ekranlara
sabit renk yazılmaz. Görünüm (Açık, Koyu, Sistem) üst banttan seçilir ve tarayıcıda saklanır.

**Dokümanlar:** Kullanım kılavuzu `/kilavuz`, API dokümanı `/api-dokumani` adresindedir; ikisine de üst banttaki **?** düğmesinden
ve menünün **Yardım** bölümünden ulaşılır. API uçları çalışan sürümün OpenAPI tanımından okunur, Türkçe açıklamaları
[app/static/docs.js](app/static/docs.js) dosyasındadır.

## Kullanıcı raporları

**Raporlarım** (`/raporlarim`) ekranında her kullanıcı kod yazmadan kendi raporunu kurar: soldan
gösterge ekler, sağdan görünümü, kırılımı, zaman dilimini ve filtreyi seçer. Hazır şablonla da başlanabilir.
Rapor paylaşılmadıkça yönetici dahil başkası göremez. Yalnız tanım saklanır (`meta.db`), veri her açılışta kullanıcının
yetkisiyle yeniden hesaplanır. Kaydetme, paylaşma, kopyalama, silme ve her hesaplama denetim kaydına yazılır.

Sahibi raporu üyesi olduğu DMS gruplarıyla paylaşabilir (DMS süper kullanıcısı bütün gruplarla).
Paylaşım salt okunurdur; gruptakiler raporu kendine kopyalayabilir. Rakamlar açan kişinin
yetkisiyle hesaplanır, ancak kart başlıkları ve filtre değerleri herkese aynı görünür.
Her kayıtta önceki hâl saklanır (son 50 sürüm) ve ekrandan önizlenip geri yüklenebilir.

**Rapor tasarımcısı** (`/tasarim`) aynı göstergelerle Power BI düzeninde çalışır: sağdaki alanlar
sayfaya sürüklenir, görseller serbestçe taşınıp boyutlandırılır, dilimleyici ve metin kutusu eklenir,
birden çok sayfa açılır. Alan, dikey çubuk, ağaç haritası, matris ve ibre görselleri yalnız buradadır.
Rapor `Raporlarım` listesine kaydedilir; paylaşım, sürüm, Excel ve e-posta orada ortaktır. Yerleşim
64 x 36 hücredir (`pages`, `box`; [app/studio.py](app/studio.py)). Sınırlar: 8 sayfa, sayfada 12,
raporda 40 görsel. Tasarımcıda SQL kartı yoktur.

**Tarih aralığı, ek gösterge ve kıyas.** Rapor hazır dönem yerine sabit bir tarih aralığı taşıyabilir
(`range`). Bir görsele en çok üç gösterge eklenir (`more`) veya değer önceki dönemle ya da geçen yılla
kıyaslanır (`compare`). Grafikte birimler aynı olmalıdır; tablo hepsini kabul eder.

**Hesaplanan gösterge** raporun içinde saklanır (`calcs`) ve kartta `calc:<id>` adıyla kullanılır:
`[islem_hacmi] / [islem_yapan_musteri]`. Her gösterge kendi tablosundan, açan kişinin yetkisiyle ve aynı
kırılımla hesaplanır; dört işlem sonuçlar üzerinde yapılır, formül SQL'e karışmaz
([app/formula.py](app/formula.py)). Sınırlar: raporda 20 hesap, hesapta 5 gösterge.

**Excel/CSV yükleme** (`/dosyalarim`): dosya sunucuda okunur ([app/tabular.py](app/tabular.py)), kolon
türleri tahmin edilir ve kullanıcı onayıyla `/data/uploads` altında Parquet olarak saklanır; özgün dosya
tutulmaz ([app/datasets.py](app/datasets.py)). Tablo yalnız sahibine ve paylaştığı DMS gruplarına açıktır,
katalogda görünmez ve maskelenmez. Sayı kolonları toplam ve ortalama göstergesi, metin kolonları kırılım
olur; SQL'de `veri.<id>` adıyla okunur. Sınırlar: 10 MB, 100.000 satır, 60 kolon, kişi başına 20 dosya.

**SQL kartı** sorgu ekranıyla aynı kurallarla çalışır: tek `SELECT`, açan kişinin yetkisi, maskeleme,
süre ve satır sınırı. Son kolon değerdir; çizgi ve sütunda ilk kolon tarihtir. Rapor dönemi
`$baslangic` (hariç) ve `$bitis` (dahil) ile kullanılır. SQL metni, raporun paylaşıldığı gruplara görünür.

**Yapay zekâ ile taslak** Ollama kuruluysa çalışır. Model yalnız gösterge ve kırılım adlarını görür;
önerisi sunucuda doğrulanır ve kullanıcı kaydetmeden rapor oluşmaz ([app/draft.py](app/draft.py)).

**E-posta ile al** raporu her gün, her pazartesi veya ayın 1'inde kullanıcının **kendi** DMS adresine
gönderir ([app/delivery.py](app/delivery.py)). Başkasının adresi seçilemez. Yetki her gönderimde yeniden
denetlenir ve kişisel veri, görme yetkisi olsa da maskelenir. Hata olursa 15 dakika arayla üç kez
denenir. Açmak için `.env` içine `LAKE_SMTP_HOST` ve ilgili ayarları ekleyin (bkz. `.env.example`).

**Rapor filtresi** şube, kanal, segment, araç veya fon gibi ortak alanları bütün kartlara birden
uygular; o alanı taşımayan kart ve SQL kartı süzülmez ve bunu üzerinde yazar. Görüntülerken grafikteki
bir gruba tıklamak da raporu o gruba süzer; bu seçim adreste durur, kayıtlı raporu değiştirmez.
**Excel** düğmesi ekrandaki dönem ve filtreyle kart başına bir sayfa üretir (`query.execute` yetkisi,
sorgu satır sınırı, `data.export` denetim kaydı).

**Eşik uyarılarım** (Uyarı merkezi) kişiseldir: gösterge seçilen sınırı aşınca ekranda, istenirse
e-postada bildirilir ([app/alerts.py](app/alerts.py)). Değer her yeni yayından sonra sahibinin o andaki
yetkisiyle denetlenir. Aşım sürdükçe yeniden e-posta gitmez; normale dönüp tekrar aşarsa gider.
Uyarı kurulurken sınır zaten aşılmışsa yalnız ekranda görünür. Kullanıcı başına 20 uyarı.

Göstergeler [app/models.py](app/models.py) içindeki `METRICS` tanımlarıdır; yeni gösterge oraya
eklenince ekranda, API'de ve MCP'de birlikte görünür. `kind` toplama kuralını belirler: `sum`
toplanır, `last` dilimin son değerini alır (fon büyüklüğü), `ratio` her kırılımda yeniden
hesaplanır (oranlar, tekil müşteri). Hesaplama ve doğrulama [app/studio.py](app/studio.py)
dosyasındadır. Sınırlar: raporda 12 kart, kullanıcı başına 100 rapor.

## MCP Gateway

Adres `http://localhost:8020/mcp/` (streamable HTTP), başlık
`Authorization: Bearer <kullanıcının DMS token'ı>`. Araçlar salt okunurdur:
`search_datasets`, `search_documents`, `list_metrics`, `get_metric`, `data_quality`, `run_history`.
Token sahibinin DMS'te "UI ayarları görüntüleme" izni olmalıdır.

## Tutarlılık

- Değişiklik tespiti içerik hash'iyledir; DMS'in `modified` alanı izin değişikliğinde
  güncellenmediği için kullanılmaz.
- Raw katmanı yalnız eklemelidir. Sonraki katmanlar her değişiklikte raw'dan yeniden
  kurulur ve hepsi birlikte yayımlanır; başarısız çalışma son yayını değiştirmez.
- Erişilemeyen veya beklenmedik biçimde boş dönen kaynak silme üretmez.
- Hatalı kayıt karantinaya düşer, son geçerli sürüm yayında kalır.

## Sınırlar

- Tek süreç, tek makine, kurulum başına tek kiracı. Dönüşüm bellekte (DuckDB) yapılır.
- Hafif sürümde eski Iceberg snapshot'ları temizlenmez; tam yığında bakım akışı temizler.
- Tam yığında Kafka'dan gelen değişiklik, Airflow'un 15 dakikalık çalışmasında yayımlanır.
- HDFS tek kopya, K3s tek düğümdür; yüksek erişilebilirlik yoktur.
- Kafka, Apache sürümüdür; Cloudera Streaming kullanılmaz.
- Anomali ölçümleri sentetik veriye yapay eklenen anomalilerle alınmıştır. Hacim tahmini
  modeli 20 günlük ortalamadan kötüdür; gerçek veriyle yeniden eğitilip değerlendirilmelidir.
- DMS'in kendisi GPLv3'tür (paperless-ngx); dağıtımdan önce lisans değerlendirmesi yapın.
