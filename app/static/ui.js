// Ortak bileşenler. Metin her zaman düğüm olarak eklenir; innerHTML kullanılmaz.

export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag)
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v)
    else if (k === 'class') el.className = v
    else if (k === 'value') el.value = v
    else el.setAttribute(k, v === true ? '' : v)
  }
  el.append(...children.flat(Infinity).filter((c) => c != null && c !== false))
  return el
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

export async function api(path, { method = 'GET', body, signal } = {}) {
  let r
  try {
    r = await fetch('/api/v1' + path, {
      method,
      signal,
      headers: { 'X-Lake-Request': '1', ...(body && { 'Content-Type': 'application/json' }) },
      body: body && JSON.stringify(body),
    })
  } catch (e) {
    if (e.name === 'AbortError') throw e
    throw new ApiError(0, 'Sunucuya erişilemedi. Bağlantınızı kontrol edip yeniden deneyin.')
  }
  const data = await r.json().catch(() => ({}))
  if (!r.ok) {
    if (r.status === 401 && path !== '/auth/login') dispatchEvent(new Event('lake:logout'))
    throw new ApiError(r.status, typeof data.detail === 'string' ? data.detail : 'İşlem tamamlanamadı')
  }
  return data
}

const nf = new Intl.NumberFormat('tr-TR', { maximumFractionDigits: 4 })
const money = new Intl.NumberFormat('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const df = new Intl.DateTimeFormat('tr-TR', { dateStyle: 'short', timeStyle: 'short', timeZone: 'Europe/Istanbul' })
export const num = (v) => (v == null ? '—' : nf.format(v))
export const when = (v) => (v ? df.format(new Date(v)) : '—')

// Durum sözlüğü: kod -> [etiket, ton]
const WORDS = {
  success: ['Başarılı', 'ok'], partial: ['Kısmi', 'warn'], failed: ['Başarısız', 'bad'], running: ['Çalışıyor', 'info'], interrupted: ['Yarıda kesildi', 'bad'],
  healthy: ['Sağlıklı', 'ok'], error: ['Hata', 'bad'], never: ['Henüz çalıştırılmadı', ''], disabled: ['Bağlantı gerekli', ''], idle: ['Boşta', ''],
  not_configured: ['Tanımlı değil', ''], unreachable: ['Erişilemedi', 'bad'],
  demo: ['Sentetik', 'warn'], rest: ['API', 'info'], file: ['Dosya', 'info'], push: ['Olay akışı', 'info'], cdc: ['CDC', 'info'], stopped: ['Kapalı', ''], startup: ['İlk açılış', ''], GERCEKLESEN: ['Gerçekleşen', ''], TAHMIN: ['Tahmin', 'info'],
  manual: ['Elle', ''], schedule: ['Zamanlı', ''], event: ['Olay', ''], ok: ['Başarılı', 'ok'], denied: ['Reddedildi', 'bad'],
  AKTIF: ['Aktif', 'ok'], PASIF: ['Pasif', ''], ACIK: ['Açık', 'info'], KAPALI: ['Kapalı', ''], BLOKELI: ['Blokeli', 'warn'],
  GERCEKLESTI: ['Gerçekleşti', 'ok'], IPTAL: ['İptal', 'bad'], BEKLIYOR: ['Bekliyor', 'info'], TAMAMLANDI: ['Tamamlandı', 'ok'], BASARISIZ: ['Başarısız', 'bad'],
  ONAYLANDI: ['Onaylandı', 'ok'], REDDEDILDI: ['Reddedildi', 'bad'], EKSIK: ['Hareket eksik', 'bad'], FARK: ['Tutar farklı', 'warn'], UYUMLU: ['Uyumlu', 'ok'],
  DUSUK: ['Düşük', 'ok'], ORTA: ['Orta', 'warn'], YUKSEK: ['Yüksek', 'bad'], ALIS: ['Alış', ''], SATIS: ['Satış', ''],
  BIREYSEL: ['Bireysel', ''], KURUMSAL: ['Kurumsal', ''], hata: ['Hata', 'bad'], 'uyarı': ['Uyarı', 'warn'],
  SOZLESME: ['Sözleşme', ''], KIMLIK: ['Kimlik belgesi', ''], IZAHNAME: ['İzahname', ''], KOMITE_KARARI: ['Komite kararı', ''], TALIMAT: ['Talimat', ''], MUTABAKAT: ['Mutabakat', ''],
  SPK_YAZISMA: ['SPK yazışması', ''], DENETIM: ['Denetim belgesi', ''], EPOSTA_KEP: ['E-posta / KEP', ''], DIGER: ['Diğer', ''],
  HISSE: ['Hisse', ''], TAHVIL: ['Tahvil', ''], EUROBOND: ['Eurobond', ''], EMTIA: ['Emtia', ''], PARA_PIYASASI: ['Para piyasası', ''], BORCLANMA: ['Borçlanma', ''], DEGISKEN: ['Değişken', ''],
  KATILIM: ['Katılım', ''], KIYMETLI_MADEN: ['Kıymetli maden', ''], SERBEST: ['Serbest', ''], FON_SEPETI: ['Fon sepeti', ''], BYF: ['Borsa yatırım fonu', ''], VARANT: ['Varant', ''], REPO: ['Ters repo', ''],
  STANDART: ['Standart', ''], OZEL: ['Özel bankacılık', ''], BELIRSIZ: ['Belirsiz', ''], GIRIS: ['Giriş', ''], TALEP: ['Talep', ''], ARAMA: ['Arama', ''], SIKAYET: ['Şikâyet', ''],
  ASIM: ['Aşım', 'bad'], UYARI: ['Uyarı', 'warn'], NORMAL: ['Normal', 'ok'], CAGRI: ['Teminat çağrısı', 'bad'], IZLEME: ['İzleme', 'warn'], GECIKTI: ['Süresi aştı', 'bad'], YENI: ['Yeni', 'info'], INCELEMEDE: ['İncelemede', ''], NAKIT: ['Nakit', ''],
  LIMIT_ASIMI: ['Limit aşımı', ''], TEMINAT_EKSIK: ['Teminat eksiği', ''], PROFIL_UYUMSUZ: ['Profil uyumsuzluğu', ''], SUPHELI_ISLEM: ['Şüpheli işlem', ''], KYC_SURESI: ['KYC süresi', ''],
}
export const word = (v) => WORDS[v]?.[0] ?? v
export const pill = (code) => h('span', { class: `pill ${WORDS[code]?.[1] ?? ''}` }, word(code) ?? '—')

const COLUMNS = {
  transaction_no: 'Hareket no', transaction_date: 'İşlem tarihi', amount: 'Tutar', anomaly_score: 'Anomali puanı', reason: 'Neden', model_version: 'Model sürümü', forecast_date: 'Tarih', volume: 'Hacim', kind: 'Tür',
  customer_no: 'Müşteri no', full_name: 'Ad / unvan', customer_type: 'Tür', risk_profile: 'Risk profili', has_contract: 'Sözleşme', has_identity: 'Kimlik belgesi', missing_count: 'Eksik belge',
  open_risk_events: 'Açık risk olayı', order_no: 'Emir no', account_no: 'Hesap no', symbol: 'Araç', side: 'Yön', order_date: 'Emir tarihi', currency: 'Para birimi', expected_amount: 'Beklenen tutar',
  settled_amount: 'Hareket tutarı', difference: 'Fark', reconciliation_status: 'Mutabakat', settlement_completed: 'Takas bitti', instrument_type: 'Araç türü', channel: 'Kanal', order_count: 'Emir', filled_count: 'Gerçekleşen',
  cancelled_count: 'İptal', filled_volume: 'İşlem hacmi', fund_code: 'Fon kodu', fund_name: 'Fon', fund_type: 'Fon türü', valuation_date: 'Değerleme', nav_per_share: 'Pay fiyatı', total_value: 'Toplam değer',
  investor_count: 'Yatırımcı', daily_return_pct: 'Günlük getiri %', return_30d_pct: '30 gün getiri %', has_prospectus: 'İzahname', portfolio_code: 'Portföy', instrument_name: 'Araç adı', position_date: 'Pozisyon tarihi',
  quantity: 'Miktar', market_value: 'Piyasa değeri', weight_pct: 'Ağırlık %', document_id: 'Belge no', title: 'Başlık', document_class: 'Belge sınıfı', version_count: 'Sürüm', approval_status: 'Onay', approver_no: 'Onaylayan',
  period: 'Tarih', line: 'Gelir türü', revenue: 'Gelir', budget: 'Bütçe', budget_rate: 'Bütçe gerçekleşme %', margin_pct: 'Marj %', revenue_change: 'Değişim', result: 'Sonuç', active_count: 'İşlem yapan', previous_volume: 'Önceki dönem hacmi', target_volume: 'Hedef', target_rate: 'Hedef gerçekleşme %', digital_rate: 'Dijital pay %',
  loan: 'Kredi', collateral: 'Teminat', equity_band: 'Özkaynak oranı', shock: 'Senaryo', call_count: 'Teminat çağrısı', margin_call: 'Tamamlama tutarı', fund_index: 'Fon endeksi', benchmark_index: 'Ölçüt endeksi', benchmark_pct: 'Ölçüt getirisi %', drawdown_pct: 'Zirveden düşüş %', liquidity: 'Nakde dönme', scenario: 'Senaryo', impact_pct: 'Etki %', var_amount: 'RMD', var_pct: 'RMD %',
  team: 'Ekip', alert_state: 'Durum', alert_count: 'Uyarı', alert_source: 'Kaynak',
  approval_date: 'Onay tarihi', veri_kumesi: 'Veri kümesi', kayit: 'Kayıt', hata: 'Hata', puan_yuzde: 'Puan %', calisma: 'Çalışma', durum: 'Durum', sector: 'Sektör', order_hour: 'Saat', weekday: 'Haftanın günü', segment: 'Segment', branch: 'Şube', amount: 'Tutar', net_volume: 'Net hacim', change_pct: 'Fiyat değişimi %', return_pct: 'Getiri %', volatility_pct: 'Yıllık oynaklık %', max_drawdown_pct: 'En büyük düşüş %', net_flow: 'Net para girişi', month: 'Ay', event_date: 'Dönem', event_type: 'Olay', severity: 'Önem', event_count: 'Olay sayısı', kyc_age: 'KYC yaşı', customer_count: 'Müşteri', customer_pct: 'Müşteri %', volume_pct: 'Hacim %', activity_date: 'Dönem', activity_type: 'Temas nedeni', activity_count: 'Temas', baslangic: 'Başlangıç', yeni_olay: 'Yeni olay', added: 'Eklenme', status: 'Durum',
}
export const colLabel = (c) => COLUMNS[c] ?? c

const isNum = (t) => /INT|DECIMAL|DOUBLE|NUMBER|FLOAT/i.test(t) && !/\[\]/.test(t)
export function cell(value, type = '') {
  if (value == null) return '—'
  if (typeof value === 'boolean') return value ? 'Evet' : 'Hayır'
  if (Array.isArray(value)) return value.join(', ') || '—'
  if (/DECIMAL\(\d+,\s*2\)/i.test(type)) return money.format(value)
  if (isNum(type)) return num(value)
  if (/TIMESTAMP|DATETIME/i.test(type)) return when(value)
  if (/^DATE$/i.test(type)) return value.split('-').reverse().join('.')
  if (WORDS[value]) return WORDS[value][1] ? pill(value) : word(value)
  return h('span', { class: 'clip', title: String(value) }, String(value))
}

export const loading = () => h('div', { class: 'loading', role: 'status' }, 'Yükleniyor…')
export const empty = (title, text, action) => h('div', { class: 'empty' }, h('strong', {}, title), text, action && h('p', {}, action))
export const notice = (text, tone = '') => h('div', { class: `notice ${tone}`, role: tone === 'bad' ? 'alert' : 'status' }, text)
export const failure = (e, retry) => h('div', { class: 'body stack' }, notice(e.message, 'bad'), retry && h('div', {}, button('Yeniden dene', retry)))

export const panel = (title, meta, actions, ...body) =>
  h('section', { class: 'panel' }, h('header', {}, h('div', { class: 'grow' }, h('h2', {}, title), meta && h('div', { class: 'muted' }, meta)), actions), ...body)

export function button(label, onclick, { kind = '', compact = true, ...rest } = {}) {
  const el = h('button', { type: 'button', class: `btn ${kind} ${compact ? 'compact' : ''}`, ...rest }, label)
  if (onclick)
    el.addEventListener('click', async () => {
      if (el.disabled) return
      el.disabled = true
      el.setAttribute('aria-busy', 'true')
      try {
        await onclick()
      } finally {
        el.disabled = false
        el.removeAttribute('aria-busy')
      }
    })
  return el
}

export const metrics = (items) =>
  h('div', { class: 'metrics' }, items.map(([label, value, note, tone]) =>
    h('div', {}, h('span', { class: 'muted' }, label), h('b', { class: tone }, value ?? '—'), h('span', { class: 'muted' }, note))))

export function bars(items) {
  const max = Math.max(...items.map((i) => Math.abs(i.value)), 0) || 1
  return items.map((i) => h('div', { class: 'bar' }, h('span', {}, i.label), h('meter', { min: 0, max, value: Math.abs(i.value), 'aria-label': i.label }), h('span', {}, i.text ?? num(i.value))))
}

export function tabs(items, active, onselect) {
  const el = h('div', { class: 'tabs', role: 'tablist' }, items.map(([key, label]) =>
    h('button', { type: 'button', role: 'tab', 'aria-selected': String(key === active), tabindex: key === active ? 0 : -1, onclick: () => onselect(key) }, label)))
  el.addEventListener('keydown', (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
    if (!step) return
    const all = [...el.children]
    const next = all[(all.indexOf(document.activeElement) + step + all.length) % all.length]
    next.focus()
    next.click()
  })
  return el
}

/** Basit tablo. columns: {key,label,num,render} */
export function grid(columns, rows, caption) {
  return h('div', { class: 'scroll' }, h('table', { class: 'cards' }, h('caption', { class: 'sr' }, caption),
    h('thead', {}, h('tr', {}, columns.map((c) => h('th', { scope: 'col', class: c.num && 'num' }, c.label)))),
    h('tbody', {}, rows.map((r) => h('tr', {}, columns.map((c) =>
      h('td', { class: c.num && 'num', 'data-label': c.label }, c.render ? c.render(r) : c.num ? num(r[c.key]) : r[c.key] ?? '—')))))))
}

export const resultGrid = (out, caption) =>
  grid(out.columns.map((c, i) => ({ label: colLabel(c.name), num: isNum(c.type), render: (r) => cell(r[i], c.type) })), out.rows, caption)

/** Sunucu sayfalamalı ortak liste; durum URL'de tutulur. */
export function dataTable({ id, path, columns, caption, search = true, exportPath, link, emptyText = 'Henüz kayıt yok' }) {
  const url = new URLSearchParams(location.search)
  const key = (k) => `${id}.${k}`
  const s = { page: +(url.get(key('page')) || 1), pageSize: +(url.get(key('size')) || 25), q: url.get(key('q')) || '', sort: url.get(key('sort')) || '' }
  const body = h('div', {})
  const foot = h('footer', {})
  let ctl, timer
  const params = () => {
    const p = new URLSearchParams({ page: s.page, pageSize: s.pageSize })
    if (s.q) p.set('q', s.q)
    if (s.sort) p.set('sort', s.sort)
    return p
  }
  const sync = () => {
    const u = new URLSearchParams(location.search)
    for (const [k, v, d] of [['page', s.page, 1], ['size', s.pageSize, 25], ['q', s.q, ''], ['sort', s.sort, '']]) v === d ? u.delete(key(k)) : u.set(key(k), v)
    history.replaceState(null, '', location.pathname + (String(u) ? '?' + u : ''))
  }
  const go = (patch) => { Object.assign(s, { page: 1 }, patch); sync(); return load() }
  async function load() {
    ctl?.abort()
    ctl = new AbortController()
    if (!body.firstChild) body.replaceChildren(loading())
    else body.classList.add('refreshing')
    try {
      const out = await api(`${path}?${params()}`, { signal: ctl.signal })
      render(out)
      body.classList.remove('refreshing')
    } catch (e) {
      if (e.name === 'AbortError') return
      body.classList.remove('refreshing')
      body.replaceChildren(failure(e, load))
      foot.replaceChildren()
    }
  }
  function render(out) {
    const cols = columns ?? out.columns.map((c, i) => ({
      key: c.name, label: colLabel(c.name), num: isNum(c.type), sortable: true,
      render: (r) => (link?.[c.name] && r[i] != null ? link[c.name](r[i]) : cell(r[i], c.type)),
    }))
    if (!out.total) {
      body.replaceChildren(s.q ? empty('Eşleşen kayıt yok', 'Arama metnini değiştirin veya temizleyin.', button('Aramayı temizle', () => { if (input) input.value = ''; return go({ q: '' }) })) : empty(emptyText, ''))
      foot.replaceChildren()
      return
    }
    const head = cols.map((c) => {
      const dir = s.sort === c.key ? 'ascending' : s.sort === '-' + c.key ? 'descending' : 'none'
      return h('th', { scope: 'col', class: c.num && 'num', 'aria-sort': c.sortable && dir },
        c.sortable ? h('button', { type: 'button', onclick: () => go({ sort: dir === 'none' ? c.key : dir === 'ascending' ? '-' + c.key : '' }) }, c.label, { ascending: ' ↑', descending: ' ↓', none: '' }[dir]) : c.label)
    })
    body.replaceChildren(h('div', { class: 'scroll' }, h('table', { class: 'cards' }, h('caption', { class: 'sr' }, caption), h('thead', {}, h('tr', {}, head)),
      h('tbody', {}, out.items.map((r) => h('tr', {}, cols.map((c) => h('td', { class: c.num && 'num', 'data-label': c.label }, c.render ? c.render(r) : c.num ? num(r[c.key]) : r[c.key] ?? '—'))))))))
    const last = Math.max(1, Math.ceil(out.total / s.pageSize))
    const size = h('select', { class: 'input compact', 'aria-label': 'Sayfa boyutu', onchange: (e) => go({ pageSize: +e.target.value }) }, [10, 25, 50, 100].map((n) => h('option', { value: n, selected: n === s.pageSize }, `${n} satır`)))
    size.style.width = 'auto'
    foot.replaceChildren(
      h('span', { class: 'muted grow', 'aria-live': 'polite' }, `${num((s.page - 1) * s.pageSize + 1)}–${num(Math.min(s.page * s.pageSize, out.total))} / ${num(out.total)} kayıt`),
      size,
      button('Önceki', () => go({ page: s.page - 1 }), { disabled: s.page <= 1 }),
      h('span', { class: 'muted' }, `${num(s.page)} / ${num(last)}`),
      button('Sonraki', () => go({ page: s.page + 1 }), { disabled: s.page >= last }))
  }
  const input = search && h('input', { class: 'input compact', type: 'search', placeholder: 'Kayıtlarda ara', 'aria-label': 'Kayıtlarda ara', value: s.q, oninput: (e) => { clearTimeout(timer); timer = setTimeout(() => go({ q: e.target.value.trim() }), 250) } })
  const bar = (search || exportPath) && h('div', { class: 'row' }, input && h('div', { class: 'grow' }, input),
    exportPath && button('CSV indir', () => { const p = params(); p.delete('page'); p.delete('pageSize'); location.href = `/api/v1${exportPath}?${p}` }, { title: 'En çok 1.000 satır' }))
  const el = h('div', {}, bar && h('div', { class: 'body toolbar' }, bar), body, foot)
  load()
  return Object.assign(el, { reload: load })
}
