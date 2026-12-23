// Giriş ekranı: Data Lake ile BI Intelligence'ı tek akışta gösterir.
import { api, failure, h, loading, num, when } from './ui.js'
import { fmt } from './charts.js'
import { table } from './reports.js'

const stat = (label, value, note, tone = '') => h('div', { class: 'kpi' }, h('span', {}, label), h('b', {}, value ?? '—'), h('span', { class: `delta ${tone}` }, note))
const step = (title, value, note) => h('li', {}, h('span', {}, title), h('b', {}, value), h('small', {}, note))

/** Bölüm kartı: göstergeler ve o bölümün ekranlarına bağlantılar. */
const block = (section, text, stats) => h('section', { class: `card half area ${section.key}` },
  h('header', {}, h('div', {}, h('h3', {}, section.label), h('p', {}, text))),
  stats.length > 0 && h('div', { class: 'kpis' }, stats),
  h('div', { class: 'groups' }, section.groups.map(([title, items]) => h('div', {}, h('h4', {}, title),
    items.map(([path, label]) => h('a', { href: path, 'data-nav': true }, label))))))

/** sections: yalnız kullanıcının görebildiği ekranlar. */
export function home(sections) {
  const root = h('div', { class: 'report' }, loading())
  const kpiOf = (r) => (r.status === 'fulfilled' && r.value.period ? table(r.value.data.kpi)[0] : null)
  async function load() {
    try {
      const [lake, ...rest] = await Promise.allSettled([api('/overview'), api('/reports/yonetim?days=90'), api('/bi/gelir?days=90'), api('/bi/risk'), api('/bi/uyari')])
      if (lake.status === 'rejected') throw lake.reason
      const d = lake.value, [exec, income, risk, alerts] = rest.map(kpiOf)
      const active = d.sources.filter((s) => s.mode !== 'disabled'), healthy = active.filter((s) => s.health === 'healthy').length
      const demo = active.some((s) => s.mode === 'demo'), rows = d.layers.reduce((a, l) => a + l.rows, 0), low = d.quality[0]
      const bi = sections.find((s) => s.key === 'bi'), dl = sections.find((s) => s.key === 'lake')
      const screens = bi ? bi.groups.reduce((a, [, items]) => a + items.length, 0) : 0
      root.replaceChildren(
        h('div', { class: 'report-title' }, h('div', {}, h('h2', {}, 'Veriden karara tek platform'), h('p', {}, 'Data Lake veriyi toplar, doğrular ve yönetir; BI Intelligence onu iş kararına dönüştürür.')),
          h('div', { class: 'tags' }, d.published_at && h('span', {}, `Son yayın ${when(d.published_at)}`), demo && h('span', { class: 'demo' }, 'Sentetik demo verisi'))),
        h('ol', { class: 'flow', 'aria-label': 'Veri akışı' },
          step('Kaynaklar', num(active.length), 'belge, emir, fon, müşteri'),
          d.layers.map((l) => step(l.label, fmt.compact(l.rows), `${num(l.tables)} tablo`)),
          step('BI Intelligence', num(screens), 'ekran')),
        h('div', { class: 'cards-grid' },
          bi && block(bi, 'Yönetim, aracı kurum, portföy, müşteri ve risk ekranları', [
            exec && stat('Yönetilen fon büyüklüğü', fmt.tl(exec.aum), 'bugün'),
            income && stat('Gelir', fmt.tl(income.revenue), `son 90 gün, bütçenin ${fmt.pct(income.budget_rate)} düzeyi`),
            risk && stat('Limit aşımı', fmt.int(risk.breaches), `${risk.warnings} limit uyarıda`, risk.breaches ? 'bad' : 'good'),
            alerts && stat('Açık uyarı', fmt.int(alerts.open), `${alerts.high} yüksek önemli`, alerts.high ? 'bad' : 'good'),
          ].filter(Boolean)),
          dl && block(dl, 'Kaynak, kalite, katalog, sorgu ve denetim ekranları', [
            stat('Sağlıklı kaynak', `${healthy} / ${active.length}`, 'bağlı kaynaklar', healthy === active.length ? 'good' : 'bad'),
            stat('Yayındaki kayıt', fmt.compact(rows), 'bütün katmanlar'),
            stat('En düşük kalite puanı', low ? fmt.pct(low.score) : '—', low ? 'veri kümeleri içinde' : 'henüz ölçülmedi'),
            stat('Karantina', num(d.quarantined), 'yayına alınmayan kayıt'),
          ])))
    } catch (e) {
      root.replaceChildren(failure(e, load))
    }
  }
  load()
  return root
}
