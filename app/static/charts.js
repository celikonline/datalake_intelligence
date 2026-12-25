// Bağımlılıksız SVG grafikleri (açık ve koyu zemin için). CSP gereği satır içi stil yok.
import { h } from './ui.js'

// Kategorik sıra renk körlüğü ayrımı için sabittir; varlık–renk eşlemesi dönemle değişmez.
export const SERIES = ['#0f62fe', '#009d9a', '#a56eff', '#b28600', '#ee5396', '#24a148', '#8a3ffc', '#eb6200']
// Yön renkleri serilerden ayrıdır: marka mavisi artı değer gibi okunmasın.
export const UP = '#009d9a', DOWN = '#fa4d56'
export const STATUS = { good: '#24a148', warning: '#f1c21b', critical: '#da1e28' }
export const MUTED = '#8d8d8d'
// Seri renkleri iki zeminde de doğrulanmıştır; yalnız ölçek uçları ve ara tonlar temaya göre değişir.
const seq = () => (window.theme.dark ? ['#001d6c', '#0043ce', '#4589ff', '#d0e2ff'] : ['#edf5ff', '#a6c8ff', '#4589ff', '#002d9c'])
const div = () => (window.theme.dark ? [DOWN, '#7d3a3f', '#393939', '#1c6664', UP] : [DOWN, '#ffb3b8', '#e0e0e0', '#a9d8d6', UP])

const nf = (o) => new Intl.NumberFormat('tr-TR', o)
const short = nf({ maximumFractionDigits: 1 })
const compact = { format: (v) => { const [d, u] = [[1e12, ' tn'], [1e9, ' mr'], [1e6, ' mn'], [1e3, ' bin']].find(([m]) => Math.abs(v) >= m * 0.9995) ?? [1, '']; return short.format(v / d) + u } }
const whole = nf({ maximumFractionDigits: 0 })
const one = nf({ minimumFractionDigits: 1, maximumFractionDigits: 1 })
const two = nf({ minimumFractionDigits: 2, maximumFractionDigits: 2 })
const signed = nf({ minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: 'exceptZero' })
export const fmt = {
  compact: (v) => compact.format(v),
  tl: (v) => '₺' + compact.format(v),
  usd: (v) => '$' + compact.format(v),
  flow: (v) => (v < 0 ? '−₺' : v > 0 ? '+₺' : '₺') + compact.format(Math.abs(v)),
  int: (v) => whole.format(v),
  pct: (v) => '%' + one.format(v),
  pct2: (v) => '%' + two.format(v),
  delta2: (v) => (v < 0 ? '−' : '') + '%' + two.format(Math.abs(v)),
  delta: (v) => (Math.abs(v) < 0.05 ? '' : v < 0 ? '−' : '+') + '%' + one.format(Math.abs(v)),
  num: (v) => one.format(v),
  signed: (v) => signed.format(v),
}
const DAY = new Intl.DateTimeFormat('tr-TR', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const FULL = new Intl.DateTimeFormat('tr-TR', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
const MONTH = new Intl.DateTimeFormat('tr-TR', { month: 'short', year: '2-digit', timeZone: 'UTC' })
export const dayLabel = (iso, bucket) => (bucket === 'month' ? MONTH : DAY).format(new Date(iso))
export const fullLabel = (iso, bucket) => (bucket === 'month' ? MONTH.format(new Date(iso)) : FULL.format(new Date(iso)) + (bucket === 'week' ? ' haftası' : ''))

let uid = 0
export function s(tag, props = {}, ...children) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag)
  for (const [k, v] of Object.entries(props)) if (v != null && v !== false) el.setAttribute(k, v)
  el.append(...children.flat(Infinity).filter((c) => c != null && c !== false))
  return el
}

// --- İpucu ------------------------------------------------------------------

let tipBox
function tip(e, title, rows = []) {
  tipBox ??= h('div', { class: 'viz-tip', role: 'status' })
  const host = document.fullscreenElement ?? document.body
  if (tipBox.parentNode !== host) host.append(tipBox)
  tipBox.replaceChildren(h('strong', {}, title), ...rows.map(([color, label, value]) => {
    const key = h('i', {})
    if (color) key.style.background = color
    return h('div', {}, key, h('span', {}, label), h('b', {}, value))
  }))
  tipBox.hidden = false
  const { offsetWidth: w, offsetHeight: ht } = tipBox
  tipBox.style.left = `${Math.max(8, e.clientX + 16 + w > innerWidth ? e.clientX - w - 16 : e.clientX + 16)}px`
  tipBox.style.top = `${Math.max(8, Math.min(e.clientY + 12, innerHeight - ht - 8))}px`
}
export const hideTip = () => { if (tipBox) tipBox.hidden = true }
const hover = (el, title, rows) => {
  el.addEventListener('pointermove', (e) => tip(e, title, rows))
  el.addEventListener('pointerleave', hideTip)
  el.classList.add('hot')
  return el
}

// --- Yardımcılar ------------------------------------------------------------

/** Genişliğe göre yeniden çizilen kapsayıcı. Giriş animasyonu yalnız ilk çizimde oynar. */
function plot(height, label, draw, least = height) {
  const el = h('div', { class: 'plot' })
  let last = 0, lastH = 0
  const paint = () => {
    const w = Math.round(el.clientWidth)
    // Tam ekran kartında çizim boş yüksekliği doldurur; yazılar en çok 1,5 kat büyür.
    // Tasarımcı tuvalinde (.fit) çizim, kutunun yüksekliğine uyar; least altına inmez.
    const full = el.closest('.card.zoomed'), fit = !full && el.closest('.fit')
    if (fit) el.style.minHeight = `${least}px`
    const room = full || fit ? el.clientHeight : 0
    if (!w || (Math.abs(w - last) < 2 && Math.abs(room - lastH) < 2)) return
    const zoom = full ? Math.max(1, Math.min(1.5, room / height, w / 640)) : 1
    const W = Math.round(w / zoom), H = full ? Math.max(height, Math.floor(room / zoom)) : fit ? Math.max(least, room) : height
    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': label, class: last ? '' : 'enter' })
    last = w
    lastH = room
    draw(svg, W, H)
    el.replaceChildren(svg)
  }
  new ResizeObserver(paint).observe(el)
  el.addEventListener('repaint', paint) // tam ekran geçişi
  el.addEventListener('recolor', () => { lastH = -9; paint() }) // tema değişti
  setTimeout(paint) // ilk çizim ekran karesini beklemez (arka plandaki sekme, yazdırma)
  el.style.minHeight = `${height}px`
  return el
}

const text = (x, y, value, props = {}) => s('text', { x, y, ...props }, value)
let ruler
const widthOf = (t, size = 12) => {
  ruler ??= document.createElement('canvas').getContext('2d')
  ruler.font = `600 ${size}px "IBM Plex Sans", "Segoe UI", system-ui, sans-serif`
  return ruler.measureText(t).width
}
const clip = (t, max, size) => {
  if (widthOf(t, size) <= max) return t
  while (t && widthOf(t + '…', size) > max) t = t.slice(0, -1)
  return t && t + '…'
}

function ticks(min, max, n = 4) {
  if (min === max) max = min + 1
  const raw = (max - min) / n
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].find((m) => m * mag >= raw) * mag
  const out = []
  for (let v = Math.floor(min / step) * step; v < max + step * 0.999; v += step) out.push(+v.toPrecision(12))
  return out
}

function mix(stops, t) {
  const x = Math.max(0, Math.min(1, t)) * (stops.length - 1)
  const i = Math.min(stops.length - 2, Math.floor(x))
  const at = (c, k) => parseInt(c.slice(1 + k * 2, 3 + k * 2), 16)
  return '#' + [0, 1, 2].map((k) => Math.round(at(stops[i], k) + (at(stops[i + 1], k) - at(stops[i], k)) * (x - i)).toString(16).padStart(2, '0')).join('')
}
const inkOn = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => (parseInt(hex.slice(i, i + 2), 16) / 255) ** 2.2)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.2 ? '#1a1a1c' : '#ffffff'
}
const column = (x, w, y0, y1) => `M${x},${y0}V${y1}H${x + w}V${y0}Z`

export function legend(items) {
  return h('div', { class: 'viz-legend' }, items.map(([label, color, onHover]) => {
    const key = h('i', {})
    key.style.background = color
    const el = h('span', {}, key, label)
    if (onHover) {
      el.addEventListener('pointerenter', () => onHover(true))
      el.addEventListener('pointerleave', () => onHover(false))
    }
    return el
  }))
}

// --- Zaman serisi -----------------------------------------------------------

/** kind: area (yığılmış) | line | column (yığılmış, negatif destekli). series: {label,color,values,dash}. grouped: sütunlar yan yana. */
export function timeChart({ xs, series, kind = 'line', format = fmt.int, axis = format, height = 260, bucket, label, glow, total, signColors, grouped }) {
  const nodes = []
  const stacked = kind !== 'line' && !grouped
  const n = xs.length
  const el = plot(height, label, (svg, W, H) => {
    const sums = xs.map((_, i) => series.reduce((a, x) => a + Math.max(0, x.values[i] ?? 0), 0))
    const all = series.flatMap((x) => x.values.filter((v) => v != null))
    const lo = Math.min(...(kind !== 'line' ? [0] : []), ...all), hi = Math.max(...(stacked ? sums : []), ...(kind !== 'line' ? [0] : []), ...all)
    const ys = ticks(lo, hi)
    const left = Math.max(...ys.map((v) => widthOf(axis(v)))) + 14
    const box = { l: left, r: W - 10, t: 12, b: H - 26 }
    const y = (v) => box.b - ((v - ys[0]) / (ys.at(-1) - ys[0])) * (box.b - box.t)
    const band = (box.r - box.l) / n
    const x = (i) => (kind === 'column' ? box.l + band * (i + 0.5) : n < 2 ? (box.l + box.r) / 2 : box.l + ((box.r - box.l) * i) / (n - 1))
    svg.append(...ys.map((v) => [s('line', { x1: box.l, x2: box.r, y1: y(v), y2: y(v), class: v === 0 ? 'base' : 'grid' }), text(box.l - 8, y(v) + 4, axis(v), { 'text-anchor': 'end', class: 'tick' })]).flat())
    const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor((box.r - box.l) / 78))))
    for (let i = 0; i < n; i += every) svg.append(text(x(i), H - 6, dayLabel(xs[i], bucket), { 'text-anchor': i === 0 && kind !== 'column' ? 'start' : x(i) > box.r - 24 ? 'end' : 'middle', class: 'tick' }))

    const base = xs.map(() => 0)
    nodes.length = 0
    series.forEach((item, k) => {
      const g = s('g', { class: 'series' })
      nodes.push(g)
      if (kind === 'column') {
        const many = grouped ? series.length : 1, w = Math.min(28, Math.max(1.5, (band * (grouped ? 0.84 : 1) - (band > 6 ? 3 : 1)) / many))
        const off = (k - (many - 1) / 2) * w * (grouped ? 1 : 0)
        item.values.forEach((v, i) => {
          if (!v) return
          const from = v > 0 && !grouped ? base[i] : 0, cx = x(i) + off
          if (v > 0) base[i] += v
          const top = grouped || !series.slice(k + 1).some((o) => o.values[i] > 0)
          const y0 = y(from) - (from ? 1 : 0), y1 = y(from + v) + (top ? 0 : 1)
          const bar = s('path', { d: top ? column(cx - w / 2, w - (grouped && w > 4 ? 1 : 0), y0, y1) : `M${cx - w / 2},${y0}V${Math.min(y0, y1)}H${cx + w / 2}V${y0}Z`, fill: signColors ? (v < 0 ? DOWN : UP) : item.color, class: 'grow' })
          bar.style.transformOrigin = `0 ${y(0)}px`
          bar.style.animationDelay = `${(i / n) * 350}ms`
          g.append(bar)
        })
      } else {
        const low = [...base]
        const pts = item.values.map((v, i) => (v == null ? null : [x(i), y(stacked ? (base[i] += v) : v)])).filter(Boolean)
        const line = 'M' + pts.map((p) => p.join(',')).join('L')
        if (stacked) {
          const id = `viz${++uid}`
          svg.append(s('defs', {}, s('linearGradient', { id, x1: 0, y1: 0, x2: 0, y2: 1 }, s('stop', { offset: 0, 'stop-color': item.color, 'stop-opacity': series.length > 1 ? 0.75 : 0.5 }), s('stop', { offset: 1, 'stop-color': item.color, 'stop-opacity': series.length > 1 ? 0.35 : 0.02 }))))
          g.append(s('path', { d: line + low.map((v, i) => `L${x(n - 1 - i)},${y(low[n - 1 - i])}`).join('') + 'Z', fill: `url(#${id})`, class: 'fade' }))
        }
        g.append(s('path', { d: line, fill: 'none', stroke: item.color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round', ...(item.dash ? { 'stroke-dasharray': '6 5', class: 'fade' } : { pathLength: 1, class: glow ? 'draw glow' : 'draw' }) }))
      }
      svg.append(g)
    })

    const guide = s('line', { y1: box.t, y2: box.b, class: 'guide', visibility: 'hidden' })
    const dots = kind === 'column' ? [] : series.map((o) => s('circle', { r: 4.5, fill: o.color, stroke: 'var(--surface)', 'stroke-width': 2, visibility: 'hidden' }))
    const hit = s('rect', { x: box.l, y: 0, width: Math.max(0, box.r - box.l), height: H, fill: 'transparent' })
    hit.addEventListener('pointermove', (e) => {
      const r = svg.getBoundingClientRect()
      const px = ((e.clientX - r.left) / r.width) * W
      const i = Math.max(0, Math.min(n - 1, kind === 'column' ? Math.floor((px - box.l) / band) : Math.round(((px - box.l) / (box.r - box.l)) * (n - 1))))
      guide.setAttribute('x1', x(i)); guide.setAttribute('x2', x(i)); guide.setAttribute('visibility', 'visible')
      let acc = 0
      series.forEach((o, k) => {
        const v = o.values[i]
        dots[k]?.setAttribute('visibility', v == null ? 'hidden' : 'visible')
        if (v == null || !dots[k]) return
        dots[k].setAttribute('cx', x(i)); dots[k].setAttribute('cy', y(stacked ? (acc += v) : v))
      })
      const rows = series.map((o) => [signColors ? null : o.color, o.label, o.values[i] == null ? '—' : format(o.values[i]), o.values[i] ?? -Infinity])
      if (kind === 'line') rows.sort((a, b) => b[3] - a[3])
      if (total && series.length > 1) rows.push([null, 'Toplam', format(series.reduce((a, o) => a + (o.values[i] ?? 0), 0))])
      tip(e, fullLabel(xs[i], bucket), rows)
    })
    hit.addEventListener('pointerleave', () => { hideTip(); [guide, ...dots].forEach((d) => d.setAttribute('visibility', 'hidden')) })
    svg.append(guide, ...dots, hit)
  }, 76)
  if (series.length < 2) return el
  const focus = (k) => (on) => nodes.forEach((g, i) => g.classList.toggle('dim', on && i !== k))
  return h('div', {}, el, legend(series.map((o, k) => [o.label, o.color, focus(k)])))
}

export function spark(values, color = SERIES[0]) {
  return plot(38, 'Eğilim', (svg, W, H) => {
    const lo = Math.min(...values), hi = Math.max(...values)
    const p = values.map((v, i) => `${(i / Math.max(1, values.length - 1)) * (W - 6) + 3},${H - 5 - ((v - lo) / (hi - lo || 1)) * (H - 10)}`)
    const id = `viz${++uid}`
    svg.append(s('defs', {}, s('linearGradient', { id, x1: 0, y1: 0, x2: 0, y2: 1 }, s('stop', { offset: 0, 'stop-color': color, 'stop-opacity': 0.4 }), s('stop', { offset: 1, 'stop-color': color, 'stop-opacity': 0 }))),
      s('path', { d: `M${p.join('L')}L${W - 3},${H}L3,${H}Z`, fill: `url(#${id})`, class: 'fade' }),
      s('path', { d: `M${p.join('L')}`, fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-linejoin': 'round', pathLength: 1, class: 'draw' }))
  })
}

// --- Akış (Sankey) ----------------------------------------------------------

/** rows: [{path:[a,b,c], value}]. Kurdele rengi ilk katmanı izler. heads: katman başlıkları. */
export function sankey({ rows, colors, heads, names = (v) => v, format = fmt.tl, height = 400, label }) {
  return plot(height, label, (svg, W, H) => {
    const total = rows.reduce((a, r) => a + r.value, 0)
    const depth = heads.length, nodeW = 12, gap = 12, top = 30
    const layers = heads.map((_, d) => {
      const m = new Map()
      for (const r of rows) m.set(r.path[d], (m.get(r.path[d]) ?? 0) + r.value)
      return [...m].sort((a, b) => b[1] - a[1])
    })
    const scale = (H - top - 8 - gap * (Math.max(...layers.map((l) => l.length)) - 1)) / total
    const pad = Math.min(130, Math.max(84, W * 0.2)), narrow = W < 520
    const xOf = (d) => 1 + (d * (W - pad - nodeW - 2)) / (depth - 1)
    const pos = layers.map((l) => {
      let y = top + (H - top - 8 - total * scale - gap * (l.length - 1)) / 2
      return new Map(l.map(([k, v]) => { const at = { y, h: v * scale, v, out: y, in: y }; y += v * scale + gap; return [k, at] }))
    })
    const order = (d, k) => layers[d].findIndex(([n]) => n === k)
    const ribbons = s('g', {}), front = s('g', {})
    for (let d = 0; d < depth - 1; d++) {
      const links = new Map()
      for (const r of rows) {
        const key = JSON.stringify([r.path[d], r.path[d + 1], r.path[0]])
        links.set(key, (links.get(key) ?? 0) + r.value)
      }
      const list = [...links].map(([k, v]) => [...JSON.parse(k), v])
      const byTarget = [...list].sort((a, b) => order(d + 1, a[1]) - order(d + 1, b[1]) || order(0, a[2]) - order(0, b[2]) || order(d, a[0]) - order(d, b[0]))
      const bySource = [...list].sort((a, b) => order(d, a[0]) - order(d, b[0]) || order(0, a[2]) - order(0, b[2]) || order(d + 1, a[1]) - order(d + 1, b[1]))
      const from = new Map(), to = new Map()
      for (const l of bySource) { const p = pos[d].get(l[0]); from.set(l, p.out); p.out += l[3] * scale }
      for (const l of byTarget) { const p = pos[d + 1].get(l[1]); to.set(l, p.in); p.in += l[3] * scale }
      for (const l of list) {
        const [a, b, root, v] = l
        const x0 = xOf(d) + nodeW, x1 = xOf(d + 1), mid = (x0 + x1) / 2, w = v * scale, y0 = from.get(l), y1 = to.get(l)
        ribbons.append(hover(s('path', {
          d: `M${x0},${y0}C${mid},${y0} ${mid},${y1} ${x1},${y1}V${y1 + w}C${mid},${y1 + w} ${mid},${y0 + w} ${x0},${y0 + w}Z`,
          fill: colors[root] ?? MUTED, class: 'ribbon fade',
        }), `${names(a)} → ${names(b)}`, [[colors[root] ?? MUTED, names(root), format(v)], [null, 'Toplam içinde', fmt.pct((100 * v) / total)]]))
      }
    }
    pos.forEach((layer, d) => {
      const last = d === depth - 1
      front.append(text(last ? xOf(d) + nodeW : xOf(d), 14, heads[d], { class: 'head', 'text-anchor': last ? 'end' : 'start' }))
      for (const [k, p] of layer) {
        front.append(hover(s('rect', { x: xOf(d), y: p.y, width: nodeW, height: Math.max(2, p.h), fill: d ? 'var(--node)' : colors[k] ?? MUTED }), names(k), [[null, heads[d], format(p.v)], [null, 'Pay', fmt.pct((100 * p.v) / total)]]))
        if (p.h < 9) continue
        const cy = p.y + p.h / 2
        front.append(text(xOf(d) + nodeW + 8, cy + (p.h > 30 ? -2 : 4), clip(names(k), last ? pad - 8 : xOf(1) - nodeW - 12, 12), { class: 'name halo' }))
        if (p.h > 30) front.append(text(xOf(d) + nodeW + 8, cy + 13, narrow ? fmt.pct((100 * p.v) / total) : `${format(p.v)} · ${fmt.pct((100 * p.v) / total)}`, { class: 'tick halo' }))
      }
    })
    svg.append(ribbons, front)
  })
}

// --- Ağaç haritası ----------------------------------------------------------

/** items: {label, note, value, change, title}. Alan = değer, renk = değişim (mavi +, kırmızı −).
 *  color ve rows verilirse renk ve ipucu satırları oradan gelir. */
export function treemap({ items, height = 340, format = fmt.tl, label }) {
  const span = Math.max(1, ...items.map((i) => Math.abs(i.change ?? 0)))
  const el = plot(height, label, (svg, W, H) => {
    const total = items.reduce((a, i) => a + i.value, 0)
    let rest = [...items].filter((i) => i.value > 0).sort((a, b) => b.value - a.value).map((i) => ({ ...i, area: (i.value / total) * W * H }))
    let [x, y, w, ht] = [0, 0, W, H], n = 0
    while (rest.length) {
      const side = Math.min(w, ht)
      const worst = (row) => { const a = row.reduce((t, i) => t + i.area, 0); return Math.max(...row.map((i) => Math.max((side * side * i.area) / (a * a), (a * a) / (side * side * i.area)))) }
      let k = 1
      while (k < rest.length && worst(rest.slice(0, k + 1)) <= worst(rest.slice(0, k))) k++
      const row = rest.slice(0, k), thick = row.reduce((t, i) => t + i.area, 0) / side
      let at = 0
      for (const i of row) {
        const len = i.area / thick
        const [tx, ty, tw, th] = w >= ht ? [x, y + at, thick, len] : [x + at, y, len, thick]
        at += len
        const fill = i.color ?? (i.change == null ? div()[2] : mix(div(), 0.5 + i.change / span / 2))
        const ink = inkOn(fill), size = Math.max(11, Math.min(22, tw / 5.5, th / 3))
        const cell = s('g', { class: 'pop' }, s('rect', { x: tx + 1, y: ty + 1, width: Math.max(0, tw - 2), height: Math.max(0, th - 2), fill }))
        cell.style.animationDelay = `${n++ * 30}ms`
        if (tw > 44 && th > 24) cell.append(text(tx + 10, ty + size + 7, clip(i.label, tw - 16, size), { fill: ink, 'font-size': size, class: 'strong' }))
        if (tw > 50 && th > size + 32 && i.change != null) cell.append(text(tx + 10, ty + size + 25, fmt.delta(i.change), { fill: ink, 'font-size': 12.5 }))
        if (tw > 80 && th > size + 58) cell.append(text(tx + 10, ty + th - 11, clip(i.note, tw - 18, 11), { fill: ink, 'font-size': 11, opacity: 0.85 }))
        svg.append(hover(cell, i.title, i.rows ?? [[null, 'Sektör', i.note], [null, 'Hacim', format(i.value)], [fill, 'Fiyat değişimi', i.change == null ? '—' : fmt.delta(i.change)]]))
      }
      if (w >= ht) { x += thick; w -= thick } else { y += thick; ht -= thick }
      rest = rest.slice(k)
    }
  }, 80)
  if (items.every((i) => i.color)) return el
  return h('div', {}, el, scaleKey(div, fmt.delta(-span), fmt.delta(span)))
}

function scaleKey(stops, from, to) {
  const bar = h('i', { class: 'ramp' })
  const fill = () => { bar.style.background = `linear-gradient(90deg, ${stops().join(',')})` }
  fill()
  bar.addEventListener('recolor', fill)
  return h('div', { class: 'viz-legend' }, h('span', {}, from, bar, to))
}

// --- Isı haritası -----------------------------------------------------------

/** value(r,c) → sayı|null. diverging: sıfır ortalı renk. */
export function heatmap({ rows, cols, value, format = fmt.int, diverging, label, cell: size = 34, unit = '' }) {
  const all = rows.flatMap((_, r) => cols.map((_, c) => value(r, c))).filter((v) => v != null)
  const max = Math.max(...all.map(Math.abs), 0) || 1
  const height = rows.length * size + 24
  const el = plot(height, label, (svg, W, H) => {
    const cell = (H - 24) / rows.length
    const left = Math.min(W * 0.34, Math.max(...rows.map((r) => widthOf(r, 12))) + 12)
    const cw = (W - left) / cols.length
    const step = Math.ceil(Math.max(...cols.map((c) => widthOf(c))) + 6 > cw ? (Math.max(...cols.map((c) => widthOf(c))) + 6) / cw : 1)
    cols.forEach((c, i) => i % step === 0 && svg.append(text(left + cw * (i + 0.5), 13, c, { 'text-anchor': 'middle', class: 'tick' })))
    rows.forEach((name, r) => {
      svg.append(text(0, 24 + cell * (r + 0.5) + 4, clip(name, left - 8, 12), { class: 'name' }))
      cols.forEach((c, i) => {
        const v = value(r, i)
        const fill = v == null ? 'var(--surface-2)' : diverging ? mix(div(), 0.5 + v / max / 2) : mix(seq(), v / max)
        const g = s('g', { class: 'pop' }, s('rect', { x: left + cw * i + 1, y: 24 + cell * r + 1, width: Math.max(0, cw - 2), height: cell - 2, fill }))
        g.style.animationDelay = `${(r + i) * 22}ms`
        const shown = v == null ? '' : format(v)
        if (widthOf(shown) + 6 < cw) g.append(text(left + cw * (i + 0.5), 24 + cell * (r + 0.5) + 4, shown, { 'text-anchor': 'middle', fill: inkOn(fill), 'font-size': 11, class: 'strong' }))
        svg.append(hover(g, `${name} · ${c}`, [[fill, unit || label, v == null ? 'Veri yok' : format(v)]]))
      })
    })
  })
  return h('div', {}, el, diverging ? scaleKey(div, format(-max), format(max)) : scaleKey(seq, format(0), format(max)))
}

// --- Halka, çubuk, gösterge, kabarcık ---------------------------------------

export function donut({ items, format = fmt.tl, center, caption, label }) {
  const total = items.reduce((a, i) => a + i.value, 0) || 1
  const size = 220, r = 82, circ = 2 * Math.PI * r
  let at = 0
  const svg = s('svg', { viewBox: `0 0 ${size} ${size}`, role: 'img', 'aria-label': label, class: 'enter' })
  for (const i of items) {
    const len = (i.value / total) * circ
    const arc = s('circle', { cx: size / 2, cy: size / 2, r, fill: 'none', stroke: i.color, 'stroke-width': 26, 'stroke-dasharray': `${Math.max(0.5, len - 3)} ${circ}`, 'stroke-dashoffset': -at, transform: `rotate(-90 ${size / 2} ${size / 2})`, class: 'fade arc' })
    svg.append(hover(arc, i.label, [[i.color, format(i.value), fmt.pct((100 * i.value) / total)]]))
    at += len
  }
  svg.append(text(size / 2, size / 2 + 2, center ?? format(total), { 'text-anchor': 'middle', class: 'center' }), text(size / 2, size / 2 + 22, caption, { 'text-anchor': 'middle', class: 'tick' }))
  return h('div', { class: 'donut' }, h('div', { class: 'ring' }, svg), h('ul', {}, items.map((i) => {
    const key = h('i', {})
    key.style.background = i.color
    return h('li', {}, key, h('span', {}, i.label), h('b', {}, fmt.pct((100 * i.value) / total)))
  })))
}

/** Yatay çubuk. signed: sıfır ortalı, mavi + / kırmızı −. */
export function hbars({ items, format = fmt.tl, signed: both, label, color = SERIES[0], unit = 'Değer' }) {
  return plot(items.length * 34 + 6, label, (svg, W, H) => {
    const row = Math.min(96, (H - 6) / items.length), thick = Math.min(36, row - 14), pad = (row - thick) / 2, mid = row / 2 + 5
    const names = Math.min(W * 0.32, Math.max(...items.map((i) => widthOf(i.label, 12.5))) + 14)
    const vals = Math.max(...items.map((i) => widthOf(format(i.value), 12))) + 10
    const max = Math.max(...items.map((i) => Math.abs(i.value))) || 1
    // Yalnız dolu yönlere yer ayrılır; iki yönde de ölçek aynıdır.
    const minus = both && items.some((i) => i.value < 0), plus = !minus || items.some((i) => i.value > 0)
    const room = (W - names - vals * (minus ? 2 : 1)) / (minus && plus ? 2 : 1)
    const x0 = names + (minus ? vals + room : 0)
    if (both) svg.append(s('line', { x1: x0, x2: x0, y1: 0, y2: items.length * row, class: 'base' }))
    items.forEach((i, k) => {
      const len = Math.max(2, (Math.abs(i.value) / max) * room), neg = both && i.value < 0, y = k * row + pad
      const d = `M${x0},${y}H${neg ? x0 - len : x0 + len}V${y + thick}H${x0}Z`
      const fill = i.color ?? (neg ? DOWN : both ? UP : color)
      const bar = s('path', { d, fill, class: 'wide' })
      bar.style.transformOrigin = `${x0}px 0`
      bar.style.animationDelay = `${k * 50}ms`
      svg.append(hover(s('g', {}, s('rect', { x: 0, y: k * row, width: W, height: row, fill: 'transparent' }),
        text(0, k * row + mid, clip(i.label, names - 10, 12.5), { class: 'name' }), bar,
        text(neg ? x0 - len - 6 : x0 + len + 6, k * row + mid, format(i.value), { 'text-anchor': neg ? 'end' : 'start', class: 'value' })), i.title ?? i.label, [[fill, unit, format(i.value)]]))
    })
  }, items.length * 24 + 6)
}

/** Dikey çubuk (kategori). signed: eksi değerler kırmızıdır. */
export function vbars({ items, format = fmt.int, label, unit = 'Değer', height = 280 }) {
  return plot(height, label, (svg, W, H) => {
    const all = items.map((i) => i.value), ys = ticks(Math.min(0, ...all), Math.max(0, ...all))
    const box = { l: Math.max(...ys.map((v) => widthOf(format(v)))) + 14, r: W - 6, t: 18, b: H - 24 }
    const y = (v) => box.b - ((v - ys[0]) / (ys.at(-1) - ys[0])) * (box.b - box.t)
    const band = (box.r - box.l) / items.length, w = Math.min(64, band * 0.68)
    svg.append(...ys.map((v) => [s('line', { x1: box.l, x2: box.r, y1: y(v), y2: y(v), class: v === 0 ? 'base' : 'grid' }), text(box.l - 8, y(v) + 4, format(v), { 'text-anchor': 'end', class: 'tick' })]).flat())
    items.forEach((i, k) => {
      const mid = box.l + band * (k + 0.5), fill = i.value < 0 ? DOWN : items.some((x) => x.value < 0) ? UP : SERIES[0], shown = format(i.value)
      const bar = s('path', { d: column(mid - w / 2, w, y(0), y(i.value)), fill, class: 'grow' })
      bar.style.transformOrigin = `0 ${y(0)}px`
      bar.style.animationDelay = `${k * 30}ms`
      svg.append(hover(s('g', {}, s('rect', { x: box.l + band * k, y: 0, width: band, height: H, fill: 'transparent' }), bar,
        widthOf(shown, 12) + 4 < band && text(mid, i.value < 0 ? y(i.value) + 14 : y(i.value) - 5, shown, { 'text-anchor': 'middle', class: 'value' }),
        text(mid, H - 6, clip(i.label, band - 6), { 'text-anchor': 'middle', class: 'tick' })), i.label, [[fill, unit, shown]]))
    })
  }, 110)
}

/** Yan yana çubuklar: her satırda birden çok gösterge veya dönem. items: {label, values}; series: {label, color}. */
export function groupBars({ items, series, format = fmt.int, label, vertical, height = 280 }) {
  const n = series.length, all = items.flatMap((i) => i.values.filter((v) => v != null))
  const tipRows = (i) => series.map((o, k) => [o.color, o.label, i.values[k] == null ? '—' : format(i.values[k])])
  const across = (svg, W, H) => {
    const row = Math.min(120, (H - 6) / items.length), thick = Math.min(22, (row - 10) / n), pad = (row - thick * n) / 2
    const names = Math.min(W * 0.32, Math.max(...items.map((i) => widthOf(i.label, 12.5))) + 14)
    const vals = Math.max(...all.map((v) => widthOf(format(v), 12))) + 10, lo = Math.min(0, ...all), hi = Math.max(0, ...all)
    const left = names + (lo < 0 ? vals : 0), scale = (W - left - vals) / (hi - lo || 1), x = (v) => left + (v - lo) * scale
    if (lo < 0) svg.append(s('line', { x1: x(0), x2: x(0), y1: 0, y2: items.length * row, class: 'base' }))
    items.forEach((i, r) => svg.append(hover(s('g', {}, s('rect', { x: 0, y: r * row, width: W, height: row, fill: 'transparent' }),
      text(0, r * row + row / 2 + 5, clip(i.label, names - 10, 12.5), { class: 'name' }),
      i.values.map((v, k) => {
        if (v == null) return null
        const y = r * row + pad + k * thick, end = v ? x(v) + (Math.abs(x(v) - x(0)) < 2 ? Math.sign(v) * 2 : 0) : x(0)
        return [s('path', { d: `M${x(0)},${y}H${end}V${y + thick - 1}H${x(0)}Z`, fill: series[k].color, class: 'fade' }),
          thick >= 11 && text(end + (v < 0 ? -6 : 6), y + thick / 2 + 4, format(v), { 'text-anchor': v < 0 ? 'end' : 'start', class: 'value' })]
      })), i.label, tipRows(i))))
  }
  const upright = (svg, W, H) => {
    const ys = ticks(Math.min(0, ...all), Math.max(0, ...all))
    const box = { l: Math.max(...ys.map((v) => widthOf(format(v)))) + 14, r: W - 6, t: 18, b: H - 24 }
    const y = (v) => box.b - ((v - ys[0]) / (ys.at(-1) - ys[0])) * (box.b - box.t)
    const band = (box.r - box.l) / items.length, w = Math.min(48, (band * 0.76) / n)
    svg.append(...ys.map((v) => [s('line', { x1: box.l, x2: box.r, y1: y(v), y2: y(v), class: v === 0 ? 'base' : 'grid' }), text(box.l - 8, y(v) + 4, format(v), { 'text-anchor': 'end', class: 'tick' })]).flat())
    items.forEach((i, r) => {
      const mid = box.l + band * (r + 0.5)
      svg.append(hover(s('g', {}, s('rect', { x: box.l + band * r, y: 0, width: band, height: H, fill: 'transparent' }),
        i.values.map((v, k) => {
          if (!v) return null
          const at = mid + (k - n / 2) * w
          return [s('path', { d: column(at, Math.max(1, w - 1), y(0), y(v)), fill: series[k].color, class: 'fade' }),
            widthOf(format(v), 12) + 4 < w && text(at + w / 2, v < 0 ? y(v) + 14 : y(v) - 5, format(v), { 'text-anchor': 'middle', class: 'value' })]
        }),
        text(mid, H - 6, clip(i.label, band - 6), { 'text-anchor': 'middle', class: 'tick' })), i.label, tipRows(i)))
    })
  }
  const least = vertical ? 76 : items.length * (14 * n + 10) + 6
  return h('div', {}, plot(vertical ? height : items.length * (18 * n + 14) + 6, label, vertical ? upright : across, least), legend(series.map((o) => [o.label, o.color])))
}

export function gauge({ value, label, note, color = SERIES[0] }) {
  const r = 70, len = Math.PI * r, v = Math.max(0, Math.min(100, value ?? 0))
  const d = `M20,90A${r},${r} 0 0 1 160,90`
  return h('div', { class: 'gauge' }, s('svg', { viewBox: '0 0 180 104', role: 'img', 'aria-label': `${label}: ${value == null ? 'veri yok' : fmt.pct(value)}`, class: 'enter' },
    s('path', { d, class: 'track' }),
    v > 0 && s('path', { d, fill: 'none', stroke: color, 'stroke-width': 14, 'stroke-dasharray': `${(v / 100) * len} ${len * 2}`, class: 'glow fade' }),
    text(90, 84, value == null ? '—' : fmt.pct(value), { 'text-anchor': 'middle', class: 'center' })), h('strong', {}, label), h('span', {}, note))
}

/** items: {label,x,y,size}. Tek renk; kimlik doğrudan etikettedir. */
export function bubbles({ items, xName, yName, sizeName, sizeFormat = fmt.tl, yFormat = fmt.delta, height = 320, label }) {
  return plot(height, label, (svg, W, H) => {
    const xt = ticks(0, Math.max(...items.map((i) => i.x)) * 1.12), yt = ticks(Math.min(0, ...items.map((i) => i.y)), Math.max(...items.map((i) => i.y)) * 1.12)
    const box = { l: 46, r: W - 14, t: 24, b: H - 44 }
    const x = (v) => box.l + 32 + (v / xt.at(-1)) * (box.r - box.l - 32), y = (v) => box.b - ((v - yt[0]) / (yt.at(-1) - yt[0])) * (box.b - box.t)
    const big = Math.max(...items.map((i) => i.size))
    svg.append(...yt.map((v) => [s('line', { x1: box.l, x2: box.r, y1: y(v), y2: y(v), class: v === 0 ? 'base' : 'grid' }), text(box.l - 8, y(v) + 4, '%' + whole.format(v), { 'text-anchor': 'end', class: 'tick' })]).flat(),
      ...xt.map((v) => text(x(v), box.b + 18, '%' + whole.format(v), { 'text-anchor': 'middle', class: 'tick' })),
      text(box.r, H - 6, `${xName} →`, { 'text-anchor': 'end', class: 'tick' }), text(0, 12, `↑ ${yName}`, { class: 'tick' }))
    const placed = []
    const marks = [...items].sort((a, b) => b.size - a.size).map((i) => ({ ...i, cx: x(i.x), cy: y(i.y), r: 7 + 23 * Math.sqrt(i.size / big) }))
    marks.forEach((i, k) => {
      const c = s('circle', { cx: i.cx, cy: i.cy, r: i.r, fill: SERIES[0], 'fill-opacity': 0.55, stroke: 'var(--brand-text)', 'stroke-width': 1.5, class: 'bubble' })
      c.style.transformOrigin = `${i.cx}px ${i.cy}px`
      c.style.animationDelay = `${k * 60}ms`
      svg.append(hover(c, i.label, [[null, yName, yFormat(i.y)], [null, xName, fmt.pct(i.x)], [null, sizeName, sizeFormat(i.size)]]))
    })
    // Etiketler çakışmayan ilk konuma yerleşir; yer yoksa ipucu ve tablo yeterlidir.
    for (const i of marks) {
      const w = widthOf(i.label), spots = [[i.cx + i.r + 5, i.cy + 4], [i.cx - i.r - 5 - w, i.cy + 4], [i.cx - w / 2, i.cy - i.r - 6], [i.cx - w / 2, i.cy + i.r + 14]]
      const spot = spots.find(([lx, ly]) => lx > box.l && lx + w < W && ly > 14 && ly < box.b
        && !placed.some((p) => lx < p[0] + p[2] + 4 && lx + w + 4 > p[0] && Math.abs(ly - p[1]) < 13)
        && !marks.some((m) => m !== i && lx < m.cx + m.r && lx + w > m.cx - m.r && ly - 10 < m.cy + m.r && ly > m.cy - m.r))
      if (!spot) continue
      placed.push([...spot, w])
      svg.append(text(...spot, i.label, { class: 'name halo' }))
    }
  })
}

/** Yoğunlaşma eğrisi: x ve y yüzde; eşit dağılım çizgisiyle birlikte. */
export function concentration({ points, xName, yName, label, height = 280 }) {
  return plot(height, label, (svg, W, H) => {
    const box = { l: 44, r: W - 12, t: 24, b: H - 40 }
    const x = (v) => box.l + (v / 100) * (box.r - box.l), y = (v) => box.b - (v / 100) * (box.b - box.t)
    const all = [{ x: 0, y: 0 }, ...points], line = 'M' + all.map((p) => `${x(p.x)},${y(p.y)}`).join('L'), id = `viz${++uid}`
    svg.append(s('defs', {}, s('linearGradient', { id, x1: 0, y1: 0, x2: 0, y2: 1 }, s('stop', { offset: 0, 'stop-color': SERIES[2], 'stop-opacity': 0.5 }), s('stop', { offset: 1, 'stop-color': SERIES[2], 'stop-opacity': 0.03 }))),
      ...[0, 25, 50, 75, 100].map((v) => [s('line', { x1: box.l, x2: box.r, y1: y(v), y2: y(v), class: v ? 'grid' : 'base' }), text(box.l - 8, y(v) + 4, `%${v}`, { 'text-anchor': 'end', class: 'tick' }), text(x(v), box.b + 17, `%${v}`, { 'text-anchor': v === 100 ? 'end' : 'middle', class: 'tick' })]).flat(),
      text(box.r, H - 4, `${xName} →`, { 'text-anchor': 'end', class: 'tick' }), text(0, 12, `↑ ${yName}`, { class: 'tick' }),
      s('line', { x1: x(0), y1: y(0), x2: x(100), y2: y(100), class: 'guide' }), text(x(70), y(62), 'Eşit dağılım', { class: 'tick halo' }),
      s('path', { d: `${line}L${x(100)},${y(0)}Z`, fill: `url(#${id})`, class: 'fade' }), s('path', { d: line, fill: 'none', stroke: SERIES[2], 'stroke-width': 2.5, pathLength: 1, class: 'draw glow' }))
    for (const p of points) {
      const mark = p.x === 20 && s('circle', { cx: x(p.x), cy: y(p.y), r: 5, fill: SERIES[2], stroke: 'var(--surface)', 'stroke-width': 2 })
      if (mark) svg.append(mark, text(x(p.x) + 12, y(p.y) + 18, `İlk %20 müşterinin hacim payı ${fmt.pct(p.y)}`, { class: 'name halo' }))
      svg.append(hover(s('rect', { x: x(p.x) - (box.r - box.l) / 40, y: box.t, width: (box.r - box.l) / 20, height: box.b - box.t, fill: 'transparent' }), `İlk %${p.x} müşteri`, [[SERIES[2], yName, fmt.pct(p.y)]]))
    }
  })
}
