// Raporlarım: /raporlarim (liste), ?id=<rapor>[&s=<sayfa>] (görüntüleme), ?id=<rapor>&duzenle=1 veya ?yeni=1[&sablon=<ad>] (düzenleme)
import { api, button, colLabel, empty, failure, grid, h, icon, loading, notice, panel, when, word } from './ui.js'
import { donut, fmt, DOWN, fullLabel, gauge, groupBars, hbars, hideTip, SERIES, timeChart, treemap, UP, vbars } from './charts.js'
import { card, change, kpi, pivot, table, uniq } from './reports.js'
import { boardView, pageTabs } from './board.js'
import { calcDialog } from './calc.js'

export const PERIODS = [[30, '30 gün'], [90, '90 gün'], [180, '6 ay'], [365, '1 yıl'], [0, 'Tümü']]
const CHARTS = [['kpi', 'Tek değer'], ['line', 'Çizgi (zaman)'], ['column', 'Sütun (zaman)'], ['bar', 'Yatay çubuk'], ['donut', 'Halka'], ['table', 'Tablo']]
const SIZES = [['third', 'Üçte bir'], ['half', 'Yarım'], ['wide', 'Geniş'], ['full', 'Tam satır']]
export const GRAINS = [['auto', 'Döneme göre'], ['day', 'Gün'], ['week', 'Hafta'], ['month', 'Ay']]
export const SORTS = [['desc', 'Büyükten küçüğe'], ['asc', 'Küçükten büyüğe'], ['label', 'Ada göre']]
const DEFAULT_SIZE = { kpi: 'third', line: 'wide', column: 'wide', bar: 'half', donut: 'third', table: 'half' }
const SIDES = { ALIS: UP, SATIS: DOWN }
const REST = 'Kalanlar', GREY = '#8d8d8d'
const DIMS = { customer_type: 'Müşteri türü', status: 'Durum', document_type: 'Belge türü', mime_type: 'Dosya türü', reason: 'Anomali nedeni' }
const dimLabel = (d) => DIMS[d] ?? colLabel(d)
export const DIM_LABEL = dimLabel
export const timed = (c) => ['line', 'column', 'area'].includes(c.chart)
export const API = '/custom-reports'
// SQL kartı da listedeki göstergeler gibi davranır; kırılım ve filtre sorgunun içindedir.
const SQL = { name: 'sql', label: 'SQL kartı', charts: CHARTS.map(([v]) => v), dims: [], shared: [], needs: [], dated: true, money: false, stack: false, sql: true }
const SQL_SAMPLE = `SELECT channel AS kanal, count(*) AS emir\nFROM mart.araci_kurum_emir\nWHERE order_date > $baslangic AND order_date <= $bitis\nGROUP BY 1 ORDER BY 2 DESC`
const FORMATS = [['sayi', 'Sayı'], ['tutar', 'Tutar'], ['yuzde', 'Yüzde']]
let known = new Map() // son okunan gösterge listesi; başlık ve ek gösterge adları buradan gelir
export const metricIndex = (o) => (known = new Map([...o.metrics, SQL].map((m) => [m.name, m])))

// --- Hesaplanan göstergeler -------------------------------------------------------
// Hesap raporun içinde saklanır; seçenekleri sunucu verir ve tanım değişmedikçe yeniden istenmez.

const checked = new Map()
/** Rapordaki hesapları gösterge listesine işler. Hepsi önceden biliniyorsa beklemeden biter. */
export function useCalcs(calcs = [], done = () => {}) {
  const apply = () => {
    for (const [n, m] of known) if (m.calc) known.delete(n)
    for (const c of calcs) { const m = checked.get(JSON.stringify(c)); if (m && !m.error) known.set(m.name, m) }
    done()
  }
  if (calcs.every((c) => checked.has(JSON.stringify(c)))) return apply()
  return api(`${API}/calcs`, { method: 'POST', body: { calcs } }).then(({ items }) => { items.forEach((m, i) => checked.set(JSON.stringify(calcs[i]), m)); apply() })
}
/** Filtre değerlerinin okunacağı hazır gösterge. */
export const sourceOf = (name, dim) => { const m = known.get(name); return m?.calc ? (dim === 'currency' && m.money_source) || m.source : name }
export const calcsOf = (state, c) => (state.calcs ?? []).filter((x) => [c.metric, ...more(c)].includes(`calc:${x.id}`))

/** Hesap penceresini açar. cards: raporun bütün kartları; changed: düzenleyiciyi yeniler. */
export function editCalc({ state, calc = null, cards, changed }) {
  const base = [...known.values()].filter((m) => !m.sql && !m.calc)
  const used = (c) => cards().filter((x) => [x.metric, ...more(x)].includes(`calc:${c.id}`))
  calcDialog({ calc, calcs: state.calcs, base,
    preview: async (next, item) => {
      if (item.needs.length) return 'Formül geçerli. Değeri görmek için fon alanını eklediğiniz bir görselde kullanın.'
      const out = await compute({ ...state, calcs: [next] }, [{ metric: item.name, chart: 'kpi' }], null, {}), r = out.cards[0]
      if (r.error) throw new Error(r.error)
      const v = r.rows[0]?.at(-1)
      return `Sonuç: ${v == null ? 'bu dönemde hesaplanamıyor' : formatter(r)(v)}${out.period ? ` · ${periodText(out.period)}` : ''}${r.currency ? ` · yalnız ${r.currency} kayıtlar` : ''}`
    },
    save: (next, item) => {
      checked.set(JSON.stringify(next), item)
      state.calcs = calc ? state.calcs.map((c) => (c.id === calc.id ? next : c)) : [...state.calcs, next]
      changed(used(next))
    },
    remove: (c) => {
      const n = used(c).length
      if (n) throw new Error(`Bu gösterge ${n} görselde kullanılıyor. Önce o görsellerden kaldırın.`)
      state.calcs = state.calcs.filter((x) => x.id !== c.id)
      changed([])
    } })
}

// --- Ek gösterge ve kıyas -------------------------------------------------------

const MULTI = ['line', 'column', 'bar', 'vbar', 'table'], MAX_MORE = 3
export const more = (c) => c.more ?? []
/** Zaman grafiğinde renkler ya serilere ya göstergelere ayrılır; ikisi birden olmaz. */
export const busy = (c) => timed(c) && (more(c).length > 0 || !!c.compare)
const canAdd = (c, m, x) => !x.sql && x.name !== m.name && [...x.charts, ...(x.canvas ?? [])].includes(c.chart) && (c.chart !== 'table' || !c.grain || x.dated)
  && [...c.by, ...Object.keys(c.filters)].every((d) => x.dims.includes(d)) && (c.chart === 'table' || (x.unit === m.unit && x.money === m.money))
  && (!x.needs.length || x.needs.some((d) => c.by.includes(d) || c.filters[d]?.length === 1))
const canCompare = (c, m) => m.dated && !m.sql && (c.chart === 'kpi' || (MULTI.includes(c.chart) && !more(c).length && !(timed(c) && c.by.length)))

/** Gösterge, tür veya kırılım değişince artık geçerli olmayan ek göstergeyi ve kıyası bırakır. */
export function trim(c, m) {
  c.more = m && MULTI.includes(c.chart) && !(timed(c) && c.by.length) ? more(c).filter((n) => known.has(n) && canAdd(c, m, known.get(n))) : []
  if (!m || !canCompare(c, m) || (c.chart === 'kpi' && c.compare === 'previous')) c.compare = null
}

/** İki düzenleyicinin ortak denetimleri. choose(etiket, değer, seçenekler, işlev, ipucu) alanı kurar. */
export function measures(c, m, choose, update) {
  const now = more(c), free = [...known.values()].filter((x) => !now.includes(x.name) && canAdd(c, m, x))
  const series = timed(c) && c.by.length > 0
  return [
    now.map((n) => { const text = known.get(n)?.label ?? n; return h('div', { class: 'well' }, h('span', {}, 'Ek gösterge'), h('div', { class: 'chip' }, h('b', {}, text), h('button', { type: 'button', 'aria-label': `Kaldır: ${text}`, onclick: () => { c.more = now.filter((x) => x !== n); update() } }, '✕'))) }),
    MULTI.includes(c.chart) && !c.compare && !series && now.length < MAX_MORE && free.length > 0 && choose('Gösterge ekle', '', [['', 'Gösterge seçin'], ...free.map((x) => [x.name, x.label])], (v) => { if (v) { c.more = [...now, v]; update() } }, c.chart === 'table' ? null : 'Yalnız aynı birimdeki göstergeler listelenir.'),
    canCompare(c, m) && choose('Kıyas', c.compare ?? '', c.chart === 'kpi' ? [['', 'Önceki dönem'], ['year', 'Geçen yılın aynı dönemi']] : [['', 'Yok'], ['previous', 'Önceki dönem'], ['year', 'Geçen yılın aynı dönemi']], (v) => { c.compare = v || null; update() }),
    series && MULTI.includes(c.chart) && h('p', {}, 'Ek gösterge veya kıyas için kırılımı kaldırın.'),
  ].flat().filter(Boolean)
}

const plainNumber = new Intl.NumberFormat('tr-TR', { maximumFractionDigits: 2 }), smallNumber = new Intl.NumberFormat('tr-TR', { maximumSignificantDigits: 3 })

// --- Kart çizimi --------------------------------------------------------------

export function formatter({ unit, currency }) {
  const base = unit === 'sayi' ? (v) => (v && v < 1 ? smallNumber : plainNumber).format(v) : unit === '%' ? fmt.pct : unit !== 'tutar' ? fmt.int : currency === 'TRY' ? fmt.tl : currency === 'USD' ? fmt.usd : (v) => `${fmt.compact(v)} ${currency}`
  return (v) => (v < 0 ? '−' : '') + base(Math.abs(v))
}

export const autoTitle = (c, m) => (m ? [m.label, ...more(c).map((n) => known.get(n)?.label ?? n)].join(', ') + (c.by.length ? ` · ${c.by.map(dimLabel).join(', ')}` : '') : c.metric.startsWith('v_') ? 'Dosyası bulunamayan gösterge' : c.metric)

/** Kartın neyi gösterdiğini söyleyen alt satır: dilim, filtre ve gösterilmeyen gruplar. */
function noteOf(c, r) {
  const many = (r.values?.length ?? 1) > 1 && !c.compare, stale = many ? r.values.filter((v) => !v.dated) : []
  const parts = [r.sql && 'SQL', many && stale.length && stale.length < r.values.length ? `${stale.map((v) => v.label).join(', ')}: güncel durum` : r.stale?.length ? `${r.stale.join(', ')}: güncel durum` : r.dated ? null : r.sql ? 'dönemden bağımsız' : 'Güncel durum; dönemden bağımsız', r.currency ?? r.values?.find((v) => v.currency)?.currency,
    r.grain && !r.sql && { day: 'günlük', week: 'haftalık', month: 'aylık' }[r.grain],
    c.compare && c.chart !== 'kpi' && r.compared && { previous: 'önceki dönemle', year: 'geçen yılla' }[c.compare] + ' kıyas',
    r.compared === false && (c.compare === 'year' ? 'geçen yılın verisi yetmediği için kıyas yok' : 'önceki dönemin verisi yetmediği için kıyas yok'),
    !many && r.kind === 'last' && (r.grain ? 'dilim sonu değeri' : 'dönem sonu değeri'),
    timed(c) && c.metric.startsWith('calc:') && r.groups > 7 && `ilk 7 / ${r.groups}`,
    ['bar', 'vbar'].includes(c.chart) && r.groups > r.rows.length && `ilk ${r.rows.length} / ${r.groups}`,
    ['bar', 'vbar'].includes(c.chart) && c.sort === 'asc' && r.groups > r.rows.length && 'en düşükler',
    r.unfiltered?.length > 0 && 'rapor filtresi uygulanmaz',
    ...Object.entries(c.filters).map(([d, v]) => `${dimLabel(d)}: ${v.map(word).join(', ')}`)]
  return parts.filter(Boolean).join(' · ')
}

/** Seri sırası toplam büyüklüğe göredir; Kalanlar her zaman sondadır. */
function seriesKeys(rows, by, value) {
  const totals = new Map()
  for (const x of rows) totals.set(x[by], (totals.get(x[by]) ?? 0) + Math.abs(x[value] ?? 0))
  const order = uniq(rows, by).filter((k) => k !== REST).sort((a, b) => totals.get(b) - totals.get(a))
  return totals.has(REST) ? [...order, REST] : order
}

/** Satır x sütun tablosu; koyuluk değerle artar. Toplam yalnız toplanabilen göstergede vardır. */
function matrix(rows, [a, b], value, format, additive, title) {
  const cols = seriesKeys(rows, b, value), lines = seriesKeys(rows, a, value)
  const at = new Map(rows.map((x) => [JSON.stringify([x[a], x[b]]), x[value]])), max = Math.max(...rows.map((x) => Math.abs(x[value] ?? 0))) || 1
  const signed = rows.some((x) => x[value] < 0)
  const total = (test) => format(rows.reduce((t, x) => t + (test(x) ? x[value] ?? 0 : 0), 0))
  const td = (v) => {
    const el = h('td', { class: 'num' }, v == null ? '—' : format(v))
    if (v) el.style.background = `rgba(${!signed ? '15, 98, 254' : v > 0 ? '0, 157, 154' : '250, 77, 86'}, ${(0.06 + 0.5 * Math.abs(v) / max).toFixed(2)})`
    return el
  }
  return h('div', { class: 'card-table matrix' }, h('table', {}, h('caption', { class: 'sr' }, title),
    h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, `${dimLabel(a)} / ${dimLabel(b)}`), cols.map((k) => h('th', { scope: 'col', class: 'num' }, word(k))), additive && h('th', { scope: 'col', class: 'num' }, 'Toplam'))),
    h('tbody', {}, lines.map((k) => h('tr', {}, h('th', { scope: 'row' }, word(k)), cols.map((x) => td(at.get(JSON.stringify([k, x])))), additive && h('td', { class: 'num sum' }, total((x) => x[a] === k)))),
      additive && h('tr', {}, h('th', { scope: 'row' }, 'Toplam'), cols.map((k) => h('td', { class: 'num sum' }, total((x) => x[b] === k))), h('td', { class: 'num sum' }, total(() => true))))))
}

function draw(c, r, title) {
  const format = formatter(r), value = r.label, by = (r.by ?? c.by)[0]
  const additive = r.kind !== 'ratio' && !r.signed
  if (r.values?.length > 1) {
    const series = r.values.map((v, i) => ({ label: v.label, color: v.compare ? GREY : SERIES[i], dash: v.compare }))
    if (timed(c)) return (rows) => timeChart({ xs: rows.map((x) => x.period), series: series.map((o) => ({ ...o, values: rows.map((x) => x[o.label]) })), kind: c.chart, grouped: c.chart === 'column', format, bucket: r.grain, height: 280, label: title })
    return (rows) => groupBars({ items: rows.map((x) => ({ label: String(word(x[by])), values: series.map((o) => x[o.label]) })), series, format, label: title, vertical: c.chart === 'vbar' })
  }
  if (timed(c)) return (rows) => {
    if (!by) return timeChart({ xs: rows.map((x) => x.period), series: [{ label: r.label, color: SERIES[0], values: rows.map((x) => x[value]) }], kind: c.chart, signColors: r.signed && c.chart === 'column', format, bucket: r.grain, height: 280, label: title })
    const keys = seriesKeys(rows, by, value)
    const p = pivot(rows, 'period', by, value, keys, additive ? 0 : null)
    const series = p.series.map((x, i) => (keys[i] === REST ? { ...x, color: GREY } : x))
    return timeChart({ xs: p.xs, series, kind: c.chart, total: additive, format, bucket: r.grain, height: 280, label: title })
  }
  if (c.chart === 'donut') return (rows) => {
    const items = rows.filter((x) => x[value] > 0).map((x, i) => ({ label: word(x[by]), value: x[value], color: x[by] === REST ? GREY : SIDES[x[by]] ?? SERIES[i % SERIES.length] }))
    return items.length ? donut({ items, format, caption: 'toplam', label: title }) : empty('Gösterilecek değer yok', 'Bütün grupların değeri sıfır.')
  }
  if (c.chart === 'matrix') return (rows) => matrix(rows, c.by, value, format, additive, title)
  if (c.chart === 'treemap') return (rows) => {
    const items = rows.filter((x) => x[value] > 0).map((x) => ({ label: String(word(x[by])), title: String(word(x[by])), note: format(x[value]), value: x[value], color: x[by] === REST ? '#6f6f6f' : SERIES[0], rows: [[null, r.label, format(x[value])]] }))
    return items.length ? treemap({ items, format, label: title }) : empty('Gösterilecek değer yok', 'Bütün grupların değeri sıfır.')
  }
  return (rows) => {
    const items = rows.filter((x) => x[value] != null).map((x) => ({ label: String(word(x[by])), value: x[value] }))
    if (items.length && c.chart === 'vbar') return vbars({ items, format, unit: r.label, label: title })
    return items.length ? hbars({ items, format, signed: r.signed, unit: r.label, label: title }) : empty('Gösterilecek değer yok', '')
  }
}

/** Sunucu yanıtından kart düğümü. r yoksa yükleniyor, r.error varsa yalnız bu kart hatalıdır. */
export function render(c, r, m, period) {
  const title = c.title || autoTitle(c, m)
  const plain = (...body) => h('section', { class: 'card' }, h('header', {}, h('div', {}, h('h3', {}, title))), body)
  if (!r) return plain(loading())
  if (r.error) return plain(notice(r.error, 'warn'))
  if (c.chart === 'kpi') {
    const value = r.rows[0]?.at(-1) ?? null
    const yearly = c.compare === 'year', points = r.unit === '%'
    const versus = r.dated && !r.stale?.length && (yearly ? r.compared : period?.comparable) ? change(value, r.previous, { points, up: null, ...(yearly && { ref: 'geçen yıla göre' }) }) : null
    return kpi(title, value, formatter(r), h('span', { class: 'delta note' }, versus, h('span', {}, noteOf(c, r))))
  }
  if (c.chart === 'gauge') return h('section', { class: 'card' }, gauge({ value: r.rows[0]?.at(-1) ?? null, label: title, note: noteOf(c, r) }))
  if (c.chart === 'table') {
    if (!r.rows.length) return plain(empty('Bu dönemde kayıt yok', 'Daha uzun bir dönem seçin veya filtreyi değiştirin.'))
    if (r.sql) return h('section', { class: 'card' }, h('header', {}, h('div', {}, h('h3', {}, title), h('p', {}, noteOf(c, r)))),
      r.truncated && notice(`Yalnız ilk ${r.rows.length} satır gösteriliyor.`, 'warn'),
      h('div', { class: 'card-table' }, grid(r.columns.map((k, i) => ({ label: k.name, num: r.rows.every((x) => x[i] == null || typeof x[i] === 'number'), render: (x) => (x[i] == null ? '—' : typeof x[i] === 'number' ? plainNumber.format(x[i]) : word(x[i])) })), r.rows, title)))
    const tail = r.values ?? [r], from = r.columns.length - tail.length, money = new Intl.NumberFormat('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    const columns = r.columns.map((k, i) => {
      const v = tail[i - from], format = v && formatter(v)
      return { label: v ? v.label : k.name === 'period' ? 'Tarih' : dimLabel(k.name), num: !!v,
        render: (x) => (v ? (x[i] == null ? '—' : v.unit === 'tutar' ? money.format(x[i]) : format(x[i])) : k.name === 'period' ? fullLabel(x[i], r.grain) : word(x[i])) }
    })
    if (r.compared) columns.push({ label: 'Değişim', num: true, render: (x) => {
      const [value, before] = x.slice(from), points = r.unit === '%'
      return value == null || before == null || (!points && !before) ? '—' : points ? `${fmt.signed(value - before)} puan` : fmt.delta((100 * (value - before)) / Math.abs(before))
    } })
    return h('section', { class: 'card' }, h('header', {}, h('div', {}, h('h3', {}, title), h('p', {}, noteOf(c, r)))),
      r.truncated && notice(`Yalnız ilk ${r.rows.length} satır gösteriliyor. Filtre ekleyin veya kırılımı azaltın.`, 'warn'),
      h('div', { class: 'card-table' }, grid(columns, r.rows, title)))
  }
  const body = draw(c, r, title)
  return card(c.size, title, noteOf(c, r), r, (rows) => body(rows ?? table(r)))
}

/** Grafikte tıklanan grubun değeri; grup değilse undefined. Sıra draw() ile aynıdır. */
function groupAt(target, c, r) {
  const rows = table(r), by = c.by[0], value = r.label
  const keys = r.values?.length > 1 ? rows.map((x) => x[by]) : timed(c) ? seriesKeys(rows, by, value) : c.chart === 'treemap' ? rows.filter((x) => x[value] > 0).sort((a, b) => b[value] - a[value]).map((x) => x[by]) : rows.filter((x) => (c.chart === 'donut' ? x[value] > 0 : x[value] != null)).map((x) => x[by])
  const mark = target.closest('.hot'), item = target.closest('.donut li, .viz-legend span')
  const at = mark ? [...mark.parentNode.querySelectorAll(':scope > .hot')].indexOf(mark) : item ? [...item.parentNode.children].indexOf(item) : -1
  return keys[at] === REST ? undefined : keys[at]
}

/** Rapor filtresi çubuğu. get/set filtre nesnesini taşır; kaynak: kartların ortak alanları. */
export function filterBar({ get, set, metrics, extra }) {
  const el = h('div', { class: 'studio-filters', role: 'group', 'aria-label': 'Rapor filtresi' })
  const without = (d) => { const next = { ...get() }; delete next[d]; return next }
  function choose(d) {
    const box = h('select', { class: 'input compact', 'aria-label': `${dimLabel(d)} değeri` }, h('option', {}, 'Yükleniyor…'))
    box.addEventListener('change', () => box.value && set({ ...get(), [d]: [...new Set([...(get()[d] ?? []), box.value])] }))
    paint(box)
    const m = metrics().find((x) => x.shared.includes(d))
    api(`${API}/values?${new URLSearchParams({ metric: sourceOf(m.name, d), dim: d })}`).then(({ values }) => {
      box.replaceChildren(h('option', { value: '' }, `${dimLabel(d)} seçin`), ...values.filter((v) => !get()[d]?.includes(v)).map((v) => h('option', { value: v }, word(v))))
      box.focus()
    }).catch((e) => box.replaceWith(notice(e.message, 'bad')))
  }
  function paint(picker) {
    const now = get(), dims = [...new Set(metrics().flatMap((m) => m.shared))]
    if (!dims.length && !Object.keys(now).length) return el.replaceChildren()
    el.replaceChildren(h('span', {}, 'Rapor filtresi'),
      ...Object.entries(now).map(([d, v]) => h('button', { type: 'button', class: 'flip', 'aria-label': `Filtreyi kaldır: ${dimLabel(d)}`, onclick: () => set(without(d)) }, `${dimLabel(d)}: ${v.map(word).join(', ')} ✕`)),
      picker ?? h('select', { class: 'input compact', 'aria-label': 'Rapor filtresi ekle', onchange: (e) => e.target.value && choose(e.target.value) }, h('option', { value: '' }, 'Filtre ekle'), dims.map((d) => h('option', { value: d }, dimLabel(d)))),
      ...(extra?.() ?? []))
  }
  return { el, paint: () => paint() }
}

/** SQL yazarken tablo ve kolon adları; tıklanan ad imlecin olduğu yere eklenir. */
function tableHelp(insert) {
  const body = h('div', { class: 'sql-help' })
  let asked = false
  const name = (text) => h('button', { type: 'button', class: 'flip', onclick: () => insert(text) }, text)
  async function open(e) {
    if (!e.target.open || asked) return
    asked = true
    try {
      const { items } = await api('/catalog'), rank = ['mart', 'staging', 'bv']
      const order = (i) => { const at = rank.indexOf(i.layer); return at < 0 ? rank.length : at }
      const columns = h('div', { class: 'row' })
      const show = async (t) => {
        if (!t) return columns.replaceChildren()
        columns.replaceChildren(loading())
        try {
          const d = await api(`/catalog/${t}`)
          columns.replaceChildren(name(t), ...d.columns.map((c) => { const b = name(c.name); b.title = `${colLabel(c.name)} · ${c.type}${c.pii ? ' · kişisel veri' : ''}`; return b }))
        } catch (x) { columns.replaceChildren(notice(x.message, 'bad')) }
      }
      body.replaceChildren(h('select', { class: 'input compact', 'aria-label': 'Tablo', onchange: (x) => show(x.target.value) }, h('option', { value: '' }, 'Tablo seçin'),
        [...items].sort((a, b) => order(a) - order(b) || a.name.localeCompare(b.name)).map((i) => h('option', { value: i.name, title: i.label }, i.name))), columns)
    } catch (x) { asked = false; body.replaceChildren(notice(x.message, 'bad')) }
  }
  return h('details', { ontoggle: open }, h('summary', {}, 'Tablolar ve kolonlar'), body)
}

async function download(time, { cards, pages, title }, filters, id) {
  const r = await fetch(`/api/v1${API}/export?report=${id}`, { method: 'POST', headers: { 'X-Lake-Request': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ ...period(time), cards, filters, pages }) })
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? 'Dosya hazırlanamadı.')
  const href = URL.createObjectURL(await r.blob())
  h('a', { href, download: `${title.replace(/[\\/:*?"<>|]/g, ' ').trim() || 'rapor'}.xlsx` }).click()
  setTimeout(() => URL.revokeObjectURL(href), 60000)
}

const slot = (c, ...children) => h('div', { class: `slot ${c.size}` }, children)
const period = ({ days, range, calcs }) => ({ days, range: range ?? null, calcs: calcs ?? [] })
/** Dönem düğmeleri ve serbest tarih aralığı. Seçim değişmedikçe yeniden kurulmaz; yazılan tarih kaybolmaz. */
export function paintPeriod(host, { days, range }, pick, shown) {
  const key = JSON.stringify([days, range ?? null])
  if (host.dataset.key === key) return
  host.dataset.key = key
  const date = (name, text) => h('input', { class: 'input compact', type: 'date', name, required: true, min: '2000-01-01', max: '2100-12-31', 'aria-label': text, value: range?.[name] ?? '' })
  const from = date('start', 'Başlangıç tarihi'), to = date('end', 'Bitiş tarihi')
  const check = () => to.setCustomValidity(from.value && to.value && from.value > to.value ? 'Bitiş tarihi başlangıçtan önce olamaz.' : '')
  from.addEventListener('input', check)
  to.addEventListener('input', check)
  const form = h('form', { class: 'range', hidden: !range, onsubmit: (e) => { e.preventDefault(); pick({ days, range: { start: from.value, end: to.value } }) } }, from, h('span', { 'aria-hidden': 'true' }, '–'), to, h('button', { class: 'btn' }, 'Uygula'))
  const open = h('button', { type: 'button', 'aria-pressed': String(!!range), 'aria-expanded': String(!!range), onclick: () => {
    form.hidden = !form.hidden
    open.setAttribute('aria-expanded', String(!form.hidden))
    if (form.hidden) return
    if (!from.value) { from.value = shown?.()?.start ?? ''; to.value = shown?.()?.end ?? '' }
    from.focus()
  } }, 'Tarih aralığı')
  host.classList.add('period')
  host.replaceChildren(h('div', { class: 'chips small', role: 'group', 'aria-label': 'Dönem' },
    PERIODS.map(([d, label]) => h('button', { type: 'button', 'aria-pressed': String(!range && d === days), onclick: () => pick({ days: d, range: null }) }, label)), open), form)
}
export const demoTag = () => h('span', { class: 'demo' }, 'Sentetik demo verisi')
export const periodText = (p) => `${fullLabel(p.start)} – ${fullLabel(p.end)}`
export const compute = (time, cards, id, filters = {}, pages = []) => api(`${API}/run${id ? `?report=${id}` : ''}`, { method: 'POST', body: { ...period(time), cards, filters, pages } })
export const go = (query, path = '/raporlarim') => { history.pushState(null, '', `${path}${query}`); dispatchEvent(new PopStateEvent('popstate')); scrollTo(0, 0) }

// --- Liste --------------------------------------------------------------------

/** Sayfalı rapor tasarımcıda, kart raporu bu ekranda düzenlenir. */
const edit = (r) => (r.pages?.length || r.pages > 0 ? go(`?id=${r.id}`, '/tasarim') : go(`?id=${r.id}&duzenle=1`))

async function copy(r) {
  const out = await api(`${API}/${r.id}/copy`, { method: 'POST' })
  edit(out)
}

/** Yapay zekâ taslağı: model yalnız gösterge adlarını görür; sonuç kaydedilmeden düzenleyicide açılır. */
function assistant(owner) {
  const text = h('textarea', { class: 'input', rows: 2, maxlength: 500, placeholder: 'Örnek: Şubelere göre işlem hacmini ve emir gerçekleşme oranını son 6 ay için göster', 'aria-label': 'Rapor isteği' })
  const model = h('select', { class: 'input compact', 'aria-label': 'Model' }), result = h('div', { 'aria-live': 'polite' })
  const run = button('Taslak hazırla', async () => {
    if (text.value.trim().length < 3) { result.replaceChildren(notice('Raporda ne görmek istediğinizi yazın.', 'warn')); return text.focus() }
    run.disabled = true
    result.replaceChildren(notice('Yerel model çalışıyor; bir iki dakika sürebilir.'))
    try {
      const d = await api(`${API}/draft`, { method: 'POST', body: { text: text.value, model: model.value } })
      sessionStorage.setItem(`studio:${owner}:sablon-ai`, JSON.stringify({ title: d.title, days: d.days, cards: d.cards, version: 0 }))
      if (run.isConnected) go('?yeni=1&sablon=ai')
    } catch (e) { result.replaceChildren(notice(e.message, 'bad')) }
    run.disabled = false
  }, { kind: 'primary' })
  const box = h('div', { class: 'assistant' }, loading())
  api('/insights/models').then((d) => {
    if (!d.models.length) return box.replaceChildren(h('p', {}, `Yerel model kullanılamıyor. ${d.message}`))
    model.replaceChildren(...d.models.map((m) => h('option', { value: m }, m)))
    box.replaceChildren(text, h('div', { class: 'row' }, model, run), result)
  }).catch((e) => box.replaceChildren(notice(e.message, 'bad')))
  return panel('Yapay zekâ ile taslak', 'Yerel model gösterge ve kırılım önerir; verilerinizi görmez. Filtreleri siz eklersiniz.', null, box)
}

function list(owner) {
  const el = h('div', { class: 'stack' }, loading())
  const feedback = h('div', { 'aria-live': 'polite' })
  const attempt = async (run) => {
    try { feedback.replaceChildren(); await run() } catch (e) { feedback.replaceChildren(notice(e.message, 'bad')) }
  }
  const remove = (r) => {
    const shared = r.groups ? ' Paylaştığınız gruplar da raporu göremez olur.' : ''
    if (confirm(`“${r.title}” raporu ve sürüm geçmişi kalıcı olarak silinsin mi?${shared}`)) attempt(async () => { await api(`${API}/${r.id}`, { method: 'DELETE' }); await load() })
  }
  const link = { label: 'Rapor', render: (r) => h('a', { href: `/raporlarim?id=${r.id}`, 'data-nav': true }, r.title) }
  const count = { key: 'cards', label: 'Kart', num: true }, kind = { label: 'Tür', render: (r) => (r.pages ? `Tasarımcı · ${r.pages} sayfa` : 'Kart raporu') }, changed = { label: 'Son değişiklik', render: (r) => when(r.updated_at) }
  const copyButton = (r) => button('Kopyala', () => attempt(() => copy(r)), { 'aria-label': `Kopyala: ${r.title}` })
  async function load() {
    try {
      const [{ items, shared }, templates] = await Promise.all([api(API), api(`${API}/templates`)])
      const add = () => h('div', { class: 'row' }, button('Tasarımcıda oluştur', () => go('', '/tasarim')), button('Yeni rapor', () => go('?yeni=1'), { kind: 'primary' }))
      el.replaceChildren(feedback, panel('Raporlarım', 'Paylaşmadıkça yalnız siz görürsünüz. Veri, her açılışta açan kişinin yetkisiyle hesaplanır.', items.length > 0 && add(), items.length
        ? grid([link, kind, count,
          { label: 'Paylaşım', render: (r) => (r.groups ? `${r.groups} grup` : 'Kişisel') }, changed,
          { label: 'İşlem', render: (r) => h('div', { class: 'row' }, button('Düzenle', () => edit(r), { 'aria-label': `Düzenle: ${r.title}` }), copyButton(r), button('Sil', () => remove(r), { 'aria-label': `Sil: ${r.title}` })) },
        ], items, 'Raporlarım')
        : empty('Henüz raporunuz yok', 'Göstergeleri seçin veya aşağıdaki şablonlardan biriyle başlayın.', add())),
      ...(shared.length ? [panel('Benimle paylaşılanlar', 'Salt okunur. Değiştirmek için kendinize kopyalayın.', null,
        grid([link, { key: 'owner', label: 'Paylaşan' }, kind, count, changed, { label: 'İşlem', render: copyButton }], shared, 'Benimle paylaşılanlar'))] : []),
      ...(templates.items.length ? [assistant(owner), panel('Hazır şablonlar', 'Şablon düzenleme ekranında açılır; kaydedene kadar rapor oluşmaz.', null,
        h('div', { class: 'templates' }, templates.items.map((t) => h('button', { type: 'button', class: 'template', onclick: () => go(`?yeni=1&sablon=${t.key}`) }, t.title, h('small', {}, `${t.text} · ${t.cards.length} kart`), icon('launch')))))] : []))
    } catch (e) { el.replaceChildren(h('section', { class: 'panel' }, failure(e, load))) }
  }
  load()
  return el
}

// --- Görüntüleme --------------------------------------------------------------

function view(id, url) {
  const nav = h('div', { class: 'report-nav' }), drawer = h('div', { class: 'studio-drawer', 'aria-live': 'polite' }), body = h('div', { class: 'report-body' }, loading())
  const root = h('div', { class: 'report' }, nav, drawer)
  const chips = h('div', {})
  let report, metrics, days, range = null, last = null, filters = null, old = null, open = null, turn = 0 // old: önizlenen eski sürüm
  let at = Math.max(0, (parseInt(url.get('s'), 10) || 1) - 1) // tasarımcı raporunda açık sayfa
  const valid = (d) => PERIODS.some(([x]) => String(x) === d)
  const readRange = () => { const [start, end] = (url.get('r') ?? '').split('_'); return [start, end].every((x) => /^\d{4}-\d\d-\d\d$/.test(x ?? '')) ? { start, end } : null }
  const base = () => (old ?? report).filters
  const changed = () => JSON.stringify(filters) !== JSON.stringify(base())
  // Seçimler adrestedir: geri tuşu bir önceki süzmeye döner, bağlantı aynı görünümü açar.
  const address = () => {
    const p = new URLSearchParams({ id, d: days, ...(range && { r: `${range.start}_${range.end}` }), ...(at && { s: at + 1 }) }), all = Object.entries(filters)
    if (changed()) all.length ? all.forEach(([k, v]) => v.forEach((x) => p.append(`f.${k}`, x))) : p.set('f', '-')
    return `/raporlarim?${p}`
  }
  const fromAddress = () => {
    const out = {}
    for (const [k, v] of url) if (k.startsWith('f.')) (out[k.slice(2)] ??= []).push(v)
    return Object.keys(out).length || url.has('f') ? out : null
  }
  const pick = (time) => {
    ;({ days, range } = time)
    history.replaceState(null, '', address())
    return load()
  }
  const refine = (next) => {
    filters = next
    if (!old) history.pushState(null, '', address())
    return load()
  }
  const bar = filterBar({ get: () => filters, set: refine, metrics: () => [...new Set((old ?? report).cards.map((c) => metrics.get(c.metric)).filter(Boolean))],
    extra: () => [h('small', {}, 'Grafikte bir gruba tıklayarak da süzebilirsiniz.'), changed() && button('Rapordaki hâline dön', () => refine({ ...base() }), { kind: 'text' })].filter(Boolean) })
  root.append(bar.el, body)

  /** Grafikteki gruba tıklanınca rapor o değere süzülür. */
  function drillable(el, c, r) {
    const by = c.by[0]
    if (!r || r.error || r.sql || ['kpi', 'gauge', 'table', 'matrix'].includes(c.chart) || !metrics.get(c.metric)?.shared.includes(by)) return el
    el.classList.add('drillable')
    el.addEventListener('click', (e) => {
      const v = groupAt(e.target, c, r)
      if (v === undefined || (filters[by]?.length === 1 && filters[by][0] === v)) return
      hideTip()
      refine({ ...filters, [by]: [v] })
    })
    return el
  }

  function toggle(name, paint) {
    open = open === name ? null : name
    drawer.replaceChildren()
    paintNav()
    if (open) return paint()
  }
  /** Çekmecenin içeriği; yanıt gelene kadar başka bölüm açılmışsa yazılmaz. */
  async function fill(name, build) {
    drawer.replaceChildren(h('section', { class: 'card' }, loading()))
    let content
    try { content = await build() } catch (e) { content = [notice(e.message, 'bad')] }
    if (open === name) drawer.replaceChildren(h('section', { class: 'card' }, content))
  }

  const sharing = () => fill('share', async () => {
    const { items } = await api(`${API}/groups`)
    // Artık üyesi olunmayan gruptaki paylaşım da görünür ve kaldırılabilir.
    const all = [...items, ...report.groups.filter((g) => !items.some((x) => x.id === g)).map((g) => ({ id: g, name: `Grup ${g} (üyesi değilsiniz)` }))]
    const picked = new Set(report.groups), result = h('div', { 'aria-live': 'polite' })
    const save = button('Paylaşımı kaydet', async () => {
      try {
        const now = await api(`${API}/${id}/share`, { method: 'PUT', body: { groups: [...picked] } })
        report.groups = now.groups
        result.replaceChildren(...(now.unshared.length ? [notice(`Bu dosyalar seçtiğiniz grupların hepsine açık değil: ${now.unshared.join(', ')}. Paylaşılmadıkça o kartlar grupta çalışmaz.`, 'warn')] : []), notice(report.groups.length ? `Rapor ${report.groups.length} grupla paylaşıldı.` : 'Paylaşım kapatıldı; raporu yalnız siz görürsünüz.', 'good'))
        paintNav()
      } catch (e) { result.replaceChildren(notice(e.message, 'bad')) }
    }, { kind: 'primary' })
    return [h('header', {}, h('div', {}, h('h3', {}, 'DMS gruplarıyla paylaş'), h('p', {}, 'Gruptakiler raporu görür ve kopyalar, değiştiremez. Rakamlar açan kişinin yetkisiyle hesaplanır; kart başlıkları, filtre değerleri ve SQL metni ise olduğu gibi görünür.'))),
      ...(all.length ? [h('div', { class: 'checks' }, all.map((g) => h('label', {}, h('input', { type: 'checkbox', checked: picked.has(g.id), onchange: (e) => (e.target.checked ? picked.add(g.id) : picked.delete(g.id)) }), h('span', {}, g.name)))), save, result]
        : [h('p', {}, 'Üyesi olduğunuz bir DMS grubu yok; paylaşım için DMS yöneticinize başvurun.')])]
  })

  const versions = () => fill('history', async () => {
    const { items } = await api(`${API}/${id}/versions`)
    return [h('header', {}, h('div', {}, h('h3', {}, 'Sürüm geçmişi'), h('p', {}, `Güncel sürüm ${report.version} · ${when(report.updated_at)}. Son 50 önceki sürüm saklanır.`))),
      items.length ? h('div', { class: 'card-table' }, grid([
        { key: 'version', label: 'Sürüm', num: true }, { key: 'title', label: 'Rapor adı' }, { key: 'cards', label: 'Kart', num: true },
        { label: 'Kaydedildi', render: (v) => when(v.saved_at) },
        { label: 'İşlem', render: (v) => button('Önizle', () => preview(v.version), { 'aria-label': `Önizle: sürüm ${v.version}` }) },
      ], items, 'Sürüm geçmişi')) : h('p', {}, 'Rapor henüz değiştirilmedi.')]
  })

  const EVERY = [['day', 'Her gün'], ['week', 'Her pazartesi'], ['month', 'Ayın 1’i']]
  const mailing = () => fill('mail', async () => {
    const { configured, email, plan } = await api(`${API}/${id}/schedule`)
    const head = h('header', {}, h('div', {}, h('h3', {}, 'E-posta ile al'), h('p', {}, 'Yalnız size, DMS’teki adresinize gider. Rakamlar sizin yetkinizle hesaplanır; kişisel veriler her zaman maskelenir.')))
    if (!configured) return [head, h('p', {}, 'E-posta sunucusu henüz tanımlı değil. Sistem yöneticiniz LAKE_SMTP_HOST ayarını yapınca kullanılabilir.')]
    if (!email) return [head, h('p', {}, 'DMS profilinizde e-posta adresi yok. Adresinizi ekleyip yeniden deneyin.')]
    const pick = (label, value, items) => { const el = h('select', { class: 'input compact' }, items.map(([v, t]) => h('option', { value: v, selected: v === value }, t))); return [el, h('label', { class: 'field' }, h('span', {}, label), el)] }
    const [every, everyField] = pick('Sıklık', plan?.every ?? 'week', EVERY), [hour, hourField] = pick('Saat (Türkiye)', String(plan?.hour ?? 9), Array.from({ length: 24 }, (_, i) => [String(i), `${String(i).padStart(2, '0')}:00`]))
    const result = h('div', { 'aria-live': 'polite' })
    const attempt = (run) => async () => { try { await run() } catch (e) { result.replaceChildren(notice(e.message, 'bad')) } }
    return [head,
      h('p', {}, plan ? `Sonraki gönderim: ${when(plan.next_at)} · ${email}` : `Adres: ${email}`),
      plan?.last_status === 'error' && notice(`Son gönderim başarısız: ${plan.last_error}`, 'warn'),
      h('div', { class: 'row mail' }, everyField, hourField,
        button(plan ? 'Planı güncelle' : 'Planla', attempt(async () => { await api(`${API}/${id}/schedule`, { method: 'PUT', body: { every: every.value, hour: +hour.value } }); await mailing() }), { kind: 'primary' }),
        button('Şimdi gönder', attempt(async () => { result.replaceChildren(notice('Gönderiliyor…')); const out = await api(`${API}/${id}/send`, { method: 'POST' }); result.replaceChildren(notice(`Rapor ${out.email} adresine gönderildi.`, 'good')) })),
        plan && button('Planı kapat', attempt(async () => { await api(`${API}/${id}/schedule`, { method: 'DELETE' }); await mailing() }))),
      result].filter(Boolean)
  })

  async function preview(number) {
    try {
      old = await api(`${API}/${id}/versions/${number}`)
      ;({ days, range } = old)
      filters = { ...old.filters }
      await load()
      body.scrollIntoView({ block: 'nearest' })
    } catch (e) { drawer.append(notice(e.message, 'bad')) }
  }
  const back = () => { old = null; ({ days, range } = report); filters = { ...report.filters }; return load() }
  async function restore() {
    if (!confirm(`Sürüm ${old.version} geri yüklensin mi? Güncel hâl geçmişte kalır.`)) return
    try {
      report = await api(`${API}/${id}/restore`, { method: 'POST', body: { version: old.version, current: report.version } })
      await back()
      if (open === 'history') versions()
    } catch (e) { body.prepend(notice(e.message, 'bad')) }
  }

  function paintNav() {
    const tab = (name, text, paint) => button(text, () => toggle(name, paint), { 'aria-expanded': String(open === name) })
    paintPeriod(chips, { days, range }, pick, () => last)
    nav.replaceChildren(chips, h('div', { class: 'row' },
      report.owned && [button('Düzenle', () => edit(report)), tab('share', report.groups.length ? `Paylaşım (${report.groups.length})` : 'Paylaş', sharing), tab('history', 'Geçmiş', versions)],
      tab('mail', 'E-posta', mailing),
      button('Kopyala', () => copy(report).catch((e) => drawer.replaceChildren(notice(e.message, 'bad')))),
      button('Excel', () => download({ days, range, calcs: (old ?? report).calcs }, old ?? report, filters, id).catch((e) => drawer.replaceChildren(notice(e.message, 'bad')))),
      button('Sunum', () => (document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen())),
      button('Yazdır / PDF', () => print())))
  }

  async function load() {
    const mine = ++turn
    hideTip()
    body.setAttribute('aria-busy', 'true')
    try {
      if (!report) {
        const [r, o] = await Promise.all([api(`${API}/${id}`), api(`${API}/options`)])
        report = r
        metrics = metricIndex(o)
        const asked = url.get('d')
        days = valid(asked) ? +asked : r.days
        range = valid(asked) ? readRange() : r.range
        filters = fromAddress() ?? { ...r.filters }
      }
      await useCalcs((old ?? report).calcs)
      if (mine !== turn) return
      paintNav()
      bar.paint()
      const shown = old ?? report, paged = shown.pages.length > 0
      at = paged ? Math.min(at, shown.pages.length - 1) : 0
      const cards = paged ? shown.cards.filter((c) => c.page === at) : shown.cards
      const out = cards.length ? await compute({ days, range, calcs: shown.calcs }, cards, id, filters, shown.pages) : { cards: [] }
      if (mine !== turn) return
      last = out.period ?? last
      body.replaceChildren(...[
        old && h('div', { class: 'notice warn version-bar' }, h('span', {}, `Sürüm ${old.version} önizleniyor; rapor değişmedi.`), h('div', { class: 'row' }, button('Güncel sürüme dön', back), button('Bu sürümü geri yükle', restore, { kind: 'primary' }))),
        h('div', { class: 'report-title' }, h('div', {}, h('h2', {}, shown.title), !report.owned && h('p', {}, `Paylaşan: ${report.owner}. Rakamlar sizin yetkinizle hesaplandı; başkasında farklı görünebilir.`)), h('div', { class: 'tags' }, out.period && h('span', {}, periodText(out.period)), out.demo && demoTag())),
        ...(paged ? [
          boardView({ page: shown.pages[at], cards, metrics: [...metrics.values()], filters, pick: refine, label: dimLabel, draw: (c, i) => render(c, out.cards[i], metrics.get(c.metric), out.period), wrap: (el, c, i) => drillable(el, c, out.cards[i]) }),
          shown.pages.length > 1 && pageTabs(shown.pages, at, (i) => { at = i; if (!old) history.replaceState(null, '', address()); return load() }),
        ] : [h('div', { class: 'cards-grid' }, cards.map((c, i) => drillable(slot(c, render(c, out.cards[i], metrics.get(c.metric), out.period)), c, out.cards[i])))]),
      ].filter(Boolean))
    } catch (e) { if (mine === turn) body.replaceChildren(failure(e, load)) }
    if (mine === turn) body.removeAttribute('aria-busy')
  }
  load()
  return root
}
// --- Düzenleme ----------------------------------------------------------------

let serial = 0

function editor(id, owner, template) {
  // Taslak sekmede tutulur: yenileme, geri tuşu ve oturum süresi dolması değişikliği kaybettirmez.
  const store = `studio:${owner}:${id ?? (template ? `sablon-${template}` : 'yeni')}`
  const drafts = {
    read: () => { try { return JSON.parse(sessionStorage.getItem(store)) } catch { return null } },
    write: (v) => { try { sessionStorage.setItem(store, JSON.stringify(v)) } catch { /* depolama kapalı */ } },
    clear: () => { try { sessionStorage.removeItem(store) } catch { /* depolama kapalı */ } },
  }
  const root = h('div', { class: 'report studio' }, loading())
  const feedback = h('div', { 'aria-live': 'polite' }), top = h('div', { class: 'report-nav' }), library = h('div', { class: 'studio-side' })
  const canvas = h('div', { class: 'cards-grid' }), side = h('div', { class: 'studio-side' })
  let state, metrics, limit, selected = null, period = null, demo = false, dirty = false, all = 0
  const uids = new WeakMap(), results = new WeakMap(), turns = new WeakMap(), choices = new Map()

  const metricOf = (c) => metrics.get(c.metric)
  const metricsOf = () => [...metrics.values()].filter((m) => !m.sql)
  const touch = () => { dirty = true; drafts.write(state); paintTop(); bar.paint() }
  const bar = filterBar({ get: () => state.filters, set: (f) => { state.filters = f; touch(); refreshAll() }, metrics: () => [...new Set(state.cards.map(metricOf).filter(Boolean))] })

  /** Seçimi göstergenin izin verdiği biçime getirir. */
  function fit(c) {
    const m = metricOf(c)
    if (!m) return
    if (m.sql) return Object.assign(c, { by: [], filters: {}, grain: null, more: [], compare: null })
    if (!m.charts.includes(c.chart)) c.chart = m.charts[0]
    c.by = c.by.filter((d) => m.dims.includes(d))
    if (c.chart === 'kpi') c.by = []
    if (timed(c)) c.by = c.chart === 'column' && !m.stack ? [] : c.by.slice(0, 1)
    if (c.chart === 'bar' || c.chart === 'donut') c.by = [c.by[0] ?? m.needs[0] ?? m.dims[0]]
    if (c.chart === 'table' && !c.by.length && !c.grain) c.by = [m.needs[0] ?? m.dims[0]]
    if (timed(c)) c.grain ??= 'auto'
    else if (c.chart !== 'table' || !m.dated) c.grain = null
    trim(c, m)
  }

  async function refresh(c) {
    const mine = (turns.get(c) ?? 0) + 1
    turns.set(c, mine)
    results.delete(c)
    paint(c)
    let out
    try {
      const d = await compute(state, [c], id, state.filters)
      if (d.period) period = d.period
      demo = d.demo
      out = d.cards[0]
    } catch (e) { out = { error: e.message } }
    if (turns.get(c) !== mine) return
    results.set(c, out)
    paint(c)
    paintTop()
  }

  async function refreshAll() {
    const mine = ++all, cards = [...state.cards]
    if (!cards.length) return
    const marks = cards.map((c) => { const t = (turns.get(c) ?? 0) + 1; turns.set(c, t); results.delete(c); return t })
    paintCanvas()
    let out
    try { out = await compute(state, cards, id, state.filters) } catch (e) { out = { cards: cards.map(() => ({ error: e.message })) } }
    if (mine !== all) return
    if (out.period) period = out.period
    demo = out.demo ?? demo
    cards.forEach((c, i) => { if (turns.get(c) === marks[i]) results.set(c, out.cards[i]) })
    paintCanvas()
    paintTop()
  }

  // Önizleme

  const nodeOf = (c) => canvas.querySelector(`[data-uid="${uids.get(c)}"]`)
  function frame(c) {
    if (!uids.has(c)) uids.set(c, ++serial)
    const at = state.cards.indexOf(c), title = c.title || autoTitle(c, metricOf(c))
    const act = (label, text, run, off) => h('button', { type: 'button', class: 'flip', title: label, 'aria-label': `${label}: ${title}`, disabled: off, onclick: run }, text)
    const el = slot(c, h('div', { class: 'slot-tools' },
      h('button', { type: 'button', class: 'flip pick', 'aria-pressed': String(c === selected), 'aria-label': `Ayarla: ${title}`, onclick: () => select(c) }, c === selected ? 'Seçili' : 'Ayarla'),
      act('Öne al', '←', () => move(c, -1), at === 0), act('Sona al', '→', () => move(c, 1), at === state.cards.length - 1),
      act('Çoğalt', 'Çoğalt', () => duplicate(c), state.cards.length >= limit), act('Kaldır', 'Kaldır', () => remove(c))),
    render(c, results.get(c), metricOf(c), period))
    el.dataset.uid = uids.get(c)
    el.classList.toggle('selected', c === selected)
    return el
  }
  function paint(c) { hideTip(); nodeOf(c)?.replaceWith(frame(c)) }
  function paintCanvas() {
    hideTip()
    canvas.replaceChildren(...(state.cards.length ? state.cards.map(frame) : [empty('Rapor boş', 'Soldaki listeden bir gösterge seçin; kart hemen eklenir.')]))
  }

  function select(c) {
    const before = selected
    selected = c
    if (before && state.cards.includes(before)) paint(before)
    if (c) paint(c)
    paintSide()
  }
  function add(c) {
    if (state.cards.length >= limit) return feedback.replaceChildren(notice(`Bir raporda en çok ${limit} kart olabilir.`, 'warn'))
    feedback.replaceChildren()
    state.cards.push(c)
    selected = c
    touch()
    paintCanvas()
    paintSide()
    paintLibrary()
    refresh(c)
    nodeOf(c).scrollIntoView({ block: 'nearest' })
  }
  function addMetric(m) {
    const chart = m.needs.length || !m.dated ? 'bar' : m.stack ? 'column' : 'line'
    const c = { title: '', metric: m.name, chart, size: DEFAULT_SIZE[chart], by: [], grain: null, currency: 'TRY', filters: {}, sort: 'desc', limit: 10 }
    fit(c)
    add(c)
  }
  const addSql = () => add({ title: '', metric: SQL.name, chart: 'bar', size: 'half', by: [], grain: null, currency: 'TRY', filters: {}, sort: 'desc', limit: 10, sql: SQL_SAMPLE, format: 'sayi' })
  const duplicate = (c) => add(structuredClone(c))
  function move(c, step) {
    const i = state.cards.indexOf(c)
    ;[state.cards[i], state.cards[i + step]] = [state.cards[i + step], state.cards[i]]
    touch()
    paintCanvas()
    nodeOf(c).querySelector('.pick').focus()
  }
  function remove(c) {
    state.cards.splice(state.cards.indexOf(c), 1)
    if (selected === c) selected = null
    touch()
    paintCanvas()
    paintSide()
    paintLibrary()
  }

  // Üst çubuk

  const title = h('input', { class: 'input studio-title', maxlength: 120, placeholder: 'Rapor adı', 'aria-label': 'Rapor adı', oninput: () => { state.title = title.value; touch() } })
  const status = h('span', { class: 'delta' })
  const chips = h('div', {}), tags = h('div', { class: 'tags' })
  const saveButton = button('Kaydet', save, { kind: 'primary' })
  function paintTop() {
    status.textContent = dirty ? 'Kaydedilmemiş değişiklik var' : period ? periodText(period) : ''
    tags.replaceChildren(...(demo ? [demoTag()] : []))
    paintPeriod(chips, state, (time) => { Object.assign(state, time); touch(); refreshAll() }, () => period)
  }
  async function save() {
    if (!state.title.trim()) {
      feedback.replaceChildren(notice('Rapora bir ad verin.', 'warn'))
      return title.focus()
    }
    if (!state.cards.length) return feedback.replaceChildren(notice('Kaydetmek için en az bir kart ekleyin.', 'warn'))
    try {
      const out = await api(id ? `${API}/${id}` : API, { method: id ? 'PUT' : 'POST', body: { title: state.title, days: state.days, range: state.range, calcs: state.calcs, cards: state.cards, filters: state.filters, version: state.version } })
      drafts.clear()
      if (root.isConnected) go(`?id=${out.id}`)
    } catch (e) { feedback.replaceChildren(notice(e.message, 'bad')) }
  }
  function leave() {
    if (dirty && !confirm('Kaydedilmemiş değişiklikler silinsin mi?')) return
    drafts.clear()
    go(id ? `?id=${id}` : '')
  }

  // Gösterge listesi

  let needle = ''
  const openCalc = (calc) => editCalc({ state, calc, cards: () => state.cards, changed: (used) => useCalcs(state.calcs, () => { used.forEach(fit); touch(); paintLibrary(); paintSide(); used.forEach(refresh) }) })
  const calcButton = (m) => h('button', { type: 'button', class: 'flip', 'aria-label': `Hesabı düzenle: ${m.label}`, onclick: () => openCalc(state.calcs.find((c) => c.id === m.calc)) }, 'Düzenle')
  const found = h('div', {})
  const fold = (t) => t.toLocaleLowerCase('tr')
  function paintLibrary() {
    const hits = metricsOf().filter((m) => fold(`${m.label} ${m.area}`).includes(fold(needle)))
    const full = state.cards.length >= limit
    found.replaceChildren(...(hits.length ? uniq(hits, 'area').map((area) => h('div', { class: 'metric-group' }, h('h4', {}, area),
      hits.filter((m) => m.area === area).map((m) => { const add = h('button', { type: 'button', class: 'metric', disabled: full, onclick: () => addMetric(m) }, m.label,
        h('small', {}, m.dated ? 'Zaman içinde izlenebilir' : 'Güncel durum')); return m.calc ? h('div', { class: 'calc-item' }, add, calcButton(m)) : add }))) : [h('p', {}, metrics.size > 1 ? 'Eşleşen gösterge yok.' : 'Henüz yayımlanmış veri yok.')]),
      h('div', { class: 'metric-group' }, h('h4', {}, 'Gelişmiş'), h('button', { type: 'button', class: 'metric', disabled: full, onclick: addSql }, 'SQL kartı', h('small', {}, 'Kendi SELECT sorgunuz')),
        h('button', { type: 'button', class: 'metric', onclick: () => openCalc() }, 'Hesaplanan gösterge', h('small', {}, 'Örnek: hacim / müşteri')),
        h('a', { class: 'metric', href: '/dosyalarim', 'data-nav': true }, 'Excel/CSV yükle', h('small', {}, 'Kendi dosyanız'))))
  }

  // Kart ayarları

  const field = (label, control, hint) => h('label', { class: 'field' }, h('span', {}, label), control, hint && h('small', {}, hint))
  const choose = (label, value, items, set, hint) => field(label, h('select', { class: 'input compact', onchange: (e) => set(e.target.value) },
    items.map(([v, text, off]) => h('option', { value: v, selected: v === value, disabled: off }, text))), hint)

  function options(metric, dim) {
    const source = sourceOf(metric, dim), key = `${source}|${dim}`
    if (!choices.has(key)) choices.set(key, api(`${API}/values?${new URLSearchParams({ metric: source, dim })}`).catch((e) => { choices.delete(key); throw e }))
    return choices.get(key)
  }

  function filterBox(c, dim, update) {
    const box = h('div', { class: 'checks' }, 'Yükleniyor…')
    options(c.metric, dim).then(({ values, truncated }) => {
      const all = [...new Set([...(c.filters[dim] ?? []), ...values])]
      box.replaceChildren(...all.map((v) => h('label', {}, h('input', { type: 'checkbox', checked: c.filters[dim]?.includes(v), onchange: (e) => {
        const now = e.target.checked ? [...(c.filters[dim] ?? []), v] : (c.filters[dim] ?? []).filter((x) => x !== v)
        if (now.length > 50) { e.target.checked = false; return }
        if (now.length) c.filters[dim] = now
        else delete c.filters[dim]
        update()
      } }), h('span', {}, word(v)))), truncated ? h('small', {}, `İlk ${values.length} değer listeleniyor.`) : '')
    }).catch((e) => box.replaceChildren(notice(e.message, 'bad')))
    return h('fieldset', {}, h('legend', {}, dimLabel(dim)), box, button('Filtreyi kaldır', () => { openFilters.get(c)?.delete(dim); const had = dim in c.filters; delete c.filters[dim]; paintSide(); if (had) update() }, { kind: 'text' }))
  }
  const openFilters = new WeakMap()

  function paintSide() {
    const c = selected, m = c && metricOf(c)
    if (!c) return side.replaceChildren(h('h3', {}, 'Kart ayarları'), h('p', {}, 'Ayarlarını görmek için bir kartta “Ayarla”yı seçin.'))
    if (!m) return side.replaceChildren(h('h3', {}, 'Kart ayarları'), notice('Bu kartın göstergesi artık yayında değil. Kartı kaldırabilirsiniz.', 'warn'))
    const update = () => { touch(); refresh(c) }
    const set = (patch) => { Object.assign(c, patch); fit(c); update(); paintSide() }
    const dims = m.dims.map((d) => [d, dimLabel(d)])
    const open = openFilters.get(c) ?? openFilters.set(c, new Set()).get(c)
    Object.keys(c.filters).forEach((d) => open.add(d))
    const name = h('input', { class: 'input compact', maxlength: 120, value: c.title, placeholder: autoTitle(c, m), oninput: (e) => { c.title = e.target.value; touch(); clearTimeout(name.timer); name.timer = setTimeout(() => state.cards.includes(c) && paint(c), 300) } })
    if (m.sql) {
      const text = h('textarea', { class: 'input sql', rows: 10, maxlength: 4000, spellcheck: 'false', oninput: () => { c.sql = text.value; touch() }, onkeydown: (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); update() } } })
      text.value = c.sql
      return side.replaceChildren(...[
        h('h3', {}, 'SQL kartı'), field('Başlık', name),
        choose('Görünüm', c.chart, CHARTS, (chart) => set({ chart, size: c.size === DEFAULT_SIZE[c.chart] ? DEFAULT_SIZE[chart] : c.size })),
        h('p', {}, { kpi: 'Sorgu tek sayı döndürmeli.', line: 'Kolonlar: tarih, (isteğe bağlı) seri adı, sayı.', column: 'Kolonlar: tarih, sayı.', table: 'Bütün kolonlar gösterilir.' }[c.chart] ?? 'Kolonlar: ad, sayı.'),
        field('Sorgu', text, 'Dönem için $baslangic (hariç) ve $bitis (dahil) kullanın. Çalıştır: Ctrl+Enter.'), tableHelp((name) => { text.setRangeText(name, text.selectionStart, text.selectionEnd, 'end'); text.dispatchEvent(new Event('input')); text.focus() }), button('Çalıştır', update, { kind: 'primary' }),
        choose('Biçim', c.format, FORMATS, (format) => set({ format })),
        c.format === 'tutar' && choose('Para birimi', c.currency, ['TRY', 'USD', 'EUR'].map((v) => [v, v]), (currency) => set({ currency }), 'Yalnız gösterimdir; sorguda tek para birimi seçin.'),
        choose('Genişlik', c.size, SIZES, (size) => { c.size = size; touch(); paint(c) }),
      ].filter(Boolean))
    }
    const stacked = c.chart === 'column' && !m.stack
    side.replaceChildren(...[
      h('h3', {}, 'Kart ayarları'), h('p', {}, m.label),
      field('Başlık', name),
      choose('Görünüm', c.chart, CHARTS.map(([v, t]) => [v, t, !m.charts.includes(v) || (v === 'kpi' && m.needs.length > 0 && !m.needs.some((d) => c.filters[d]?.length === 1))]), (chart) => set({ chart, size: c.size === DEFAULT_SIZE[c.chart] ? DEFAULT_SIZE[chart] : c.size })),
      ((timed(c) && !stacked && !busy(c)) || c.chart === 'bar' || c.chart === 'donut') && choose('Kırılım', c.by[0] ?? '', [...(timed(c) ? [['', 'Yok']] : []), ...dims], (d) => set({ by: d ? [d] : [] }), timed(c) && c.by.length ? 'En büyük 7 grup ve kalanlar gösterilir.' : null),
      stacked && h('p', {}, 'Bu gösterge yığılamaz. Kırılım için çizgi grafik seçin.'),
      c.chart === 'table' && h('fieldset', {}, h('legend', {}, 'Kırılımlar (en çok 3)'), h('div', { class: 'checks' }, dims.map(([d, t]) => h('label', {}, h('input', { type: 'checkbox', checked: c.by.includes(d), disabled: !c.by.includes(d) && c.by.length >= 3, onchange: (e) => set({ by: e.target.checked ? [...c.by, d] : c.by.filter((x) => x !== d) }) }), h('span', {}, t))))),
      measures(c, m, choose, () => set({})),
      m.dated && (timed(c) || c.chart === 'table') && choose('Zaman dilimi', c.grain ?? '', [...(c.chart === 'table' ? [['', 'Zaman kolonu yok']] : []), ...GRAINS], (g) => set({ grain: g || null })),
      m.money && choose('Para birimi', c.currency, [[c.currency, c.currency]], (currency) => set({ currency }), 'Farklı para birimleri toplanmaz.'),
      (c.chart === 'bar' || c.chart === 'table') && choose('Sıralama', c.sort, SORTS, (sort) => set({ sort })),
      c.chart === 'bar' && choose('Kaç grup', String(c.limit), [['5', 'İlk 5'], ['10', 'İlk 10'], ['20', 'İlk 20']], (n) => set({ limit: +n })),
      choose('Genişlik', c.size, SIZES, (size) => { c.size = size; touch(); paint(c) }),
      h('h4', {}, 'Filtreler'),
      [...open].filter((d) => m.dims.includes(d)).map((d) => filterBox(c, d, update)),
      dims.some(([d]) => !open.has(d)) && choose('Filtre ekle', '', [['', 'Alan seçin'], ...dims.filter(([d]) => !open.has(d))], (d) => { if (d) { open.add(d); paintSide() } }),
    ].flat(2).filter(Boolean))
    if (m.money) {
      const box = [...side.querySelectorAll('.field')].find((f) => f.firstChild.textContent === 'Para birimi').querySelector('select')
      options(c.metric, 'currency').then(({ values }) => box.replaceChildren(...[...new Set([c.currency, ...values])].sort().map((v) => h('option', { value: v, selected: v === c.currency }, v)))).catch(() => {})
    }
  }

  async function start() {
    try {
      const [o, saved] = await Promise.all([api(`${API}/options`), id ? api(`${API}/${id}`) : template ? api(`${API}/templates`).then(({ items }) => items.find((t) => t.key === template)) : null])
      if (id && !saved.owned) return go(`?id=${id}`) // paylaşılan rapor salt okunurdur
      if (id && saved.pages.length) return edit(saved)
      metrics = metricIndex(o)
      limit = o.max_cards
      const draft = drafts.read()
      state = draft ?? { title: saved?.title ?? '', days: saved?.days ?? 90, range: saved?.range ?? null, calcs: saved?.calcs ?? [], cards: saved?.cards ?? [], filters: saved?.filters ?? {}, version: saved?.version ?? 0 }
      state.filters ??= {}
      state.range ??= null
      state.calcs ??= []
      await useCalcs(state.calcs)
      dirty = !!draft
      title.value = state.title
      if (draft) feedback.replaceChildren(template === 'ai' ? notice('Taslağı yapay zekâ hazırladı. Göstergeleri ve kırılımları kontrol edip kaydedin.') : notice('Kaydedilmemiş taslağınız geri yüklendi. Son kayda dönmek için Vazgeç’i seçin.'))
      top.replaceChildren(title, chips, tags, status, h('div', { class: 'row' }, button('Vazgeç', leave), saveButton))
      library.replaceChildren(h('h3', {}, 'Göstergeler'), h('input', { class: 'input compact', type: 'search', placeholder: 'Gösterge ara', 'aria-label': 'Gösterge ara', oninput: (e) => { needle = e.target.value; paintLibrary() } }), found)
      root.replaceChildren(top, feedback, bar.el, h('div', { class: 'studio-grid' }, library, canvas, side))
      paintTop()
      bar.paint()
      paintLibrary()
      paintCanvas()
      paintSide()
      refreshAll()
    } catch (e) { root.replaceChildren(failure(e, start)) }
  }
  start()
  return root
}

export function studio(owner) {
  const url = new URLSearchParams(location.search), id = url.get('id')
  if (url.has('yeni') || (id && url.has('duzenle'))) return editor(id, owner, id ? null : url.get('sablon'))
  return id ? view(id, url) : list(owner)
}
