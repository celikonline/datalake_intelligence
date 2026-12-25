// Eşik uyarılarım: Uyarı merkezi'nin başındaki kişisel panel.
import { api, button, empty, failure, grid, h, loading, notice, panel, when, word } from './ui.js'
import { DIM_LABEL, formatter, PERIODS } from './studio.js'

const field = (label, control) => h('label', { class: 'field' }, h('span', {}, label), control)
const select = (items, onchange) => h('select', { class: 'input compact', onchange }, items.map(([v, t]) => h('option', { value: v }, t)))
const STATE = { ok: ['Normal', 'ok'], breach: ['Sınır aşıldı', 'bad'], error: ['Hesaplanamadı', 'warn'] }

export function thresholds() {
  const list = h('div', {}, loading()), form = h('div', { class: 'alert-form' }), feedback = h('div', { 'aria-live': 'polite' })
  let open = false

  const attempt = async (run) => {
    try { feedback.replaceChildren(); await run() } catch (e) { feedback.replaceChildren(notice(e.message, 'bad')) }
  }
  const remove = (a) => confirm(`“${a.label}” uyarısı silinsin mi?`) && attempt(async () => { await api(`/alerts/${a.id}`, { method: 'DELETE' }); await load() })

  async function paintForm(mail) {
    const { metrics: all } = await api('/custom-reports/options'), metrics = all.filter((m) => !m.dataset)
    if (!metrics.length) return form.replaceChildren(notice('Henüz yayımlanmış veri yok.', 'warn'))
    const metric = select(metrics.map((m) => [m.name, m.label]), sync)
    const op = select([['above', 'Üstüne çıkınca'], ['below', 'Altına inince']])
    const limit = h('input', { class: 'input compact', type: 'number', step: 'any', required: true })
    const days = select(PERIODS), currency = h('select', { class: 'input compact' }), dim = select([], values), value = h('select', { class: 'input compact' })
    const post = h('input', { type: 'checkbox', disabled: !mail })
    const daysField = field('Dönem', days), currencyField = field('Para birimi', currency), valueField = field('Değer', value)
    const current = () => metrics.find((m) => m.name === metric.value)
    const fill = (el, items) => el.replaceChildren(...items.map(([v, t]) => h('option', { value: v }, t)))
    function sync() {
      const m = current()
      daysField.hidden = !m.dated
      currencyField.hidden = !m.money
      fill(dim, [['', 'Yok'], ...m.dims.map((d) => [d, DIM_LABEL(d)])])
      if (m.money) attempt(async () => fill(currency, (await options(m, 'currency')).map((v) => [v, v])))
      values()
    }
    const options = async (m, d) => (await api(`/custom-reports/values?${new URLSearchParams({ metric: m.name, dim: d })}`)).values
    function values() {
      valueField.hidden = !dim.value
      const m = current(), d = dim.value
      fill(value, [])
      if (d) attempt(async () => { const all = await options(m, d); if (current() === m && dim.value === d) fill(value, all.map((v) => [v, word(v)])) })
    }
    const save = button('Uyarıyı kur', () => attempt(async () => {
      if (limit.value === '' || !limit.checkValidity()) { limit.focus(); throw new Error('Sınır için bir sayı girin.') }
      if (dim.value && !value.value) throw new Error('Filtre için bir değer seçin.')
      await api('/alerts', { method: 'POST', body: { metric: metric.value, op: op.value, threshold: +limit.value, days: +days.value, currency: current().money && currency.value ? currency.value : 'TRY', filters: dim.value ? { [dim.value]: [value.value] } : {}, mail: post.checked } })
      open = false
      await load()
    }), { kind: 'primary' })
    form.replaceChildren(field('Gösterge', metric), field('Koşul', op), field('Sınır', limit), daysField, currencyField, field('Filtre', dim), valueField,
      h('label', { class: 'check', title: mail ? null : 'E-posta sunucusu tanımlı değil' }, post, h('span', {}, mail ? 'Bana e-posta gönder' : 'E-posta (sunucu tanımlı değil)')), save)
    days.value = '30'
    sync()
  }

  const toggle = button('Yeni uyarı', () => { open = !open; return load() }, { kind: 'primary' })
  async function load() {
    try {
      const { items, mail } = await api('/alerts')
      toggle.setAttribute('aria-expanded', String(open))
      toggle.textContent = open ? 'Vazgeç' : 'Yeni uyarı'
      form.hidden = !open
      if (open) await paintForm(mail)
      list.replaceChildren(items.length ? grid([
        { label: 'Durum', render: (a) => h('span', { class: `pill ${STATE[a.state][1]}`, title: a.error }, STATE[a.state][0]) },
        { label: 'Gösterge', render: (a) => [a.label, ...Object.values(a.filters).map((v) => ` · ${v.map(word).join(', ')}`)].join('') },
        { label: 'Güncel değer', num: true, render: (a) => (a.value == null ? '—' : formatter(a)(a.value)) },
        { label: 'Koşul', render: (a) => `${a.op === 'above' ? '>' : '<'} ${formatter(a)(a.threshold)}` },
        { label: 'Dönem', render: (a) => (a.dated ? PERIODS.find(([d]) => d === a.days)[1] : 'Güncel durum') },
        { label: 'Durum değişimi', render: (a) => when(a.changed_at) },
        { label: 'E-posta', render: (a) => (a.mail ? 'Evet' : 'Hayır') },
        { label: 'İşlem', render: (a) => button('Sil', () => remove(a), { 'aria-label': `Sil: ${a.label}` }) },
      ], items, 'Eşik uyarılarım') : open ? '' : empty('Eşik uyarınız yok', 'Bir göstergeye sınır koyun; aşılınca burada görünür.'))
    } catch (e) { list.replaceChildren(failure(e, load)) }
  }
  load()
  return panel('Eşik uyarılarım', 'Yalnız siz görürsünüz. Veri her yayımlandığında sizin yetkinizle yeniden denetlenir.', toggle, form, h('div', { class: 'alert-feedback' }, feedback), list)
}
