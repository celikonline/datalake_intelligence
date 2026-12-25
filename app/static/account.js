// Profil ve Ayarlar ekranları. Kimlik ve roller DMS'ten gelir, burada değiştirilmez.
import { button, h, icon, notice, panel } from './ui.js'
import { PERIODS } from './reports.js'
import { prefs } from './prefs.js'

export const PERMISSIONS = [
  ['catalog.read', 'Raporları ve veri kataloğunu görme'],
  ['report.write', 'Kendi raporlarını hazırlama ve paylaşma'],
  ['query.execute', 'Sorgu çalıştırma'],
  ['insights.ask', 'Yapay zekâya soru sorma'],
  ['pii.read', 'Kişisel verileri maskesiz görme'],
  ['audit.read', 'Denetim kaydını görme'],
  ['pipeline.run', 'Veri aktarımını başlatma'],
  ['source.manage', 'Veri kaynaklarını yönetme'],
  ['model.promote', 'Modelleri yayına alma'],
]

export const initials = (name) => {
  const words = name.trim().split(/\s+/)
  return [words[0], words.length > 1 && words.at(-1)].filter(Boolean).map((w) => w[0]).join('').toLocaleUpperCase('tr')
}
export const avatar = (name) => h('span', { class: 'avatar', 'aria-hidden': 'true' }, initials(name))

const LOOKS = [['light', 'Açık'], ['dark', 'Koyu'], ['system', 'Sistem ayarı']]
/** theme-pick sınıfı sayesinde bütün görünüm seçicileri theme.js ile eş kalır. */
export function themePick() {
  const { theme } = window
  const el = h('select', { class: 'input theme-pick', 'aria-label': 'Görünüm', onchange: () => theme.set(el.value) }, LOOKS.map(([value, label]) => h('option', { value }, label)))
  el.value = theme.choice
  return el
}

export function profile(me) {
  const list = (items) => h('dl', {}, items.map(([k, v]) => [h('dt', {}, k), h('dd', {}, v)]))
  return h('div', { class: 'stack' },
    h('section', { class: 'panel identity' }, avatar(me.name),
      h('div', { class: 'grow' }, h('h2', {}, me.name), h('div', { class: 'muted' }, me.username)),
      h('div', { class: 'row' }, me.roles.map((r) => h('span', { class: 'pill' }, r)))),
    h('div', { class: 'grid2' },
      panel('Hesap', 'Bilgileriniz Sense DMS’ten alınır', null, h('div', { class: 'body stack' },
        list([['Ad', me.name], ['Kullanıcı adı', me.username], ['Kurum', me.tenant || '—'], ['Roller', me.roles.join(', ')], ['Oturum süresi', 'Girişten sonra 8 saat']]),
        me.dms_url && h('div', {}, h('a', { class: 'btn', href: me.dms_url, target: '_blank', rel: 'noopener' }, 'Bilgileri DMS’te düzenle', icon('launch'))))),
      panel('Yetkiler', 'DMS gruplarınıza göre belirlenir', null, h('ul', { class: 'grants' }, PERMISSIONS.map(([key, label]) => {
        const on = me.permissions.includes(key)
        return h('li', {}, h('span', { class: 'grow' }, label), h('span', { class: `pill ${on ? 'ok' : ''}` }, on ? 'Var' : 'Yok'))
      })))))
}

export function settings(sections) {
  const el = h('div', { class: 'stack' }), saved = h('div', { 'aria-live': 'polite' })
  const note = (text) => saved.replaceChildren(notice(text))
  const select = (label, value, options, save) => {
    const box = h('select', { class: 'input', 'aria-label': label, onchange: () => { save(box.value); note(`${label} kaydedildi.`) } }, options.map(([v, text]) => h('option', { value: v }, text)))
    box.value = String(value)
    if (box.selectedIndex < 0) box.selectedIndex = 0
    return box
  }
  const line = (title, text, control) => h('div', { class: 'setting' }, h('div', {}, h('h3', {}, title), h('p', { class: 'muted' }, text)), control)
  const render = () => {
    const look = themePick()
    look.addEventListener('change', () => note('Görünüm kaydedildi.'))
    const start = h('select', { class: 'input', 'aria-label': 'Başlangıç sayfası', onchange: () => { prefs.set({ start: start.value }); note('Başlangıç sayfası kaydedildi.') } },
      h('option', { value: '/' }, 'Ana sayfa'),
      sections.flatMap((s) => s.groups).map(([title, items]) => h('optgroup', { label: title }, items.map(([path, label]) => h('option', { value: path }, label)))))
    start.value = prefs.start
    if (start.selectedIndex < 0) start.value = '/'
    el.replaceChildren(saved,
      panel('Görünüm', null, null,
        line('Tema', 'Sistem ayarı, bilgisayarınızın açık veya koyu tercihini izler.', look),
        line('Tablo sıklığı', 'Sık görünüm, ekrana daha çok satır sığdırır.', select('Tablo sıklığı', prefs.density, [['normal', 'Normal'], ['compact', 'Sık']], (density) => prefs.set({ density }))),
        line('Yan menü', 'Geniş ekranda menünün ikon veya tam görünümü.', select('Yan menü', prefs.nav, [['', 'Yalnız ikonlar'], ['open', 'İkonlar ve adlar']], prefs.setNav))),
      panel('Çalışma tercihleri', null, null,
        line('Başlangıç sayfası', 'Giriş yaptıktan sonra açılacak ekran.', start),
        line('Rapor dönemi', 'Dönem seçilebilen hazır raporlar bu aralıkla açılır.', select('Rapor dönemi', prefs.days, PERIODS, (d) => prefs.set({ days: +d })))),
      panel('Tercihleri sıfırla', 'Ayarlar bu tarayıcıda saklanır; başka bilgisayara taşınmaz.', button('Varsayılana dön', () => { prefs.reset(); render(); note('Varsayılan ayarlara dönüldü.') })))
  }
  render()
  return el
}
