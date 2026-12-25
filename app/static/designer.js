// Rapor tasarımcısı: /tasarim (yeni), ?id=<rapor> (düzenleme). Kayıt ve hesaplama Raporlarım ile ortaktır.
import { api, button, empty, failure, h, loading, notice, word } from './ui.js'
import { hideTip, s } from './charts.js'
import { uniq } from './reports.js'
import { API, autoTitle, busy, calcsOf, compute, demoTag, DIM_LABEL as dimLabel, filterBar, go, GRAINS, editCalc, measures, metricIndex, more, paintPeriod, periodText, render, SORTS, sourceOf, timed, trim, useCalcs } from './studio.js'
import { COLS, pageName, pageTabs, place, ROWS, slicer, textBox, valueLoader } from './board.js'

const MAX_PAGES = 8, MAX_ON_PAGE = 12, MAX_CARDS = 40, MAX_UNDO = 60
const LIMITS = { cards: MAX_ON_PAGE, texts: 12, slicers: 6 }
const MIN = { w: 4, h: 3 }

// Görsel türleri: ad, 24x24 simge, varsayılan boyut ve alan yuvaları.
const VISUALS = {
  kpi: ['Tek değer', 'M4 6h16v12H4zM8 14v-4l-1.5 1M12 10h3v2h-3v2h3', [16, 7], []],
  gauge: ['Gösterge', 'M4 17a8 8 0 0 1 16 0M12 17l4-5', [16, 12], []],
  column: ['Sütun (zaman)', 'M4 20h16M6 20v-6M10 20V9M14 20v-8M18 20V5', [32, 15], ['Seri']],
  line: ['Çizgi (zaman)', 'M4 20h16M4 15l5-5 4 3 7-8', [32, 15], ['Seri']],
  area: ['Alan (zaman)', 'M4 20l0-6 5-5 4 3 7-7v15zM4 14l5-5 4 3 7-7', [32, 15], ['Seri']],
  vbar: ['Dikey çubuk', 'M4 20h16M6 20V6h3v14M11 20v-9h3v9M16 20v-5h3v5', [32, 15], ['Kategori']],
  bar: ['Yatay çubuk', 'M4 4v16M4 6h14v3H4M4 11h9v3H4M4 16h5v3H4', [32, 15], ['Kategori']],
  donut: ['Halka', 'M12 4a8 8 0 1 0 8 8h-4a4 4 0 1 1-4-4zM14 4a7 7 0 0 1 6 6h-4a3 3 0 0 0-2-2z', [22, 15], ['Kategori']],
  treemap: ['Ağaç haritası', 'M4 4h16v16H4zM12 4v16M12 12h8M16 12v8', [32, 15], ['Kategori']],
  matrix: ['Matris', 'M4 4h16v16H4zM4 9h16M9 4v16M4 14.5h16M14.5 4v16', [32, 15], ['Satırlar', 'Sütunlar']],
  table: ['Tablo', 'M4 4h16v16H4zM4 9h16M4 14.5h16', [32, 15], ['Kolon 1', 'Kolon 2', 'Kolon 3']],
}
const SLOTS = (c) => VISUALS[c.chart][3]
const icon = (d) => s('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, s('path', { d, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.7, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }))
const supports = (m, chart) => m.charts.includes(chart) || m.canvas.includes(chart)
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v))
const newPage = () => ({ title: '', cards: [], texts: [], slicers: [] })
const newCard = (chart, box) => ({ title: '', metric: '', more: [], compare: null, chart, by: [], grain: timed({ chart }) ? 'auto' : null, currency: 'TRY', filters: {}, sort: 'desc', limit: 10, box })

/** Eksik alan varsa ne yapılacağını söyler; tam ise null. Sunucudaki doğrulamanın kısa hâlidir. */
function missing(c, m) {
  if (!c.metric) return 'Veri bölmesinden bir gösterge ekleyin.'
  if (!m) return 'Bu gösterge artık yayında değil. Başka bir gösterge seçin.'
  if (['bar', 'vbar', 'donut', 'treemap'].includes(c.chart) && !c.by.length) return 'Kategori için bir alan ekleyin.'
  if (c.chart === 'matrix' && c.by.length < 2) return c.by.length ? 'Sütunlar için ikinci bir alan ekleyin.' : 'Satır ve sütun için iki alan ekleyin.'
  if (c.chart === 'table' && !c.by.length && !c.grain) return 'Tablo için bir alan veya zaman dilimi ekleyin.'
  if (m.needs.length && !m.needs.some((d) => c.by.includes(d) || c.filters[d]?.length === 1)) return `${m.label} için ${m.needs.map(dimLabel).join(' veya ')} alanını ekleyin ya da tek değere süzün.`
  return null
}

/** Kart şablonunu sayfaya dizer: kartlar soldan sağa, sığmayınca alt satıra. */
function arrange(cards) {
  const width = { third: 21, half: 32, wide: 43, full: 64 }
  let x = 0, y = 0, row = 0
  return cards.map((c) => {
    const w = width[c.size], tall = c.chart === 'kpi' ? 7 : 14
    if (x + w > COLS) { x = 0; y += row; row = 0 }
    const box = { x, y, w: COLS - x - w < 2 ? COLS - x : w, h: Math.min(tall, ROWS - y) }
    x += w
    row = Math.max(row, tall)
    return { ...c, box }
  }).filter((c) => c.box.h >= MIN.h)
}

const toServer = (st) => ({
  title: st.title, days: st.days, range: st.range ?? null, calcs: st.calcs ?? [], filters: st.filters, version: st.version,
  pages: st.pages.map(({ title, texts, slicers }) => ({ title, texts, slicers })),
  cards: st.pages.flatMap((p, page) => p.cards.map((c) => ({ ...c, page }))),
})
const fromServer = (r) => ({
  title: r.title, days: r.days, range: r.range ?? null, calcs: r.calcs ?? [], filters: r.filters, version: r.version,
  pages: r.pages.map((p, i) => ({ ...p, cards: r.cards.filter((c) => c.page === i) })),
})

export function designer(owner) {
  const id = new URLSearchParams(location.search).get('id')
  const store = `studio:${owner}:tasarim-${id ?? 'yeni'}`
  const drafts = {
    read: () => { try { return JSON.parse(sessionStorage.getItem(store)) } catch { return null } },
    write: (v) => { try { sessionStorage.setItem(store, v) } catch { /* depolama kapalı */ } },
    clear: () => { try { sessionStorage.removeItem(store) } catch { /* depolama kapalı */ } },
  }
  const root = h('div', { class: 'report studio designer' }, loading())
  const feedback = h('div', { 'aria-live': 'polite' }), top = h('div', { class: 'report-nav' }), foot = h('div', {})
  const board = h('div', { class: 'board editing', 'aria-label': 'Rapor sayfası' })
  const visuals = h('div', { class: 'pane-body' }), fields = h('div', { class: 'pane-body' })

  let state, metrics, load, templates = [], at = 0, sel = null // sel: {list: 'cards'|'texts'|'slicers', i}
  let saved = '', now = '', lastTag = null, past = [], future = []
  let period = null, demo = false, needle = ''
  const results = new Map(), nodes = new Map() // hesap sonuçları; ekrandaki öğeler

  const page = () => state.pages[at]
  const current = () => (sel ? page()[sel.list][sel.i] : null)
  const metricOf = (c) => metrics.get(c.metric)
  const all = () => [...metrics.values()].filter((m) => !m.sql)
  const sharedDims = () => new Set(all().flatMap((m) => m.shared))
  const say = (text, tone = 'warn') => feedback.replaceChildren(...(text ? [notice(text, tone)] : []))

  // --- Durum ve geri alma ---------------------------------------------------------

  /** Değişikliği geçmişe yazar ve ekranı yeniler. Aynı tag'li ardışık değişiklikler tek adımdır (yazı yazma). */
  function commit(tag = null) {
    const next = JSON.stringify(state)
    if (next === now) return
    if (!tag || tag !== lastTag) past = [...past.slice(1 - MAX_UNDO), now]
    lastTag = tag
    future = []
    now = next
    drafts.write(now)
    paint(!tag)
  }
  function travel(from, to) {
    if (!from.length) return
    to.push(now)
    now = from.pop()
    lastTag = null
    state = JSON.parse(now)
    drafts.write(now)
    at = Math.min(at, state.pages.length - 1)
    if (sel && !page()[sel.list][sel.i]) sel = null
    title.value = state.title
    state.calcs ??= []
    useCalcs(state.calcs, () => paint())?.catch((e) => say(e.message, 'bad'))
  }
  const undo = () => travel(past, future), redo = () => travel(future, past)
  const dirty = () => now !== saved

  // --- Hesaplama ------------------------------------------------------------------

  const keyOf = (c) => JSON.stringify([state.days, state.range, state.filters, c.metric, more(c), c.compare, calcsOf(state, c), c.chart, c.by, c.grain, c.currency, c.filters, c.sort, c.limit])
  /** Yalnız görünen sayfanın, sonucu elde olmayan görselleri istenir. */
  async function fetchMissing() {
    const wanted = new Map(page().cards.filter((c) => !missing(c, metricOf(c))).map((c) => [keyOf(c), c]).filter(([k]) => !results.has(k)))
    if (!wanted.size) return
    const keys = [...wanted.keys()]
    keys.forEach((k) => results.set(k, null))
    try {
      const out = await compute(state, [...wanted.values()].map((c) => ({ ...c, page: 0 })), id, state.filters, [{ title: '' }])
      if (out.period) period = out.period
      demo = out.demo
      keys.forEach((k, i) => results.set(k, out.cards[i]))
    } catch (e) { keys.forEach((k) => results.set(k, { error: e.message })) }
    if (!root.isConnected) return
    paintBoard()
    paintTop()
  }
  const recalc = () => { results.clear(); paintBoard(); return fetchMissing() }

  // --- Tuval ----------------------------------------------------------------------

  function content(list, item) {
    if (list === 'texts') return textBox(item)
    if (list === 'slicers') return slicer(item.dim, dimLabel(item.dim), state.filters, load, (f) => setFilters(f))
    const m = metricOf(item), problem = missing(item, m), name = item.title || (item.metric ? autoTitle(item, m) : VISUALS[item.chart][0])
    if (problem) return h('section', { class: 'card blank' }, icon(VISUALS[item.chart][1]), h('h3', {}, name), h('p', {}, problem))
    return render(item, results.get(keyOf(item)), m, period)
  }
  /** Öğenin içeriğini belirleyen her şey; değişmediyse düğüm yeniden çizilmez (taşıma, seçim). */
  function signature(list, item) {
    if (list === 'texts') return JSON.stringify([item.text, item.style])
    if (list === 'slicers') return JSON.stringify([item.dim, state.filters])
    const k = keyOf(item)
    return JSON.stringify([item.title, k, results.get(k) ? 1 : 0, period?.comparable])
  }
  const labelOf = (list, item) => (list === 'texts' ? 'Metin kutusu' : list === 'slicers' ? `Dilimleyici: ${dimLabel(item.dim)}` : item.title || (item.metric ? autoTitle(item, metricOf(item)) : VISUALS[item.chart][0]))

  function paintBoard() {
    hideTip()
    const live = new Set()
    let z = 0
    for (const list of ['texts', 'slicers', 'cards']) page()[list].forEach((item, i) => {
      const key = `${at}:${list}:${i}`, sig = signature(list, item), picked = sel?.list === list && sel.i === i
      let node = nodes.get(key)
      if (node?.sig !== sig) {
        const focused = node?.el === document.activeElement
        const el = h('div', { class: `board-item fit v-${item.chart ?? list}`, tabindex: 0, role: 'group' }, content(list, item),
          ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'].map((d) => h('span', { class: `grip ${d}`, 'data-dir': d })))
        Object.assign(el.dataset, { list, i })
        node ? node.el.replaceWith(el) : board.append(el)
        nodes.set(key, node = { sig, el })
        if (focused) el.focus({ preventScroll: true })
      }
      live.add(key)
      place(node.el, item.box)
      node.el.style.zIndex = picked ? 30 : ++z
      node.el.classList.toggle('selected', picked)
      node.el.setAttribute('aria-label', `${labelOf(list, item)}${picked ? ' (seçili)' : ''}`)
    })
    for (const [key, { el }] of nodes) if (!live.has(key)) { el.remove(); nodes.delete(key) }
    board.querySelector('.board-empty')?.remove()
    if (!live.size) board.append(h('div', { class: 'board-empty' }, empty('Sayfa boş', 'Sağdaki bir göstergeyi buraya sürükleyin veya bir görsel türü seçin.'),
      templates.length > 0 && h('div', { class: 'row' }, h('span', {}, 'Hazır düzen:'), templates.map((t) => button(t.title, () => useTemplate(t))))))
  }

  function useTemplate(t) {
    page().cards = arrange(t.cards)
    page().title ||= t.title
    if (state.pages.length === 1) { state.days = t.days; state.range = null }
    if (!state.title) title.value = state.title = t.title
    commit()
  }

  function select(next, focus) {
    sel = next
    lastTag = null
    paintBoard()
    paintSide()
    if (focus && sel) nodes.get(`${at}:${sel.list}:${sel.i}`)?.el.focus({ preventScroll: true })
  }
  const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
  /** İlk boş yer; yoksa sayfanın ortasına yakın, üst üste. */
  function spot([w, height], point) {
    if (point) return { x: clamp(point.x, 0, COLS - w), y: clamp(point.y, 0, ROWS - height), w, h: height }
    const taken = ['texts', 'slicers', 'cards'].flatMap((l) => page()[l].map((i) => i.box))
    for (let y = 0; y <= ROWS - height; y++) for (let x = 0; x <= COLS - w; x++) {
      const box = { x, y, w, h: height }
      if (!taken.some((t) => overlaps(t, box))) return box
    }
    const step = taken.length % 6
    return { x: clamp(14 + step, 0, COLS - w), y: clamp(8 + step, 0, ROWS - height), w, h: height }
  }
  const countCards = () => state.pages.reduce((n, p) => n + p.cards.length, 0)
  function add(list, item) {
    if (page()[list].length >= LIMITS[list]) return say(`Bir sayfada bu türden en çok ${LIMITS[list]} öğe olabilir.`)
    if (list === 'cards' && countCards() >= MAX_CARDS) return say(`Bir raporda en çok ${MAX_CARDS} görsel olabilir.`)
    say()
    page()[list].push(item)
    sel = { list, i: page()[list].length - 1 }
    commit()
    return item
  }
  const addCard = (chart, point) => add('cards', newCard(chart, spot(VISUALS[chart][2], point)))
  const addSlicer = (dim, point) => add('slicers', { box: spot([16, 12], point), dim })
  function remove() {
    if (!sel) return
    page()[sel.list].splice(sel.i, 1)
    sel = null
    commit()
  }
  function duplicate() {
    if (!sel) return
    const copy = structuredClone(current())
    copy.box = spot([copy.box.w, copy.box.h])
    add(sel.list, copy)
  }
  function front() {
    const list = page()[sel.list]
    list.push(...list.splice(sel.i, 1))
    sel = { ...sel, i: list.length - 1 }
    commit()
  }

  /** Taşıma ve boyutlandırma; dir yoksa taşıma. Sonuç her zaman sayfanın içinde kalır. */
  function moved(b, dir, dx, dy) {
    if (!dir) return { ...b, x: clamp(b.x + dx, 0, COLS - b.w), y: clamp(b.y + dy, 0, ROWS - b.h) }
    let { x, y, w, h: tall } = b
    if (dir.includes('e')) w = clamp(b.w + dx, MIN.w, COLS - b.x)
    if (dir.includes('s')) tall = clamp(b.h + dy, MIN.h, ROWS - b.y)
    if (dir.includes('w')) { x = clamp(b.x + dx, 0, b.x + b.w - MIN.w); w = b.x + b.w - x }
    if (dir.includes('n')) { y = clamp(b.y + dy, 0, b.y + b.h - MIN.h); tall = b.y + b.h - y }
    return { x, y, w, h: tall }
  }
  board.addEventListener('pointerdown', (e) => {
    if (e.button || e.target.closest('button, input, select, a')) return
    const el = e.target.closest('.board-item')
    if (!el) return select(null)
    const picked = { list: el.dataset.list, i: +el.dataset.i }
    if (sel?.list !== picked.list || sel.i !== picked.i) select(picked)
    el.focus({ preventScroll: true })
    e.preventDefault()
    const item = current(), from = item.box, dir = e.target.dataset.dir, area = board.getBoundingClientRect()
    let started = false
    const move = (ev) => {
      if (!started && Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < 4) return
      if (!started) { started = true; board.classList.add('dragging'); hideTip() }
      item.box = moved(from, dir, Math.round(((ev.clientX - e.clientX) * COLS) / area.width), Math.round(((ev.clientY - e.clientY) * ROWS) / area.height))
      place(el, item.box)
    }
    const end = (ev) => {
      removeEventListener('pointermove', move)
      removeEventListener('pointerup', end)
      removeEventListener('pointercancel', end)
      board.classList.remove('dragging')
      if (ev.type === 'pointercancel') { item.box = from; place(el, from) } else if (started) commit()
    }
    addEventListener('pointermove', move)
    addEventListener('pointerup', end)
    addEventListener('pointercancel', end)
  })
  board.addEventListener('focusin', (e) => {
    const el = e.target.classList.contains('board-item') && e.target
    if (el && (sel?.list !== el.dataset.list || sel.i !== +el.dataset.i)) select({ list: el.dataset.list, i: +el.dataset.i })
  })
  board.addEventListener('keydown', (e) => {
    if (!sel || !e.target.classList.contains('board-item')) return
    const arrow = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]
    if (arrow) { current().box = moved(current().box, e.shiftKey ? 'se' : null, ...arrow); commit(`move:${sel.list}:${sel.i}`); paintSide() }
    else if (e.key === 'Delete' || e.key === 'Backspace') remove()
    else if (e.key === 'Escape') { e.target.blur(); select(null) }
    else return
    e.preventDefault()
  })
  const shortcuts = (e) => {
    if (!root.isConnected) return document.removeEventListener('keydown', shortcuts)
    if (!(e.ctrlKey || e.metaKey) || !state) return
    const key = e.key.toLowerCase(), typing = e.target.closest?.('input, textarea, select')
    if (key === 's') { e.preventDefault(); return saveButton.click() }
    if (typing) return
    if (key === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo() }
    if (key === 'y') { e.preventDefault(); redo() }
    if (key === 'd' && sel) { e.preventDefault(); duplicate() }
  }
  document.addEventListener('keydown', shortcuts)

  // --- Alan yerleştirme -----------------------------------------------------------

  /** Seçimi göstergenin ve görselin izin verdiği biçime getirir. */
  function fit(c) {
    const m = metricOf(c)
    if (m) {
      if (!supports(m, c.chart)) c.chart = c.chart === 'column' || c.chart === 'area' ? (supports(m, 'line') ? 'line' : 'vbar') : 'vbar'
      c.by = c.by.filter((d) => m.dims.includes(d))
      for (const d of Object.keys(c.filters)) if (!m.dims.includes(d)) delete c.filters[d]
      if (c.chart === 'column' && !m.stack) c.by = []
      if (['bar', 'vbar', 'donut', 'treemap'].includes(c.chart) && !c.by.length && m.needs.length) c.by = [m.needs[0]]
    }
    c.by = c.by.slice(0, SLOTS(c).length)
    if (timed(c)) c.grain ??= 'auto'
    else if (c.chart !== 'table' || (m && !m.dated)) c.grain = null
    trim(c, m)
  }
  function setMetric(c, m) {
    c.metric = m.name
    fit(c)
    commit()
  }
  function addMetric(m, point) {
    const chart = m.needs.length || !m.dated ? 'vbar' : m.stack ? 'column' : 'line'
    const c = newCard(chart, spot(VISUALS[chart][2], point))
    c.metric = m.name
    if (chart === 'vbar') c.by = [m.needs[0] ?? m.dims[0]]
    fit(c)
    add('cards', c)
  }
  function setDim(c, d, slot) {
    const m = metricOf(c)
    if (m && !m.dims.includes(d)) return say(`“${m.label}” göstergesi ${dimLabel(d)} alanını taşımıyor.`)
    if (busy(c)) return say('Bu grafikte ek gösterge veya kıyas var. Seri eklemek için önce onu kaldırın.')
    if (!SLOTS(c).length) c.chart = 'vbar'
    if (c.chart === 'column' && m && !m.stack) c.chart = 'line' // yığılamayan gösterge
    const slots = SLOTS(c).length, by = c.by.filter((x) => x !== d)
    slot ??= Math.min(by.length, slots - 1)
    if (c.by.includes(d) && slots > 1) by.splice(slot, 0, d)
    else by[Math.min(slot, by.length)] = d
    c.by = by.slice(0, slots)
    const before = more(c).length
    fit(c)
    say(more(c).length < before ? 'Bu alanı taşımayan ek gösterge görselden çıkarıldı.' : '')
    commit()
  }
  function setChart(c, chart) {
    c.chart = chart
    fit(c)
    commit()
  }
  function clickMetric(m) {
    if (sel?.list === 'cards') return setMetric(current(), m)
    addMetric(m)
  }
  function clickDim(d) {
    const c = sel?.list === 'cards' && current()
    if (c && c.by.includes(d)) { c.by = c.by.filter((x) => x !== d); fit(c); return commit() }
    if (c) return setDim(c, d)
    dropDim(d)
  }
  function dropDim(d, point) {
    if (sharedDims().has(d)) return addSlicer(d, point)
    say(`${dimLabel(d)} her göstergede aynı anlama gelmediği için dilimleyici olamaz. Önce bir görsel seçin.`)
  }
  function setFilters(f) {
    if (Object.keys(f).length > 6) return say('Rapor filtresinde en çok 6 alan kullanılabilir.')
    if (Object.values(f).some((v) => v.length > 50)) return say('Bir alanda en çok 50 değer seçilebilir.')
    state.filters = f
    commit()
  }

  // Sürükle-bırak: bölmeden alan veya görsel türü. İşaretçi olaylarıyla yapılır; HTML5 sürükleme
  // Firefox'ta düğmelerde başlamaz. Aynı işlerin hepsi tıklayarak da yapılır (dokunmatik, klavye).
  const targets = new WeakMap()
  const over = (el, test, drop) => { targets.set(el, { test, drop }); return el }
  const under = (e) => { const el = e.target.closest?.('.board-item'); return el?.dataset.list === 'cards' ? el : null }
  function draggable(el, what) {
    el.addEventListener('pointerdown', (e) => {
      if (e.button || e.pointerType === 'touch') return
      let ghost = null, target = null, hit = null
      const mark = (x) => { root.querySelectorAll('.over').forEach((o) => o !== x && o.classList.remove('over')); x?.classList.add('over') }
      const move = (ev) => {
        if (!ghost && Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < 5) return
        if (!ghost) document.body.append(ghost = h('div', { class: 'drag-ghost' }, what.label))
        ghost.style.left = `${ev.clientX + 12}px`
        ghost.style.top = `${ev.clientY + 12}px`
        hit = document.elementFromPoint(ev.clientX, ev.clientY)
        target = hit
        while (target && !targets.get(target)?.test(what)) target = target.parentElement
        mark(target === board ? (what.kind === 'chart' ? null : under({ target: hit })) : target)
      }
      const end = (ev) => {
        removeEventListener('pointermove', move)
        removeEventListener('pointerup', end)
        removeEventListener('pointercancel', end)
        ghost?.remove()
        mark(null)
        if (ghost && target && ev.type === 'pointerup') targets.get(target).drop(what, { target: hit, clientX: ev.clientX, clientY: ev.clientY })
      }
      addEventListener('pointermove', move)
      addEventListener('pointerup', end)
      addEventListener('pointercancel', end)
    })
    return el
  }
  over(board, () => true, (what, e) => {
    const hit = under(e), area = board.getBoundingClientRect()
    const point = { x: Math.floor(((e.clientX - area.left) * COLS) / area.width), y: Math.floor(((e.clientY - area.top) * ROWS) / area.height) }
    if (what.kind === 'chart') return addCard(what.name, point)
    if (hit) {
      sel = { list: 'cards', i: +hit.dataset.i }
      const c = current(), before = now
      what.kind === 'metric' ? setMetric(c, metrics.get(what.name)) : setDim(c, what.name)
      if (now === before) paint()
      return
    }
    what.kind === 'metric' ? addMetric(metrics.get(what.name), point) : dropDim(what.name, point)
  })

  // --- Sağ bölmeler ---------------------------------------------------------------

  const field = (label, control, hint) => h('label', { class: 'field' }, h('span', {}, label), control, hint && h('small', {}, hint))
  const choose = (label, value, items, set, hint) => field(label, h('select', { class: 'input compact', 'data-k': label, onchange: (e) => set(e.target.value) },
    items.map(([v, text]) => h('option', { value: v, selected: v === value }, text))), hint)
  const well = (label, text, accept, drop, clear) => over(h('div', { class: 'well' }, h('span', {}, label),
    text ? h('div', { class: 'chip' }, h('b', {}, text), clear && h('button', { type: 'button', 'aria-label': `Kaldır: ${text}`, onclick: clear }, '✕')) : h('div', { class: 'chip none' }, 'Alanı buraya bırakın')), accept, drop)

  function gallery() {
    const c = sel?.list === 'cards' ? current() : null, m = c && metricOf(c)
    return h('div', { class: 'gallery', role: 'group', 'aria-label': c ? 'Görselin türü' : 'Yeni görsel ekle' }, Object.entries(VISUALS).map(([chart, [name, d]]) => {
      const off = m && !supports(m, chart)
      return draggable(h('button', { type: 'button', title: off ? `${name}: bu göstergeyle kullanılamaz` : name, 'aria-label': name, 'data-k': `chart-${chart}`, 'aria-pressed': c && String(c.chart === chart), disabled: off, onclick: () => (c ? setChart(c, chart) : addCard(chart)) }, icon(d)), { kind: 'chart', name: chart, label: name })
    }))
  }

  const opened = new Set() // filtre için açılmış, henüz değer seçilmemiş alanlar
  function filterBox(c, d) {
    const box = h('div', { class: 'checks' }, 'Yükleniyor…')
    load(d, sourceOf(c.metric, d)).then(({ values }) => box.replaceChildren(...[...new Set([...(c.filters[d] ?? []), ...values])].map((v) => h('label', {},
      h('input', { type: 'checkbox', checked: c.filters[d]?.includes(v), 'data-k': `${d}=${v}`, onchange: (e) => {
        const next = e.target.checked ? [...(c.filters[d] ?? []), v] : c.filters[d].filter((x) => x !== v)
        if (next.length > 50) { e.target.checked = false; return say('Bir alanda en çok 50 değer seçilebilir.') }
        opened.add(d)
        if (next.length) c.filters[d] = next
        else delete c.filters[d]
        commit(`filter:${sel.i}:${d}`)
        lastTag = null
      } }), h('span', {}, word(v)))))).catch((e) => box.replaceChildren(notice(e.message, 'bad')))
    return h('fieldset', {}, h('legend', {}, dimLabel(d)), box, button('Filtreyi kaldır', () => { opened.delete(d); delete c.filters[d]; commit(); paintSide() }, { kind: 'text' }))
  }

  function addMore(c, m, name) {
    c.more = [...more(c), name]
    fit(c)
    if (!more(c).includes(name)) return say(`“${metrics.get(name).label}” bu görsele eklenemez: birimi farklı veya seçili alanı taşımıyor. Tablo görselini deneyin.`)
    say()
    commit()
  }
  function cardSettings(c) {
    const m = metricOf(c), slots = SLOTS(c), dims = m?.dims ?? []
    const chosen = dims.filter((d) => c.filters[d] || opened.has(d)), rest = dims.filter((d) => !chosen.includes(d))
    const name = h('input', { class: 'input compact', maxlength: 120, value: c.title, placeholder: c.metric ? autoTitle(c, m) : VISUALS[c.chart][0], oninput: (e) => { c.title = e.target.value; commit(`title:${at}:${sel.i}`) } })
    const currency = m?.money && choose('Para birimi', c.currency, [[c.currency, c.currency]], (v) => { c.currency = v; commit() }, 'Farklı para birimleri toplanmaz.')
    if (currency) load('currency', sourceOf(c.metric, 'currency')).then(({ values }) => currency.querySelector('select').replaceChildren(...[...new Set([c.currency, ...values])].sort().map((v) => h('option', { value: v, selected: v === c.currency }, v)))).catch(() => {})
    return [
      h('h4', {}, 'Alanlar'),
      well('Değer', c.metric && (m?.label ?? c.metric), (x) => x?.kind === 'metric', (x) => setMetric(c, metrics.get(x.name)), () => { c.metric = ''; trim(c, null); commit() }),
      m && measures(c, m, choose, () => { fit(c); commit() }).map((el) => (el.querySelector('[data-k="Gösterge ekle"]') ? over(el, (x) => x?.kind === 'metric', (x) => addMore(c, m, x.name)) : el)),
      timed(c) && c.chart === 'column' && m && !m.stack ? h('p', {}, 'Bu gösterge yığılamaz; seri eklerseniz çizgiye dönüşür.') : null,
      slots.map((label, i) => (i > c.by.length || busy(c) ? null : well(label, c.by[i] && dimLabel(c.by[i]), (x) => x?.kind === 'dim', (x) => setDim(c, x.name, i), () => { c.by = c.by.filter((_, k) => k !== i); commit() }))),
      (timed(c) || (c.chart === 'table' && (!m || m.dated))) && choose('Zaman dilimi', c.grain ?? '', [...(c.chart === 'table' ? [['', 'Zaman kolonu yok']] : []), ...GRAINS], (v) => { c.grain = v || null; commit() }),
      h('h4', {}, 'Biçim'),
      field('Başlık', name),
      currency,
      ['bar', 'vbar', 'table'].includes(c.chart) && choose('Sıralama', c.sort, SORTS, (v) => { c.sort = v; commit() }),
      ['bar', 'vbar', 'treemap'].includes(c.chart) && choose('Kaç grup', String(c.limit), [5, 10, 15, 20].map((n) => [String(n), `İlk ${n}`]), (v) => { c.limit = +v; commit() }),
      h('h4', {}, 'Bu görseldeki filtreler'),
      m ? [chosen.map((d) => filterBox(c, d)), rest.length > 0 && chosen.length < 6 && choose('Filtre ekle', '', [['', 'Alan seçin'], ...rest.map((d) => [d, dimLabel(d)])], (d) => { if (d) { opened.add(d); paintSide() } })] : h('p', {}, 'Önce gösterge ekleyin.'),
    ]
  }

  function boxSettings(item) {
    const number = (label, k) => field(label, h('input', { class: 'input compact', type: 'number', 'data-k': `box-${k}`, min: MIN[k] ?? 0, max: k === 'x' || k === 'w' ? COLS : ROWS, value: item.box[k], onchange: (e) => {
      const b = { ...item.box, [k]: Math.round(+e.target.value) || 0 }
      b.w = clamp(b.w, MIN.w, COLS); b.h = clamp(b.h, MIN.h, ROWS)
      item.box = { ...b, x: clamp(b.x, 0, COLS - b.w), y: clamp(b.y, 0, ROWS - b.h) }
      commit()
      paintSide()
    } }))
    return [h('h4', {}, 'Konum ve boyut'), h('div', { class: 'box-grid' }, number('Yatay', 'x'), number('Dikey', 'y'), number('Genişlik', 'w'), number('Yükseklik', 'h')),
      h('small', {}, 'Klavye: oklar taşır, Shift + ok boyutlandırır.'),
      h('div', { class: 'row' }, button('Çoğalt', duplicate), button('Öne getir', front), button('Sil', remove))]
  }

  function pageSettings() {
    const swap = (step) => { const p = state.pages; [p[at], p[at + step]] = [p[at + step], p[at]]; at += step; nodes.forEach(({ el }) => el.remove()); nodes.clear(); commit() }
    return [h('h4', {}, 'Sayfa'), field('Sayfa adı', h('input', { class: 'input compact', maxlength: 60, value: page().title, placeholder: `Sayfa ${at + 1}`, oninput: (e) => { page().title = e.target.value; commit(`page:${at}`) } })),
      h('div', { class: 'row' }, button('Çoğalt', () => {
        if (state.pages.length >= MAX_PAGES) return say(`Bir raporda en çok ${MAX_PAGES} sayfa olabilir.`)
        if (countCards() + page().cards.length > MAX_CARDS) return say(`Bir raporda en çok ${MAX_CARDS} görsel olabilir.`)
        const copy = structuredClone(page())
        copy.title = `${pageName(page(), at)} (kopya)`.slice(0, 60)
        state.pages.splice(at + 1, 0, copy)
        commit()
        openPage(at + 1)
      }), at > 0 && button('Sola', () => swap(-1)), at < state.pages.length - 1 && button('Sağa', () => swap(1)),
      state.pages.length > 1 && button('Sil', () => { state.pages.splice(at, 1); at = Math.max(0, at - 1); commit() })),
      h('p', {}, 'Bir görsel seçtiğinizde alanları, biçimi ve filtreleri burada görünür.')]
  }

  /** Bölmeyi yeniden kurar; klavye odağı aynı denetimde kalır. */
  function paintSide() {
    const k = visuals.contains(document.activeElement) && document.activeElement.dataset.k
    const item = current(), list = sel?.list
    const words = { cards: 'Seçili görselin türü', texts: 'Yeni görsel', slicers: 'Yeni görsel' }
    visuals.replaceChildren(...[
      h('h4', {}, words[list] ?? 'Yeni görsel'), gallery(),
      h('div', { class: 'row' }, button('Metin kutusu', () => add('texts', { box: spot([32, 4]), text: '', style: 'title' })), item && button('Seçimi bırak', () => select(null))),
      list === 'cards' ? cardSettings(item) : null,
      list === 'texts' ? textSettings(item) : null,
      list === 'slicers' ? [h('h4', {}, 'Dilimleyici'), choose('Alan', item.dim, [...sharedDims()].map((d) => [d, dimLabel(d)]), (d) => { item.dim = d; commit() }, 'Seçilen değerler bu alanı taşıyan bütün görselleri, her sayfada süzer.')] : null,
      item ? boxSettings(item) : pageSettings(),
    ].flat(Infinity).filter(Boolean))
    if (k) [...visuals.querySelectorAll('[data-k]')].find((x) => x.dataset.k === k)?.focus()
    paintFields()
  }
  function textSettings(t) {
    const text = h('textarea', { class: 'input', rows: 3, maxlength: 500, oninput: () => { t.text = text.value; commit(`text:${at}:${sel.i}`) } })
    text.value = t.text
    return [h('h4', {}, 'Metin kutusu'), field('Metin', text), choose('Görünüm', t.style, [['title', 'Başlık'], ['body', 'Açıklama']], (v) => { t.style = v; commit() })]
  }

  const openCalc = (calc) => editCalc({ state, calc, cards: () => state.pages.flatMap((p) => p.cards), changed: (used) => useCalcs(state.calcs, () => { used.forEach(fit); commit() }) })
  const calcRow = (m, row) => h('div', { class: 'calc-item' }, row, h('button', { type: 'button', class: 'flip', 'aria-label': `Hesabı düzenle: ${m.label}`, onclick: () => openCalc(state.calcs.find((c) => c.id === m.calc)) }, 'Düzenle'))
  const found = h('div', {}), fold = (t) => t.toLocaleLowerCase('tr')
  const search = h('input', { class: 'input compact', type: 'search', placeholder: 'Alan ara', 'aria-label': 'Alan ara', oninput: () => { needle = search.value; paintFields() } })
  function paintFields() {
    const focus = found.contains(document.activeElement) && document.activeElement.dataset.k
    const c = sel?.list === 'cards' ? current() : null, m = c && metricOf(c)
    const hit = (t) => fold(t).includes(fold(needle)), hits = all().filter((x) => hit(`${x.label} ${x.area}`))
    const dims = uniq(all().flatMap((x) => x.dims.map((d) => ({ d }))), 'd').filter((d) => hit(dimLabel(d))).sort((a, b) => dimLabel(a).localeCompare(dimLabel(b), 'tr'))
    const row = (kind, name, label, sign, props) => draggable(h('button', { type: 'button', class: 'field-row', 'data-k': `${kind}-${name}`, ...props }, h('i', { 'aria-hidden': 'true' }, sign), label), { kind, name, label })
    found.replaceChildren(h('p', { class: 'field-hint' }, c ? 'Tıklanan alan seçili görsele eklenir.' : 'Göstergeye tıklayınca görsel, alana tıklayınca dilimleyici eklenir.'),
      ...uniq(hits, 'area').map((area) => h('details', { open: true }, h('summary', {}, area), hits.filter((x) => x.area === area).map((x) => { const el = row('metric', x.name, x.label, x.calc ? 'ƒ' : 'Σ', { 'aria-pressed': c && String(c.metric === x.name), onclick: () => clickMetric(x) }); return x.calc ? calcRow(x, el) : el }))),
      dims.length ? h('details', { open: true }, h('summary', {}, 'Alanlar'), dims.map((d) => row('dim', d, dimLabel(d), '▤', { 'aria-pressed': c && String(c.by.includes(d)), disabled: !!m && !m.dims.includes(d), onclick: () => clickDim(d) }))) : '',
      hits.length || dims.length ? '' : h('p', {}, all().length ? 'Eşleşen alan yok.' : 'Henüz yayımlanmış veri yok.'))
    if (focus) [...found.querySelectorAll('[data-k]')].find((x) => x.dataset.k === focus)?.focus()
  }

  const pane = (name, body) => {
    const toggle = h('button', { type: 'button', class: 'flip', 'aria-expanded': 'true', onclick: () => {
      const closed = el.classList.toggle('closed')
      toggle.setAttribute('aria-expanded', String(!closed))
      toggle.textContent = closed ? '«' : '»'
      toggle.setAttribute('aria-label', `${name} bölmesini ${closed ? 'aç' : 'daralt'}`)
    }, 'aria-label': `${name} bölmesini daralt` }, '»')
    const el = h('aside', { class: 'studio-side pane', 'aria-label': name }, h('header', {}, h('h3', {}, name), toggle), body)
    return el
  }

  // --- Üst çubuk, sayfalar ve kayıt -------------------------------------------------

  const title = h('input', { class: 'input studio-title', maxlength: 120, placeholder: 'Rapor adı', 'aria-label': 'Rapor adı', oninput: () => { state.title = title.value; commit('title') } })
  const chips = h('div', {}), tags = h('div', { class: 'tags' }), status = h('span', { class: 'delta' })
  const back = button('Geri al', undo, { title: 'Ctrl+Z' }), forth = button('Yinele', redo, { title: 'Ctrl+Y' })
  const saveButton = button('Kaydet', save, { kind: 'primary', title: 'Ctrl+S' })
  const bar = filterBar({ get: () => state.filters, set: setFilters, metrics: () => [...new Set(state.pages.flatMap((p) => p.cards).map(metricOf).filter(Boolean))] })

  function paintTop() {
    paintPeriod(chips, state, (time) => { Object.assign(state, time); commit() }, () => period)
    tags.replaceChildren(...(demo ? [demoTag()] : []))
    status.textContent = dirty() ? 'Kaydedilmemiş değişiklik var' : period ? periodText(period) : ''
    // button() tıklama bitince düğmeyi yeniden açar; kapalı görünüm sınıfla verilir.
    for (const [b, on] of [[back, past.length], [forth, future.length]]) { b.setAttribute('aria-disabled', String(!on)) }
  }
  function openPage(i) { at = i; sel = null; lastTag = null; paint() }
  const paintTabs = () => foot.replaceChildren(pageTabs(state.pages, at, openPage, h('button', { type: 'button', class: 'add', 'aria-label': 'Sayfa ekle', title: 'Sayfa ekle', onclick: () => {
    if (state.pages.length >= MAX_PAGES) return say(`Bir raporda en çok ${MAX_PAGES} sayfa olabilir.`)
    state.pages.push(newPage())
    at = state.pages.length - 1
    sel = null
    commit()
  } }, '+')))
  function paint(side = true) {
    paintTop()
    paintTabs()
    paintBoard()
    if (side) { bar.paint(); paintSide() }
    fetchMissing()
  }

  async function save() {
    if (!state.title.trim()) { say('Rapora bir ad verin.'); return title.focus() }
    if (!countCards()) return say('Kaydetmek için en az bir görsel ekleyin.')
    for (const [p, { cards }] of state.pages.entries()) {
      const i = cards.findIndex((c) => missing(c, metricOf(c)))
      if (i < 0) continue
      openPage(p)
      select({ list: 'cards', i }, true)
      return say(`Seçili görsel eksik: ${missing(cards[i], metricOf(cards[i]))}`)
    }
    try {
      const out = await api(id ? `${API}/${id}` : API, { method: id ? 'PUT' : 'POST', body: toServer(state) })
      drafts.clear()
      if (root.isConnected) go(`?id=${out.id}`)
    } catch (e) { say(e.message, 'bad') }
  }
  function leave() {
    if (dirty() && !confirm('Kaydedilmemiş değişiklikler silinsin mi?')) return
    drafts.clear()
    go(id ? `?id=${id}` : '')
  }

  async function start() {
    try {
      const [o, report, t] = await Promise.all([api(`${API}/options`), id ? api(`${API}/${id}`) : null, api(`${API}/templates`)])
      if (report && (!report.owned || !report.pages.length)) return go(`?id=${id}${report.owned ? '&duzenle=1' : ''}`)
      metrics = metricIndex(o)
      load = valueLoader(all())
      templates = t.items
      state = report ? fromServer(report) : { title: '', days: 90, range: null, calcs: [], filters: {}, version: 0, pages: [newPage()] }
      saved = JSON.stringify(state)
      const draft = drafts.read()
      if (draft?.pages) { state = draft; say('Kaydedilmemiş taslağınız geri yüklendi. Son kayda dönmek için Vazgeç’i seçin.', '') }
      state.calcs ??= []
      await useCalcs(state.calcs)
      now = JSON.stringify(state)
      title.value = state.title
      top.replaceChildren(title, chips, tags, status, h('div', { class: 'row' }, back, forth, button('Verileri yenile', recalc), button('Vazgeç', leave), saveButton))
      fields.replaceChildren(search, button('Yeni hesaplanan gösterge', () => openCalc()), button('Excel/CSV yükle', () => go('', '/dosyalarim')), found)
      root.replaceChildren(top, feedback, bar.el, h('div', { class: 'designer-grid' }, h('div', { class: 'designer-main' }, board, foot), pane('Görselleştirmeler', visuals), pane('Veri', fields)))
      paint()
    } catch (e) { root.replaceChildren(failure(e, start)) }
  }
  start()
  return root
}
