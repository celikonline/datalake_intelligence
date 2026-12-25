// Tasarımcı sayfasının tuvali: 64 x 36 hücre (16:9). Hem düzenleme hem görüntüleme kullanır.
import { api, h, notice, word } from './ui.js'

export const COLS = 64, ROWS = 36

/** Öğeyi hücre konumuna yerleştirir. Yüzde kullanıldığından tuval her genişlikte aynı görünür. */
export function place(el, { x, y, w, h: height }) {
  Object.assign(el.style, { left: `${(100 * x) / COLS}%`, top: `${(100 * y) / ROWS}%`, width: `${(100 * w) / COLS}%`, height: `${(100 * height) / ROWS}%` })
  el.classList.toggle('low', height < 10)
  return el
}

/** Alan değerleri ekran boyunca bir kez okunur. metric verilmezse alanı ortak taşıyan ilk gösterge kullanılır. */
export function valueLoader(metrics) {
  const seen = new Map()
  return (dim, metric = metrics.find((m) => m.shared.includes(dim))?.name) => {
    const key = `${metric}|${dim}`
    if (!metric) return Promise.reject(new Error('Bu alan için yayında veri yok.'))
    if (!seen.has(key)) seen.set(key, api(`/custom-reports/values?${new URLSearchParams({ metric, dim })}`).catch((e) => { seen.delete(key); throw e }))
    return seen.get(key)
  }
}

export const textBox = (t) => h('div', { class: `board-text ${t.style}` }, t.text || 'Metin')

/** Dilimleyici: seçilen değerler rapor filtresine yazılır; birden çok değer seçilebilir. */
export function slicer(dim, label, filters, load, pick) {
  const chosen = filters[dim] ?? [], list = h('div', { class: 'slicer-list' }, 'Yükleniyor…')
  const without = () => { const next = { ...filters }; delete next[dim]; return next }
  const toggle = (v) => {
    const now = chosen.includes(v) ? chosen.filter((x) => x !== v) : [...chosen, v]
    pick(now.length ? { ...filters, [dim]: now } : without())
  }
  load(dim).then(({ values }) => list.replaceChildren(...[...new Set([...chosen, ...values])].map((v) =>
    h('button', { type: 'button', 'aria-pressed': String(chosen.includes(v)), onclick: () => toggle(v) }, word(v))))).catch((e) => list.replaceChildren(notice(e.message, 'bad')))
  return h('section', { class: 'card slicer', 'aria-label': `Dilimleyici: ${label}` },
    h('header', {}, h('h3', {}, label), chosen.length > 0 && h('button', { type: 'button', class: 'flip', onclick: () => pick(without()) }, 'Temizle')), list)
}

/** Salt okunur sayfa. draw kartı çizer, wrap tıklayarak süzmeyi ekler. */
export function boardView({ page, cards, metrics, filters, pick, label, draw, wrap }) {
  const load = valueLoader(metrics)
  const item = (box, kind, child) => place(h('div', { class: `board-item fit v-${kind}` }, child), box)
  return h('div', { class: 'board view' },
    page.texts.map((t) => item(t.box, 'text', textBox(t))),
    page.slicers.map((s) => item(s.box, 'slice', slicer(s.dim, label(s.dim), filters, load, pick))),
    cards.map((c, i) => wrap(item(c.box, c.chart, draw(c, i)), c, i)))
}

export const pageName = (p, i) => p.title || `Sayfa ${i + 1}`
export const pageTabs = (pages, at, open, extra) => h('div', { class: 'page-tabs', role: 'group', 'aria-label': 'Rapor sayfaları' },
  pages.map((p, i) => h('button', { type: 'button', 'aria-pressed': String(i === at), onclick: () => open(i) }, pageName(p, i))), extra)
