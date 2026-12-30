<template>
  <el-dialog
    v-model="visible"
    title="🔑 接入令牌"
    :width="dialogWidth"
    append-to-body
    @closed="reset"
  >
    <p class="intro">
      给外部系统（MCP 客户端、自建 Agent 等）用的凭据。每个系统建一个，
      能只给只读权限，不用了随时吊销，不用把登录密码交出去。
    </p>
    <div class="endpoint">
      <span class="endpoint-label">MCP 地址</span>
      <code v-if="mcpUrl">{{ mcpUrl }}</code>
      <span v-else class="endpoint-missing">
        还没配置。管理员需要在服务器的 backend/.env 里设置 MCP_PUBLIC_URL（如 https://你的域名），
        并让 Nginx 把 /mcp 转发到 MCP 服务，重启后这里会显示完整地址。
      </span>
    </div>

    <!-- 刚创建:明文只显示这一次 -->
    <div v-if="created" class="created">
      <div class="created-title">✅ 令牌「{{ created.item.name }}」已创建，请现在复制保存</div>
      <div class="created-warn">关掉以后就再也看不到了；丢了就吊销重建。</div>
      <div class="token-row">
        <el-input :model-value="created.token" readonly class="token-input" @focus="$event.target.select()" />
        <el-button type="primary" @click="copy(created.token)">复制</el-button>
      </div>
      <div class="snippet-title">在客户端里这样配置：</div>
      <pre class="snippet">{{ snippet }}</pre>
      <el-button text @click="copy(snippet)">复制配置</el-button>
      <el-button text @click="created = null">完成</el-button>
    </div>

    <!-- 新建 -->
    <el-form v-else-if="creating" label-position="top" class="create-form" @submit.prevent>
      <el-form-item label="名称（用在哪个系统）">
        <el-input v-model="form.name" maxlength="40" placeholder="例如：kagura" />
      </el-form-item>
      <el-form-item label="权限">
        <el-radio-group v-model="form.scope">
          <el-radio value="read">只读（推荐）：只能查账、看持仓</el-radio>
          <el-radio value="write">读写：还能记账、删除、改预算和持仓</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item label="有效期">
        <el-select v-model="form.expires_days" style="width: 100%">
          <el-option :value="30" label="30 天" />
          <el-option :value="90" label="90 天" />
          <el-option :value="365" label="1 年" />
          <el-option :value="0" label="不过期（不建议）" />
        </el-select>
      </el-form-item>
      <el-form-item label="登录密码（确认是你本人）">
        <el-input v-model="form.password" type="password" show-password autocomplete="current-password"
                  @keyup.enter="submit" />
      </el-form-item>
      <div class="form-actions">
        <el-button @click="creating = false">取消</el-button>
        <el-button type="primary" :loading="saving" :disabled="!form.name.trim() || !form.password"
                   @click="submit">创建</el-button>
      </div>
    </el-form>

    <template v-else>
      <div class="list-head">
        <span>{{ items.length ? `${items.length} 个令牌` : '还没有令牌' }}</span>
        <el-button type="primary" size="small" @click="startCreate">＋ 新建令牌</el-button>
      </div>
      <div v-loading="loading" class="token-list">
        <div v-for="t in items" :key="t.id" class="token-card" :class="{ expired: t.expired }">
          <div class="token-main">
            <div class="token-name">
              {{ t.name }}
              <span class="badge" :class="t.scope">{{ t.scope === 'write' ? '读写' : '只读' }}</span>
              <span v-if="t.expired" class="badge expired-badge">已过期</span>
            </div>
            <div class="token-meta"><code>{{ t.prefix }}…</code> · 创建于 {{ fmt(t.created_at) }}</div>
            <div class="token-meta">
              {{ t.expires_at ? `到期 ${fmt(t.expires_at)}` : '不过期' }} ·
              {{ t.last_used_at ? `最近使用 ${fmt(t.last_used_at)}${t.last_used_ip ? `（${t.last_used_ip}）` : ''}` : '从未使用' }}
            </div>
          </div>
          <el-button size="small" type="danger" plain @click="revoke(t)">吊销</el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '@/api'

const props = defineProps({ modelValue: Boolean })
const emit = defineEmits(['update:modelValue'])
const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const _mq = window.matchMedia('(max-width: 768px)')
const isMobile = ref(_mq.matches)
function _onMq(e) { isMobile.value = e.matches }
onMounted(() => _mq.addEventListener('change', _onMq))
onBeforeUnmount(() => _mq.removeEventListener('change', _onMq))
const dialogWidth = computed(() => isMobile.value ? 'calc(100vw - 32px)' : '560px')

const items = ref([])
const mcpUrl = ref('')
const loading = ref(false)
const creating = ref(false)
const saving = ref(false)
const created = ref(null)
const blankForm = () => ({ name: '', scope: 'read', expires_days: 90, password: '' })
const form = ref(blankForm())

// 异步组件首次挂载时弹窗已经可见，不能只依赖 open 事件。
watch(visible, open => { if (open) load() }, { immediate: true })

async function load() {
  loading.value = true
  try {
    const { data } = await api.get('/api/tokens')
    items.value = data.items
    mcpUrl.value = data.mcp_url
  } finally {
    loading.value = false
  }
}

function reset() {
  created.value = null
  creating.value = false
  form.value = blankForm()
}

function startCreate() {
  form.value = blankForm()
  creating.value = true
}

async function submit() {
  if (!form.value.name.trim() || !form.value.password) return
  saving.value = true
  try {
    const { data } = await api.post('/api/tokens', form.value)
    created.value = data
    creating.value = false
    form.value = blankForm()
    await load()
  } catch {
    form.value.password = ''      // 错误提示由全局拦截器弹出
  } finally {
    saving.value = false
  }
}

async function revoke(t) {
  try {
    await ElMessageBox.confirm(`吊销「${t.name}」后，用它的系统会立刻无法访问。`, '吊销令牌',
      { type: 'warning', confirmButtonText: '吊销', cancelButtonText: '取消' })
  } catch {
    return
  }
  await api.delete(`/api/tokens/${t.id}`)
  ElMessage.success('已吊销')
  await load()
}

const snippet = computed(() => created.value ? JSON.stringify({
  url: created.value.mcp_url || 'https://<你的域名>/mcp',
  headers: { Authorization: `Bearer ${created.value.token}` },
}, null, 2) : '')

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制')
  } catch {
    // 非 HTTPS 页面没有剪贴板权限:让用户手动复制
    ElMessage.info('浏览器不允许自动复制，请选中后手动复制')
  }
}

function fmt(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  })
}
</script>

<style scoped>
.intro { margin: 0 0 12px; color: var(--el-text-color-regular); line-height: 1.6; font-size: 13px; }
.endpoint { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 16px;
  font-size: 13px; }
.endpoint-label { color: var(--el-text-color-secondary); }
.endpoint-missing { color: #b26a00; line-height: 1.6; }
.endpoint code, .token-meta code { background: rgba(0, 0, 0, 0.05); padding: 2px 6px; border-radius: 6px;
  word-break: break-all; }
.list-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.token-list { min-height: 60px; display: flex; flex-direction: column; gap: 10px; }
.token-card { display: flex; gap: 12px; align-items: center; justify-content: space-between;
  border: 1px solid var(--el-border-color-lighter); border-radius: 14px; padding: 12px 14px; }
.token-card.expired { opacity: 0.6; }
.token-main { min-width: 0; }
.token-name { font-weight: 700; display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.token-meta { font-size: 12px; color: var(--el-text-color-secondary); margin-top: 4px; word-break: break-all; }
.badge { font-size: 11px; font-weight: 600; padding: 1px 8px; border-radius: 999px; }
.badge.read { background: #e6f6f1; color: #2f8a6d; }
.badge.write { background: #fdecea; color: #c0392b; }
.expired-badge { background: #eee; color: #888; }
.created { border: 2px solid #82d5bb; border-radius: 14px; padding: 14px; background: #f3fbf8; }
.created-title { font-weight: 700; }
.created-warn { font-size: 12px; color: #c0392b; margin: 4px 0 10px; }
.token-row { display: flex; gap: 8px; }
.token-input :deep(input) { font-family: ui-monospace, monospace; font-size: 12px; }
.snippet-title { margin-top: 14px; font-size: 13px; }
.snippet { background: #2b2118; color: #f0e3cf; padding: 10px 12px; border-radius: 10px; font-size: 12px;
  overflow-x: auto; white-space: pre; margin: 6px 0; }
.create-form :deep(.el-radio) { display: flex; margin: 0 0 6px; height: auto; white-space: normal; }
.form-actions { display: flex; justify-content: flex-end; gap: 8px; }
</style>
