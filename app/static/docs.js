// Kullanım kılavuzu ve API dokümanı. API uçları /api/openapi.json'dan okunur; aşağıdaki
// sözlük yalnız Türkçe açıklama ve yetkiyi ekler. Sözlükte olmayan uç da listelenir.
import { api, button, failure, grid, h, icon, loading, notice, panel } from './ui.js'
import { PERMISSIONS } from './account.js'

const code = (text) => h('pre', { class: 'code', tabindex: 0 }, h('code', {}, text))
const c = (text) => h('code', {}, text)
const p = (...x) => h('p', {}, ...x)
const list = (...items) => h('ul', {}, items.map((x) => h('li', {}, x)))
const steps = (...items) => h('ol', {}, items.map((x) => h('li', {}, x)))
const table = (heads, rows, caption) => grid(heads.map((label, i) => ({ label, render: (r) => r[i] })), rows, caption)

/** İçindekiler solda, bölümler sağda. Bölüm: [kimlik, başlık, ...içerik] */
function layout(sections, actions) {
  const go = (id) => {
    history.replaceState(null, '', `${location.pathname}#${id}`)
    document.getElementById(id)?.scrollIntoView({ block: 'start' })
  }
  const body = h('div', { class: 'stack docs' }, sections.map(([id, title, ...content]) => {
    const el = panel(title, null, null, h('div', { class: 'body prose' }, content))
    el.id = id
    return el
  }))
  const print = button('Yazdır / PDF', () => {
    const closed = [...body.querySelectorAll('details:not([open])')]
    closed.forEach((d) => { d.open = true })
    window.print()
    closed.forEach((d) => { d.open = false })
  })
  const el = h('div', { class: 'split docs-page' },
    h('nav', { class: 'panel sidelist toc', 'aria-label': 'İçindekiler' }, sections.map(([id, title]) => h('a', { href: `#${id}`, onclick: (e) => { e.preventDefault(); go(id) } }, title)), h('div', { class: 'row' }, print, actions)),
    body)
  if (location.hash) requestAnimationFrame(() => document.getElementById(location.hash.slice(1))?.scrollIntoView({ block: 'start' }))
  return el
}

// --- Kullanım kılavuzu --------------------------------------------------------

const SCREENS = {
  '/yonetici': 'Fon büyüklüğü, işlem hacmi ve müşteri akışının grup genelindeki özeti.',
  '/gelir': 'Gelir türleri, bütçe gerçekleşmesi ve faaliyet kârı.',
  '/uyarilar': 'Risk, limit, teminat ve mutabakat uyarıları; kendi eşik uyarılarınız da buradadır.',
  '/islemler': 'Emir akışı, seans yoğunluğu ve pay piyasası ısı haritası.',
  '/subeler': 'Şubelerin ve temsilcilerin hedef gerçekleşmesi, müşteri aktivasyonu ve dijital payı.',
  '/kredi': 'Kredili işlemler, özkaynak oranı ve teminat çağrıları.',
  '/fonlar': 'Fonların getirisi, büyüklüğü ve para girişi.',
  '/fon-360': 'Seçtiğiniz tek fonun performansı, riski, pozisyonları ve para akışı.',
  '/musteriler': 'Müşteri dağılımı ve kanal bazında temaslar.',
  '/musteri-360': 'Seçtiğiniz müşterinin varlık, işlem, temas ve risk bilgisi.',
  '/risk': 'Riske maruz değer, stres testi ve limit kullanımı.',
  '/uyum': 'Risk olayları, mutabakat istisnaları ve eksik belgeler.',
  '/raporlarim': 'Kendi raporlarınız, sizinle paylaşılanlar ve hazır şablonlar.',
  '/tasarim': 'Sürükle-bırak rapor hazırlama ekranı.',
  '/dosyalarim': 'Excel ve CSV dosyalarınızı yükleyip raporda kullanma.',
  '/ai': 'Verinize ve belgelerinize yerel yapay zekâ modeliyle soru sorma.',
  '/modeller': 'Makine öğrenmesi modellerinin sürümleri ve sonuçları.',
  '/veri-hatti': 'Katmanların, kaynakların ve son çalışmanın genel durumu.',
  '/kaynaklar': 'Bağlı veri kaynakları ve durumları.',
  '/calismalar': 'Veri aktarım çalışmalarının geçmişi.',
  '/kalite': 'Kalite puanları, başarısız kurallar ve karantinadaki kayıtlar.',
  '/katalog': 'Bütün tablolar; kayıtlar, şema, snapshot ve lineage sekmeleri.',
  '/vault': 'Data Vault hub, link ve satellite tabloları.',
  '/analitik': 'İş kollarına hazır özet tablolar ve temel göstergeler.',
  '/sorgu': 'Salt okunur SQL sorgusu çalıştırma.',
  '/platform': 'Kafka, Ollama ve diğer servislerin durumu.',
  '/denetim': 'Kim, ne zaman, hangi veriye erişti.',
}

export function guide(sections, link) {
  const open = sections.flatMap((s) => s.groups.flatMap(([group, items]) => items.map(([path, label]) => [link(path, label), `${s.label} / ${group}`, SCREENS[path] ?? '—'])))
  return layout([
    ['baslangic', 'Başlarken',
      p('Biriksin Inteligence, kurum verisini tek yerde toplar ve rapora dönüştürür. İki bölümü vardır: ', h('strong', {}, 'BI Intelligence'), ' raporları, ', h('strong', {}, 'Data Lake'), ' ise verinin kaynağını, kalitesini ve tablolarını gösterir.'),
      steps('Sense DMS kullanıcı adınız ve şifrenizle giriş yapın. DMS’te iki adımlı doğrulama kullanıyorsanız kodu da yazın.',
        'Üst banttan bölümü, soldaki menüden ekranı seçin. ☰ düğmesi menüyü adlarıyla açar.',
        'Sağ üstteki ikonlardan yardıma, uygulamalara, ayarlara ve hesabınıza ulaşın.'),
      notice('Giriş yapıp “Data Lake erişiminiz yok” uyarısı alıyorsanız DMS yöneticinizin sizi bir DataLake grubuna eklemesi gerekir. Oturum 8 saat sonra kapanır.')],
    ['ekranlar', 'Ekranlar', p('Yetkinizin olduğu ekranlar aşağıdadır. Adına tıklayarak açabilirsiniz.'), table(['Ekran', 'Yer', 'Ne gösterir'], open, 'Ekranlar')],
    ['raporlar', 'Hazır raporları okuma',
      list('Dönemi üstteki düğmelerden seçin: 30 gün, 90 gün, 6 ay, 1 yıl veya tümü. Açılış dönemini Ayarlar’dan değiştirebilirsiniz.',
        'Sayının altındaki ok, önceki eşit döneme göre değişimi gösterir.',
        'Grafiğin üzerine gelince ayrıntı çıkar. Tablo düğmesi aynı veriyi tablo olarak verir, köşe simgesi kartı büyütür.',
        'Sunum tam ekran açar. Yazdır / PDF yatay A4 çıktı üretir.',
        '“Sentetik demo verisi” etiketi olan rapor gerçek veri içermez; karar için kullanmayın.')],
    ['tasarimci', 'Rapor tasarımcısı',
      steps(['Menüden ', link('/tasarim', 'Rapor tasarımcısı'), ' ekranını açın. Boş sayfada hazır bir düzenle de başlayabilirsiniz.'],
        'Sağdaki Veri bölmesinden bir göstergeyi sayfaya sürükleyin. Göstergeye tıklamak da görseli ekler, alana tıklamak dilimleyici ekler.',
        'Görseli seçin; türünü, kategorisini, zaman dilimini ve filtresini Görselleştirmeler bölmesinden ayarlayın.',
        'Aynı görselde birden çok gösterge için Gösterge ekle’yi kullanın. Grafikte göstergelerin birimi aynı olmalıdır; farklı birimler için Tablo seçin.',
        'Kendi göstergeniz için Veri bölmesindeki Yeni hesaplanan gösterge’ye basın. Örnek: [Gerçekleşen işlem hacmi] / [İşlem yapan müşteri]. Dene düğmesi kaydetmeden sonucu gösterir.',
        'Kıyas alanından önceki dönemi veya geçen yılın aynı dönemini ekleyin. Tek değer kartında yüzde değişim, grafikte ikinci seri, tabloda değişim kolonu görünür. Günlük ve haftalık grafikte geçen yıl 364 gün geriden alınır; böylece aynı hafta günleri karşılaştırılır.',
        'Üstteki Tarih aralığı ile iki tarih arasını seçin. İki gün de dahildir ve aralık raporla birlikte kaydedilir.',
        'Kenarlarından tutarak boyutlandırın, sürükleyerek taşıyın. Alttaki + ile yeni sayfa ekleyin.',
        'Rapora ad verip Kaydet’e basın. Rapor, Raporlarım listesine düşer.'),
      table(['Kısayol', 'İşlev'], [['Ctrl + S', 'Kaydet'], ['Ctrl + Z / Ctrl + Y', 'Geri al / yinele'], ['Ctrl + D', 'Seçili görseli çoğalt'], ['Ok tuşları', 'Seçili görseli taşı'], ['Shift + ok', 'Seçili görseli boyutlandır'], ['Delete', 'Seçili görseli sil'], ['Esc', 'Seçimi kaldır']], 'Tasarımcı kısayolları'),
      p('Sınırlar: raporda 8 sayfa ve 40 görsel, bir sayfada 12 görsel, bir görselde 4 gösterge. Ek gösterge ve kıyas aynı görselde birlikte kullanılamaz; zaman grafiğinde seri varken ikisi de kapalıdır. Raporda en çok 20 hesap, bir hesapta en çok 5 gösterge olur. Hesap yalnız o rapora aittir, raporla birlikte paylaşılır ve kopyalanır. Tutar içeren hesap tek para birimiyle çalışır; aynı tablodaki adetler de o para birimine süzülür. Sıfıra bölünen değer boş görünür. Kıyaslanan dönemin verisi eksikse rakam yerine açıklama görünür.')],
    ['raporlarim', 'Raporlarım: kaydetme ve paylaşma',
      list('Yeni rapor, kart düzeninde rapor kurar; SQL bilenler kendi SELECT sorgusunu da kart yapabilir.',
        'Raporu siz paylaşmadıkça başkası göremez. Paylaşım, üyesi olduğunuz DMS gruplarına salt okunurdur; gruptakiler raporu kendine kopyalayabilir.',
        'Rakamlar açan kişinin yetkisiyle hesaplanır. Kart başlıkları, filtre değerleri ve SQL metni ise herkese aynı görünür.',
        'Sürüm geçmişi son 50 kaydı saklar; eski bir sürümü önizleyip geri yükleyebilirsiniz.',
        'Excel, ekrandaki dönem ve filtreyle dosya indirir.',
        'Tarih aralığı sabittir: e-postayla düzenli gönderilen raporda 30 gün gibi kayan bir dönem seçin.',
        'E-posta ile al, raporu her gün, her pazartesi veya ayın 1’inde yalnız sizin DMS adresinize gönderir. E-posta sunucusu tanımlı değilse kapalıdır.',
        'Grafikte bir gruba tıklamak bütün raporu o gruba süzer; kayıtlı rapor değişmez.',
        'Yapay zekâ ile taslak, yazdığınız istekten rapor önerir. Siz kaydetmeden rapor oluşmaz.')],
    ['dosyalar', 'Excel ve CSV yükleme',
      steps(['', link('/dosyalarim', 'Veri dosyalarım'), ' ekranında dosyanızı seçin veya sürükleyip bırakın.'],
        'Kolon türlerini ve örnek değerleri kontrol edin. Müşteri no gibi kodları Metin yapın, almak istemediğiniz kolonda Alma’yı seçin.',
        'Zaman kolonunu seçip Kaydet’e basın. Raporun dönem seçimi bu kolona uygulanır.',
        'Rapor ekranında dosyanın adıyla açılan göstergeleri kullanın. Her sayı kolonunun toplamı ve ortalaması vardır; metin kolonları kırılım ve filtre olur.',
        'Yeni veri geldiğinde dosyayı açıp Veriyi yenile’ye basın. Aynı adlı kolonları kullanan raporlar çalışmaya devam eder.'),
      list('Sınırlar: dosya 10 MB, 100.000 satır, 60 kolon; kişi başına 20 dosya. Eski .xls ve şifreli dosya okunmaz.',
        'Formüllerin Excel’de kayıtlı son sonucu okunur. Özgün dosya saklanmaz.',
        'Raporu paylaşmak dosyayı paylaşmaz; gruptakilerin kartları görmesi için dosyayı da paylaşın. Dosyadaki kişisel veriler raporda ve e-postada maskelenmez.',
        'Raporun genel filtresi ve dilimleyicisi dosya kartlarına uygulanmaz; filtreyi kartın içinde seçin. Eşik uyarısı yalnız hazır göstergelerle kurulur.',
        'Raporda yalnız dosya verisi varsa son 30 gün gibi dönemler dosyanın son gününden geriye sayılır.')],
    ['uyarilar', 'Eşik uyarıları',
      steps(['', link('/uyarilar', 'Uyarı merkezi'), ' ekranında Yeni uyarı’ya basın.'], 'Göstergeyi, “üstüne çıkınca” veya “altına inince” koşulunu ve sınırı girin.', 'İsterseniz e-posta bildirimini açın.'),
      p('Uyarıları yalnız siz görürsünüz. Değer, veri her yayımlandığında yeniden denetlenir. En çok 20 uyarı kurabilirsiniz.')],
    ['veri', 'Veri arama ve sorgu',
      list(['', link('/katalog', 'Katalog'), ': tablo adına göre arayın, kayıtları inceleyin, CSV indirin (en çok 1.000 satır). Lineage sekmesi tablonun nereden beslendiğini gösterir.'],
        ['', link('/sorgu', 'Sorgu'), ': tabloyu ', c('katman.tablo'), ' biçiminde yazın, Ctrl + Enter ile çalıştırın. Yalnız tek bir SELECT kabul edilir.'],
        'Kişisel veriler yetkiniz yoksa maskeli görünür. Belge satırları, DMS’te görebildiğiniz belgelerle sınırlıdır.'),
      code("SELECT fund_code, valuation_date, nav_per_share\nFROM bv.fund_performance\nORDER BY valuation_date DESC")],
    ['yapay-zeka', 'Yapay zekâya sorma',
      p('', link('/ai', 'AI Insights'), ' ekranında sorunuzu yazın ve Sor’a basın. Model kurum içinde çalışır; yanıt bir iki dakika sürebilir.'),
      p('Yanıt yalnız görebildiğiniz veri ve belgelerden üretilir. Karar vermeden önce rakamları rapordan doğrulayın.')],
    ['ayarlar', 'Profil ve ayarlar',
      list(['', link('/profil', 'Profil'), ': adınız, rolleriniz ve yetkileriniz. Bilgiler DMS’ten gelir, değişiklik DMS’te yapılır.'],
        ['', link('/ayarlar', 'Ayarlar'), ': tema, tablo sıklığı, yan menü, başlangıç sayfası ve rapor dönemi. Ayarlar kullandığınız tarayıcıda saklanır.'])],
    ['sorunlar', 'Sık karşılaşılan durumlar', table(['Durum', 'Ne yapmalı'], [
      ['Bir ekran menüde yok', 'O ekran için yetkiniz yoktur. Profil’den yetkilerinize bakın, DMS yöneticinize başvurun.'],
      ['“Henüz veri yok”', 'İlk aktarım tamamlanmamıştır. Çalışmalar ekranından durumu izleyin.'],
      ['DMS’te değişen izin yansımadı', 'Belge izinleri bir sonraki veri aktarımında güncellenir.'],
      ['Yanlış girilmiş kayıt raporda yok', 'Kayıt karantinada olabilir. Kaynakta düzeltilince sonraki aktarımda yayına girer.'],
      ['Yapay zekâ yanıt vermiyor', 'Yerel model kapalı olabilir. Platform servisleri ekranında Ollama’ya bakın.'],
    ], 'Sık karşılaşılan durumlar')],
  ], link('/api-dokumani', [icon('/api-dokumani'), 'API dokümanı'], { class: 'btn compact' }))
}

// --- API dokümanı -------------------------------------------------------------

const V = '/api/v1'
const GROUPS = [
  ['oturum', 'Oturum', {
    'POST /auth/login': ['Kullanıcı adı ve şifreyle oturum açar, oturum çerezi döner.', '—', 'X-Lake-Request: 1 başlığı zorunludur.'],
    'POST /auth/logout': ['Oturum çerezini siler.', 'read'],
    'GET /me': ['Oturumdaki kullanıcının adı, rolleri ve yetkileri.', 'read'],
  }],
  ['veri-hatti', 'Veri hattı', {
    'GET /overview': ['Katman, kalite ve son çalışma özeti.', 'read'],
    'GET /sources': ['Veri kaynakları ve durumları.', 'read'],
    'GET /runs': ['Aktarım çalışmaları, yeniden eskiye.', 'read'],
    'POST /runs': ['Aktarımı başlatır ve çalışma kimliğini döner. source verilmezse bütün kaynaklar aktarılır.', 'pipeline.run', 'Bir çalışma sürüyorsa 409 döner. wait yalnız servis hesabında geçerlidir.'],
    'POST /events': ['Kaynak ürünlerden imzalı olay alır.', 'İmza', 'Kullanıcı token’ı yerine HMAC imzası ister; bkz. Olay gönderme.'],
    'GET /quality': ['Kalite puanları ve kural sonuçları.', 'read'],
    'GET /quarantine': ['Yayına alınmayan hatalı kayıtlar. Kayıt içeriği yalnız ham veri yetkisiyle görünür.', 'read'],
    'GET /platform': ['Platform servislerinin durumu.', 'read'],
  }],
  ['katalog', 'Katalog ve sorgu', {
    'GET /catalog': ['Görebildiğiniz tablolar ve katmanlar.', 'catalog.read'],
    'GET /catalog/{name}': ['Tablonun kolonları, snapshot’ları ve lineage bilgisi.', 'catalog.read'],
    'GET /catalog/{name}/rows': ['Tablonun kayıtları, sayfalı.', 'catalog.read', 'Kolon filtresi: f.<kolon>=değer. Sıralama: sort=kolon veya sort=-kolon.'],
    'GET /catalog/{name}/export': ['Kayıtları CSV olarak indirir.', 'query.execute', 'Satır sınırı sorguyla aynıdır. f.<kolon> filtreleri burada da geçerlidir.'],
    'GET /vault': ['Data Vault hub, link ve satellite listesi.', 'catalog.read'],
    'POST /query': ['Tek bir SELECT çalıştırır; columns, rows, tables ve truncated döner.', 'query.execute'],
  }],
  ['gostergeler', 'Göstergeler ve raporlar', {
    'GET /semantic/metrics': ['Tanımlı göstergeler ve boyutları.', 'read'],
    'GET /semantic/metrics/{name}': ['Göstergeyi hesaplar.', 'read', 'by birden çok kez verilebilir: ?by=channel&by=side.'],
    'GET /reports': ['Hazır raporların listesi ve geçerli dönemler.', 'catalog.read'],
    'GET /reports/{name}': ['Hazır raporun verisi.', 'catalog.read', 'days: 30, 90, 180, 365 veya 0 (tümü).'],
    'GET /bi/{name}': ['BI ekranının verisi: gelir, sube, kredi, fon, risk, uyari, musteri.', 'catalog.read', 'Bu ekranlar şimdilik yalnız sentetik veriyle çalışır. key, fon ve müşteri ekranlarında kaydı seçer.'],
  }],
  ['dosyalar', 'Yüklenen dosyalar', {
    'GET /datasets': ['Kendi dosyalarınız ve sizinle paylaşılanlar.', 'report.write'],
    'POST /datasets/preview': ['Dosyayı kaydetmeden okur; kolon türlerini ve örnekleri döner.', 'report.write', 'content dosyanın base64 hâlidir (en çok 10 MB). types yalnız değiştirmek istediğiniz kolonları taşır.'],
    'POST /datasets': ['Dosyayı kaydeder.', 'report.write', 'Göstergeler /custom-reports/options yanıtında v_<id>_… adıyla, tablo SQL’de veri.<id> adıyla kullanılır.'],
    'GET /datasets/{did}': ['Dosyanın kolonları ve ilk 50 satırı.', 'report.write'],
    'PUT /datasets/{did}': ['Dosyanın verisini yeniler.', 'report.write', 'Göstergeler kolon adıyla eşleşir. Yalnız sahibi yapabilir.'],
    'PUT /datasets/{did}/share': ['Dosyayı DMS gruplarıyla paylaşır.', 'report.write', 'Gönderilen liste eskisinin yerine geçer.'],
    'DELETE /datasets/{did}': ['Dosyayı kalıcı olarak siler.', 'report.write'],
  }],
  ['ozel-raporlar', 'Kullanıcı raporları', {
    'GET /custom-reports': ['Kendi raporlarınız ve sizinle paylaşılanlar.', 'report.write'],
    'POST /custom-reports': ['Rapor oluşturur.', 'report.write', 'Kullanıcı başına en çok 100 rapor.'],
    'GET /custom-reports/options': ['Raporda kullanılabilecek göstergeler ve seçenekler.', 'report.write'],
    'GET /custom-reports/values': ['Bir boyutun filtrede kullanılabilecek değerleri.', 'report.write'],
    'POST /custom-reports/run': ['Rapor tanımını kaydetmeden hesaplar.', 'report.write', 'range {start, end} verilirse days yerine geçer; iki gün de dahildir. Kartta more ek göstergeleri (en çok 3), compare kıyası (previous veya year) belirler. Yanıttaki values, sondaki değer kolonlarını tanımlar.'],
    'POST /custom-reports/calcs': ['Hesaplanan göstergeleri doğrular; kaydetmez.', 'report.write', 'formula göstergeleri kısa adıyla yazar: [islem_hacmi] / [emir_sayisi]. Rapor tanımına calcs olarak eklenir, kartta metric: "calc:<id>" ile kullanılır.'],
    'GET /custom-reports/templates': ['Hazır şablonlar.', 'report.write'],
    'GET /custom-reports/groups': ['Paylaşım yapabileceğiniz DMS grupları.', 'report.write'],
    'POST /custom-reports/export': ['Raporu Excel dosyası olarak döner.', 'query.execute'],
    'POST /custom-reports/draft': ['Yazılı istekten yerel modelle taslak üretir; kaydetmez.', 'report.write'],
    'GET /custom-reports/{rid}': ['Rapor tanımı.', 'report.write'],
    'PUT /custom-reports/{rid}': ['Raporu günceller. version, okuduğunuz sürüm olmalıdır.', 'report.write'],
    'DELETE /custom-reports/{rid}': ['Raporu siler.', 'report.write'],
    'POST /custom-reports/{rid}/copy': ['Raporu kendinize kopyalar.', 'report.write'],
    'PUT /custom-reports/{rid}/share': ['Raporun paylaşıldığı grupları belirler. Boş liste paylaşımı kapatır.', 'report.write'],
    'GET /custom-reports/{rid}/versions': ['Sürüm geçmişi.', 'report.write'],
    'GET /custom-reports/{rid}/versions/{number}': ['Eski bir sürümün tanımı.', 'report.write'],
    'POST /custom-reports/{rid}/restore': ['Eski sürümü geri yükler.', 'report.write'],
    'GET /custom-reports/{rid}/schedule': ['E-posta planı.', 'report.write'],
    'PUT /custom-reports/{rid}/schedule': ['E-posta planını kaydeder. Saat Türkiye saatidir.', 'report.write'],
    'DELETE /custom-reports/{rid}/schedule': ['E-posta planını kaldırır.', 'report.write'],
    'POST /custom-reports/{rid}/send': ['Raporu şimdi kendi DMS adresinize gönderir.', 'report.write'],
  }],
  ['uyari-uclari', 'Eşik uyarıları', {
    'GET /alerts': ['Eşik uyarılarınız.', 'report.write'],
    'POST /alerts': ['Uyarı kurar. op: above (üstünde) veya below (altında).', 'report.write', 'Kullanıcı başına en çok 20 uyarı.'],
    'DELETE /alerts/{aid}': ['Uyarıyı siler.', 'report.write'],
  }],
  ['ai-uclari', 'Yapay zekâ ve modeller', {
    'GET /insights/models': ['Kurulu yerel modeller.', 'insights.ask'],
    'POST /insights/ask': ['Verinize ve belgelerinize soru sorar.', 'insights.ask'],
    'GET /ml/models': ['Makine öğrenmesi modellerinin sürümleri.', 'read', 'Tam yığın kurulu değilse 503 döner.'],
    'POST /ml/models/{name}/{version}/promote': ['Model sürümünü yayına alır.', 'model.promote'],
  }],
  ['denetim', 'Denetim ve sağlık', {
    'GET /audit': ['Denetim kaydı, yeniden eskiye.', 'audit.read'],
    'GET /healthz': ['Servisin çalıştığını bildirir. /api/v1 ön eki yoktur.', '—'],
  }],
]

const typeOf = (s) => {
  if (s.$ref) return s.$ref.split('/').pop()
  if (s.anyOf) return s.anyOf.map(typeOf).filter((t) => t !== 'null').join(' | ')
  if (s.type === 'array') return `${typeOf(s.items ?? {})}[]`
  return s.type ?? 'any'
}
function rules(s) {
  const x = s.anyOf ? { ...s.anyOf.find((a) => a.type !== 'null'), ...s } : s, out = []
  if (x.enum) out.push(x.enum.join(', '))
  if (x.minimum != null || x.maximum != null) out.push(`${x.minimum ?? '…'} – ${x.maximum ?? '…'}`)
  if (x.maxLength != null) out.push(`en çok ${x.maxLength} karakter`)
  if (x.maxItems != null) out.push(`en çok ${x.maxItems} öğe`)
  if (x.pattern) out.push(x.pattern)
  if (x.default != null && x.default !== '' && typeof x.default !== 'object') out.push(`varsayılan ${x.default}`)
  return out.join(' · ') || '—'
}
const fields = (schema) => table(['Alan', 'Tür', 'Zorunlu', 'Kural'],
  Object.entries(schema.properties ?? {}).map(([k, s]) => [c(k), c(typeOf(s)), schema.required?.includes(k) ? 'Evet' : 'Hayır', rules(s)]), 'Gövde alanları')

/** Şemanın kendisi ve içinde geçen diğer şemalar. */
function nested(name, all, seen = new Set()) {
  if (seen.has(name) || !all[name]) return seen
  seen.add(name)
  for (const m of JSON.stringify(all[name]).matchAll(/#\/components\/schemas\/(\w+)/g)) nested(m[1], all, seen)
  return seen
}

function endpoint(method, path, op, info, schemas) {
  const [text, right, extra] = info ?? [op.summary ?? '', '—']
  const ref = op.requestBody?.content?.['application/json']?.schema?.$ref?.split('/').pop()
  const params = op.parameters ?? []
  return h('details', { class: 'endpoint' },
    h('summary', {}, h('span', { class: `verb ${method.toLowerCase()}` }, method), c(path), h('span', { class: 'muted grow' }, text)),
    h('div', { class: 'body prose' },
      p('Yetki: ', c(right)), extra && p(extra),
      params.length > 0 && [h('h3', {}, 'Parametreler'), table(['Ad', 'Yer', 'Tür', 'Zorunlu', 'Kural'], params.map((x) => [c(x.name), x.in === 'path' ? 'Adres' : 'Sorgu', c(typeOf(x.schema)), x.required ? 'Evet' : 'Hayır', rules(x.schema)]), 'Parametreler')],
      ref && [...nested(ref, schemas)].map((n) => [h('h3', {}, n === ref ? 'JSON gövdesi' : n), fields(schemas[n])])))
}

export function apiDocs(link) {
  const el = h('div', {}, loading())
  const base = location.origin + V
  const load = async () => {
    try {
      const r = await fetch('/api/openapi.json')
      if (!r.ok) throw new Error('API tanımı okunamadı.')
      const spec = await r.json(), schemas = spec.components?.schemas ?? {}
      const metrics = (await api('/semantic/metrics')).items
      const left = new Map(Object.entries(spec.paths).flatMap(([path, ops]) => Object.entries(ops).map(([m, op]) => [`${m.toUpperCase()} ${path.startsWith(V) ? path.slice(V.length) : path}`, { m: m.toUpperCase(), path, op }])))
      const groups = GROUPS.map(([id, title, items]) => [id, title, Object.entries(items).map(([key, info]) => {
        const e = left.get(key)
        left.delete(key)
        return e && endpoint(e.m, e.path, e.op, info, schemas)
      })])
      if (left.size) groups.push(['diger', 'Diğer uçlar', [...left.values()].map((e) => endpoint(e.m, e.path, e.op, null, schemas))])
      el.replaceChildren(layout([
        ['giris', 'Genel bilgi',
          p('API; raporları, tabloları ve göstergeleri başka uygulamalardan okumak için kullanılır. Yanıtlar JSON’dur. Kurallar ekranlardakiyle aynıdır: her istek kullanıcının kendi yetkisiyle çalışır, kişisel veri maskelenir, erişim denetim kaydına yazılır.'),
          table(['Bilgi', 'Değer'], [['Kök adres', c(base)], ['Sürüm', spec.info.version], ['Makine tarafından okunan tanım', h('a', { href: '/api/openapi.json', target: '_blank', rel: 'noopener' }, '/api/openapi.json')]], 'Genel bilgi')],
        ['kimlik', 'Kimlik doğrulama',
          p('Her isteğe Sense DMS API token’ınızı ekleyin. Token’ı DMS’te Profilim ekranından alırsınız.'),
          code('Authorization: Bearer <DMS token>'),
          notice('Token şifre gibidir: koda veya paylaşılan dosyalara yazmayın, ortam değişkeninden okuyun.', 'warn'),
          p('Tarayıcı oturumu çerezle çalışır. Çerezle yapılan yazma isteklerinde ', c('X-Lake-Request: 1'), ' başlığı da gerekir.'),
          h('h3', {}, 'Yetki kodları'),
          table(['Kod', 'Anlamı'], [['read', 'Data Lake’e giriş; her rolde vardır'], ...PERMISSIONS].map(([k, v]) => [c(k), v]), 'Yetki kodları')],
        ['ornekler', 'Örnekler',
          h('h3', {}, 'curl ile bağlantıyı deneme'),
          code(`curl -H "Authorization: Bearer $DMS_TOKEN" \\\n  "${base}/me"`),
          h('h3', {}, 'curl ile gösterge okuma'),
          code(`curl -H "Authorization: Bearer $DMS_TOKEN" \\\n  "${base}/semantic/metrics/islem_hacmi?by=channel"`),
          h('h3', {}, 'Python ile sorgu'),
          code(`import os\nimport requests\n\nr = requests.post(\n    "${base}/query",\n    headers={"Authorization": f"Bearer {os.environ['DMS_TOKEN']}"},\n    json={"sql": "SELECT fund_code, valuation_date, nav_per_share FROM bv.fund_performance"},\n    timeout=60,\n)\nr.raise_for_status()\nsonuc = r.json()\nkolonlar = [k["name"] for k in sonuc["columns"]]\nsatirlar = [dict(zip(kolonlar, s)) for s in sonuc["rows"]]`)],
        ['kurallar', 'Sayfalama, sınırlar ve hatalar',
          p('Sayfalı uçlar ', c('page'), ' (1’den başlar) ve ', c('pageSize'), ' (en çok 100) alır; yanıtta ', c('items'), ', ', c('total'), ', ', c('page'), ', ', c('pageSize'), ' bulunur.'),
          p('Sorgular varsayılan kurulumda 20 saniye ve 1.000 satırla sınırlıdır. Satır sınırında kesilen yanıtta ', c('truncated'), ' alanı ', c('true'), ' olur.'),
          table(['Kod', 'Anlamı'], [['400', 'Sorgu, tablo, kolon veya gösterge hatalı'], ['401', 'Token yok, geçersiz veya oturum bitmiş'], ['403', 'Yetki yok ya da X-Lake-Request başlığı eksik'], ['404', 'Kayıt yok veya görme yetkiniz yok'], ['409', 'Çakışma: çalışma sürüyor, sürüm değişmiş veya kayıt sınırı dolmuş'], ['413', 'Olay gövdesi 10 MB’tan büyük'], ['422', 'Alanlar kurala uymuyor'], ['502 / 503', 'DMS, e-posta sunucusu, model veya başka bir servise erişilemiyor']].map(([k, v]) => [c(k), v]), 'Hata kodları'),
          p('Hata açıklaması ', c('detail'), ' alanındadır. 422 yanıtında ', c('detail'), ' hatalı alanların listesi olabilir.')],
        ...groups,
        ['gosterge-listesi', 'Gösterge adları', p('Göstergeler ', c('/semantic/metrics/{name}'), ' ile hesaplanır; ', c('by'), ' parametresinde yalnız kendi boyutları kullanılabilir.'),
          table(['Ad', 'Gösterge', 'Birim', 'Boyutlar'], metrics.map((m) => [c(m.name), m.label, m.unit, m.dimensions.join(', ') || '—']), 'Göstergeler')],
        ['olaylar', 'Olay gönderme',
          p('Kaynak ürünler değişiklikleri ', c(`POST ${V}/events`), ' ile gönderir. Gövde en çok 10 MB ve 5.000 olaydır. Aynı ', c('eventId'), ' ikinci kez işlenmez.'),
          table(['Başlık', 'Değer'], [['X-Lake-Source', 'Kaynağın adı, örneğin trade'], ['X-Lake-Timestamp', 'Unix zamanı, saniye. Sunucu saatinden en çok 5 dakika sapabilir'], ['X-Lake-Signature', 'sha256= ve HMAC-SHA256(secret, "<timestamp>." + gövde)']].map(([k, v]) => [c(k), v]), 'Olay başlıkları'),
          code('{\n  "events": [{\n    "source": "trade", "entity": "order", "operation": "update",\n    "eventId": "tekil-id", "tenant": "default", "schemaVersion": 1,\n    "occurredAt": "2026-12-23T09:00:00Z",\n    "payload": {"order_no": "E1"}\n  }]\n}')],
        ['mcp', 'MCP ile yapay zekâ bağlantısı',
          p('Yapay zekâ istemcileri ', c(`${location.origin}/mcp/`), ' adresine streamable HTTP ile bağlanır ve aynı Bearer başlığını gönderir. Araçlar salt okunurdur. Token sahibinin DMS’te “UI ayarları görüntüleme” izni olmalıdır.'),
          table(['Araç', 'İşlev'], [['search_datasets', 'Tablo ve kolon arar'], ['search_documents', 'Görebildiğiniz DMS belgelerinde arar'], ['list_metrics', 'Göstergeleri listeler'], ['get_metric', 'Göstergeyi hesaplar'], ['data_quality', 'Kalite puanlarını verir'], ['run_history', 'Son aktarımları listeler']].map(([k, v]) => [c(k), v]), 'MCP araçları')],
      ], link('/kilavuz', [icon('/kilavuz'), 'Kullanım kılavuzu'], { class: 'btn compact' })))
    } catch (e) {
      el.replaceChildren(h('section', { class: 'panel' }, failure(e, load)))
    }
  }
  load()
  return el
}
