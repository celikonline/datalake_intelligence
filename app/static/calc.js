// Hesaplanan gösterge penceresi. Formül ekranda gösterge adlarıyla, kayıtta kısa adlarla durur.
import { api, button, h, notice } from './ui.js'

const UNITS = [['sayi', 'Sayı'], ['tutar', 'Tutar'], ['%', 'Yüzde']]
const fold = (t) => t.toLocaleLowerCase('tr').replace(/\s+/g, ' ').trim()

const toLabels = (text, base) => text.replace(/\[(\w+)\]/g, (all, n) => (base.some((m) => m.name === n) ? `[${base.find((m) => m.name === n).label}]` : all))
/** Ekrandaki metni kayıt biçimine çevirir; bilinmeyen ad hata verir. */
function toNames(text, base) {
  return text.replace(/[×✕]/g, '*').replace(/÷/g, '/').replace(/[−–]/g, '-').replace(/\[([^\]]*)\]/g, (all, label) => {
    const m = base.find((x) => fold(x.label) === fold(label) || x.name === label.trim())
    if (!m) throw new Error(`“${label}” adında bir gösterge yok. Listeden seçerek ekleyin.`)
    return `[${m.name}]`
  })
}

/**
 * calc: düzenlenen hesap veya null. calcs: rapordaki bütün hesaplar. base: formülde kullanılabilen göstergeler.
 * preview(calc) sonucu metin olarak verir. save(calc, seçenek) ve remove(calc) düzenleyicinindir.
 */
export function calcDialog({ calc, calcs, base, preview, save, remove }) {
  const name = h('input', { class: 'input', maxlength: 60, placeholder: 'Örnek: Müşteri başına hacim' })
  const text = h('textarea', { class: 'input', rows: 3, maxlength: 600, spellcheck: 'false', placeholder: '[Gerçekleşen işlem hacmi] / [İşlem yapan müşteri]' })
  const unit = h('select', { class: 'input' }, UNITS.map(([v, t]) => h('option', { value: v, selected: v === (calc?.unit ?? 'sayi') }, t)))
  const result = h('div', { 'aria-live': 'polite' })
  name.value = calc?.label ?? ''
  text.value = calc ? toLabels(calc.formula, base) : ''
  const insert = (t) => { text.setRangeText(t, text.selectionStart, text.selectionEnd, 'end'); text.focus() }
  const areas = [...new Set(base.map((m) => m.area))]
  const picker = h('select', { class: 'input', onchange: () => { if (picker.value) insert(`[${picker.value}]`); picker.value = '' } }, h('option', { value: '' }, 'Gösterge seçin'),
    areas.map((a) => h('optgroup', { label: a }, base.filter((m) => m.area === a).map((m) => h('option', { value: m.label }, m.label)))))
  const field = (label, control, hint) => h('label', { class: 'field' }, h('span', {}, label), control, hint && h('small', {}, hint))

  async function read() {
    if (!name.value.trim()) { name.focus(); throw new Error('Göstergeye bir ad verin.') }
    if (!text.value.trim()) { text.focus(); throw new Error('Formülü yazın.') }
    const next = { id: calc?.id ?? Math.random().toString(36).slice(2, 10), label: name.value.trim(), formula: toNames(text.value, base), unit: unit.value }
    if (next.formula.length > 300) throw new Error('Formül çok uzun.')
    const { items } = await api('/custom-reports/calcs', { method: 'POST', body: { calcs: [...calcs.filter((c) => c.id !== next.id), next] } })
    const item = items.at(-1)
    if (item.error) throw new Error(item.error)
    return [next, item]
  }
  const attempt = (run) => async () => { try { await run() } catch (e) { result.replaceChildren(notice(e.message, 'bad')) } }
  const el = h('dialog', { class: 'calc', 'aria-labelledby': 'calc-title' },
    h('h2', { id: 'calc-title' }, calc ? 'Hesabı düzenle' : 'Yeni hesaplanan gösterge'),
    h('p', {}, 'Göstergeler önce kendi içinde toplanır, işlem sonuçlar üzerinde yapılır. Oranlar bu yüzden her şube, ay ve toplamda doğru çıkar.'),
    field('Ad', name), field('Formül', text, 'Sayı ve parantez de yazabilirsiniz. Yüzde için sonucu 100 ile çarpın: 100 * [A] / [B]'),
    h('div', { class: 'calc-tools' }, field('Göstergeyi formüle ekle', picker), h('div', { class: 'row', role: 'group', 'aria-label': 'İşlemler' }, [['+', 'Artı', ' + '], ['−', 'Eksi', ' - '], ['×', 'Çarpı', ' * '], ['÷', 'Bölü', ' / '], ['(', 'Parantez aç', '('], [')', 'Parantez kapat', ')']].map(([sign, label, t]) => button(sign, () => insert(t), { 'aria-label': label })))),
    field('Biçim', unit), result,
    h('div', { class: 'row end' },
      calc && button('Sil', attempt(async () => { remove(calc); el.close() })),
      button('Vazgeç', () => el.close()),
      button('Dene', attempt(async () => { const [next, item] = await read(); result.replaceChildren(notice('Hesaplanıyor…')); result.replaceChildren(notice(await preview(next, item))) })),
      button('Kaydet', attempt(async () => { const [next, item] = await read(); save(next, item); el.close() }), { kind: 'primary' })))
  el.addEventListener('close', () => el.remove())
  document.body.append(el)
  el.showModal()
  name.focus()
}
