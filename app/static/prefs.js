// Bu tarayıcıda saklanan tercihler. Görünüm (theme.js) ilk boyamadan önce okunduğu için ayrı anahtardadır.
const KEY = 'i-intelligence-prefs', NAV = 'i-intelligence-nav'
const DEFAULTS = { start: '/', days: 90, density: 'normal' }
const store = {
  get: (k) => { try { return localStorage.getItem(k) } catch { return null } },
  set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v) } catch { /* depolama kapalı */ } },
}
const root = document.documentElement

function read() {
  try { return { ...DEFAULTS, ...JSON.parse(store.get(KEY)) } } catch { return { ...DEFAULTS } }
}
export const prefs = {
  get start() { return read().start },
  get days() { return read().days },
  get density() { return read().density },
  get nav() { return root.dataset.nav === 'open' ? 'open' : '' },
  set(patch) {
    store.set(KEY, JSON.stringify({ ...read(), ...patch }))
    apply()
  },
  setNav(value) {
    root.dataset.nav = value
    store.set(NAV, value)
  },
  reset() {
    store.set(KEY, null)
    prefs.setNav('')
    window.theme.set('system')
    apply()
  },
}
const apply = () => { root.dataset.density = read().density }
root.dataset.nav = store.get(NAV) ?? ''
apply()
