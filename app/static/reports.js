// Görsel raporlar: /raporlar?r=<rapor>&d=<gün>
import { prefs } from './prefs.js'
import { api, button, empty, failure, h, loading, resultGrid, word } from './ui.js'
import { bubbles, concentration, donut, DOWN, fmt, fullLabel, gauge, hbars, heatmap, hideTip, s, sankey, SERIES, spark, STATUS, timeChart, treemap, UP } from './charts.js'

export const PERIODS = [[30, '30 gün'], [90, '90 gün'], [180, '6 ay'], [365, '1 yıl'], [0, 'Tümü']]
const FUND_TYPES = ['PARA_PIYASASI', 'HISSE', 'BORCLANMA', 'KIYMETLI_MADEN', 'DEGISKEN', 'KATILIM', 'SERBEST', 'FON_SEPETI']
export const ASSETS = ['HISSE', 'TAHVIL', 'REPO', 'EMTIA', 'BYF', 'VARANT', 'EUROBOND']
export const CHANNELS = ['D-Light', 'Algo / FIX', 'Şube', 'Web', 'Telefon']
const TOUCH = ['Mobil', 'Web', 'Çağrı Merkezi', 'Şube']
const SEGMENTS = { KURUMSAL: SERIES[0], OZEL: SERIES[1], STANDART: SERIES[2] }
export const LEVELS = [['DUSUK', STATUS.good], ['ORTA', STATUS.warning], ['YUKSEK', STATUS.critical]]
const WEEK = ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma']
const FIRST = { yonetim: 'Yönetici özeti' }

export const table = (d) => d.rows.map((r) => Object.fromEntries(d.columns.map((c, i) => [c.name, r[i]])))
export const uniq = (rows, key) => [...new Set(rows.map((r) => r[key]))]
export const sum = (rows, key) => rows.reduce((a, r) => a + (r[key] ?? 0), 0)
export const top = (rows, key) => rows.reduce((a, r) => (a == null || r[key] > a[key] ? r : a), null)
/** Bilinen varlıklar sabit renk alır; listede olmayanlar gri "Diğer" grubunda toplanır. */
const SIDES = { ALIS: UP, SATIS: DOWN }
export const colorOf = (list, k) => SIDES[k] ?? (list.includes(k) ? SERIES[list.indexOf(k)] : '#8d8d8d')
const known = (list, keys) => [...list.filter((k) => keys.includes(k)), ...keys.filter((k) => !list.includes(k))]
export function pivot(rows, x, by, value, list, fill = 0) {
  const xs = uniq(rows, x), at = new Map(rows.map((r) => [`${r[x]}|${r[by]}`, r[value]]))
  return { xs, series: known(list, uniq(rows, by)).map((k) => ({ label: word(k) ?? 'Belirsiz', color: colorOf(list, k), values: xs.map((d) => at.get(`${d}|${k}`) ?? fill) })) }
}

function countUp(el, value, format) {
  el.textContent = format(value)
  if (document.hidden || matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const from = performance.now()
  const step = (now) => {
    const t = Math.min(1, (now - from) / 900)
    el.textContent = format(value * (1 - (1 - t) ** 3))
    if (t < 1 && el.isConnected) requestAnimationFrame(step)
    else el.textContent = format(value)
  }
  requestAnimationFrame(step)
}

/** points: yüzde değerlerin farkı puan olarak gösterilir. up: artış iyi mi (null: nötr). */
export function change(value, prev, { points, up = true, ref = 'önceki döneme göre' } = {}) {
  if (value == null || prev == null || (!points && !prev)) return h('span', { class: 'delta' }, 'Karşılaştırma yok')
  const d = points ? value - prev : (100 * (value - prev)) / Math.abs(prev)
  const flat = Math.abs(d) < 0.05
  const tone = flat || up == null ? '' : d > 0 === up ? 'good' : 'bad'
  return h('span', { class: `delta ${tone}` }, `${flat ? '•' : d > 0 ? '▲' : '▼'} ${points ? `${fmt.signed(d)} puan` : fmt.delta(d)}`, h('small', {}, ` ${ref}`))
}

export function kpi(label, value, format, note, trend) {
  const b = h('b', {}, '—')
  if (value != null) countUp(b, value, format)
  return h('div', { class: 'kpi' }, h('span', {}, label), b, note, trend?.length > 1 && spark(trend))
}

/** Bulunduğu kartı tam ekran açıp kapatan düğme. Tarayıcı izin vermezse (iframe, iPhone) kart pencereyi kaplar. */
export function expand(title) {
  const icon = s('path', { fill: 'none', stroke: 'currentColor', 'stroke-width': 1.8, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })
  const el = h('button', { type: 'button', class: 'flip expand', onclick: () => toggle(!el.closest('.card').classList.contains('zoomed')) }, s('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, icon))
  const paint = (on) => {
    icon.setAttribute('d', on ? 'M6 2v4H2M10 2v4h4M6 14v-4H2M10 14v-4h4' : 'M2 6V2h4M14 6V2h-4M2 10v4h4M14 10v4h-4')
    el.title = on ? 'Tam ekrandan çık' : 'Tam ekran'
    el.setAttribute('aria-label', `${el.title}: ${title}`)
  }
  const repaint = (card) => card.querySelectorAll('.plot').forEach((p) => p.dispatchEvent(new Event('repaint')))
  const onKey = (e) => { if (e.key === 'Escape') toggle(false) }
  const toggle = (on) => {
    const card = el.closest('.card')
    hideTip()
    card.classList.toggle('zoomed', on)
    paint(on)
    repaint(card)
    if (on) {
      document.addEventListener('keydown', onKey)
      card.onfullscreenchange = () => { document.fullscreenElement === card ? repaint(card) : toggle(false) }
      card.requestFullscreen?.().catch(() => {})
    } else {
      document.removeEventListener('keydown', onKey)
      card.onfullscreenchange = null
      if (document.fullscreenElement === card) document.exitFullscreen()
      card.scrollIntoView({ block: 'nearest' })
    }
  }
  paint(false)
  return el
}
export const heroChart = (title, chart) => h('div', { class: 'hero-chart' }, expand(title), chart)

/** Grafik kartı; her grafiğin aynı veriden tablo görünümü vardır. */
export function card(size, title, note, data, draw) {
  const body = h('div', { class: 'card-body' })
  let asTable = false
  const show = () => body.replaceChildren(!data.rows.length ? empty('Bu dönemde kayıt yok', 'Daha uzun bir dönem seçin.') : asTable ? h('div', { class: 'card-table' }, resultGrid(data, title)) : draw(table(data)))
  const flip = h('button', { type: 'button', class: 'flip', 'aria-pressed': 'false', onclick: () => {
    asTable = !asTable
    hideTip()
    flip.setAttribute('aria-pressed', String(asTable))
    flip.textContent = asTable ? 'Grafik' : 'Tablo'
    show()
  } }, 'Tablo')
  show()
  return h('section', { class: `card ${size}` }, h('header', {}, h('div', {}, h('h3', {}, title), h('p', {}, note)), h('div', { class: 'card-tools' }, flip, expand(title))), body)
}

export const findings = (items) => h('section', { class: 'card findings' }, h('h3', {}, 'Öne çıkanlar'), h('ul', {}, items.filter(Boolean).map(([strong, rest]) => h('li', {}, h('strong', {}, strong), ' ', rest))))

// --- Rapor görünümleri: (veri, dönem) → düğümler -----------------------------

const VIEWS = {
  yonetim(d, { bucket, cmp }) {
    const k = table(d.kpi)[0], aum = table(d.aum), flow = table(d.akis), vol = table(d.hacim)
    const total = uniq(aum, 'valuation_date').map((x) => sum(aum.filter((r) => r.valuation_date === x), 'total_value'))
    const big = h('b', {}, '—')
    if (k.aum != null) countUp(big, k.aum, fmt.tl)
    const byChannel = uniq(flow, 'channel').map((c) => ({ c, v: sum(flow.filter((r) => r.channel === c), 'filled_volume') }))
    const lead = top(byChannel, 'v'), all = sum(byChannel, 'v')
    const corporate = sum(flow.filter((r) => r.segment === 'KURUMSAL'), 'filled_volume')
    const peak = top(vol, 'filled_volume')
    return [
      h('section', { class: 'card hero' }, h('div', {}, h('span', {}, 'Yönetilen toplam fon büyüklüğü'), big, change(k.aum, cmp(k.aum_prev)), h('p', {}, 'Dönem net para girişi ', h('strong', {}, k.net_flow == null ? '—' : fmt.flow(k.net_flow)))),
        total.length > 1 && heroChart('Toplam fon büyüklüğü eğilimi', timeChart({ xs: uniq(aum, 'valuation_date'), series: [{ label: 'Fon büyüklüğü', color: SERIES[0], values: total }], kind: 'line', glow: true, format: fmt.tl, height: 210, bucket, label: 'Toplam fon büyüklüğü eğilimi' }))),
      h('div', { class: 'kpis' },
        kpi('Gerçekleşen işlem hacmi', k.volume, fmt.tl, change(k.volume, cmp(k.volume_prev)), vol.map((r) => r.filled_volume)),
        kpi('İşlem yapan müşteri', k.traders, fmt.int, change(k.traders, cmp(k.traders_prev))),
        kpi('Fon yatırımcısı (fon bazında toplam)', k.investors, fmt.int, change(k.investors, cmp(k.investors_prev))),
        kpi('Emir gerçekleşme oranı', k.fill_rate, fmt.pct, change(k.fill_rate, cmp(k.fill_rate_prev), { points: true }))),
      card('full', 'İşlem hacmi nereden geliyor, nereye akıyor?', 'Segment → kanal → araç türü, gerçekleşen TRY hacmi', d.akis, (rows) => sankey({ rows: rows.map((r) => ({ path: [r.segment, r.channel, r.instrument_type], value: r.filled_volume })), colors: SEGMENTS, heads: ['Segment', 'Kanal', 'Araç türü'], names: word, label: 'Segment, kanal ve araç türü arasında işlem hacmi akışı' })),
      card('wide', 'Fon büyüklüğünün bileşimi', 'Fon türüne göre, TRY', d.aum, (rows) => timeChart({ ...pivot(rows, 'valuation_date', 'fund_type', 'total_value', FUND_TYPES), kind: 'area', total: true, format: fmt.tl, height: 300, bucket, label: 'Fon türüne göre büyüklük' })),
      findings([
        lead && [`${lead.c} ${fmt.pct((100 * lead.v) / all)} payla ilk sırada.`, 'En yüksek hacimli kanal.'],
        all > 0 && [`Kurumsal müşteriler ${fmt.pct((100 * corporate) / all)} paya sahip.`, `Toplam hacim ${fmt.tl(all)}.`],
        peak && [`En yoğun dönem ${fullLabel(peak.order_date, bucket)}.`, `${fmt.tl(peak.filled_volume)} işlem gerçekleşti.`],
        k.net_flow != null && [`Fonlara net ${k.net_flow < 0 ? 'çıkış' : 'giriş'} ${fmt.tl(Math.abs(k.net_flow))}.`, 'Piyasa getirisi hariç.'],
      ]),
    ]
  },

  araci(d, { bucket, cmp }) {
    const k = table(d.kpi)[0], heat = table(d.isi), tree = table(d.agac), net = table(d.net), hours = uniq(heat, 'order_hour').sort((a, b) => a - b)
    const at = new Map(heat.map((r) => [`${r.weekday}|${r.order_hour}`, r.order_count]))
    const busy = top(heat, 'order_count'), gain = top(tree.filter((r) => r.change_pct != null), 'change_pct')
    const buy = top(net, 'net_volume')
    return [
      h('div', { class: 'kpis' },
        kpi('Gerçekleşen hacim (TRY)', k.volume, fmt.tl, change(k.volume, cmp(k.volume_prev))),
        kpi('Eurobond hacmi (USD)', k.volume_usd, fmt.usd, change(k.volume_usd, cmp(k.volume_usd_prev))),
        kpi('Emir sayısı', k.orders, fmt.int, change(k.orders, cmp(k.orders_prev))),
        kpi('Ortanca işlem büyüklüğü', k.ticket, fmt.tl, change(k.ticket, cmp(k.ticket_prev), { up: null })),
        kpi('Gerçekleşme oranı', k.fill_rate, fmt.pct, change(k.fill_rate, cmp(k.fill_rate_prev), { points: true }))),
      card('wide', 'Pay piyasası ısı haritası', 'Kutu alanı işlem hacmi, renk dönem fiyat değişimi', d.agac, (rows) => treemap({ items: rows.map((r) => ({ label: r.symbol, title: r.instrument_name ?? r.symbol, note: r.sector ?? '—', value: r.filled_volume, change: r.change_pct })), label: 'Pay bazında hacim ve fiyat değişimi' })),
      findings([
        busy && [`En yoğun saat ${WEEK[busy.weekday - 1] ?? 'Hafta sonu'} ${busy.order_hour}:00.`, `${fmt.int(busy.order_count)} emir iletildi.`],
        gain && [`${gain.symbol} ${fmt.delta(gain.change_pct)} ile fiyatı en çok artan pay.`, `${gain.sector ?? ''} sektörü.`],
        buy?.net_volume > 0 && [`En güçlü net alım ${buy.symbol}.`, `${fmt.flow(buy.net_volume)} net alım.`],
      ]),
      card('wide', 'Alış ve satış hacmi', 'Gerçekleşen TRY işlemler', d.hacim, (rows) => timeChart({ ...pivot(rows, 'order_date', 'side', 'filled_volume', ['ALIS', 'SATIS']), kind: 'column', total: true, format: fmt.tl, bucket, label: 'Alış ve satış hacmi' })),
      card('third', 'Kanal dağılımı', 'Emir sayısına göre', d.kanal, (rows) => donut({ items: rows.map((r) => ({ label: r.channel ?? 'Belirsiz', value: r.order_count, color: colorOf(CHANNELS, r.channel) })), format: fmt.int, caption: 'emir', label: 'Kanala göre emir sayısı' })),
      card('half', 'Seans yoğunluğu', 'Gün ve saate göre emir sayısı', d.isi, () => heatmap({ rows: WEEK, cols: hours.map((x) => `${x}:00`), value: (r, c) => at.get(`${r + 1}|${hours[c]}`) ?? 0, cell: 46, unit: 'Emir', label: 'Gün ve saate göre emir yoğunluğu' })),
      card('half', 'Net alım / satım', 'Alış eksi satış, en büyük 10 araç', d.net, (rows) => hbars({ items: rows.map((r) => ({ label: r.symbol, title: r.instrument_name, value: r.net_volume })).sort((a, b) => b.value - a.value), signed: true, format: fmt.flow, unit: 'Net', label: 'Araç bazında net alım satım' })),
      card('full', 'Şube sıralaması', 'Hesabın bağlı olduğu şubeye göre gerçekleşen TRY hacmi', d.sube, (rows) => hbars({ items: rows.map((r) => ({ label: r.branch, value: r.filled_volume })), unit: 'Hacim', label: 'Şubeye göre işlem hacmi' })),
    ]
  },

  pys(d, { bucket, cmp }) {
    const k = table(d.kpi)[0], nav = table(d.endeks), score = table(d.karne), months = table(d.aylik)
    const codes = uniq(nav, 'fund_code').sort(), xs = uniq(nav, 'valuation_date')
    const nameOf = Object.fromEntries([...nav, ...months].map((r) => [r.fund_code, (r.fund_name ?? r.fund_code).replace(/^Demo /, '')]))
    const at = new Map(nav.map((r) => [`${r.valuation_date}|${r.fund_code}`, r.nav_per_share]))
    const ms = uniq(months, 'month').sort(), monthly = new Map(months.map((r) => [`${r.fund_code}|${r.month}`, r.return_pct])), funds = uniq(months, 'fund_code')
    const best = top(score, 'return_pct'), inflow = top(score, 'net_flow'), calm = top(score, 'max_drawdown_pct')
    const short = (name) => name.replace(/^Demo /, '')
    return [
      h('div', { class: 'kpis' },
        kpi('Toplam fon büyüklüğü', k.aum, fmt.tl, change(k.aum, cmp(k.aum_prev))),
        kpi('Net para girişi', k.net_flow, fmt.flow, change(k.net_flow, cmp(k.net_flow_prev))),
        kpi('Büyüklük ağırlıklı getiri', k.weighted_return, fmt.delta, h('span', { class: 'delta' }, 'dönem getirisi, yıllıklandırılmamış')),
        kpi('Yatırımcı (fon bazında toplam)', k.investors, fmt.int, change(k.investors, cmp(k.investors_prev)))),
      card('wide', 'Fon performans yarışı', 'Dönem başı = 100. Açıklamadaki fonun üzerine gelince öne çıkar', d.endeks, () => timeChart({ xs, bucket, height: 330, format: fmt.num, axis: fmt.int, label: 'Fonların endekslenmiş pay fiyatı', series: codes.slice(0, 8).map((c, i) => {
        const base = xs.map((x) => at.get(`${x}|${c}`)).find((v) => v != null)
        return { label: nameOf[c], color: SERIES[i], values: xs.map((x) => (at.has(`${x}|${c}`) ? (100 * at.get(`${x}|${c}`)) / base : null)) }
      }) })),
      findings([
        best && [`${short(best.fund_name)} ${fmt.delta(best.return_pct)} getiriyle önde.`, `Yıllık oynaklığı ${fmt.pct(best.volatility_pct)}.`],
        inflow?.net_flow > 0 && [`En yüksek para girişi: ${short(inflow.fund_name)}.`, `${fmt.flow(inflow.net_flow)} net giriş.`],
        calm && [`En sığ düşüş ${short(calm.fund_name)}.`, calm.max_drawdown_pct > -0.05 ? 'Dönem boyunca belirgin gerileme yok.' : `Zirveden en fazla ${fmt.pct(Math.abs(calm.max_drawdown_pct))} geriledi.`],
      ]),
      card('half', 'Risk – getiri konumu', 'Kabarcık büyüklüğü fon büyüklüğünü gösterir', d.karne, (rows) => bubbles({ items: rows.map((r) => ({ label: short(r.fund_name), x: r.volatility_pct ?? 0, y: r.return_pct ?? 0, size: r.total_value })), xName: 'Yıllık oynaklık', yName: 'Dönem getirisi', sizeName: 'Büyüklük', height: 340, label: 'Fonların risk ve getirisi' })),
      card('half', 'Varlık dağılımı', 'Son pozisyon tarihi, bütün fonlar', d.dagilim, (rows) => donut({ items: rows.map((r) => ({ label: word(r.instrument_type) ?? 'Belirsiz', value: r.market_value, color: colorOf(ASSETS, r.instrument_type) })), caption: 'piyasa değeri', label: 'Araç türüne göre portföy dağılımı' })),
      card('full', 'Aylık getiri haritası', 'Son 12 ay; dönem seçiminden bağımsız. İçinde bulunulan ay kısmidir', d.aylik, () => heatmap({ rows: funds.map((f) => nameOf[f]), cols: ms.map((m) => fullLabel(m, 'month')), value: (r, c) => monthly.get(`${funds[r]}|${ms[c]}`), diverging: true, format: fmt.delta, cell: 38, unit: 'Aylık getiri', label: 'Fon ve aya göre getiri' })),
      card('half', 'Net para akışı', 'Mavi giriş, kırmızı çıkış; getiri etkisi hariç', d.akis, (rows) => timeChart({ xs: rows.map((r) => r.valuation_date), series: [{ label: 'Net akış', values: rows.map((r) => r.net_flow) }], kind: 'column', signColors: true, format: fmt.flow, bucket, height: 300, label: 'Fonlara net para akışı' })),
      card('half', 'Zirveden en büyük düşüş', 'Dönem içindeki en derin gerileme', d.karne, (rows) => hbars({ items: rows.map((r) => ({ label: short(r.fund_name), value: r.max_drawdown_pct })).sort((a, b) => a.value - b.value), signed: true, format: fmt.delta, unit: 'En büyük düşüş', label: 'Fonlarda en büyük düşüş' })),
    ]
  },

  risk(d, { bucket, cmp }) {
    const k = table(d.kpi)[0], m = table(d.matris), rec = table(d.mutabakat), kyc = table(d.kyc)
    const types = uniq(m, 'event_type').sort((a, b) => sum(m.filter((r) => r.event_type === b), 'event_count') - sum(m.filter((r) => r.event_type === a), 'event_count'))
    const at = new Map(m.map((r) => [`${r.event_type}|${r.severity}`, r.event_count]))
    const byTime = pivot(table(d.trend), 'event_date', 'severity', 'event_count', LEVELS.map(([l]) => l))
    const levels = LEVELS.filter(([l]) => table(d.trend).some((r) => r.severity === l))
    const ages = ['0–12 ay', '12–18 ay', '18–24 ay', '24 ay üzeri', 'Tarih yok'], old = sum(kyc.filter((r) => ['24 ay üzeri', 'Tarih yok'].includes(r.kyc_age)), 'customer_count')
    return [
      h('section', { class: 'card gauges' }, expand('Uyum göstergeleri'),
        gauge({ value: k.match_rate, label: 'Takas mutabakatı', note: 'emirle birebir uyuşan işlem', color: SERIES[2] }),
        gauge({ value: k.closed_rate, label: 'Kapatılan risk olayı', note: 'dönemde açılanlar içinde', color: SERIES[3] }),
        gauge({ value: k.kyc_rate, label: 'Güncel KYC', note: 'son 24 ayda yenilenen müşteri', color: SERIES[6] })),
      h('div', { class: 'kpis' },
        kpi('Açık risk olayı', k.open_events, fmt.int, h('span', { class: 'delta' }, 'bugün itibarıyla')),
        kpi('Açık ve yüksek önemli', k.open_high, fmt.int, h('span', { class: `delta ${k.open_high ? 'bad' : ''}` }, k.open_high ? '! öncelikli inceleme' : 'yok')),
        kpi('Dönemde açılan olay', k.events, fmt.int, change(k.events, cmp(k.events_prev), { up: false })),
        kpi('KYC’si 24 ayı aşan müşteri', old, fmt.int, h('span', { class: 'delta' }, 'yenileme bekliyor'))),
      card('wide', 'Risk olaylarının seyri', 'Önem derecesine göre açılan olay', d.trend, () => timeChart({ xs: byTime.xs, series: byTime.series.map((o, i) => ({ ...o, color: levels[i]?.[1] ?? o.color })), kind: 'column', total: true, bucket, label: 'Zaman içinde risk olayları' })),
      findings([
        types.length && [`En sık olay: ${word(types[0])}.`, `${fmt.int(sum(m.filter((r) => r.event_type === types[0]), 'event_count'))} kez görüldü.`],
        [`${fmt.int(sum(rec, 'order_count'))} mutabakat istisnası var.`, 'Eksik hareket veya tutar farkı.'],
        old > 0 && [`${fmt.int(old)} müşterinin KYC’si yenilenmeli.`, '24 aydan eski veya tarihi yok.'],
      ]),
      card('half', 'Risk matrisi', 'Olay türü ve önem derecesi', d.matris, () => heatmap({ rows: types.map(word), cols: LEVELS.map(([l]) => word(l)), value: (r, c) => at.get(`${types[r]}|${LEVELS[c][0]}`) ?? 0, cell: 50, unit: 'Olay', label: 'Olay türü ve önem derecesi' })),
      card('half', 'KYC güncelliği', 'Aktif müşteriler, son KYC tarihine göre', d.kyc, (rows) => hbars({ items: ages.map((a) => rows.find((r) => r.kyc_age === a)).filter(Boolean).map((r) => ({ label: r.kyc_age, value: r.customer_count })), color: SERIES[6], format: fmt.int, unit: 'Müşteri', label: 'KYC yaşına göre müşteri' })),
      card('full', 'Mutabakat istisnaları', 'Emir – takas karşılaştırması', d.mutabakat, (rows) => timeChart({ ...pivot(rows, 'order_date', 'reconciliation_status', 'order_count', ['EKSIK', 'FARK']), kind: 'column', total: true, bucket, height: 220, label: 'Zaman içinde mutabakat istisnası' })),
    ]
  },

  musteri(d, { bucket, cmp }) {
    const k = table(d.kpi)[0], seg = table(d.segment), curve = table(d.pareto), touch = table(d.temas)
    const acts = uniq(touch, 'activity_type'), at = new Map(touch.map((r) => [`${r.activity_type}|${r.channel}`, r.activity_count]))
    const p20 = curve.find((r) => r.customer_pct === 20), segs = Object.keys(SEGMENTS).filter((x) => seg.some((r) => r.segment === x)), risks = LEVELS.map(([l]) => l)
    const count = new Map(seg.map((r) => [`${r.segment}|${r.risk_profile}`, r.customer_count])), v = table(d.hacim)
    const lead = v[0], lost = top(touch.filter((r) => r.activity_type === 'SIKAYET'), 'activity_count')
    return [
      h('div', { class: 'kpis' },
        kpi('Aktif müşteri', k.customers, fmt.int, h('span', { class: 'delta' }, 'bugün itibarıyla')),
        kpi('İşlem yapan müşteri', k.traders, fmt.int, change(k.traders, cmp(k.traders_prev))),
        kpi('Müşteri teması', k.contacts, fmt.int, change(k.contacts, cmp(k.contacts_prev), { up: null })),
        kpi('Dijital temas payı', k.digital_rate, fmt.pct, change(k.digital_rate, cmp(k.digital_rate_prev), { points: true })),
        kpi('Şikâyet oranı', k.complaint_rate, fmt.pct, change(k.complaint_rate, cmp(k.complaint_rate_prev), { points: true, up: false }))),
      card('wide', 'Hacim yoğunlaşması', 'Müşteriler hacme göre sıralı, birikimli pay', d.pareto, (rows) => concentration({ points: rows.map((r) => ({ x: r.customer_pct, y: r.volume_pct })), xName: 'Müşteri oranı', yName: 'Hacim payı', height: 320, label: 'Müşteri ve hacim yoğunlaşması' })),
      findings([
        p20 && [`En büyük %20 müşterinin hacim payı ${fmt.pct(p20.volume_pct)}.`, 'Hacim az sayıda müşteride yoğunlaşıyor.'],
        lead && [`${word(lead.segment)} segmenti ${fmt.pct((100 * lead.filled_volume) / sum(v, 'filled_volume'))} hacim payıyla önde.`, `${fmt.tl(lead.filled_volume)} işlem.`],
        lost && [`Şikâyet en çok ${lost.channel} kanalında.`, `${fmt.int(lost.activity_count)} kayıt.`],
      ]),
      card('wide', 'Kanal bazında müşteri teması', 'Giriş, talep, arama ve şikâyet kayıtları', d.kanal, (rows) => timeChart({ ...pivot(rows, 'activity_date', 'channel', 'activity_count', TOUCH), kind: 'area', total: true, bucket, height: 290, label: 'Kanala göre temas' })),
      card('third', 'Segment hacim payı', 'Gerçekleşen TRY hacmi', d.hacim, (rows) => donut({ items: rows.map((r) => ({ label: word(r.segment), value: r.filled_volume, color: SEGMENTS[r.segment] ?? '#8d8d8d' })), caption: 'hacim', label: 'Segmente göre hacim' })),
      card('half', 'Segment ve risk profili', 'Aktif müşteri sayısı', d.segment, () => heatmap({ rows: segs.map(word), cols: risks.map(word), value: (r, c) => count.get(`${segs[r]}|${risks[c]}`) ?? 0, cell: 62, unit: 'Müşteri', label: 'Segment ve risk profili' })),
      card('half', 'Temas nedeni ve kanal', 'Dönemdeki kayıt sayısı', d.temas, () => heatmap({ rows: acts.map(word), cols: TOUCH, value: (r, c) => at.get(`${acts[r]}|${TOUCH[c]}`) ?? 0, cell: 46, unit: 'Temas', label: 'Temas nedeni ve kanal' })),
    ]
  },
}

/** Rapor ve BI ekranlarının ortak kabuğu. name verilmezse raporlar arasında geçiş sunulur. */
export function screen({ base = 'reports', name, views = VIEWS, ranged = true } = {}) {
  const url = new URLSearchParams(location.search)
  const days = PERIODS.some(([d]) => String(d) === url.get('d')) ? +url.get('d') : ranged ? prefs.days : 90
  const state = { r: name ?? (views[url.get('r')] ? url.get('r') : 'yonetim'), d: days, k: url.get('k') ?? '' }
  const nav = h('div', { class: 'report-nav' }), body = h('div', { class: 'report-body' }), root = h('div', { class: 'report' }, nav, body)
  let turn = 0, items = name ? [] : Object.entries(FIRST).map(([key, label]) => ({ name: key, label })), options = []

  const pick = (patch) => {
    Object.assign(state, patch)
    const q = new URLSearchParams({ ...(!name && { r: state.r }), ...(ranged && { d: state.d }), ...(state.k && { k: state.k }) })
    history.replaceState(null, '', location.pathname + (String(q) ? `?${q}` : ''))
    return load()
  }
  const chip = (on, label, go) => h('button', { type: 'button', 'aria-pressed': String(on), onclick: go }, label)
  const controls = () => nav.replaceChildren(...[
    items.length > 0 && h('div', { class: 'chips', role: 'group', 'aria-label': 'Rapor' }, items.map((i) => chip(i.name === state.r, i.label, () => pick({ r: i.name })))),
    options.length > 0 && h('select', { class: 'input compact picker', 'aria-label': 'Kayıt seçin', onchange: (e) => pick({ k: e.target.value }) }, options.map((o) => h('option', { value: o.value, selected: o.value === state.k }, o.label))),
    ranged && h('div', { class: 'chips small', role: 'group', 'aria-label': 'Dönem' }, PERIODS.map(([d, label]) => chip(d === state.d, label, () => pick({ d })))),
    h('div', { class: 'row' }, button('Sunum', () => (document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen())), button('Yazdır / PDF', () => print())),
  ].filter(Boolean))

  async function load() {
    const mine = ++turn
    hideTip()
    controls()
    body.setAttribute('aria-busy', 'true')
    if (!body.firstChild) body.replaceChildren(loading())
    try {
      const out = await api(`/${base}/${state.r}?${new URLSearchParams({ days: state.d, ...(state.k && { key: state.k }) })}`)
      if (mine !== turn) return
      if (out.options?.length) {
        options = out.options
        state.k = out.key
        controls()
      }
      const p = out.period, demo = out.sources.some((x) => x.mode === 'demo'), slices = ranged && p && p.bucket !== 'day'
      body.replaceChildren(
        h('div', { class: 'report-title' }, h('div', {}, h('h2', {}, out.label), h('p', {}, out.subtitle)),
          h('div', { class: 'tags' }, p && h('span', {}, ranged ? `${fullLabel(p.start)} – ${fullLabel(p.end)}` : `${fullLabel(p.end)} itibarıyla`), slices && h('span', { title: 'Dönemin ilk ve son dilimi eksik gün içerebilir' }, p.bucket === 'week' ? 'Haftalık dilimler · uçlar kısmi' : 'Aylık dilimler · uçlar kısmi'), base === 'reports' && out.sources.map((x) => h('span', {}, x.label)), demo && h('span', { class: 'demo' }, 'Sentetik demo verisi'))),
        p ? h('div', { class: 'cards-grid' }, views[state.r](out.data, { bucket: p.bucket, cmp: (v) => (p.comparable ? v : null) })) : empty('Henüz veri yok', out.message ?? 'İlk aktarım tamamlanınca raporlar burada görünür.'))
    } catch (e) {
      if (mine === turn) body.replaceChildren(failure(e, load))
    }
    if (mine === turn) body.removeAttribute('aria-busy')
  }
  if (!name) api('/reports').then((d) => { items = d.items.filter((i) => views[i.name]); controls() }).catch(() => {})
  load()
  return root
}

export const report = (name) => () => screen({ name })
