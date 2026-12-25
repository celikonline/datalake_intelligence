// BI ekranları: /api/v1/bi/<ekran>. Veri şimdilik sentetiktir (app/bi.py).
import { grid, h, num, pill, word } from './ui.js'
import { bubbles, donut, fmt, fullLabel, gauge, hbars, heatmap, sankey, SERIES, STATUS, timeChart } from './charts.js'
import { ASSETS, card, change, CHANNELS, colorOf, expand, findings, heroChart, kpi, LEVELS, pivot, screen, sum, table, top, uniq } from './reports.js'

const LINES = ['Fon yönetim ücreti', 'Aracılık komisyonu', 'Kredi faiz geliri', 'Kurumsal finansman', 'Saklama ve diğer']
const STATES = [['NORMAL', STATUS.good], ['UYARI', STATUS.warning], ['ASIM', STATUS.critical]]
const note = (text, tone = '') => h('span', { class: `delta ${tone}` }, text)
const date = (iso) => (iso ? iso.split('-').reverse().join('.') : '—')
const rateColor = (v) => (v >= 100 ? STATUS.good : v >= 85 ? STATUS.warning : STATUS.critical)
const customer = (no) => (no ? h('a', { href: `/musteri-360?k=${no}`, 'data-nav': true }, no) : '—')

/** Grafiği olmayan, doğrudan liste gösteren kart. */
const list = (size, title, text, columns, rows, ...before) => h('section', { class: `card ${size}` },
  h('header', {}, h('div', {}, h('h3', {}, title), h('p', {}, text)), expand(title)), before, h('div', { class: 'card-table' }, grid(columns, rows, title)))

/** Kullanım oranı çubuğu: 85 üzeri sarı, 100 üzeri kırmızı. */
function usage(value) {
  const bar = h('i', {}), box = h('div', { class: 'usage' }, h('div', {}, bar), h('b', {}, fmt.pct(value)))
  bar.style.width = `${Math.min(100, value)}%`
  bar.style.background = value > 100 ? STATUS.critical : value >= 85 ? STATUS.warning : STATUS.good
  return box
}

const VIEWS = {
  gelir(d, { bucket, cmp }) {
    const k = table(d.kpi)[0], budget = table(d.butce), diff = table(d.degisim)
    const best = top(budget, 'budget_rate'), low = budget.reduce((a, r) => (r.budget_rate < a.budget_rate ? r : a)), lead = top(budget, 'revenue')
    return [
      h('div', { class: 'kpis' },
        kpi('Toplam gelir', k.revenue, fmt.tl, change(k.revenue, cmp(k.revenue_prev))),
        kpi('Faaliyet kârı', k.profit, fmt.tl, change(k.profit, cmp(k.profit_prev))),
        kpi('Gider / gelir oranı', k.cost_income, fmt.pct, change(k.cost_income, cmp(k.cost_income_prev), { points: true, up: false })),
        kpi('Bütçe gerçekleşmesi', k.budget_rate, fmt.pct, note(Math.abs(k.budget_rate - 100) < 0.5 ? 'bütçeyle uyumlu' : k.budget_rate > 100 ? 'bütçenin üzerinde' : 'bütçenin altında', k.budget_rate > 99.5 ? 'good' : 'bad')),
        kpi('Fon ücret marjı', k.fee_yield, fmt.pct2, note('yıllık, ortalama fon büyüklüğüne göre'))),
      card('full', 'Gelir nereden geliyor, ne kadarı kâra dönüşüyor?', 'Gelir türü → müşteri segmenti → gider ve faaliyet kârı', d.akis, (rows) => sankey({ rows: rows.map((r) => ({ path: [r.line, r.segment, r.result], value: r.revenue })), colors: Object.fromEntries(LINES.map((l, i) => [l, SERIES[i]])), heads: ['Gelir türü', 'Segment', 'Sonuç'], names: word, label: 'Gelir türü, segment ve kâr akışı' })),
      card('wide', 'Gelirin seyri', 'TRY; komisyon ve kurumsal finansman, demo emirlerinden bağımsız örnek tutarlardır', d.seyir, (rows) => timeChart({ ...pivot(rows, 'period', 'line', 'revenue', LINES), kind: 'column', total: true, format: fmt.tl, height: 300, bucket, label: 'Gelir türüne göre gelir' })),
      findings([
        [`${lead.line} gelirin ${fmt.pct((100 * lead.revenue) / k.revenue)} kadarını oluşturuyor.`, `${fmt.tl(lead.revenue)} gelir.`],
        [`${best.line} bütçenin ${fmt.pct(best.budget_rate)} düzeyinde.`, 'En yüksek gerçekleşme.'],
        low.budget_rate < 100 && [`${low.line} bütçenin gerisinde.`, `Açık ${fmt.tl(low.budget - low.revenue)}.`],
      ]),
      card('half', 'Bütçe gerçekleşmesi', 'Yeşil hedefte, sarı %85 üzeri, kırmızı altında', d.butce, (rows) => hbars({ items: rows.map((r) => ({ label: r.line, value: r.budget_rate, color: rateColor(r.budget_rate) })), format: fmt.pct, unit: 'Gerçekleşme', label: 'Gelir türüne göre bütçe gerçekleşmesi' })),
      diff.length
        ? card('half', 'Önceki döneme göre değişim', 'Gelir türü bazında artış ve azalış', d.degisim, (rows) => hbars({ items: rows.map((r) => ({ label: r.line, value: r.revenue_change })).sort((a, b) => b.value - a.value), signed: true, format: fmt.flow, unit: 'Değişim', label: 'Gelir değişimi' }))
        : card('half', 'Faaliyet kâr marjı', 'Doğrudan giderler düşüldükten sonra', d.butce, (rows) => hbars({ items: rows.map((r) => ({ label: r.line, value: r.margin_pct })), format: fmt.pct, unit: 'Marj', label: 'Gelir türüne göre marj' })),
    ]
  },

  sube(d, { cmp }) {
    const k = table(d.kpi)[0], b = table(d.sube), a = table(d.temsilci), m = table(d.aylik)
    const best = top(b, 'target_rate'), low = b.reduce((x, r) => (r.target_rate < x.target_rate ? r : x)), digital = top(b, 'digital_rate')
    const names = uniq(m, 'branch'), months = uniq(m, 'month'), at = new Map(m.map((r) => [`${r.branch}|${r.month}`, r.filled_volume]))
    return [
      h('div', { class: 'kpis' },
        kpi('İşlem hacmi', k.volume, fmt.tl, change(k.volume, cmp(k.volume_prev))),
        kpi('Hedef gerçekleşme', k.target_rate, fmt.pct, note(`${k.on_target} / ${k.branches} şube hedefte`, k.target_rate >= 100 ? 'good' : '')),
        kpi('TRY işlemi gerçekleşen müşteri', k.active, fmt.int, change(k.active, cmp(k.active_prev))),
        kpi('Temsilci başına hacim', k.per_advisor, fmt.tl, note(`${a.length} temsilci`))),
      card('wide', 'Şube hedef gerçekleşmesi', 'İşlem hacmi hedefi; yeşil hedefte, sarı %85 üzeri, kırmızı altında', d.sube, (rows) => hbars({ items: rows.map((r) => ({ label: r.branch, value: r.target_rate, color: rateColor(r.target_rate) })).sort((x, y) => y.value - x.value), format: fmt.pct, unit: 'Gerçekleşme', label: 'Şubeye göre hedef gerçekleşme' })),
      findings([
        [`${best.branch} ${fmt.pct(best.target_rate)} gerçekleşmeyle önde.`, `${fmt.tl(best.filled_volume)} işlem hacmi.`],
        low.target_rate < 100 && [`${low.branch} hedefin en gerisinde.`, `Hedefe ${fmt.tl(low.target_volume - low.filled_volume)} kaldı.`],
        [`Dijital pay en yüksek ${digital.branch} şubesinde.`, `Emirlerin ${fmt.pct(digital.digital_rate)} kadarı mobil ve web’den.`],
      ]),
      card('half', 'Dijitalleşme ve hedef', 'Kabarcık büyüklüğü işlem hacmini gösterir', d.sube, (rows) => bubbles({ items: rows.map((r) => ({ label: r.branch, x: r.digital_rate, y: r.target_rate, size: r.filled_volume })), xName: 'Dijital emir payı', yName: 'Hedef gerçekleşme', sizeName: 'Hacim', yFormat: fmt.pct, height: 330, label: 'Şubelerin dijital payı ve hedef gerçekleşmesi' })),
      card('half', 'Şube ve ay', 'Son 12 ay, işlem hacmi (mn TRY); dönem seçiminden bağımsız', d.aylik, () => heatmap({ rows: names, cols: months.map((x) => fullLabel(x, 'month')), value: (r, c) => (at.get(`${names[r]}|${months[c]}`) ?? 0) / 1e6, format: fmt.num, cell: 38, unit: 'Hacim (mn TRY)', label: 'Şube ve aya göre hacim' })),
      list('full', 'Temsilci karnesi', 'Hacme göre sıralı', [
        { key: 'advisor', label: 'Temsilci' }, { key: 'customer_count', label: 'Müşteri', num: true }, { key: 'active_count', label: 'İşlem yapan', num: true }, { key: 'order_count', label: 'Emir', num: true },
        { label: 'Hacim', num: true, render: (r) => fmt.tl(r.filled_volume) }, { label: 'Hedef', num: true, render: (r) => fmt.tl(r.target_volume) }, { label: 'Hedef gerçekleşme', num: true, render: (r) => fmt.pct(r.target_rate) }, { label: 'Dijital pay', num: true, render: (r) => fmt.pct(r.digital_rate) },
      ], a),
    ]
  },

  kredi(d) {
    const k = table(d.kpi)[0], stress = table(d.stres), shock = stress.find((r) => r.shock.includes('15')), first = table(d.teminat)[0]
    return [
      h('div', { class: 'kpis' },
        kpi('Kredi bakiyesi', k.loan, fmt.tl, change(k.loan, k.loan_prev, { up: null, ref: 'bir ay öncesine göre' })),
        kpi('Teminat değeri', k.collateral, fmt.tl, note(`${k.borrowers} kredili müşteri`)),
        kpi('Ortalama özkaynak oranı', k.equity_ratio, fmt.pct, note('sürdürme eşiği %35')),
        kpi('Teminat çağrısı', k.calls, fmt.int, note(`${fmt.tl(k.call_amount)} tamamlama tutarı`, k.calls ? 'bad' : 'good')),
        kpi('Yakın izleme', k.watch, fmt.int, note('özkaynak oranı %35–42'))),
      card('wide', 'Piyasa düşerse kaç müşteri çağrıya düşer?', 'Pay endeksi şoku, kıymetlerin betasıyla teminata yansıtılır', d.stres, (rows) => hbars({ items: rows.map((r, i) => ({ label: r.shock, value: r.call_count, color: i ? SERIES[1] : SERIES[0], title: `${r.shock}: ${fmt.tl(r.margin_call)} tamamlama` })), format: fmt.int, unit: 'Teminat çağrısı', label: 'Şok senaryolarında teminat çağrısı sayısı' })),
      findings([
        k.calls ? [`Bugün ${fmt.int(k.calls)} müşteri sürdürme eşiğinin altında.`, `Tamamlanması gereken ${fmt.tl(k.call_amount)}.`] : ['Bugün teminat çağrısı yok.', `Yakın izlemede ${fmt.int(k.watch)} müşteri var.`],
        shock && [`Endeks %15 düşerse çağrı ${fmt.int(shock.call_count)} müşteriye çıkar.`, `Tamamlama ihtiyacı ${fmt.tl(shock.margin_call)}.`],
        [`En büyük 10 kredi, bakiyenin ${fmt.pct(k.top10)} kadarı.`, first && `Teminatta ilk sırada ${first.symbol} var.`],
      ]),
      card('half', 'Kredi bakiyesi', 'Son 52 hafta, hafta sonu bakiyesi', d.seyir, (rows) => timeChart({ xs: rows.map((r) => r.period), series: [{ label: 'Kredi bakiyesi', color: SERIES[0], values: rows.map((r) => r.loan) }], kind: 'area', format: fmt.tl, bucket: 'week', height: 270, label: 'Kredi bakiyesinin seyri' })),
      card('half', 'Özkaynak oranı dağılımı', 'Müşteri sayısı', d.dagilim, (rows) => hbars({ items: rows.map((r, i) => ({ label: r.equity_band, value: r.customer_count, color: [STATUS.critical, STATUS.warning][i] })), format: fmt.int, unit: 'Müşteri', label: 'Özkaynak oranına göre müşteri' })),
      card('half', 'Teminat yoğunlaşması', 'En büyük 10 kıymet', d.teminat, (rows) => hbars({ items: rows.map((r) => ({ label: r.symbol, title: r.instrument_name, value: r.collateral })), unit: 'Teminat', label: 'Kıymete göre teminat' })),
      list('half', 'Öncelikli müşteriler', 'En düşük özkaynak oranından başlayarak 25 müşteri', [
        { label: 'Müşteri', render: (r) => customer(r.customer_no) }, { label: 'Kredi', num: true, render: (r) => fmt.tl(r.loan) }, { label: 'Özkaynak', num: true, render: (r) => fmt.pct(r.equity_ratio) }, { label: 'Durum', render: (r) => pill(r.margin_state) }, { label: 'Tamamlama', num: true, render: (r) => (r.margin_call ? fmt.tl(r.margin_call) : '—') },
      ], table(d.liste)),
    ]
  },

  fon(d, { bucket }) {
    const k = table(d.kpi)[0], idx = table(d.endeks), months = table(d.aylik), edge = k.return_pct - k.benchmark_pct
    const beat = months.filter((m) => m.return_pct > m.benchmark_pct).length, big = h('b', {}, fmt.tl(k.aum))
    return [
      h('section', { class: 'card hero' }, h('div', {}, h('span', {}, `${k.fund_code} · ${k.fund_name}`), big, change(k.aum, k.aum_prev, { ref: 'dönem başına göre' }), h('p', {}, 'Pay fiyatı ', h('strong', {}, num(k.nav)), ' · yönetim ücreti ', h('strong', {}, fmt.pct(k.fee_pct)))),
        heroChart('Fon ve karşılaştırma ölçütü', timeChart({ xs: idx.map((r) => r.period), series: [{ label: k.fund_name, color: SERIES[0], values: idx.map((r) => r.fund_index) }, { label: 'Karşılaştırma ölçütü', color: SERIES[1], values: idx.map((r) => r.benchmark_index) }], format: fmt.num, axis: fmt.int, height: 230, label: 'Fon ve karşılaştırma ölçütü, dönem başı 100' }))),
      h('div', { class: 'kpis' },
        kpi('Dönem getirisi', k.return_pct, fmt.delta, note(`ölçüte göre ${fmt.signed(edge)} puan`, edge >= 0 ? 'good' : 'bad')),
        kpi('Yıllık oynaklık', k.volatility_pct, fmt.pct, note(`en büyük düşüş ${fmt.pct(Math.abs(k.max_drawdown_pct))}`)),
        kpi('Sharpe oranı', k.sharpe, fmt.num, note(k.sharpe == null ? 'risksiz getiri ölçütü bu fon' : 'para piyasası fonuna göre')),
        kpi('RMD (%99, 1 gün)', k.var_pct, fmt.pct2, note('tarihsel simülasyon')),
        kpi('Yatırımcı', k.investors, fmt.int, change(k.investors, k.investors_prev, { ref: 'dönem başına göre' }))),
      card('wide', 'Aylık getiri', 'Fon ve karşılaştırma ölçütü, son 12 ay; içinde bulunulan ay kısmidir', d.aylik, (rows) => heatmap({ rows: ['Fon', 'Ölçüt', 'Fark'], cols: rows.map((r) => fullLabel(r.month, 'month')), value: (r, c) => [rows[c].return_pct, rows[c].benchmark_pct, rows[c].return_pct - rows[c].benchmark_pct][r], diverging: true, format: fmt.delta, cell: 52, unit: 'Getiri', label: 'Aylık fon ve ölçüt getirisi' })),
      findings([
        [`${months.length} ayın ${beat} tanesinde ölçütün üzerinde.`, `Takip hatası ${fmt.pct(k.tracking_pct)}.`],
        [`Dönemde ${fmt.tl(Math.abs(k.net_flow))} net ${k.net_flow < 0 ? 'çıkış' : 'giriş'}.`, 'Getiri etkisi hariç.'],
      ]),
      card('half', 'Zirveden düşüş', 'Pay fiyatının dönem içi zirvesine uzaklığı', d.dusus, (rows) => timeChart({ xs: rows.map((r) => r.period), series: [{ label: 'Düşüş', color: SERIES[7], values: rows.map((r) => r.drawdown_pct) }], format: (v) => fmt.delta(v) , height: 260, label: 'Zirveden düşüş' })),
      card('half', 'Net para akışı', 'Mavi giriş, kırmızı çıkış', d.akis, (rows) => timeChart({ xs: rows.map((r) => r.period), series: [{ label: 'Net akış', values: rows.map((r) => r.net_flow) }], kind: 'column', signColors: true, format: fmt.flow, bucket, height: 260, label: 'Fona net para akışı' })),
      card('third', 'Varlık dağılımı', 'Son pozisyon tarihi', d.varlik, (rows) => donut({ items: rows.map((r) => ({ label: word(r.instrument_type), value: r.market_value, color: colorOf(ASSETS, r.instrument_type) })), caption: 'portföy', label: 'Araç türüne göre dağılım' })),
      card('third', 'En büyük pozisyonlar', 'Portföy içindeki pay', d.pozisyon, (rows) => hbars({ items: rows.map((r) => ({ label: r.symbol, title: r.instrument_name, value: r.weight_pct })), format: fmt.pct, unit: 'Ağırlık', label: 'En büyük pozisyonlar' })),
      card('third', 'Likidite profili', 'Portföyün nakde dönme süresi', d.likidite, (rows) => hbars({ items: rows.map((r) => ({ label: r.liquidity, value: r.weight_pct })), color: SERIES[2], format: fmt.pct, unit: 'Pay', label: 'Likidite profili' })),
    ]
  },

  risk(d) {
    const k = table(d.kpi)[0], limits = table(d.limit), stress = table(d.stres), back = table(d.geriye), first = limits[0]
    const funds = uniq(stress, 'fund_name'), cases = uniq(stress, 'scenario'), at = new Map(stress.map((r) => [`${r.fund_name}|${r.scenario}`, r.impact_pct]))
    const worst = stress.reduce((a, r) => (r.impact_pct < a.impact_pct ? r : a)), ok = k.limits - k.breaches - k.warnings
    return [
      h('div', { class: 'kpis' },
        kpi('Toplam RMD (%99, 1 gün)', k.var_amount, fmt.tl, note(`fon büyüklüğünün ${fmt.pct2(k.var_pct)} kadarı`)),
        kpi('Beklenen kayıp (kuyruk)', k.tail_amount, fmt.tl, note('en kötü 3 günün ortalaması')),
        kpi('Limit aşımı', k.breaches, fmt.int, note(`${k.warnings} limit uyarı bölgesinde`, k.breaches ? 'bad' : 'good')),
        kpi('Çeşitlendirme faydası', k.diversification, fmt.pct, note('tekil RMD toplamına göre')),
        kpi('En kötü stres kaybı', Math.abs(k.worst), fmt.tl, note('birleşik senaryo, bütün fonlar'))),
      list('wide', 'Limit kullanımı', `${k.limits} limitin ${ok} tanesi normal`, [
        { label: 'Fon', render: (r) => h('a', { href: `/fon-360?k=${r.fund_code}`, 'data-nav': true }, r.fund_name) }, { key: 'limit_name', label: 'Limit' }, { label: 'Değer', num: true, render: (r) => fmt.pct2(r.value_pct) }, { label: 'Limit', num: true, render: (r) => fmt.pct2(r.limit_pct) }, { label: 'Kullanım', render: (r) => usage(r.usage_pct) }, { label: 'Durum', render: (r) => pill(r.limit_state) },
      ], limits),
      findings([
        first && [`${first.fund_name}: ${first.limit_name} limitin ${fmt.pct(first.usage_pct)} düzeyinde.`, first.limit_state === 'ASIM' ? 'Limit aşıldı, aksiyon gerekiyor.' : 'En yüksek kullanım.'],
        [`En kırılgan fon ${worst.fund_name}.`, `${worst.scenario} senaryosunda ${fmt.pct(Math.abs(worst.impact_pct))} kayıp.`],
        [`Model ${k.tested} günde ${k.exceptions} kez aşıldı.`, `%99 güven düzeyinde beklenen yaklaşık ${fmt.int(Math.max(1, k.tested * 0.01))}.`],
      ]),
      card('half', 'Stres testi', 'Senaryoya göre fon değerindeki değişim', d.stres, () => heatmap({ rows: funds, cols: cases, value: (r, c) => at.get(`${funds[r]}|${cases[c]}`), diverging: true, format: (v) => fmt.delta(v) || '%0', cell: 40, unit: 'Etki', label: 'Fon ve senaryoya göre stres etkisi' })),
      card('half', 'Fon bazında RMD', '%99 güven, 1 gün, son 250 iş günü', d.rmd, (rows) => hbars({ items: rows.map((r) => ({ label: r.fund_name, value: r.var_amount, title: `${r.fund_name}: ${fmt.pct2(r.var_pct)}` })), unit: 'RMD', label: 'Fon bazında riske maruz değer' })),
      card('full', 'Geriye dönük test', 'Günlük portföy getirisi ve önceki 120 günden hesaplanan RMD sınırı', d.geriye, () => timeChart({ xs: back.map((r) => r.period), series: [{ label: 'Günlük getiri', color: SERIES[0], values: back.map((r) => r.return_pct) }, { label: 'RMD sınırı', color: SERIES[1], values: back.map((r) => r.var_pct) }], format: fmt.delta2, axis: fmt.delta2, height: 260, label: 'Geriye dönük RMD testi' })),
    ]
  },

  uyari(d) {
    const k = table(d.kpi)[0], all = table(d.liste), team = table(d.ekip), grid2 = table(d.matris)
    const kinds = uniq(grid2, 'alert_source'), at = new Map(grid2.map((r) => [`${r.alert_source}|${r.severity}`, r.alert_count]))
    const teams = uniq(team, 'team').map((t) => ({ label: t, value: sum(team.filter((r) => r.team === t), 'alert_count'), late: sum(team.filter((r) => r.team === t && r.alert_state === 'GECIKTI'), 'alert_count') })).sort((a, b) => b.value - a.value)
    const weeks = pivot(table(d.yas), 'period', 'severity', 'alert_count', LEVELS.map(([l]) => l)), late = top(teams, 'late'), oldest = top(all, 'age_days')
    const box = h('div', { class: 'card-table tall' }), chips = h('div', { class: 'chips small', role: 'group', 'aria-label': 'Uyarı süzgeci' })
    const filters = [['Tümü', () => true], ['Yüksek önemli', (r) => r.severity === 'YUKSEK'], ['Süresi aşan', (r) => r.alert_state === 'GECIKTI'], ...kinds.map((s) => [s, (r) => r.alert_source === s])]
    const show = (i) => {
      const rows = all.filter(filters[i][1])
      chips.replaceChildren(...filters.map(([label, test], n) => h('button', { type: 'button', 'aria-pressed': String(n === i), onclick: () => show(n) }, `${label} (${all.filter(test).length})`)))
      box.replaceChildren(grid([
        { key: 'alert_no', label: 'No' }, { label: 'Önem', render: (r) => pill(r.severity) }, { key: 'alert_source', label: 'Kaynak' }, { key: 'subject', label: 'Konu' }, { label: 'Müşteri', render: (r) => customer(r.customer_no) }, { key: 'team', label: 'Sorumlu ekip' }, { label: 'Açılış', render: (r) => date(r.opened_at) }, { key: 'age_days', label: 'Yaş (gün)', num: true }, { label: 'Durum', render: (r) => pill(r.alert_state) },
      ], rows, 'Uyarılar'))
    }
    show(0)
    return [
      h('div', { class: 'kpis' },
        kpi('Açık uyarı', k.open, fmt.int, note(`${k.new} yeni`)),
        kpi('Yüksek önemli', k.high, fmt.int, note('15 gün içinde kapatılmalı', k.high ? 'bad' : 'good')),
        kpi('Süresi aşan', k.late, fmt.int, note('hedef süre: 15 / 45 / 90 gün', k.late ? 'bad' : 'good')),
        kpi('Ortalama yaş (gün)', k.age, fmt.num, note('açık uyarılar'))),
      h('section', { class: 'card full' }, h('header', {}, h('div', {}, h('h3', {}, 'Uyarı listesi'), h('p', {}, 'Önem ve yaşa göre sıralı')), h('div', { class: 'card-tools' }, chips, expand('Uyarı listesi'))), box),
      card('third', 'Ekip yükü', 'Açık uyarı sayısı', d.ekip, () => hbars({ items: teams, format: fmt.int, unit: 'Uyarı', label: 'Ekibe göre açık uyarı' })),
      card('third', 'Kaynak ve önem', 'Açık uyarı sayısı', d.matris, () => heatmap({ rows: kinds, cols: LEVELS.map(([l]) => word(l)), value: (r, c) => at.get(`${kinds[r]}|${LEVELS[c][0]}`) ?? 0, cell: 46, unit: 'Uyarı', label: 'Kaynak ve öneme göre uyarı' })),
      findings([
        late?.late > 0 && [`En çok geciken ekip: ${late.label}.`, `${late.late} uyarının süresi aşıldı.`],
        oldest && [`En eski uyarı ${oldest.age_days} gündür açık.`, `${oldest.alert_no}: ${oldest.subject}.`],
      ]),
      card('full', 'Açık uyarıların açılış haftası', 'Önem derecesine göre', d.yas, () => timeChart({ xs: weeks.xs, series: weeks.series.map((o) => ({ ...o, color: LEVELS.find(([l]) => word(l) === o.label)?.[1] ?? o.color })), kind: 'column', total: true, bucket: 'week', height: 220, label: 'Açılış haftasına göre uyarı' })),
    ]
  },

  musteri(d) {
    const k = table(d.kpi)[0], months = table(d.hacim), fact = (label, value) => [h('dt', {}, label), h('dd', {}, value)]
    const oldKyc = k.kyc_age_days > 730, main = table(d.kanal)[0]
    return [
      h('section', { class: 'card hero person' },
        h('div', {}, h('span', {}, `${k.customer_no} · ${word(k.segment)}`), h('b', {}, k.full_name), h('div', { class: 'row' }, pill(k.customer_type), h('span', { class: 'pill info' }, `Risk profili: ${word(k.risk_profile)}`), k.open_events > 0 && h('span', { class: 'pill bad' }, `${k.open_events} açık risk olayı`))),
        h('dl', {}, fact('Şube', k.branch), fact('Temsilci', k.advisor), fact('Son KYC', [date(k.kyc_date), ' ', oldKyc && h('span', { class: 'pill warn' }, 'Yenilenmeli')]), fact('Son işlem', date(k.last_trade)))),
      h('div', { class: 'kpis' },
        kpi('Toplam varlık', k.assets, fmt.tl, note(`nakit payı ${fmt.pct(k.cash_rate)}`)),
        kpi('İşlem hacmi', k.volume, fmt.tl, note(`son 12 ay, ${fmt.int(k.orders)} emir`)),
        kpi('Kredi bakiyesi', k.loan, fmt.tl, note(k.equity_ratio == null ? 'kredi kullanmıyor' : `özkaynak oranı ${fmt.pct(k.equity_ratio)}`, k.equity_ratio != null && k.equity_ratio < 35 ? 'bad' : '')),
        kpi('Şikâyet', k.complaints, fmt.int, note('son 12 ay'))),
      card('wide', 'Aylık işlem hacmi', 'Gerçekleşen TRY işlemler, son 12 ay', d.hacim, () => timeChart({ xs: months.map((r) => r.month), series: [{ label: 'Hacim', color: SERIES[0], values: months.map((r) => r.filled_volume) }], kind: 'column', format: fmt.tl, bucket: 'month', height: 290, label: 'Müşterinin aylık işlem hacmi' })),
      findings([
        k.cash_rate > 15 && [`Varlığın ${fmt.pct(k.cash_rate)} kadarı nakitte bekliyor.`, 'Temsilci görüşmesi için konu.'],
        oldKyc && ['KYC 24 ayı aştı.', 'Bir sonraki temasta yenilenmeli.'],
        k.equity_ratio != null && k.equity_ratio < 42 && [`Özkaynak oranı ${fmt.pct(k.equity_ratio)}.`, 'Teminat durumu izlenmeli.'],
        main && [`En çok ${main.channel} kanalını kullanıyor.`, `${fmt.tl(main.filled_volume)} işlem.`],
        k.complaints > 0 && [`Son 12 ayda ${k.complaints} şikâyet var.`, 'Temastan önce kontrol edin.'],
      ]),
      card('third', 'Varlık dağılımı', 'Araç türüne göre', d.varlik, (rows) => donut({ items: rows.map((r) => ({ label: word(r.instrument_type), value: r.market_value, color: colorOf(ASSETS, r.instrument_type) })), caption: 'varlık', label: 'Müşterinin varlık dağılımı' })),
      card('third', 'Pozisyonlar', 'Güncel değer', d.pozisyon, (rows) => hbars({ items: rows.map((r) => ({ label: r.symbol, title: r.instrument_name, value: r.market_value })), unit: 'Değer', label: 'Müşterinin pozisyonları' })),
      card('third', 'Kanal tercihi', 'Son 12 ay işlem hacmi', d.kanal, (rows) => hbars({ items: rows.map((r) => ({ label: r.channel, value: r.filled_volume, color: colorOf(CHANNELS, r.channel) })), unit: 'Hacim', label: 'Müşterinin kanal tercihi' })),
      list('full', 'Zaman çizgisi', 'Son işlem, temas ve risk olayları', [
        { label: 'Tarih', render: (r) => date(r.event_at) }, { key: 'event_kind', label: 'Tür' }, { key: 'event_text', label: 'Ayrıntı' }, { label: 'Tutar', num: true, render: (r) => (r.amount == null ? '—' : fmt.tl(r.amount)) },
      ], table(d.akis)),
    ]
  },
}

export const bi = (name, options) => () => screen({ base: 'bi', name, views: VIEWS, ranged: false, ...options })
