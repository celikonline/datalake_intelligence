import { api, bars, button, cell, dataTable, empty, failure, grid, h, loading, metrics, notice, num, panel, pill, resultGrid, tabs, when, word } from './ui.js'
import { report, screen } from './reports.js'
import { bi } from './bi.js'
import { home } from './home.js'

const root = document.getElementById('app')
let me, epoch = 0

// Sayfa manifesti: rota, menü, erişim ve başlık tek yerden türetilir.
const SECTIONS = [
  { key: 'bi', label: 'BI Intelligence', groups: [
    ['Yönetim', [
      ['/yonetici', 'Yönetici özeti', 'catalog.read', report('yonetim')],
      ['/gelir', 'Gelir ve kârlılık', 'catalog.read', bi('gelir', { ranged: true })],
      ['/uyarilar', 'Uyarı merkezi', 'catalog.read', bi('uyari')],
    ]],
    ['Aracı kurum', [
      ['/islemler', 'İşlem ve emir', 'catalog.read', report('araci')],
      ['/subeler', 'Şube ve temsilci', 'catalog.read', bi('sube', { ranged: true })],
      ['/kredi', 'Kredi ve teminat', 'catalog.read', bi('kredi')],
    ]],
    ['Portföy yönetimi', [
      ['/fonlar', 'Fon performansı', 'catalog.read', report('pys')],
      ['/fon-360', 'Fon 360', 'catalog.read', bi('fon', { ranged: true })],
    ]],
    ['Müşteri', [
      ['/musteriler', 'Müşteri ve kanal', 'catalog.read', report('musteri')],
      ['/musteri-360', 'Müşteri 360', 'catalog.read', bi('musteri')],
    ]],
    ['Risk ve uyum', [
      ['/risk', 'Risk ve limitler', 'catalog.read', bi('risk')],
      ['/uyum', 'Uyum ve mutabakat', 'catalog.read', report('risk')],
    ]],
    ['Yapay zekâ', [
      ['/ai', 'AI Insights', 'insights.ask', insights],
      ['/modeller', 'Modeller', 'read', models],
    ]],
  ] },
  { key: 'lake', label: 'Data Lake', groups: [
    ['Veri akışı', [
      ['/veri-hatti', 'Veri hattı', 'read', overview],
      ['/kaynaklar', 'Veri kaynakları', 'read', sources],
      ['/calismalar', 'Çalışmalar', 'read', runs],
      ['/kalite', 'Veri kalitesi', 'read', quality],
    ]],
    ['Keşif', [
      ['/katalog', 'Katalog', 'catalog.read', catalog],
      ['/vault', 'Data Vault', 'catalog.read', vault],
      ['/analitik', 'Data mart’lar', 'catalog.read', marts],
      ['/sorgu', 'Sorgu', 'query.execute', studio],
    ]],
    ['Yönetişim', [
      ['/platform', 'Platform servisleri', 'read', platform],
      ['/denetim', 'Denetim kaydı', 'audit.read', audit],
    ]],
  ] },
]
// Menüde yer almayan sayfalar; /raporlar eski bağlantılar içindir.
const OTHERS = [
  ['/', 'Ana sayfa', 'read', () => home(visibleSections())],
  ['/raporlar', 'Görsel raporlar', 'catalog.read', () => screen()],
]
/** Yalnız kullanıcının yetkili olduğu ekranlar. */
const visibleSections = () => SECTIONS.map((s) => ({ ...s, groups: s.groups.map(([t, items]) => [t, items.filter(([, , p]) => can(p))]).filter(([, items]) => items.length) })).filter((s) => s.groups.length)
const can = (p) => me.permissions.includes(p)
const link = (href, label, props) => h('a', { href, 'data-nav': true, ...props }, label)
const tableLink = (name) => link(`/katalog?t=${name}`, name, { class: 'mono' })

/** Veriyi yükler; yükleniyor ve hata durumlarını tek yerde ele alır. */
function area(load, render) {
  const el = h('div', { class: 'stack' }, loading())
  const run = async () => {
    try {
      el.replaceChildren(...[render(await load(), run)].flat().filter(Boolean))
    } catch (e) {
      el.replaceChildren(h('section', { class: 'panel' }, failure(e, run)))
    }
  }
  run()
  return Object.assign(el, { reload: run })
}

async function startRun(source, after) {
  const mine = epoch
  let out
  try {
    const { id } = await api('/runs', { method: 'POST', body: { source } })
    do {
      await new Promise((r) => setTimeout(r, 1500))
      if (mine !== epoch) return
      out = (await api('/runs?pageSize=100')).items.find((r) => r.id === id)
    } while (out?.status === 'running')
    toast(out?.error ? `Çalışma: ${word(out.status)}. ${out.error}` : 'Çalışma tamamlandı.', out?.status === 'success' ? '' : 'warn')
  } catch (e) {
    toast(e.message, 'bad')
  }
  if (mine === epoch) after()
}

function toast(text, tone) {
  const box = document.getElementById('feedback')
  if (!box) return
  const el = notice(text, tone)
  box.replaceChildren(el)
  if (!tone) setTimeout(() => el.remove(), 6000)
}

// --- Sayfalar ---------------------------------------------------------------

function overview() {
  return area(() => api('/overview'), (d, reload) => {
    const active = d.sources.filter((s) => s.mode !== 'disabled')
    const ok = active.filter((s) => s.health === 'healthy').length
    const run = d.last_run
    return [
      panel('Veri hattı', d.published_at ? `Son yayın ${when(d.published_at)}` : 'Henüz yayın yok',
        can('pipeline.run') && button('Şimdi çalıştır', () => startRun(null, reload), { kind: 'primary' }),
        metrics([
          ['Son çalışma', run ? word(run.status) : 'Henüz çalıştırılmadı', run && when(run.started_at), run && { success: 'ok', partial: 'warn', failed: 'bad', interrupted: 'bad' }[run.status]],
          ['Sağlıklı kaynak', `${ok} / ${active.length}`, `${active.filter((s) => s.mode === 'demo').length} sentetik, ${d.sources.length - active.length} bağlı değil`, ok < active.length && 'warn'],
          ['Kaynak kaydı', num(d.raw_keys), 'güncel, silinmemiş'],
          ['Karantina', num(d.quarantined), 'yayına alınmayan kayıt', d.quarantined && 'warn'],
          ['Sorunlu çalışma', num(d.failed_runs_7d), 'son 7 gün', d.failed_runs_7d && 'warn'],
        ])),
      h('div', { class: 'grid2' },
        panel('Katmanlar', 'Yayımlanan satır sayısı', null, h('div', { class: 'body' }, d.published_at
          ? bars(d.layers.map((l) => ({ label: l.label, value: l.rows, text: `${num(l.rows)} · ${l.tables} tablo` })))
          : empty('Henüz veri yok', 'İlk çalışma tamamlanınca burada görünür.'))),
        panel('En düşük kalite puanı', 'Yayındaki veri', link('/kalite', 'Tümünü gör'), d.quality.length
          ? grid([{ key: 'entity', label: 'Veri kümesi', render: (r) => tableLink(`staging.${r.entity}`) }, { key: 'records', label: 'Kayıt', num: true }, { key: 'failed', label: 'Hata', num: true }, { key: 'score', label: 'Puan %', num: true }], d.quality, 'Kalite')
          : empty('Henüz ölçülmedi', ''))),
      panel('Kaynaklar ve servisler', null, link('/kaynaklar', 'Kaynaklara git'),
        grid([{ key: 'label', label: 'Ad' }, { label: 'Durum', render: (r) => pill(r.health) }, { label: 'Tür', render: (r) => (r.mode === 'disabled' ? '—' : r.mode === 'service' ? 'Servis' : pill(r.mode)) }, { key: 'message', label: 'Açıklama' }],
          [...d.sources, { label: 'Kafka', health: d.kafka.status, mode: 'service', message: d.kafka.message }, { label: 'Ollama', health: d.ollama.status, mode: 'service', message: d.ollama.message }].map((r) => (r.mode === 'service' && r.health === 'disabled' ? { ...r, health: 'not_configured' } : r)), 'Kaynaklar')),
    ]
  })
}

function sources() {
  return area(() => api('/sources'), (d, reload) => panel('Veri kaynakları', `${d.items.length} kaynak`, null,
    grid([
      { key: 'label', label: 'Kaynak' },
      { label: 'Durum', render: (r) => pill(r.health) },
      { label: 'Bağlantı', render: (r) => (r.mode === 'disabled' ? '—' : pill(r.mode)) },
      { label: 'Veri kümeleri', render: (r) => r.entity_labels.join(', ') },
      { key: 'records', label: 'Okunan kayıt', num: true },
      { label: 'Son başarı', render: (r) => when(r.last_success) },
      { key: 'message', label: 'Açıklama' },
      ...(can('pipeline.run') ? [{ label: 'İşlem', render: (r) => (['rest', 'file', 'demo'].includes(r.mode) ? button('Aktar', () => startRun(r.source, reload)) : '—') }] : []),
    ], d.items, 'Veri kaynakları')))
}

const CONSOLES = { 'Apache Airflow': 8081, MLflow: 5000, 'Apache Spark': 4040, 'Hadoop HDFS': 9870 }

function platform() {
  return area(() => api('/platform'), (d, reload) => panel('Platform servisleri', `${d.items.filter((i) => i.status === 'healthy').length} / ${d.items.length} sağlıklı`, button('Yenile', reload),
    grid([
      { key: 'name', label: 'Servis' },
      { key: 'role', label: 'Görev' },
      { label: 'Durum', render: (r) => pill(r.status) },
      { key: 'message', label: 'Açıklama' },
      // Yönetim ekranları yalnız sunucunun kendi tarayıcısına açıktır.
      { label: 'Yönetim ekranı', render: (r) => (CONSOLES[r.name] && ['localhost', '127.0.0.1'].includes(location.hostname) ? h('a', { href: `http://localhost:${CONSOLES[r.name]}`, target: '_blank', rel: 'noopener' }, 'Aç') : '—') },
    ], d.items, 'Platform servisleri')))
}

const MODEL_NAMES = { 'dinteligence-anomaly': 'İşlem anomalisi (Isolation Forest)', 'dinteligence-forecast': 'Hacim tahmini (PyTorch)' }
const pct = (v) => `%${num(Math.round(v * 1000) / 10)}`
const measure = ({ tags: t }) => (t.roc_auc_injected
  ? `ROC AUC ${num(+t.roc_auc_injected)} · yakalama ${pct(t.recall_injected)} · yanlış alarm ${pct(t.flag_rate_normal)}`
  : `Ortalama hata ${num(Math.round(t.mae))} · basit ortalamanın hatası ${num(Math.round(t.baseline_mae))}`)

function models() {
  const results = ['mart.ml_islem_anomali', 'mart.ml_hacim_tahmin']
  return [
    area(() => api('/ml/models'), (d, reload) => {
      const promote = async (r) => {
        try {
          await api(`/ml/models/${r.model}/${r.version}/promote`, { method: 'POST' })
          toast(`Sürüm ${r.version} yayında. Sonuçlar bir sonraki puanlamada güncellenir.`)
        } catch (e) { toast(e.message, 'bad') }
        reload()
      }
      const weak = d.items.find((i) => i.champion && i.tags.beats_baseline === 'False')
      return [
        weak && notice('Yayındaki hacim tahmin modeli, son 20 günün ortalamasından daha iyi sonuç vermiyor. Tahminleri karar için kullanmayın.', 'warn'),
        panel('Model sürümleri', d.serving.status === 'healthy' ? 'K3s model servisi çalışıyor' : 'K3s model servisine erişilemiyor', null, d.items.length
          ? grid([
            { label: 'Model', render: (r) => MODEL_NAMES[r.model] ?? r.model },
            { key: 'version', label: 'Sürüm', num: true },
            { label: 'Durum', render: (r) => (r.serving ? h('span', { class: 'pill ok' }, 'Yayında') : r.champion ? h('span', { class: 'pill warn' }, 'Seçili, yayında değil') : 'Aday') },
            { label: 'Eğitim', render: (r) => when(r.created_at) },
            { label: 'Ölçüm', render: measure },
            { label: 'Değerlendirme', render: (r) => r.tags.evaluation ?? '—' },
            ...(can('model.promote') ? [{ label: 'İşlem', render: (r) => (r.serving ? '—' : button('Yayına al', () => promote(r))) }] : []),
          ], d.items, 'Model sürümleri')
          : empty('Henüz eğitilmiş model yok', 'Airflow’daki dinteligence_ml akışı, ML servisleri açıkken her gece modeli eğitir.')),
      ]
    }),
    area(() => api('/semantic/metrics/hacim_tahmini'), (d) => {
      const rows = d.rows.map(([kind, day, value]) => ({ kind, day, value: +value })).sort((a, b) => (a.day < b.day ? -1 : 1)).slice(-15)
      return panel('Günlük TRY işlem hacmi', 'Son 10 iş günü ve sonraki 5 iş günü tahmini', null, h('div', { class: 'body' }, bars(rows.map((r) => ({ label: `${r.day.split('-').reverse().join('.')}${r.kind === 'TAHMIN' ? ' · tahmin' : ''}`, value: r.value, text: cell(String(r.value), 'DECIMAL(24,2)') })))))
    }),
    can('catalog.read') && panel('Anomali olarak işaretlenen işlemler', tableLink(results[0]), null, dataTable({ id: 'an', path: `/catalog/${results[0]}/rows`, exportPath: can('query.execute') && `/catalog/${results[0]}/export`, caption: 'Anomaliler', emptyText: 'İşaretlenen işlem yok' })),
  ].filter(Boolean)
}

function runs() {
  const detail = h('div', {})
  const show = (r) => {
    const rows = Object.entries(r.stats.sources || {}).flatMap(([s, es]) => Object.entries(es).map(([entity, c]) => ({ s, entity, ...c })))
    detail.replaceChildren(panel(`Çalışma ${r.id}`, `${when(r.started_at)} · ${r.actor}`, pill(r.status),
      r.error && h('div', { class: 'body' }, notice(r.error, r.status === 'failed' ? 'bad' : 'warn')),
      rows.length ? grid([{ key: 's', label: 'Kaynak' }, { key: 'entity', label: 'Veri kümesi' }, { key: 'read', label: 'Okunan', num: true }, { key: 'I', label: 'Yeni', num: true }, { key: 'U', label: 'Değişen', num: true }, { key: 'D', label: 'Silinen', num: true }, { key: 'rejected', label: 'Reddedilen', num: true }], rows, 'Çalışma ayrıntısı') : empty('Kaynaktan okuma yapılmadı', 'Yalnız gelen olaylar yayımlandı veya kaynaklara erişilemedi.'),
      h('footer', {}, h('span', { class: 'muted' }, r.stats.publish ? `${r.stats.publish.tables} tablo, ${num(r.stats.publish.rows)} satır yayımlandı` : 'Yeni yayın yapılmadı; önceki yayın geçerli'))))
    detail.scrollIntoView({ block: 'nearest' })
  }
  const list = dataTable({
    id: 'runs', path: '/runs', search: false, caption: 'Çalışmalar', emptyText: 'Henüz çalıştırılmadı',
    columns: [
      { label: 'Çalışma', render: (r) => h('button', { type: 'button', class: 'btn text mono', onclick: () => show(r) }, r.id) },
      { label: 'Durum', render: (r) => pill(r.status) },
      { label: 'Başlatan', render: (r) => `${word(r.trigger)} · ${r.actor}` },
      { label: 'Başlangıç', render: (r) => when(r.started_at) },
      { label: 'Süre (sn)', num: true, render: (r) => (r.finished_at ? num(Math.round((new Date(r.finished_at) - new Date(r.started_at)) / 100) / 10) : '—') },
      { key: 'events', label: 'Yeni olay', num: true },
      { key: 'error', label: 'Hata' },
    ],
  })
  return [panel('Çalışmalar', null, can('pipeline.run') && button('Şimdi çalıştır', () => startRun(null, list.reload), { kind: 'primary' }), list), detail]
}

const RULES = { zorunlu: 'Zorunlu alan', tip: 'Veri tipi', izinli_deger: 'İzinli değer', pozitif: 'Pozitif değer', referans: 'Referans' }

function quality() {
  return [
    area(() => api('/quality'), (d) => {
      const failed = d.rules.filter((r) => r.failed)
      return d.published_at
        ? [panel('Kalite puanı', `Yayın ${when(d.published_at)}`, null, grid([{ key: 'label', label: 'Veri kümesi' }, { key: 'records', label: 'Kayıt', num: true }, { key: 'failed', label: 'Hatalı kontrol', num: true }, { key: 'score', label: 'Puan %', num: true }], d.datasets, 'Veri kümesi puanları')),
          panel('Başarısız kurallar', `${failed.length} / ${d.rules.length} kural`, null, failed.length
            ? grid([{ key: 'entity', label: 'Veri kümesi' }, { label: 'Kural', render: (r) => RULES[r.rule] ?? r.rule }, { key: 'field', label: 'Alan' }, { label: 'Önem', render: (r) => pill(r.severity) }, { key: 'checked', label: 'Kontrol', num: true }, { key: 'failed', label: 'Başarısız', num: true }], failed, 'Başarısız kurallar')
            : empty('Bütün kurallar geçti', ''))]
        : h('section', { class: 'panel' }, empty('Henüz ölçülmedi', 'İlk çalışma tamamlanınca sonuçlar burada görünür.'))
    }),
    panel('Karantina', 'Hatalı kayıtlar yayımlanmaz; kaynakta düzeltilince sonraki aktarımda kendiliğinden yayına girer', null, dataTable({
      id: 'q', path: '/quarantine', search: false, caption: 'Karantina', emptyText: 'Karantinada kayıt yok',
      columns: [{ key: 'source', label: 'Kaynak' }, { key: 'entity', label: 'Veri kümesi' }, { key: 'key', label: 'Anahtar' }, { label: 'Neden', render: (r) => r.reason.replace(/(\w+):(\w+)/g, (_, a, b) => `${RULES[a] ?? a}: ${b}`) }, { label: 'Zaman', render: (r) => when(r.created_at) }],
    })),
  ]
}

function catalog() {
  return area(() => api('/catalog'), (d) => {
    if (!d.items.length) return h('section', { class: 'panel' }, empty('Katalog boş', 'İlk çalışma tamamlanınca tablolar burada listelenir.'))
    const current = new URLSearchParams(location.search).get('t') || 'staging.document'
    const list = h('div', {})
    const draw = (q = '') => list.replaceChildren(...Object.entries(d.layers).map(([layer, label]) => {
      const items = d.items.filter((i) => i.layer === layer && `${i.name} ${i.label}`.toLocaleLowerCase('tr').includes(q.toLocaleLowerCase('tr')))
      return items.length ? h('details', { open: !!q || current.startsWith(layer + '.') }, h('summary', {}, `${label} (${items.length})`),
        items.map((i) => link(`/katalog?t=${i.name}`, [i.label, h('small', {}, i.name)], { 'aria-current': i.name === current && 'page' }))) : ''
    }))
    draw()
    return h('div', { class: 'split' },
      h('nav', { class: 'panel sidelist', 'aria-label': 'Tablolar' }, h('input', { class: 'input compact', type: 'search', placeholder: 'Tablo ara', 'aria-label': 'Tablo ara', oninput: (e) => draw(e.target.value) }), list),
      tableDetail(current))
  })
}

function tableDetail(name) {
  return area(() => api(`/catalog/${name}`), (d) => {
    const body = h('div', {})
    const bar = h('div', {})
    const views = {
      rows: () => dataTable({ id: 't', path: `/catalog/${name}/rows`, exportPath: can('query.execute') && `/catalog/${name}/export`, caption: d.label, link: { document_id: docLink }, emptyText: 'Görüntüleyebileceğiniz kayıt yok' }),
      schema: () => grid([{ label: 'Alan', render: (r) => h('code', {}, r.name) }, { label: 'Tür', render: (r) => h('code', {}, r.type) }, { label: 'Kişisel veri', render: (r) => (r.pii ? h('span', { class: 'pill warn' }, can('pii.read') ? 'Evet' : 'Maskeli') : '—') }], d.columns, 'Şema'),
      snap: () => grid([{ label: 'Snapshot', render: (r) => [h('code', {}, r.snapshot_id), ' ', r.snapshot_id === d.publication.snapshot_id && h('span', { class: 'pill ok' }, 'Yayında')] }, { label: 'Zaman', render: (r) => when(r.committed_at) }, { key: 'operation', label: 'İşlem' }, { key: 'records', label: 'Kayıt', num: true }], d.snapshots, 'Snapshot'),
      lineage: () => h('div', { class: 'body' }, h('dl', {},
        h('dt', {}, 'Beslendiği'), h('dd', { class: 'row' }, d.upstream.map((n) => (n.includes('.') ? tableLink(n) : h('span', { class: 'pill info' }, n)))),
        h('dt', {}, 'Beslediği'), h('dd', { class: 'row' }, d.downstream.length ? d.downstream.map(tableLink) : '—'),
        d.location && [h('dt', {}, 'Konum'), h('dd', {}, h('code', {}, d.location))])),
    }
    const select = (k) => {
      bar.replaceChildren(tabs([['rows', 'Kayıtlar'], ['schema', 'Şema'], ['snap', 'Snapshot’lar'], ['lineage', 'Lineage']], k, select))
      body.replaceChildren(views[k]())
    }
    select('rows')
    return panel(d.label, [h('code', {}, d.name), d.publication.published_at && ` · yayın ${when(d.publication.published_at)}`], null, bar, body)
  })
}
const docLink = (id) => h('a', { href: `${me.dms_url}/documents/${encodeURIComponent(id)}`, target: '_blank', rel: 'noopener', title: 'DMS’te aç' }, id)

function vault() {
  return area(() => api('/vault'), (d) => {
    const cols = (extra) => [...extra, { label: 'Tablo', render: (r) => tableLink(r.table) }, { key: 'rows', label: 'Satır', num: true }]
    return [
      panel('Hub’lar', 'İş anahtarları', null, grid(cols([{ label: 'Hub', render: (r) => r.name }, { label: 'İş anahtarı', render: (r) => h('code', {}, r.key) }]), d.hubs, 'Hub')),
      panel('Link’ler', 'İş anahtarları arasındaki ilişkiler', null, grid(cols([{ key: 'label', label: 'İlişki' }, { label: 'Hub’lar', render: (r) => r.hubs.join(' → ') }]), d.links, 'Link')),
      panel('Satellite’lar', 'Zaman içindeki değişim geçmişi', null, grid(cols([{ key: 'label', label: 'Geçmiş' }, { key: 'hub', label: 'Hub' }]), d.satellites, 'Satellite')),
    ]
  })
}

const SAMPLES = [
  ['Belgesi eksik yüksek riskliler', "SELECT customer_no, customer_type, missing_count, open_risk_events\nFROM mart.uyum_eksik_belge\nWHERE risk_profile = 'YUKSEK'\nORDER BY open_risk_events DESC"],
  ['Belge sürüm geçmişi', 'SELECT document_id, title, version_count, valid_from, valid_to, is_deleted\nFROM vault.sat_document_version\nORDER BY document_id, valid_from'],
  ['Fon getirisi', 'SELECT fund_code, valuation_date, nav_per_share, return_30d_pct\nFROM bv.fund_performance\nORDER BY valuation_date DESC, fund_code'],
]

function studio() {
  const text = h('textarea', { class: 'input', id: 'sql', spellcheck: 'false', 'aria-label': 'SQL sorgusu' })
  text.value = SAMPLES[0][1]
  const out = h('div', {})
  const run = async () => {
    try {
      const d = await api('/query', { method: 'POST', body: { sql: text.value } })
      out.replaceChildren(panel('Sonuç', `${num(d.rows.length)} satır${d.truncated ? ' (sınırda kesildi)' : ''} · ${d.tables.join(', ')}`, null, d.rows.length ? resultGrid(d, 'Sorgu sonucu') : empty('Sonuç yok', 'Sorgu çalıştı, eşleşen kayıt bulunamadı.')))
    } catch (e) {
      out.replaceChildren(notice(e.message, 'bad'))
    }
  }
  const go = button('Sorguyu çalıştır', run, { kind: 'primary' })
  text.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) go.click() })
  return [
    panel('SQL sorgusu', 'Salt okunur SELECT · tabloyu katman.tablo biçiminde yazın', go,
      h('div', { class: 'body stack' }, text, h('div', { class: 'row' }, h('span', { class: 'muted' }, 'Örnekler'), SAMPLES.map(([label, sql]) => button(label, () => { text.value = sql }))))),
    out,
  ]
}

const MARTS = {
  yonetim: ['Yönetim / BI', []],
  araci: ['Aracı Kurum', [['mart.araci_kurum_mutabakat', 'Mutabakat istisnaları'], ['mart.araci_kurum_islem', 'Günlük emir ve işlem']], [['islem_hacmi', 'instrument_type'], ['emir_sayisi', 'channel']]],
  pys: ['PYŞ', [['mart.pys_fon_ozet', 'Fon özeti'], ['mart.pys_portfoy_dagilim', 'Portföy dağılımı']], [['fon_buyuklugu', 'fund_name'], ['portfoy_degeri', 'instrument_type']]],
  uyum: ['Uyum / Denetim', [['mart.uyum_eksik_belge', 'Belgesi eksik müşteriler'], ['mart.uyum_belge_onay', 'Belge onayları']], [['eksik_belgeli_musteri', 'risk_profile'], ['bekleyen_onay', '']]],
}

function chart(name, by) {
  return area(() => api(`/semantic/metrics/${name}${by ? `?by=${by}` : ''}`), (d) => panel(d.label, d.source, null, h('div', { class: 'body' }, d.rows.length
    ? bars(d.rows.map((r) => ({ label: r.slice(0, -1).map((v) => word(v) ?? 'Belirsiz').join(' · '), value: +r.at(-1), text: d.unit === 'tutar' ? cell(r.at(-1), 'DECIMAL(24,2)') : undefined })))
    : empty('Kayıt yok', ''))))
}

function marts() {
  const wrap = h('div', { class: 'stack' })
  const select = (k) => {
    const u = new URLSearchParams({ g: k })
    if (new URLSearchParams(location.search).get('g') !== k) history.replaceState(null, '', `/analitik?${u}`)
    const [, tables, charts = []] = MARTS[k]
    wrap.replaceChildren(
      h('section', { class: 'panel' }, tabs(Object.entries(MARTS).map(([key, v]) => [key, v[0]]), k, select)),
      ...(k === 'yonetim' ? [area(() => api('/catalog/mart.yonetim_kpi/rows?pageSize=50'), (d) => panel('Temel göstergeler', null, null, d.items.length ? metrics(d.items.map((r) => [r[1], num(r[2]), r[3]])) : empty('Henüz veri yok', '')))] : []),
      charts.length ? h('div', { class: 'grid2' }, charts.map(([n, by]) => chart(n, by))) : '',
      ...tables.map(([t, label]) => panel(label, tableLink(t), null, dataTable({ id: t.split('.')[1], path: `/catalog/${t}/rows`, exportPath: can('query.execute') && `/catalog/${t}/export`, caption: label, link: { document_id: docLink }, emptyText: 'Kayıt yok' }))))
  }
  const g = new URLSearchParams(location.search).get('g')
  select(MARTS[g] ? g : 'yonetim')
  return wrap
}

function insights() {
  const out = h('div', { class: 'stack' })
  const input = h('input', { class: 'input', 'aria-label': 'Sorunuz', placeholder: 'Örn. Veri kalitesi en düşük üç dataset hangisi?', maxlength: 1000 })
  const model = h('select', { class: 'input', 'aria-label': 'Yerel model' }, h('option', { value: '' }, 'Model olmadan (yalnız kaynaklar)'))
  const state = h('div', { class: 'muted' }, 'Modeller sorgulanıyor…')
  const refresh = async () => {
    try {
      const d = await api('/insights/models')
      model.replaceChildren(h('option', { value: '' }, 'Model olmadan (yalnız kaynaklar)'), ...d.models.map((m) => h('option', { value: m }, m)))
      state.textContent = `Ollama: ${d.message}`
    } catch (e) { state.textContent = e.message }
  }
  const ask = async () => {
    if (input.value.trim().length < 3) return input.focus()
    try {
      const d = await api('/insights/ask', { method: 'POST', body: { question: input.value.trim(), model: model.value || null } })
      out.replaceChildren(...[
        d.answer && panel('Yanıt', `Model: ${d.model}`, null, h('div', { class: 'body answer' }, d.answer)),
        d.message && notice(d.message, d.status === 'answered' || d.status.startsWith('model') ? 'warn' : ''),
        ...d.evidence.map((e) => panel(`[${e.id}] ${e.title}`, e.document_id ? ['DMS belgesi ', docLink(e.document_id)] : e.source.includes('.') ? tableLink(e.source) : `Kaynak: ${e.source === 'runs' ? 'çalışma geçmişi' : 'kalite ölçümleri'}`, null, e.document_id ? h('div', { class: 'body answer' }, e.data.rows[0][0]) : resultGrid({ columns: e.data.columns.map((n, i) => ({ name: n, type: e.data.types?.[i] ?? (typeof e.data.rows[0][i] === 'number' ? 'INT' : n === 'baslangic' ? 'TIMESTAMP' : '') })), rows: e.data.rows }, e.title))),
      ].filter(Boolean))
    } catch (e) { out.replaceChildren(notice(e.message, 'bad')) }
  }
  const go = button('Sor', ask, { kind: 'primary', compact: false })
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') go.click() })
  refresh()
  return [
    panel('Verinize sorun', state, button('Modelleri yenile', refresh), h('div', { class: 'body stack' }, h('div', { class: 'row' }, h('div', { class: 'grow' }, input), go), h('label', { class: 'field' }, h('span', {}, 'Yerel model'), model),
      h('div', { class: 'row' }, ['Belgesi eksik müşterileri özetle', 'Mutabakat farkları neler?', 'Sözleşme belgelerinde fesih şartı ne?'].map((q) => button(q, () => { input.value = q; go.click() }))))),
    out,
  ]
}

function audit() {
  return panel('Denetim kaydı', null, null, dataTable({
    id: 'a', path: '/audit', caption: 'Denetim kaydı',
    columns: [{ label: 'Zaman', render: (r) => when(r.at) }, { key: 'actor', label: 'Kullanıcı' }, { label: 'İşlem', render: (r) => h('code', {}, r.action) }, { key: 'target', label: 'Hedef' }, { label: 'Sonuç', render: (r) => pill(r.outcome) }, { label: 'Ayrıntı', render: (r) => h('span', { class: 'clip', title: r.detail }, r.detail || '—') }],
  }))
}

// --- Kabuk ------------------------------------------------------------------

const brand = () => h('div', { class: 'brand' }, h('img', { src: '/static/icon.svg', alt: '' }), h('span', {}, 'dinteligence', h('small', {}, 'Data Lake + BI Intelligence')))

function shell() {
  epoch++
  const page = [...SECTIONS.flatMap((s) => s.groups.flatMap(([, items]) => items)), ...OTHERS].find(([path]) => path === location.pathname)
  const sections = visibleSections()
  const section = sections.find((s) => s.groups.some(([, items]) => items.some(([path]) => path === location.pathname))) ?? sections[0]
  const allowed = page && can(page[2])
  document.title = `${page?.[1] ?? 'Bulunamadı'} · dinteligence`
  document.body.classList.remove('menu-open')
  root.replaceChildren(h('div', { class: 'shell' },
    h('aside', { class: 'sidebar' }, link('/', brand(), { class: 'home', title: 'Ana sayfa' }),
      h('nav', { class: 'switch', 'aria-label': 'Bölüm' }, sections.map((s) => link(s.groups[0][1][0][0], s.label, { 'aria-current': s === section && page?.[0] !== '/' && 'true' }))),
      h('nav', { 'aria-label': section.label }, section.groups.map(([title, items]) => [h('div', { class: 'nav-title' }, title), items.map(([path, label]) => link(path, label, { 'aria-current': path === location.pathname && 'page' }))]))),
    h('div', {},
      h('div', { class: 'topbar' },
        h('button', { type: 'button', class: 'btn compact menu', 'aria-label': 'Menü', onclick: () => document.body.classList.toggle('menu-open') }, '☰'),
        h('h1', { class: 'grow' }, page?.[1] ?? 'Sayfa bulunamadı'),
        h('a', { href: me.dms_url, target: '_blank', rel: 'noopener' }, 'DMS'),
        h('span', { class: 'muted who' }, `${me.name} · ${me.roles.join(', ')}`),
        button('Çıkış', async () => { await api('/auth/logout', { method: 'POST' }).catch(() => {}); loginPage() })),
      h('main', { class: 'stack' },
        me.demo && notice('Bağlanmamış Infina ürünleri için sentetik veri gösteriliyor. Bu rakamlar gerçek değildir.', 'warn'),
        h('div', { id: 'feedback', 'aria-live': 'polite' }),
        allowed ? page[3]() : h('section', { class: 'panel' }, empty(page ? 'Bu sayfa için yetkiniz yok' : 'Sayfa bulunamadı', '', link('/', 'Ana sayfaya dön')))))))
}

function loginPage(message) {
  epoch++
  me = null
  document.title = 'Oturum aç · dinteligence'
  const error = h('div', { 'aria-live': 'assertive' }, message && notice(message))
  const input = (name, label, props) => h('label', { class: 'field' }, h('span', {}, label), h('input', { class: 'input', name, ...props }))
  const go = h('button', { class: 'btn primary', type: 'submit' }, 'Oturum aç')
  const form = h('form', { class: 'panel', onsubmit: async (e) => {
    e.preventDefault()
    if (go.disabled) return
    go.disabled = true
    go.setAttribute('aria-busy', 'true')
    try {
      me = await api('/auth/login', { method: 'POST', body: Object.fromEntries([...new FormData(form)].filter(([, v]) => v)) })
      shell()
    } catch (err) { error.replaceChildren(notice(err.message, 'bad')) }
    go.disabled = false
    go.removeAttribute('aria-busy')
  } }, brand(), h('p', { class: 'muted' }, 'DMS hesabınızla oturum açın.'), error,
    input('username', 'Kullanıcı adı', { required: true, autocomplete: 'username' }),
    input('password', 'Parola', { required: true, type: 'password', autocomplete: 'current-password' }),
    input('code', 'Doğrulama kodu (varsa)', { inputmode: 'numeric', autocomplete: 'one-time-code' }), go)
  root.replaceChildren(h('main', { class: 'login' }, form))
}

document.addEventListener('click', (e) => {
  const a = e.target.closest?.('a[data-nav]')
  if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return
  e.preventDefault()
  history.pushState(null, '', a.href)
  shell()
  scrollTo(0, 0)
})
addEventListener('popstate', () => me && shell())
addEventListener('lake:logout', () => me && loginPage('Oturumunuz sona erdi.'))

try {
  me = await api('/me')
  shell()
} catch (e) {
  loginPage(e.status === 401 ? '' : e.message)
}
