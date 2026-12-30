<!-- src/App.vue -->
<template>
  <el-container style="height: 100vh; height: 100dvh">
    <!-- PC 侧边栏 -->
    <el-aside v-if="!isMobile && !isBare" width="220px" class="app-aside">
      <router-link class="brand" to="/home" title="回到首页">
        <img src="/pick.svg" width="45" height="45" alt="">
        <span class="brand-name">Anon<small>FINANCE</small></span>
      </router-link>
      <nav class="side-nav" aria-label="主导航">
        <router-link to="/home" class="nav-item" :class="{ active: route.path === '/home' }" :aria-current="route.path === '/home' ? 'page' : null">
          <AppIcon name="home" /> 首页
        </router-link>
        <router-link to="/chat" class="nav-item" :class="{ active: route.path === '/chat' }" :aria-current="route.path === '/chat' ? 'page' : null">
          <AppIcon name="chat" /> 聊天记账
        </router-link>
        <router-link to="/ledger" class="nav-item" :class="{ active: route.path === '/ledger' }" :aria-current="route.path === '/ledger' ? 'page' : null">
          <AppIcon name="ledger" /> 账本管理
        </router-link>
        <router-link to="/investment" class="nav-item" :class="{ active: route.path === '/investment' }" :aria-current="route.path === '/investment' ? 'page' : null">
          <AppIcon name="investment" /> 投资理财
        </router-link>
        <router-link to="/reports" class="nav-item" :class="{ active: route.path === '/reports' }" :aria-current="route.path === '/reports' ? 'page' : null">
          <AppIcon name="reports" /> 月度报告
        </router-link>
        <router-link to="/travel" class="nav-item" :class="{ active: route.path === '/travel' }" :aria-current="route.path === '/travel' ? 'page' : null">
          <AppIcon name="travel" /> 旅行计划
        </router-link>
        <router-link v-if="isAdmin" to="/admin" class="nav-item" :class="{ active: route.path === '/admin' }" :aria-current="route.path === '/admin' ? 'page' : null">
          <AppIcon name="admin" /> 用户管理
        </router-link>
      </nav>

      <!-- 中间装饰：Anon 提示卡（点头像换一句）+ 实时时钟
           填充 nav 与 footer 之间的视觉空白 -->
      <div class="side-mid">
        <div class="side-tip">
          <img
            src="@/assets/decor/anon-face.webp"
            class="side-tip-avatar"
            :class="{ 'is-loading': tipLoading }"
            alt="点击换一句"
            title="点击让 Anon 换一句"
            @click="refreshTip"
          >
          <div class="side-tip-bubble">
            <div class="side-tip-text">{{ tip }}</div>
          </div>
        </div>
        <div class="side-clock" aria-hidden="true">
          <span class="clock-time">{{ clockTime }}</span>
          <span class="clock-date">{{ clockDate }}</span>
        </div>
      </div>

      <div class="side-footer">
        <div class="user-info">
          <div class="user-avatar">{{ username.slice(0, 1).toUpperCase() }}</div>
          <div class="user-name">{{ username }}</div>
        </div>
        <div class="side-actions">
          <button class="side-btn primary" @click="showDecisionHelper = true"><AppIcon name="chat" /> 买之前问一下</button>
          <button class="side-btn" @click="showCheckup = true"><AppIcon name="check" /> 财务体检</button>
          <!-- 两个不常用的入口并排,侧栏高度不变 -->
          <div class="side-row">
            <button class="side-btn" @click="showThemePicker = true"><AppIcon name="theme" /> 主题</button>
            <button class="side-btn" @click="showApiTokens = true"><AppIcon name="key" /> 令牌</button>
          </div>
          <button class="side-btn" @click="openConfigPanel"><AppIcon name="config" /> 模型配置</button>
          <button class="side-btn danger" @click="logout"><AppIcon name="exit" /> 退出登录</button>
        </div>
        <!-- 海浪条带：sidebar 底部装饰 -->

      </div>
    </el-aside>

    <!-- 移动端侧边抽屉 -->
    <el-drawer
      v-if="isMobile && !isBare"
      v-model="showDrawer"
      :with-header="false"
      size="240px"
      class="mobile-drawer"
      direction="ltr"
    >
      <div class="app-aside drawer-inner">
        <div class="brand">
          <img src="/pick.svg" width="45" height="45" alt="">
          <span class="brand-name">Anon<small>FINANCE</small></span>
        </div>
        <nav class="side-nav">
          <router-link to="/home" class="nav-item" :class="{ active: route.path === '/home' }" @click="showDrawer=false">
            <AppIcon name="home" /> 首页
          </router-link>
          <router-link to="/chat" class="nav-item" :class="{ active: route.path === '/chat' }" @click="showDrawer=false">
            <AppIcon name="chat" /> 聊天记账
          </router-link>
          <router-link to="/ledger" class="nav-item" :class="{ active: route.path === '/ledger' }" @click="showDrawer=false">
            <AppIcon name="ledger" /> 账本管理
          </router-link>
          <router-link to="/investment" class="nav-item" :class="{ active: route.path === '/investment' }" @click="showDrawer=false">
            <AppIcon name="investment" /> 投资理财
          </router-link>
          <router-link to="/reports" class="nav-item" :class="{ active: route.path === '/reports' }" @click="showDrawer=false">
            <AppIcon name="reports" /> 月度报告
          </router-link>
          <router-link to="/travel" class="nav-item" :class="{ active: route.path === '/travel' }" @click="showDrawer=false">
            <AppIcon name="travel" /> 旅行计划
          </router-link>
          <router-link v-if="isAdmin" to="/admin" class="nav-item" :class="{ active: route.path === '/admin' }" @click="showDrawer=false">
            <AppIcon name="admin" /> 用户管理
          </router-link>
        </nav>

        <!-- 中间装饰：与 PC sidebar 一致 -->
        <div class="side-mid" aria-hidden="true">
          <div class="side-tip">
            <img src="@/assets/decor/anon-face.webp" class="side-tip-avatar" alt="" @click="refreshTip">
            <div class="side-tip-bubble">
              <div class="side-tip-text">{{ tip }}</div>
            </div>
          </div>
          <div class="side-clock">
            <span class="clock-time">{{ clockTime }}</span>
            <span class="clock-date">{{ clockDate }}</span>
          </div>
        </div>

        <div class="side-footer">
          <div class="user-info">
            <div class="user-avatar">{{ username.slice(0, 1).toUpperCase() }}</div>
            <div class="user-name">{{ username }}</div>
          </div>
          <div class="side-actions">
            <div class="side-row">
              <button class="side-btn" @click="showThemePicker = true; showDrawer=false"><AppIcon name="theme" /> 主题</button>
              <button class="side-btn" @click="showApiTokens = true; showDrawer=false"><AppIcon name="key" /> 令牌</button>
            </div>
            <button class="side-btn" @click="openConfigPanel(); showDrawer=false"><AppIcon name="config" /> 模型配置</button>
            <button class="side-btn danger" @click="logout"><AppIcon name="exit" /> 退出登录</button>
          </div>

        </div>
      </div>
    </el-drawer>

    <el-container style="flex-direction: column; overflow: hidden; min-width: 0;">
      <!-- 移动端顶部导航栏 -->
      <header v-if="isMobile && !isBare" class="mobile-topbar">
        <button class="topbar-menu-btn" @click="showDrawer = true" aria-label="打开菜单">☰</button>
        <span class="topbar-title">{{ topbarTitle }}</span>
        <button
          class="topbar-decide-btn checkup"
          @click="showCheckup = true"
          aria-label="财务体检"
          title="财务体检"
        ><AppIcon name="check" /></button>
        <button
          class="topbar-decide-btn"
          @click="showDecisionHelper = true"
          aria-label="买之前问一下"
          title="买之前问一下"
        ><AppIcon name="chat" /></button>
        <div class="topbar-user">{{ username.slice(0, 1).toUpperCase() }}</div>
      </header>

      <el-main :class="{ 'has-topbar': isMobile && !isBare, 'bare-main': isBare }">
        <router-view v-slot="{ Component }">
          <transition name="page" mode="out-in" appear>
            <keep-alive :max="3">
              <component :is="Component" :key="route.path" />
            </keep-alive>
          </transition>
        </router-view>

        <!-- LLM 配置弹窗 -->
        <el-dialog v-model="showConfig" title="⚙ LLM 配置" width="460px">
          <el-form label-width="100px" autocomplete="off">
            <el-form-item label="服务商">
              <el-select v-model="llmProvider" style="width: 100%" @change="onProviderChange">
                <el-option
                  v-for="p in providerOptions"
                  :key="p.value"
                  :value="p.value"
                  :label="p.label"
                />
              </el-select>
              <div class="provider-hint">{{ activeProviderDesc }}</div>
            </el-form-item>
            <el-form-item label="API URL">
              <el-input v-model="llmUrl" :placeholder="urlPlaceholder" autocomplete="off" />
            </el-form-item>
            <el-form-item label="API Key">
              <el-input v-model="llmKey" type="password" show-password autocomplete="new-password" />
            </el-form-item>
            <el-form-item label="模型名称">
              <el-input v-model="llmModel" :placeholder="modelPlaceholder" autocomplete="off" />
            </el-form-item>
            <el-form-item label="角色人设">
              <el-input v-model="llmPersona" type="textarea" :rows="2" placeholder="一个有点傲娇的财务顾问" autocomplete="off" />
            </el-form-item>
          </el-form>
          <template #footer>
            <el-button @click="useDefault">加载系统默认</el-button>
            <el-button type="primary" @click="saveConfig">保存配置</el-button>
          </template>
        </el-dialog>

        <!-- 主题切换器 -->
        <ThemePicker v-model="showThemePicker" />

        <!-- 决策助手：买之前问一下 -->
        <DecisionHelper v-model="showDecisionHelper" />

        <!-- 接入令牌：给 MCP 等外部系统用 -->
        <ApiTokens v-if="showApiTokensMounted" v-model="showApiTokens" />

        <!-- 财务体检：健康分 + 四维 + 趋势 -->
        <FinancialCheckup v-if="showCheckupMounted" v-model="showCheckup" />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup>
import { useRoute, useRouter } from 'vue-router'
import { ref, computed, onMounted, watch, onBeforeUnmount, onErrorCaptured, defineAsyncComponent } from 'vue'
import { storeToRefs } from 'pinia'
import { ElMessage } from 'element-plus'
import { useUserStore } from '@/stores/user'
import bus from '@/event-bus'
import AppIcon from '@/components/AppIcon.vue'
import ThemePicker from '@/components/ThemePicker.vue'
import DecisionHelper from '@/components/DecisionHelper.vue'
// 接入令牌弹窗不常用,按需加载
const ApiTokens = defineAsyncComponent(() => import('@/components/ApiTokens.vue'))
// FinancialCheckup 自带 ECharts 仪表 + 折线，挂在全局 App.vue 里会拖首屏。
// 改成异步组件——只有用户点「🩺 财务体检」按钮 v-model 切到 true 时才网络拉。
const FinancialCheckup = defineAsyncComponent(() => import('@/components/FinancialCheckup.vue'))

const route = useRoute()
// 「裸页」:登录页与公开分享页都不套应用外壳——分享页的访客不该看到
// 侧边栏里的账本/投资等入口,也不该发任何需要登录的请求。
// 路由组件是懒加载的,App.vue 挂载时首次导航可能还没解析完(route.path 仍是 '/'),
// 所以首帧用 location.pathname 兜底;SPA 内跳转时两者都会同步更新。
function _isBarePath(p) {
  return p === '/login' || p.startsWith('/s/')
}
const isBare = computed(() =>
  _isBarePath(route.path) ||
  (typeof window !== 'undefined' && _isBarePath(window.location.pathname)))
const router = useRouter()
const userStore = useUserStore()
const { isAdmin } = storeToRefs(userStore)

const username = computed(() => userStore.username)
const topbarTitle = computed(() => {
  const map = {
    '/travel': '旅行计划',
    '/chat': '聊天记账',
    '/ledger': '账本管理',
    '/investment': '投资理财',
    '/reports': '月度报告',
    '/admin': '用户管理',
  }
  return map[route.path] || 'Anon Finance'
})

const showConfig = ref(false)
const showThemePicker = ref(false)
const showDecisionHelper = ref(false)
const showApiTokens = ref(false)
const showApiTokensMounted = ref(false)
watch(showApiTokens, open => { if (open) showApiTokensMounted.value = true })
const showCheckup = ref(false)
const showCheckupMounted = ref(false)
watch(showCheckup, open => { if (open) showCheckupMounted.value = true })
const llmUrl = ref('')
const llmKey = ref('')
const llmModel = ref('')
const llmPersona = ref('')
const llmProvider = ref('openai')

// 三大 provider 协议族 + 常用预设。选择时自动填默认 url / model 提示。
const providerOptions = [
  { value: 'openai', label: 'OpenAI 兼容（DeepSeek / SiliconFlow / Qwen / Kimi / 智谱 / Ollama）',
    desc: '走 /chat/completions 协议；URL 填到 /chat/completions 完整地址。',
    urlExample: 'https://api.siliconflow.cn/v1/chat/completions',
    modelExample: 'Pro/deepseek-ai/DeepSeek-V3' },
  { value: 'anthropic', label: 'Anthropic Claude',
    desc: 'Claude Messages API（自动补全 /v1/messages）。',
    urlExample: 'https://api.anthropic.com',
    modelExample: 'claude-sonnet-4-5' },
  { value: 'gemini', label: 'Google Gemini',
    desc: 'generateContent API；API Key 通过 query 参数注入。',
    urlExample: 'https://generativelanguage.googleapis.com',
    modelExample: 'gemini-2.5-flash' },
]
const activeProvider = computed(
  () => providerOptions.find(p => p.value === llmProvider.value) || providerOptions[0],
)
const activeProviderDesc = computed(() => activeProvider.value.desc)
const urlPlaceholder = computed(() => activeProvider.value.urlExample)
const modelPlaceholder = computed(() => activeProvider.value.modelExample)

function onProviderChange() {
  // 切换 provider 时如果当前 url / model 是空或别家的预设，刷成新预设占位
  const p = activeProvider.value
  if (!llmUrl.value || providerOptions.some(o => llmUrl.value === o.urlExample)) {
    llmUrl.value = p.urlExample
  }
  if (!llmModel.value || providerOptions.some(o => llmModel.value === o.modelExample)) {
    llmModel.value = p.modelExample
  }
}
const isMobile = ref(window.innerWidth < 768)
const showDrawer = ref(false)

function updateIsMobile() {
  isMobile.value = window.innerWidth < 768
}
// 防抖：resize 触发频率极高，原始监听会让 ECharts 等组件被反复 resize。
// 拖动窗口时延迟 150ms 仅响应最后一次。
let _resizeTimer = null
function onResize() {
  if (_resizeTimer) clearTimeout(_resizeTimer)
  _resizeTimer = setTimeout(updateIsMobile, 150)
}
onMounted(() => {
  updateIsMobile()
  window.addEventListener('resize', onResize)
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  if (_resizeTimer) clearTimeout(_resizeTimer)
})


// 首次导航和后续页面切换走同一身份检查。
watch(() => route.path, () => { if (!isBare.value) userStore.fetchMe() })

// 未配置 LLM 不再强弹模态框拦路(首页会显示温和的提示条,见 HomeView);
// 这里只监听提示条/其它入口发来的打开请求。
onMounted(() => bus.on('open-llm-config', openConfigPanel))
onBeforeUnmount(() => bus.off('open-llm-config', openConfigPanel))

// ===== Sidebar 中间装饰：实时时钟 + LLM 生成的随机小贴士 =====
const _now = ref(new Date())
let _clockTimer = null
const clockTime = computed(() => {
  const d = _now.value
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
})
const clockDate = computed(() => {
  const d = _now.value
  const w = ['日', '一', '二', '三', '四', '五', '六']
  return `${d.getMonth() + 1}/${d.getDate()} 周${w[d.getDay()]}`
})

// tip 由后端 /api/anon/tip 异步生成；点头像 refreshTip() 重新请求
import api from '@/api'
const tip = ref('Anon 正在想小贴士…')
const tipLoading = ref(false)
async function refreshTip() {
  if (tipLoading.value) return
  tipLoading.value = true
  try {
    const res = await api.get('/api/anon/tip', { silent: true })
    if (res.data?.tip) tip.value = res.data.tip
  } catch {
    // 拦截器已显示错误；保留旧文案不替换
  } finally {
    tipLoading.value = false
  }
}

onMounted(() => {
  _clockTimer = setInterval(() => { _now.value = new Date() }, 30_000)
  // 首次进入页面 + 用户名就绪时拉一句
  if (userStore.username && !isBare.value) refreshTip()
})
// 用户登录后再拉
watch(() => userStore.username, (v) => { if (v) refreshTip() })

onBeforeUnmount(() => {
  if (_clockTimer) clearInterval(_clockTimer)
})

async function saveConfig() {
  await userStore.saveLlmConfig({
    url: llmUrl.value,
    apikey: llmKey.value,
    model: llmModel.value,
    persona: llmPersona.value,
    provider: llmProvider.value,
  })
  showConfig.value = false
}
async function useDefault() {
  await userStore.useDefaultLlm()
  showConfig.value = false
}
async function logout() {
  await userStore.logout()
  router.push('/login')
}
function openConfigPanel() {
  // 把 store / localStorage 里已存的配置回填到表单，避免每次都从空开始
  const cfg = userStore.llmPayload
  if (cfg && typeof cfg === 'object') {
    llmProvider.value = cfg.provider || 'openai'
    llmUrl.value = cfg.url || ''
    llmKey.value = cfg.apikey || ''
    llmModel.value = cfg.model || ''
    llmPersona.value = cfg.persona || ''
  } else if (!llmUrl.value && !llmModel.value) {
    // 首次打开：填默认 provider 的占位
    onProviderChange()
  }
  showConfig.value = true
}

// 全局错误边界：捕获子组件渲染/生命周期里未处理的异常，转 toast。
// 避免页面整块白屏。仅 dev 时弹出详情，线上只露简短提示并打 console。
onErrorCaptured((err, _instance, info) => {
  // eslint-disable-next-line no-console
  console.error('[Vue ErrorBoundary]', info, err)
  const msg = (err && err.message) || '页面出现了一个错误，请刷新或重新登录'
  try { ElMessage.error(msg.length > 120 ? msg.slice(0, 120) + '…' : msg) } catch {}
  // 返回 false 阻止继续向上传播，避免被 unhandledrejection 重复提示
  return false
})

if (typeof window !== 'undefined') {
  // Promise 链中未 catch 的错误（比如 axios reject 没处理）兜底
  window.addEventListener('unhandledrejection', (e) => {
    const reason = e?.reason
    // axios 失败已经走 api.js 拦截器 toast 过；这里只对未捕获的纯错误做兜底
    if (reason && !reason.config) {
      // eslint-disable-next-line no-console
      console.warn('[unhandledrejection]', reason)
    }
  })
}
</script>

<style>
/* 默认配色与组件令牌 */
:root {
  /* 背景 / 表面 */
  --anon-pink: #ff8899;
  --anon-blue: #3388bb;
  --color-bg: #fff9fb;
  --color-surface: #fff;
  --color-surface-2: #f8f5f9;
  /* 文字 */
  --color-text: #292a43;
  --color-text-strong: #171931;
  --color-text-muted: #706e82;
  --color-text-disabled: #848196;
  /* 爱音粉 */
  --color-primary: #d12f60;
  --color-primary-dark: #b81f50;
  --color-primary-hover: #bf2858;
  --color-primary-light: #ffe7ef;
  /* 分隔线 */
  --color-border: #dcd9e3;
  --color-border-light: #ebe6ee;
  /* 状态色（动森色板） */
  --color-success: #6fba2c;
  --color-success-active: #5a9e1e;
  --color-warning: #f5c31c;
  --color-warning-active: #dba90e;
  --color-error: #e05a5a;
  --color-error-active: #c94444;
  --color-focus: #ffcc00;
  --color-focus-active: #e0b800;
  /* 涨/盈红 跌/亏绿 — WCAG AA 合规深色，不被薄荷主色覆盖 */
  --color-up: #DC2626;
  --color-down: #15803D;
  /* 3D 偏移阴影锚色 */
  --shadow-anchor: #e5d7df;
  --shadow-anchor-light: #ebe6ee;
  /* 卡片柔阴影 */
  --shadow-card: 0 3px 12px rgb(76 34 66 / 4%);
  --shadow-card-hover: 0 8px 24px rgb(76 34 66 / 10%);
  /* 圆角 */
  --radius-pill: 50px;
  --radius-card: 16px;
  --radius-card-organic: 18px;
  --radius-tile: 12px;
  --radius-tile-large: 22px;
  /* 布局 */
  --topbar-height: 56px;

  /* === 映射到 Element Plus 内部 CSS 变量，避免逐组件 override === */
  --el-color-primary: var(--color-primary);
  --el-color-primary-light-3: #e95880;
  --el-color-primary-light-5: #f180a2;
  --el-color-primary-light-7: #f7b2c5;
  --el-color-primary-light-8: #fbd3df;
  --el-color-primary-light-9: var(--color-primary-light);
  --el-color-primary-dark-2: var(--color-primary-dark);
  --el-color-success: var(--color-success);
  --el-color-warning: var(--color-warning);
  --el-color-danger: var(--color-error);
  --el-color-error: var(--color-error);
  --el-text-color-primary: var(--color-text);
  --el-text-color-regular: var(--color-text);
  --el-text-color-secondary: var(--color-text-muted);
  --el-text-color-placeholder: var(--color-text-disabled);
  --el-border-color: var(--color-border);
  --el-border-color-light: var(--color-border-light);
  --el-border-color-lighter: #f0ecf2;
  --el-bg-color: var(--color-surface);
  --el-bg-color-page: var(--color-bg);
  --el-bg-color-overlay: var(--color-surface);
  --el-fill-color-light: var(--color-surface-2);
  --el-fill-color-blank: var(--color-surface);
  --el-border-radius-base: 12px;
  --el-border-radius-small: 8px;
  --el-border-radius-round: 50px;
}

* { box-sizing: border-box; }

body {
  margin: 0;
  /* Nunito 自托管(拉丁 / 数字);中文交给系统字体——自托管 CJK 要几十 MB,
     而且这几款本来就因为 CSP 从没加载成功过。 */
  font-family: 'Nunito', -apple-system, BlinkMacSystemFont, 'PingFang SC',
               'Hiragino Sans GB', 'Microsoft YaHei', 'Noto Sans CJK SC',
               'Noto Sans SC', 'Helvetica Neue', sans-serif;
  font-weight: 500;
  letter-spacing: 0.01em;
  background: var(--color-bg);
  color: var(--color-text);
  -webkit-font-smoothing: antialiased;
}

/* 离场无需等待动画，下一页可立即挂载并请求数据。 */
@media (prefers-reduced-motion: no-preference) {
  .page-enter-active { animation: page-enter .15s ease-out; }
  @keyframes page-enter { from { opacity: .55; } }
}
.el-main .page-title {
  margin: 0;
  font-size: clamp(20px, 2vw, 26px);
  font-weight: 750;
  color: var(--color-text-strong);
}
.el-main > :is(.ledger-page, .reports-page, .invest-page, .admin-page, .travel-page) {
  max-width: 1440px;
  margin-inline: auto;
}
.el-main .page-header { flex-wrap: wrap; gap: 12px; }
.el-main {

  background: transparent;
  padding: 20px;
  overflow-y: auto;
  overflow-x: hidden;
}
.el-main.has-topbar {
  padding: calc(var(--topbar-height) + 12px) 14px 12px;
}
/* 无外壳页面（登录 / 公开分享）自己铺满整屏：去掉 el-main 的 20px 内边距，
   否则满宽头图会被框在一圈留白里，登录页也会因为双层 padding 多出滚动条。 */
.el-main.bare-main { padding: 0; }

/* 桌面侧栏与移动抽屉共享导航样式 */
.app-aside {
  background: var(--color-surface);
  border-right: 1px solid var(--color-border-light);
  display: flex;
  flex-direction: column;
  overflow-y: auto;
  flex-shrink: 0;
}
.drawer-inner { height: 100%; }
.brand {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 24px 22px;
  color: var(--color-text-strong);
  font-weight: 850;
  font-size: 19px;
  text-decoration: none;
}
.brand-name {
  font-size: 34px;
  font-weight: 900;
  line-height: 1;
  transform: skew(-10deg);
}
.brand-name small {
  display: block;
  font-size: 10px;
  margin: 4px 0 0 4px;
  letter-spacing: .46em;
  transform: skew(10deg);
}
.el-main .page-title::after, .home-page h2::after {
  content: "";
  display: inline-block;
  width: 5px;
  height: .8em;
  margin-left: 15px;
  background: var(--anon-pink);
  box-shadow: 8px 0 var(--anon-blue);
  transform: skew(-24deg);
  border-radius: 2px;
}
.side-nav, .side-actions {
  display: grid;
  gap: 4px;
  padding: 0 14px;
}
.side-nav { flex-shrink: 0; }
.nav-item, .side-btn {
  display: flex;
  align-items: center;
  gap: 14px;
  color: var(--color-text);
  text-decoration: none;
  padding: 12px 15px;
  border-radius: 11px;
  border: 0;
  background: transparent;
  font-family: inherit;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}
.nav-item:hover, .side-btn:hover { background: var(--color-surface-2); }
.nav-item.active, .side-btn.primary {
  background: var(--color-primary-light);
  color: var(--color-primary-dark);
}
.nav-item.active { font-weight: 800; }
.side-footer { padding: 12px 0; border-top: 1px solid var(--color-border-light); }
.side-btn { font-size: 13px; padding: 8px 12px; gap: 10px; }
.side-btn svg { width: 17px; height: 17px; }
.side-btn.danger { color: var(--color-error); }
.side-row { display: flex; }
.side-row button { flex: 1; }
.user-info { padding: 0 24px; }
/* 中间装饰区。overflow:hidden 兜底——无论贴士多长都不允许压到下方
   footer 的用户名/按钮区;正常情况由行数钳制 + 高度媒体查询保证不触发裁切 */
.side-mid {
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: stretch;
  padding: 12px 12px 0;
  gap: 12px;
  min-height: 0;
  overflow: hidden;
}
.side-tip {
  display: flex;
  align-items: flex-end;
  gap: 6px;
  padding: 0 2px;
}
.side-tip-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: #fff;
  border: 2px solid var(--color-surface);
  box-shadow: 0 3px 0 0 var(--shadow-anchor);
  flex-shrink: 0;
  cursor: pointer;
  animation: animal-tip-bob 4s ease-in-out infinite;
  transition: transform 0.2s ease;
}
.side-tip-avatar:hover {
  transform: scale(1.1);
}
.side-tip-avatar:active,
.side-tip-avatar.is-loading {
  /* 点击或正在请求时强烈摇头 0.5s 表示"在想"，loading 时持续 */
  animation: animal-tip-shake 0.5s ease;
}
.side-tip-avatar.is-loading {
  animation-iteration-count: infinite;
}
@keyframes animal-tip-bob {
  0%, 100% { transform: translateY(0) rotate(0deg); }
  50% { transform: translateY(-3px) rotate(-3deg); }
}
@keyframes animal-tip-shake {
  0%, 100% { transform: rotate(0deg); }
  20% { transform: rotate(-15deg) scale(1.1); }
  40% { transform: rotate(12deg) scale(1.1); }
  60% { transform: rotate(-10deg) scale(1.05); }
  80% { transform: rotate(8deg) scale(1.05); }
}
.side-tip-bubble {
  flex: 1;
  position: relative;
  background: var(--color-surface);
  border: 2px solid var(--color-border-light);
  border-radius: 14px 14px 14px 4px;
  padding: 8px 10px;
  font-size: 11px;
  color: var(--color-text);
  line-height: 1.5;
  min-width: 0;
  box-shadow: 0 2px 0 0 var(--shadow-anchor-light);
}
.side-tip-bubble::before {
  /* 气泡左下小尖角，指向头像 */
  content: "";
  position: absolute;
  left: -8px;
  bottom: 2px;
  width: 8px;
  height: 8px;
  background: var(--color-surface);
  border-left: 2px solid var(--color-border-light);
  border-bottom: 2px solid var(--color-border-light);
  transform: rotate(45deg);
  border-bottom-left-radius: 3px;
}
.side-tip-text {
  word-break: break-word;
  /* 最多 3 行,再长省略——LLM 偶尔话痨,不能让气泡无限长高 */
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  overflow: hidden;
}

.side-clock {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 10px 8px;
  background: linear-gradient(135deg, var(--color-primary-light), var(--color-surface));
  border-radius: 16px;
  border: 2px solid var(--color-border-light);
  box-shadow: var(--shadow-card);
}
.clock-time {
  font-size: 22px;
  font-weight: 900;
  color: var(--color-primary-dark);
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.06em;
}
.clock-date {
  font-size: 11px;
  color: var(--color-text-muted);
  font-weight: 600;
}

@media (max-height: 900px) {
  .side-clock { display: none; }
  .brand { padding-block: 16px; }
  .nav-item { padding-block: 9px; }
  .side-tip-text { -webkit-line-clamp: 2; }
}
@media (max-height: 760px) {
  .app-aside:not(.drawer-inner) .side-mid { min-height: 0; padding: 0; }
  .app-aside:not(.drawer-inner) .side-tip { display: none; }
  .side-actions { gap: 0; }
}
.drawer-inner .side-clock { display: none; }
.user-info {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.user-avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--color-primary-light);
  color: var(--color-primary);
  font-size: 13px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.user-name {
  font-size: 13px;
  color: var(--color-text);
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mobile-topbar {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  height: var(--topbar-height);
  background: var(--color-bg);
  display: flex;
  align-items: center;
  padding: 0 12px;
  z-index: 1000;
  box-shadow: 0 2px 8px rgba(37,99,235,0.10);
}
.topbar-menu-btn {
  background: none;
  border: none;
  color: var(--color-text-muted);
  font-size: 20px;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 6px;
  line-height: 1;
}
.topbar-menu-btn:hover {
  background: var(--color-bg);
  color: var(--color-primary);
}
.topbar-title {
  flex: 1;
  color: var(--color-text);
  font-size: 16px;
  font-weight: 600;
  text-align: center;
}
.topbar-decide-btn {
  width: 36px;
  height: 36px;
  margin-right: 6px;
  border: none;
  border-radius: 50%;
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--color-primary-light);
  color: var(--color-primary-dark);
}
.topbar-decide-btn:hover { background: var(--color-surface-2); }
.topbar-user {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: var(--color-primary-light);
  color: var(--color-primary);
  font-size: 13px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}

/* 移动端抽屉内边距清零 */
.mobile-drawer .el-drawer__body {
  padding: 0 !important;
  overflow: hidden;
}

/* LLM 配置弹窗 provider 选择下方说明 */
.provider-hint {
  font-size: 12px;
  color: var(--color-text-muted);
  margin-top: 4px;
  line-height: 1.5;
}
</style>
