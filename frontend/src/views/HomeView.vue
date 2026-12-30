<template>
  <div class="home-page">
    <header>
      <div>
        <div class="date">{{ dateLine }}</div>
        <h1>{{ greeting }}，{{ userStore.username || '朋友' }}</h1>
      </div>
      <button class="compose" @click="go('/chat')"><AppIcon name="plus" />聊天记账</button>
    </header>

    <button class="overview" :aria-busy="loading" :disabled="loading && !glance" @click="glance ? go('/ledger') : loadGlance()">
      <span>本月支出</span>
      <strong>{{ glance ? '¥ ' + fmt(glance.month_spend) : '—' }}</strong>
      <span v-if="glance" class="details">
        <span>今日支出<b>¥ {{ fmt(glance.today_spend) }}</b></span>
        <span v-if="glance.budget_remaining != null">
          剩余预算<b :class="{ over: glance.budget_remaining < 0 }">¥ {{ fmt(glance.budget_remaining) }}</b>
        </span>
      </span>
      <span v-else>{{ loading ? '正在读取账本…' : '加载失败，点击重试' }}</span>
    </button>

    <aside v-if="showLlmHint">
      <img src="/favicon.ico" alt="" width="34" height="34">
      <div>还没配置 AI 模型<small>可选择系统默认模型，开启聊天记账、月报和财务体检。</small></div>
      <el-button size="small" type="primary" @click="openLlmConfig">去配置</el-button>
      <button aria-label="暂不配置" @click="dismissLlmHint">×</button>
    </aside>

    <h2>常用功能</h2>
    <nav aria-label="常用功能">
      <router-link v-for="tile in visibleTiles" :key="tile.path" :to="tile.path" class="tile">
        <span class="icon" :style="{ color: tile.color }"><AppIcon :name="tile.path.slice(1)" /></span>
        <span>{{ tile.label }}<small>{{ tile.desc }}</small></span>
        <AppIcon class="arrow" name="arrow" />
      </router-link>
    </nav>
  </div>
</template>

<script setup>
import { computed, ref, onActivated } from 'vue'
import { useRouter } from 'vue-router'
import { useUserStore } from '@/stores/user'
import api from '@/api'
import bus from '@/event-bus'
import AppIcon from '@/components/AppIcon.vue'

const router = useRouter()
const userStore = useUserStore()
const TILES = [
  { path: '/ledger', label: '账本管理', desc: '收支明细、预算与图表', color: '#108974' },
  { path: '/investment', label: '投资理财', desc: '持仓、攒钱目标与 AI 顾问', color: '#5868ca' },
  { path: '/reports', label: '月度报告', desc: '本月回顾与 AI 月报', color: '#c27926' },
  { path: '/travel', label: '旅行计划', desc: '行程、手记与打包清单', color: '#b75d88' },
  { path: '/admin', label: '用户管理', desc: '用户与模型用量', color: '#40849f', adminOnly: true },
]
const visibleTiles = computed(() =>
  TILES.filter(t => !t.adminOnly || userStore.isAdmin),
)

// 问候语随时段变化,比一成不变的"你好"更像有人在等你回来
const greeting = computed(() => {
  const h = new Date().getHours()
  if (h < 5) return '夜深了'
  if (h < 11) return '早上好'
  if (h < 13) return '中午好'
  if (h < 18) return '下午好'
  return '晚上好'
})

const dateLine = new Date().toLocaleDateString('zh-CN', {
  month: 'long', day: 'numeric', weekday: 'long',
})

function go(path) {
  router.push(path)
}

const glance = ref(null)
const loading = ref(false)
const fmt = n => Number(n).toLocaleString('zh-CN', {
  minimumFractionDigits: 2, maximumFractionDigits: 2,
})
let requestId = 0
async function loadGlance() {
  const id = ++requestId
  loading.value = true
  try {
    const res = await api.get('/api/stats/today', { silent: true })
    if (id === requestId) glance.value = res.data
  } catch {
    if (id === requestId) glance.value = null
  } finally {
    if (id === requestId) loading.value = false
  }
}

onActivated(loadGlance)

// ── 未配置 AI 的温和提示 ──
// llmConfig 为 null 表示用户还没做过选择(既没自配也没点"用系统默认")。
// 「×」只在本次会话内静音,下次打开还会轻轻提醒一次。
const llmHintDismissed = ref(!!sessionStorage.getItem('llmHintDismissed'))
const showLlmHint = computed(() => !llmHintDismissed.value && !userStore.llmConfig)

function openLlmConfig() {
  bus.emit('open-llm-config')
}
function dismissLlmHint() {
  llmHintDismissed.value = true
  try { sessionStorage.setItem('llmHintDismissed', '1') } catch { /* ignore */ }
}
</script>

<style scoped>
.home-page { max-width: 1060px; margin: auto; padding: clamp(6px, 3vw, 44px) clamp(0px, 2vw, 32px); }
header, aside, .compose, .tile, .icon, .details { display: flex; align-items: center; }
header { justify-content: space-between; gap: 12px; margin-bottom: 26px; }
.date, small { color: var(--color-text-muted); font-size: 14px; font-weight: 500; }
h1 { font-size: clamp(22px, 2.5vw, 32px); margin: 6px 0 0; overflow-wrap: anywhere; }
h2 { font-size: 18px; margin: 32px 0 16px; }
button { font: inherit; cursor: pointer; border: none; background: transparent; color: inherit; }
.compose {
  background: var(--color-primary); color: var(--on-primary, white); gap: 6px; font-size: 15px; font-weight: 700;
  border-radius: 13px; padding: 13px 20px; flex: none;
}
.compose:hover { background: var(--color-primary-dark); }
.overview {
  width: 100%; text-align: left; color: #ebfff9; display: flex; flex-direction: column;
  align-items: flex-start; justify-content: center; min-height: 260px; padding: 32px 4%;
  background: linear-gradient(90deg,#104a4c calc(100% - 519px), transparent calc(100% - 250px)),
              url('@/assets/decor/lake.svg') right center / auto 260px no-repeat, #104a4c;
  border-radius: 24px; font-size: 15px; font-variant-numeric: tabular-nums;
}
.overview strong { font-size: clamp(32px,4vw,50px); margin: 4px 0 25px; color: white; }
.details { font-size: 14px; gap: 20px; }
.details span + span { border-left: 1px solid #ffffff50; padding-left: 20px; }
.details b { display: block; margin-top: 5px; font-size: 20px; }
.over { color: #ffbe9a; }
aside, .tile {
  background: var(--color-surface); border: 1px solid var(--color-border-light);
  border-radius: var(--radius-card); box-shadow: var(--shadow-card);
}
aside { padding: 12px 16px; margin-top: 16px; font-size: 14px; gap: 10px; }
aside div { flex: 1; }
aside button:last-child { font-size: 20px; }
nav { display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 16px; }
.tile { text-decoration: none; color: inherit; font-weight: 700; gap: 16px; padding: 24px; transition: box-shadow .16s, border-color .16s; }
.tile:hover { box-shadow: var(--shadow-card-hover); border-color: var(--color-primary); }
.icon { border-radius: 15px; width: 50px; height: 50px; justify-content: center; background: color-mix(in srgb, currentColor 12%, white); flex: none; }
.icon svg { width: 26px; height: 26px; }
.arrow { color: var(--color-text-muted); margin-left: auto; flex: none; }
small { display: block; margin-top: 5px; font-size: 13px; }
@media (max-width: 1024px) {
  .home-page { padding: 12px 0; }
  .overview { background-position: center, right -65px center; }
  .tile { padding: 16px; gap: 12px; }
}
@media (max-width: 640px) {
  .compose { padding: 11px 12px; font-size: 14px; }
  header { margin-bottom: 18px; }
  .overview {
    background-image: linear-gradient(90deg,#104a4c 18%, transparent 85%),linear-gradient(0deg,#104a4c 8%,transparent 64%),url('@/assets/decor/lake.svg');
    background-size: cover,cover,auto 85%; background-position: center, center, right -34px top;
    padding: 22px 18px; min-height: 210px; border-radius: 18px;
  }
  .overview strong { font-size: 30px; text-shadow: 0 1px 5px #104a4c; }
  .details { font-size: 13px; gap: 12px; flex-wrap: wrap; }
  .details span + span { padding-left: 12px; }
  .details b { font-size: 17px; }
  nav { gap: 10px; }
  .tile { flex-direction: column; align-items: flex-start; padding: 14px; font-size: 15px; }
  .icon { width: 40px; height: 40px; border-radius: 12px; }
  .icon svg { width: 22px; height: 22px; }
  small { font-size: 12px; }
  .arrow, aside small { display: none; }
  h2 { margin: 22px 0 12px; }
}
</style>
