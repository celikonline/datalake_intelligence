// Veri dosyalarım: /dosyalarim (liste ve yükleme), ?id=<dosya> (ayrıntı). Tür tahmini ve okuma sunucudadır.
import { api, button, empty, failure, grid, h, loading, notice, num, panel, resultGrid, when } from './ui.js'

const API = '/datasets'
const TYPES = [['text', 'Metin'], ['number', 'Sayı (1.234,56)'], ['number_en', 'Sayı (1,234.56)'], ['date', 'Tarih (gün.ay.yıl)'], ['date_us', 'Tarih (ay/gün/yıl)'], ['skip', 'Alma']]
const KIND = { text: 'Metin', number: 'Sayı', date: 'Tarih' }
const day = (d) => d.split('-').reverse().join('.')
const shown = (v) => (typeof v === 'number' ? num(v) : /^\d{4}-\d{2}-\d{2}$/.test(v) ? day(v) : v)
const field = (label, control, hint) => h('label', { class: 'field' }, h('span', {}, label), control, hint && h('small', {}, hint))
const open = (query = '') => { history.pushState(null, '', `/dosyalarim${query}`); dispatchEvent(new PopStateEvent('popstate')); scrollTo(0, 0) }

const read = (file) => new Promise((done, fail) => {
  const r = new FileReader()
  r.onload = () => done(r.result.slice(r.result.indexOf(',') + 1))
  r.onerror = () => fail(new Error('Dosya okunamadı. Başka bir programda açıksa kapatıp yeniden seçin.'))
  r.readAsDataURL(file)
})

/** Dosya seçme, önizleme ve kaydetme. old doluysa var olan dosyanın verisi yenilenir. */
function uploader({ old, limit, saved }) {
  const box = h('div', { class: 'stack' }), body = h('div', { class: 'stack', 'aria-live': 'polite' })
  const input = h('input', { type: 'file', accept: '.xlsx,.csv,.txt,.tsv', class: 'input', onchange: () => choose(input.files[0]) })
  let ask = null, turn = 0
  const title = h('input', { class: 'input', maxlength: 40, value: old?.title ?? '' })

  async function choose(file) {
    if (!file) return
    ask = null
    turn++
    if (file.size > limit) return body.replaceChildren(notice(`Dosya en çok ${Math.round(limit / 1048576)} MB olabilir.`, 'bad'))
    body.replaceChildren(loading())
    try {
      const next = { file_name: file.name.slice(-200), content: await read(file), types: {} }
      if (!next.content) throw new Error('Dosya boş.')
      ask = next
      if (!title.value) title.value = file.name.replace(/\.[^.]+$/, '').replace(/[_[\]]+/g, ' ').trim().slice(0, 40)
      await preview()
    } catch (e) { body.replaceChildren(notice(e.message, 'bad')) }
  }

  async function preview(change = {}, focus) {
    const mine = ++turn, before = ask
    ask = { ...ask, ...change }
    body.setAttribute('aria-busy', 'true')
    try {
      const out = await api(`${API}/preview${old ? `?dataset=${old.id}` : ''}`, { method: 'POST', body: ask })
      if (mine === turn) { paint(out); if (focus) body.querySelector(`[data-k="${CSS.escape(focus)}"]`)?.focus() }
    } catch (e) {
      if (mine !== turn) return
      // İlk okumada hata varsa gösterilecek önceki önizleme yoktur.
      if (Object.keys(change).length) { ask = before; body.querySelector('.file-error')?.replaceChildren(notice(e.message, 'bad')) } else body.replaceChildren(notice(e.message, 'bad'))
    } finally { if (mine === turn) body.removeAttribute('aria-busy') }
  }

  function paint(out) {
    const select = (key, items, value, change, label) => h('select', { class: 'input compact', 'data-k': key, 'aria-label': label, onchange: (e) => change(e.target.value) }, items.map(([v, t]) => h('option', { value: v, selected: v === value }, t)))
    const dates = out.columns.filter((c) => c.type.startsWith('date'))
    const header = h('input', { class: 'input compact', type: 'number', min: 1, value: out.header, 'data-k': 'header', onchange: () => header.checkValidity() && header.value && preview({ header: +header.value, types: {}, date_column: null }, 'header') })
    const error = h('div', { class: 'file-error' })
    const save = button(old ? 'Veriyi yenile' : 'Kaydet', async () => {
      error.replaceChildren()
      if (!title.value.trim()) { title.focus(); return error.replaceChildren(notice('Dosyaya bir ad verin.', 'bad')) }
      try {
        // Ekranda görülen türler gönderilir; sunucu kaydederken yeniden tahmin etmez.
        const types = Object.fromEntries(out.columns.map((c) => [c.name, c.type]))
        saved(await api(old ? `${API}/${old.id}` : API, { method: old ? 'PUT' : 'POST', body: { ...ask, title: title.value, types, date_column: out.date_column ?? '', drop_total: out.dropped } }))
      } catch (e) { error.replaceChildren(notice(e.message, 'bad')) }
    }, { kind: 'primary' })
    body.replaceChildren(...[
      h('div', { class: 'file-options' }, field('Ad', title, 'Göstergeler bu adla görünür.'),
        out.sheets.length > 1 && field('Sayfa', select('sheet', out.sheets.map((s) => [s, s]), out.sheet, (sheet) => preview({ sheet, header: null, types: {}, date_column: null, drop_total: null }, 'sheet'), 'Sayfa')),
        field('Başlık satırı', header),
        dates.length > 0 && field('Zaman kolonu', select('axis', [['', 'Yok'], ...dates.map((c) => [c.name, c.name])], out.date_column ?? '', (date_column) => preview({ date_column }, 'axis'), 'Zaman kolonu'), 'Dönem seçimi bu kolona uygulanır.')),
      out.total && h('label', { class: 'check' }, h('input', { type: 'checkbox', 'data-k': 'total', checked: out.dropped, onchange: (e) => preview({ drop_total: e.target.checked }, 'total') }), ' Son satır toplam gibi görünüyor; alma'),
      out.notes.length > 0 && h('div', { class: 'notice warn' }, h('ul', {}, out.notes.map((n) => h('li', {}, n)))),
      grid([
        { label: 'Kolon', render: (c) => c.name },
        { label: 'Tür', render: (c) => select(`type-${c.name}`, TYPES, c.type, (t) => preview({ types: { ...ask.types, [c.name]: t } }, `type-${c.name}`), `${c.name} türü`) },
        { label: 'Örnek değerler', render: (c) => (c.type === 'skip' ? '—' : c.sample.length ? c.sample.map(shown).join(' · ') : 'Boş') },
        { label: 'Boş', num: true, render: (c) => (c.type === 'skip' ? '—' : num(c.empty + c.bad)) },
      ], out.columns, 'Kolonlar'),
      h('p', { class: 'muted' }, `${num(out.rows)} satır okunacak. Sayılar toplanır ve ortalaması alınır; metinler kırılım ve filtre olur. Müşteri no gibi kodları Metin yapın.`),
      error, h('div', { class: 'row' }, save)].filter(Boolean))
  }

  box.addEventListener('dragover', (e) => { e.preventDefault(); box.classList.add('drop') })
  box.addEventListener('dragleave', () => box.classList.remove('drop'))
  box.addEventListener('drop', (e) => { e.preventDefault(); box.classList.remove('drop'); input.value = ''; choose(e.dataTransfer.files[0]) })
  box.append(field(old ? 'Yeni dosya' : 'Dosya', input, `.xlsx veya .csv; en çok ${Math.round(limit / 1048576)} MB, 100.000 satır, 60 kolon. Buraya sürükleyip bırakabilirsiniz.`), body)
  return box
}

function sharing(item, done) {
  const box = h('div', { class: 'body stack' }, loading()), result = h('div', { 'aria-live': 'polite' })
  api('/custom-reports/groups').then(({ items }) => {
    const all = [...items, ...item.groups.filter((g) => !items.some((x) => x.id === g)).map((g) => ({ id: g, name: `Grup ${g} (üyesi değilsiniz)` }))], picked = new Set(item.groups)
    if (!all.length) return box.replaceChildren(notice('Paylaşabileceğiniz bir DMS grubu yok.'))
    box.replaceChildren(notice('Gruptakiler dosyadaki bütün satırları maskesiz görür ve raporlarında kullanır. Kişisel veri içeriyorsa paylaşmadan önce o kolonları çıkarın.', 'warn'),
      h('div', { class: 'checks' }, all.map((g) => h('label', {}, h('input', { type: 'checkbox', checked: picked.has(g.id), onchange: (e) => (e.target.checked ? picked.add(g.id) : picked.delete(g.id)) }), h('span', {}, g.name)))),
      h('div', { class: 'row' }, button('Paylaşımı kaydet', async () => {
        try {
          const now = await api(`${API}/${item.id}/share`, { method: 'PUT', body: { groups: [...picked] } })
          item.groups = now.groups
          result.replaceChildren(notice(now.groups.length ? `Dosya ${now.groups.length} grupla paylaşıldı.` : 'Paylaşım kapatıldı.', 'good'))
          done()
        } catch (e) { result.replaceChildren(notice(e.message, 'bad')) }
      }, { kind: 'primary' })), result)
  }).catch((e) => box.replaceChildren(notice(e.message, 'bad')))
  return box
}

export function files() {
  const el = h('div', { class: 'stack files' }, loading()), id = new URLSearchParams(location.search).get('id')
  const link = (path, label, kind = '') => h('a', { href: path, 'data-nav': true, class: `btn compact ${kind}` }, label)

  function detail(item, limit, fresh) {
    const extra = h('div', {}), result = h('div', { 'aria-live': 'polite' })
    let shownPart = null
    const toggle = (name, build) => () => { shownPart = shownPart === name ? null : name; extra.replaceChildren(...(shownPart ? [build()] : [])) }
    const head = () => [item.file_name, `${num(item.rows)} satır`, item.first && `${day(item.first)} – ${day(item.last)}`, item.owned ? (item.groups.length ? `${item.groups.length} grupla paylaşıldı` : 'Yalnız siz görürsünüz') : `Sahibi: ${item.owner}`].filter(Boolean).join(' · ')
    const meta = h('span', {}, head())
    const remove = async () => {
      if (!confirm(`“${item.title}” dosyası kalıcı olarak silinsin mi?${item.reports ? ` ${item.reports} kayıtlı raporda kullanılıyor; o kartlar çalışmaz.` : ''}`)) return
      try { await api(`${API}/${item.id}`, { method: 'DELETE' }); open() } catch (e) { result.replaceChildren(notice(e.message, 'bad')) }
    }
    el.replaceChildren(...[fresh && notice('Dosya kaydedildi. Göstergeleri rapor ekranlarında dosyanın adıyla listelenir.', 'good'),
      panel(item.title, meta, h('div', { class: 'row' }, link('/dosyalarim', 'Bütün dosyalar'),
        item.owned && [button('Veriyi yenile', toggle('new', () => panel('Veriyi yenile', 'Yeni dosya eskisinin yerine geçer. Aynı adlı kolonları kullanan raporlar çalışmaya devam eder.', null, h('div', { class: 'body' }, uploader({ old: item, limit, saved: (d) => detail(d, limit, true) }))))),
          button('Paylaş', toggle('share', () => panel('DMS gruplarıyla paylaş', null, null, sharing(item, () => meta.replaceChildren(head()))))), button('Sil', remove)],
        link('/tasarim', 'Raporda kullan', 'primary')), h('div', { class: 'body' }, h('p', {}, 'SQL kartında ve sorgu ekranında tablo adı: ', h('code', {}, item.table)), result)),
      extra,
      panel('İlk satırlar', item.rows > item.sample.rows.length ? `İlk ${item.sample.rows.length} / ${num(item.rows)} satır` : null, null, resultGrid(item.sample, 'İlk satırlar'))].filter(Boolean))
  }

  async function load() {
    try {
      const out = await api(API)
      if (id) return detail(await api(`${API}/${encodeURIComponent(id)}`), out.max_bytes)
      el.replaceChildren(panel('Dosya yükle', 'Excel veya CSV dosyanız rapor göstergesine dönüşür. Paylaşmadıkça yalnız siz görürsünüz; özgün dosya saklanmaz.', null,
        h('div', { class: 'body' }, uploader({ limit: out.max_bytes, saved: (d) => { history.pushState(null, '', `/dosyalarim?id=${d.id}`); detail(d, out.max_bytes, true); scrollTo(0, 0) } }))),
      panel('Veri dosyalarım', `En çok ${out.max_datasets} dosya`, null, out.items.length ? grid([
        { label: 'Dosya', render: (r) => h('a', { href: `/dosyalarim?id=${r.id}`, 'data-nav': true }, r.title) },
        { label: 'Satır', num: true, render: (r) => num(r.rows) },
        { label: 'Kolonlar', render: (r) => ['number', 'text', 'date'].map((k) => [r.columns.filter((c) => c.type === k).length, KIND[k].toLocaleLowerCase('tr')]).filter(([n]) => n).map((x) => x.join(' ')).join(', ') },
        { label: 'Dönem', render: (r) => (r.first ? `${day(r.first)} – ${day(r.last)}` : '—') },
        { label: 'Paylaşım', render: (r) => (!r.owned ? `Sahibi: ${r.owner}` : r.groups.length ? `${r.groups.length} grup` : 'Kişisel') },
        { label: 'Rapor', num: true, render: (r) => (r.owned ? num(r.reports) : '—') },
        { label: 'Güncellendi', render: (r) => when(r.updated_at) },
      ], out.items, 'Veri dosyalarım') : empty('Henüz dosya yok', 'Yukarıdan bir Excel veya CSV dosyası seçin.')))
    } catch (e) { el.replaceChildren(failure(e, load)) }
  }
  load()
  return el
}
