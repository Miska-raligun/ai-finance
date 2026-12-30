// 入口、主题面板和所有爱音组件共用同一个主题，避免启动时短暂显示上一次的手动选择。
import { computed, ref, watch } from 'vue'

const seasons = ['winter', 'spring', 'summer', 'autumn']
const portraits = import.meta.glob('./assets/decor/*.webp', {
  eager: true, query: '?url', import: 'default',
})

function seasonNow() {
  // 本地月份从 0 开始，12 月和次年 1、2 月同属冬季。
  return seasons[Math.floor((new Date().getMonth() + 1) / 3) % 4]
}

function read(key) {
  try { return localStorage.getItem(key) } catch { return null }
}

const saved = read('theme')
export const auto = ref(read('theme_auto') === '1')
export const current = ref(auto.value ? seasonNow()
  : seasons.includes(saved) || saved === 'dark' ? saved : 'default')

// Vite 只把带哈希的 URL 写入脚本。由浏览器根据当前主题和屏幕宽度选择图片。
export const anon = computed(() => {
  const key = seasons.includes(current.value) ? current.value : 'anon'
  const path = './assets/decor/' + key
  return {
    full: portraits[path + '.webp'],
    small: portraits[path + '-small.webp'],
    face: portraits[path + '-face.webp'],
  }
})
export const avatarSrc = computed(() => anon.value.face)

export function apply(theme) {
  current.value = theme
  auto.value = false
  clearTimeout(timer)
  try {
    localStorage.removeItem('theme_auto')
    localStorage.setItem('theme', theme)
  } catch { /* 存储不可用时，仍保留本次选择 */ }
}

export function onAutoChange(enabled) {
  if (!enabled) {
    apply(current.value)
    return
  }
  auto.value = true
  syncSeason()
  try { localStorage.setItem('theme_auto', '1') } catch { /* 仅本次会话 */ }
}

let timer
function syncSeason() {
  clearTimeout(timer)
  if (!auto.value) return
  current.value = seasonNow()
  // 只在午夜唤醒一次，后台休眠时由 visibilitychange 恢复。
  const midnight = new Date()
  midnight.setHours(24, 0, 0, 0)
  timer = setTimeout(syncSeason, midnight.getTime() - Date.now())
}

export function startTheme() {
  const stop = watch(current, theme => {
    if (theme === 'default') document.body.removeAttribute('data-theme')
    else document.body.dataset.theme = theme
  }, { immediate: true, flush: 'sync' })
  syncSeason()
  document.addEventListener('visibilitychange', syncSeason)
  window.addEventListener('pageshow', syncSeason)
  if (import.meta.hot) import.meta.hot.dispose(() => {
    stop()
    clearTimeout(timer)
    document.removeEventListener('visibilitychange', syncSeason)
    window.removeEventListener('pageshow', syncSeason)
  })
}
