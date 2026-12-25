// Görünüm: light | dark | system. Sayfa boyanmadan çalışması için modül değildir ve <head> içindedir.
(() => {
  const KEY = 'i-intelligence-theme', root = document.documentElement, system = matchMedia('(prefers-color-scheme: dark)')
  const read = () => { try { return localStorage.getItem(KEY) } catch { return null } }
  const known = (v) => (['light', 'dark'].includes(v) ? v : 'system')
  let choice = known(read())
  const apply = () => {
    const next = choice === 'system' ? (system.matches ? 'dark' : 'light') : choice
    if (root.dataset.theme !== next) {
      root.dataset.theme = next
      // Grafikler yeniden hesaplanmadan, yalnız yeni renklerle çizilir; ekrandaki iş kaybolmaz.
      document.querySelectorAll('.plot, .ramp').forEach((el) => el.dispatchEvent(new Event('recolor')))
    }
    document.querySelectorAll('select.theme-pick').forEach((el) => { el.value = choice })
  }
  system.addEventListener('change', apply)
  addEventListener('storage', (e) => { if (e.key === KEY || e.key === null) { choice = known(read()); apply() } }) // diğer sekmeler
  window.theme = {
    get choice() { return choice },
    get dark() { return root.dataset.theme === 'dark' },
    set(value) {
      choice = known(value)
      try { localStorage.setItem(KEY, choice) } catch { /* depolama kapalı */ }
      apply()
    },
  }
  apply()
})()