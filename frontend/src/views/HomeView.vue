<template>
  <div class="home-page">
    <header>
      <h1><AppIcon :name="night ? 'moon' : 'sun'" />{{ greeting }}，{{ userStore.username || '朋友' }}</h1>
      <router-link class="compose" to="/chat"><AppIcon name="plus" />聊天记账</router-link>
    </header>

    <section class="stage" aria-label="爱音的记账提醒">
      <picture>
        <source media="(max-width: 740px)" :srcset="anon.small">
        <img class="anon" :src="anon.full" fetchpriority="high" alt="千早爱音">
      </picture>
      <div class="dialogue">
        <span class="name">千早爱音</span>
        <p class="speech" aria-live="polite"><span v-for="line in lines" :key="line">{{ line }}</span></p>
        <router-link to="/chat" class="talk">和爱音聊聊<AppIcon name="arrow" /></router-link>
      </div>
      <svg class="autograph" viewBox="0 0 130 75" aria-hidden="true">
        <path d="M8 59Q46-18 40 16L35 60M11 45L53 33M45 49Q61 14 49 51Q69 22 64 37T79 39Q78 29 73 39T82 42Q86 35 79 34M83 40Q99 16 89 41Q108 13 103 30T126 21M24 67Q57 51 126 43M58 67L100 55"/>
      </svg>
    </section>

    <button class="overview" :aria-busy="loading" :disabled="loading && !glance"
            @click="glance ? router.push('/ledger') : loadGlance()">
      <template v-if="glance">
        <span class="stat">
          <span><AppIcon name="bag" />本月支出</span>
          <b>¥ {{ fmt(glance.month_spend) }}</b>
        </span>
        <span class="stat">
          <span><AppIcon name="reports" />今日支出</span>
          <b>¥ {{ fmt(glance.today_spend) }}</b>
        </span>
        <span class="stat">
          <span><AppIcon name="ledger" />剩余预算</span>
          <template v-if="glance.budget_remaining != null">
            <b :class="{ over: glance.budget_remaining < 0 }">¥ {{ fmt(glance.budget_remaining) }}</b>
            <span class="meter" :title="'已用预算 ' + usedPct + '%'" aria-hidden="true">
              <i :style="{ width: Math.min(100, usedPct) + '%' }"></i>
            </span>
          </template>
          <b v-else class="not-set">去设置预算 ›</b>
        </span>
      </template>
      <span v-else class="retry">{{ loading ? '正在读取账本…' : '加载失败，点击重试' }}</span>
    </button>
    <aside v-if="showLlmHint">
      <img :src="anon.face" alt="" width="34" height="34">
      <div>还没配置 AI 模型<small>可选择系统默认模型，开启聊天记账、月报和财务体检。</small></div>
      <el-button size="small" type="primary" @click="openLlmConfig">去配置</el-button>
      <button aria-label="暂不配置" @click="dismissLlmHint">×</button>
    </aside>

    <h2>常用功能</h2>
    <nav aria-label="常用功能">
      <router-link v-for="tile in visibleTiles" :key="tile.path" :to="tile.path" class="tile" :title="tile.desc">
        <span class="icon" :style="{ color: tile.color }"><AppIcon :name="tile.path.slice(1)" /></span>
        <span>{{ tile.label }}</span>
        <AppIcon class="arrow" name="arrow" />
      </router-link>
    </nav>
  </div>
</template>

<script setup>
import { anon, current } from '@/theme'
import { computed, ref, onActivated } from 'vue'
import { useRouter } from 'vue-router'
import { useUserStore } from '@/stores/user'
import api from '@/api'
import bus from '@/event-bus'
import AppIcon from '@/components/AppIcon.vue'

const router = useRouter()
const userStore = useUserStore()
const TILES = [
  { path: '/ledger', label: '账本管理', desc: '收支明细、预算与图表', color: '#ec4679' },
  { path: '/investment', label: '投资理财', desc: '持仓、攒钱目标与 AI 顾问', color: '#3388bb' },
  { path: '/reports', label: '月度报告', desc: '本月回顾与 AI 月报', color: '#ef9a39' },
  { path: '/travel', label: '旅行计划', desc: '行程、手记与打包清单', color: '#2ca9ad' },
  { path: '/admin', label: '用户管理', desc: '用户与模型用量', color: '#40849f', adminOnly: true },
]
const visibleTiles = computed(() =>
  TILES.filter(t => !t.adminOnly || userStore.isAdmin),
)

const hour = ref(new Date().getHours())
const night = computed(() => hour.value < 5 || hour.value >= 18)
const greeting = computed(() => {
  if (hour.value < 5) return '夜深了'
  if (hour.value < 11) return '早上好'
  if (hour.value < 13) return '中午好'
  if (hour.value < 18) return '下午好'
  return '晚上好'
})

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

onActivated(() => {
  hour.value = new Date().getHours()
  loadGlance()
})

const usedPct = computed(() => {
  const stats = glance.value
  if (!stats?.budget_total) return 0
  return Math.max(0, Math.round(stats.month_spend / stats.budget_total * 100))
})

// 台词只读取速览数据，不给外部模型传递账本，也不等待额外请求。
const lines = computed(() => {
  const stats = glance.value
  const encore = {
    spring: '记完账，一起去看樱花吧♪',
    summer: '冰汽水的钱也记上了吗？',
    autumn: '记完账，去踩落叶吧♪',
    winter: '记完这笔就把手揣回兜里吧♪',
  }[current.value]
  if (!stats) return ['今天的账，交给我吧！', '练吉他之前先记一笔♪']
  if (stats.budget_remaining != null && stats.budget_remaining < 0) return ['诶，这个月超预算啦！', '一起看看花在哪了吧？']
  if (stats.budget_remaining === 0) return ['这个月的预算刚好用完！', '下次买东西前，先问问我？']
  if (usedPct.value >= 90) return ['这个月的预算快用完啦。', '剩下的日子，一起省着点♪']
  if (!stats.today_spend) return ['今天还没记支出呢。', encore || '有想让我记下来的事吗？']
  if (stats.today_spend < 50) return ['诶，今天只花了 ' + fmt(stats.today_spend) + ' 元？', encore || '看来我的理财指导很有效嘛♪']
  return ['今天已记了 ' + fmt(stats.today_spend) + ' 元。', encore || '还有漏掉的账吗？我来记♪']
})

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
.home-page {
  max-width: 1280px;
  margin: auto;
  padding: 0 clamp(0px, 1.2vw, 22px) 18px;
  color: var(--color-text-strong);
  container-type: inline-size;
}
header, .compose, .talk, .tile, aside, .stat > span:first-child { display: flex; align-items: center; }
a { text-decoration: none; color: inherit; }
button { font: inherit; color: inherit; border: 0; cursor: pointer; background: transparent; }
header { justify-content: space-between; gap: 12px; padding: 10px 0 26px; }
h1 { font-size: clamp(23px, 3.4cqw, 42px); margin: 0; overflow-wrap: anywhere; }
h1 svg { color: var(--color-primary); width: 1.1em; height: 1.1em; vertical-align: -.16em; margin-right: .38em; }
.compose, .talk {
  width: fit-content;
  gap: 8px;
  font-weight: 750;
  flex: none;
  padding: 12px 22px;
  border-radius: 12px;
}
.compose { background: var(--color-primary); color: var(--on-primary, white); }
.compose:hover { background: var(--color-primary-dark); }
.stage {
  position: relative;
  isolation: isolate;
  background: var(--stage-art) center / 100% 100%, var(--stage-sky);
  border-radius: 20px;
  color: #191b35;
  display: flex;
  align-items: center;
  min-height: 36cqw;
}
:global(body[data-theme="dark"] .home-page .stage) {
  background-color: #34304f;
  background-image: url('@/assets/decor/stage.svg'), linear-gradient(120deg, #251e39, #673559 60%, #353767);
  background-blend-mode: soft-light, normal;
}
.anon {
  position: absolute;
  bottom: 0;
  right: 0;
  width: 64%;
  pointer-events: none;
  border-radius: 0 0 20px 0;
  z-index: -1;
}
.dialogue { padding: 2.5cqw 0 6.2cqw 3cqw; max-width: 48%; }
.name {
  display: inline-block;
  position: relative;
  transform: rotate(-6deg);
  font-weight: 850;
  font-size: clamp(17px, 2.6cqw, 34px);
  padding: .16em 1em;
  letter-spacing: .08em;
  background: var(--stage-label, linear-gradient(105deg,#e3426b,#d63062));
  color: white;
}
.name::before, .name::after {
  content: "";
  position: absolute;
  width: 32%;
  height: 41%;
  background: #f2d7b7cb;
  top: -8%;
  left: -13%;
  transform: rotate(-14deg);
}
.name::after { left: 83%; top: 70%; transform: rotate(-20deg); }
.speech {
  position: relative;
  background: #fffcfd;
  border: 2px solid;
  border-radius: 2em;
  padding: .85em 1.16em;
  margin: 1.9cqw 0 2.9cqw;
  font-size: clamp(16px, 2.47cqw, 32px);
  font-weight: 800;
  line-height: 1.55;
  overflow-wrap: anywhere;
  text-wrap: balance;
}
.speech span { display: block; }
.speech::after {
  content: "";
  position: absolute;
  right: -.52em;
  top: 40%;
  width: .85em;
  height: .85em;
  border: solid;
  border-width: 2px 2px 0 0;
  background: inherit;
  transform: scaleX(1.32) rotate(45deg);
}
.talk {
  background: #fff9;
  border: 2px solid;
  border-radius: 40px;
  padding: .5em 1.25em;
  font-size: clamp(14px,1.72cqw,22px);
}
.talk:hover { background: white; }
.talk svg { transform: rotate(-45deg); }
.autograph {
  position: absolute;
  width: 11%;
  bottom: 4%;
  right: 2%;
  fill: none;
  stroke: #1879ba;
  stroke-width: 3;
  stroke-linecap: round;
  filter: drop-shadow(0 0 3px white);
}
.overview, aside, .tile {
  border: 1px solid var(--color-border-light);
  background: var(--color-surface);
  box-shadow: var(--shadow-card);
  border-radius: var(--radius-card);
}
.overview {
  margin: 18px 0 0;
  display: grid;
  grid-template-columns: repeat(3, minmax(0,1fr));
  width: 100%;
  padding: 2cqw 0;
  text-align: left;
  min-height: 12cqw;
}
.stat { padding: 0 3cqw; font-size: clamp(14px,1.8cqw,23px); font-weight: 650; }
.stat + .stat { border-left: 1px solid var(--color-border); }
.stat > span:first-child { gap: .5em; }
.stat svg { width: 1.24em; height: 1.24em; color: #ec4679; }
.stat:nth-child(2) svg { color: var(--anon-blue); }
.stat b {
  display: block;
  font-size: clamp(19px,3.65cqw,48px);
  font-weight: 850;
  margin-top: .13em;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.stat .not-set { font-size: 1em; color: var(--color-primary); margin-top: .6em; }
.over { color: var(--color-error); }
.meter { display: block; height: 7px; border-radius: 10px; background: var(--color-surface-2); margin-top: .32em; }
.meter i { display: block; height: 100%; border-radius: inherit; background: linear-gradient(90deg,#fa7194,var(--anon-pink)); }
.retry { grid-column: 1 / -1; align-self: center; text-align: center; }
aside { padding: 12px 16px; margin-top: 16px; font-size: 14px; gap: 10px; }
aside div { flex: 1; }
aside img { border-radius: 50%; }
aside small { display: block; color: var(--color-text-muted); margin-top: 4px; }
aside button:last-child { font-size: 20px; }
h2 { margin: 22px 0 14px; font-size: clamp(19px,2.45cqw,30px); }
nav { display: grid; grid-template-columns: repeat(auto-fit,minmax(18%,1fr)); gap: 1.3cqw; }
.tile { padding: 1.85cqw 1.4cqw; gap: 1cqw; font-size: clamp(14px,1.65cqw,22px); font-weight: 750; }
.icon { display: flex; }
.icon svg { width: 1.8em; height: 1.8em; }
.arrow { margin-left: auto; width: 1em; }
.tile:hover, .overview:hover { border-color: var(--color-primary); box-shadow: var(--shadow-card-hover); }
@container (max-width: 830px) {
  nav { grid-template-columns: repeat(2,minmax(0,1fr)); gap: 12px; }
  .tile { padding: 14px; gap: 10px; }
  .speech { font-size: 2.65cqw; }
  .stat { padding: 0 2cqw; }
  .stat b { font-size: 3.5cqw; }
}
@container (max-width: 610px) {
  header { padding: 6px 0 16px; }
  h1 { font-size: clamp(17px,5.4cqw,24px); }
  .compose { padding: 10px 12px; gap: 3px; font-size: 14px; }
  .stage { min-height: 64cqw; overflow: hidden; background-size: auto 100%, cover; }
  .anon { width: 96%; right: -18%; }
  .dialogue { max-width: 52%; padding: 4cqw 0 5cqw 3cqw; }
  .name { font-size: 4.4cqw; }
  .speech { font-size: clamp(13px,3.8cqw,18px); border-width: 1.5px; border-radius: 16px; padding: .68em; margin: 3cqw 0; }
  .talk { font-size: 13px; padding: .4em .85em; border-width: 1.5px; gap: 3px; }
  .talk svg { width: 16px; }
  .autograph { display: none; }
  .overview { margin-top: 12px; padding: 14px 0; min-height: 83px; }
  .stat { font-size: clamp(12px,3.3cqw,16px); }
  .stat b { font-size: clamp(13px,4.1cqw,22px); margin-top: 6px; }
  .stat .not-set { font-size: 12px; }
  .meter { height: 4px; }
  aside small { display: none; }
  nav { gap: 10px; }
  h2 { margin: 18px 0 10px; }
  .tile { gap: 7px; padding: 19px 10px; }
}
</style>
