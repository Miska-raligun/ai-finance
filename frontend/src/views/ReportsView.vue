<template>
  <div class="reports-page">
    <div class="page-header">
      <h2 class="page-title">月度报告</h2>
      <div class="header-actions">
        <el-date-picker
          v-model="month"
          type="month"
          format="YYYY-MM"
          value-format="YYYY-MM"
          placeholder="选择月份"
          style="width: 160px"
        />
        <el-button
          type="primary"
          :loading="store.generating"
          :disabled="!month"
          @click="onGenerate"
        >
          ✨ 生成本月报告
        </el-button>
        <ExportMenu scope="reports" :report-period="store.current?.period || ''" />
      </div>
    </div>

    <div class="reports-layout">
      <el-card :class="{ vacant: !store.list.length }" class="side-list animal-pop" :style="{ '--i': 0 }">
        <template #header>历史报告</template>
        <EmptyHint
          v-if="!store.list.length"
          kind="letter"
          title="还没有月度报告"
          hint="选个月份点「✨ 生成本月报告」试试，Anon 会帮你写一份带建议的总结。"
        />
        <div
          v-for="r in store.list"
          :key="r.period"
          class="period-row"
          :class="{ active: store.current?.period === r.period }"
          @click="select(r.period)"
        >
          <div class="period-name">{{ r.period }}</div>
          <div class="period-time">{{ fmtDate(r.created_at) }}</div>
          <el-button
            link
            type="danger"
            size="small"
            @click.stop="remove(r.period)"
          >删除</el-button>
        </div>
      </el-card>

      <div class="main-pane animal-pop" :style="{ '--i': 1 }">
        <div class="view-toggle">
          <el-radio-group v-model="viewMode" size="small">
            <el-radio-button label="recap">✨ 回顾卡片</el-radio-button>
            <el-radio-button label="detail">📑 详细报告</el-radio-button>
          </el-radio-group>
        </div>

        <RecapCard
          v-if="viewMode === 'recap'"
          :recap="store.recap"
          :loading="store.recapLoading"
        />
        <template v-else>
          <el-skeleton v-if="store.loading" :rows="6" animated />
          <MonthlyReport v-else :report="store.current" />
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, onActivated, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useReportsStore } from '@/stores/reports'
import { useUserStore } from '@/stores/user'
import MonthlyReport from '@/components/MonthlyReport.vue'
import ExportMenu from '@/components/ExportMenu.vue'
import EmptyHint from '@/components/EmptyHint.vue'
import RecapCard from '@/components/RecapCard.vue'
import { fmtDate } from '@/utils/format'

const store = useReportsStore()
const userStore = useUserStore()
const month = ref(currentMonth())
const viewMode = ref('recap')

function currentMonth() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

async function loadRecap() {
  if (!month.value) return
  try {
    await store.fetchRecap(month.value)
  } catch {
    // 回顾卡片拉取失败不阻塞页面
  }
}

// 切月份即刷新回顾卡片（即时计算，无需点生成）
watch(month, loadRecap)

async function onGenerate() {
  try {
    ElMessage.info('生成中…LLM 写整月报告通常需要 1-3 分钟，可继续浏览其他页面')
    loadRecap()
    const data = await store.generate(month.value, userStore.llmPayload)
    if (data?.content?.includes('无任何记录')) {
      ElMessage.warning('该月暂无记账数据')
    } else {
      ElMessage.success(`已生成 ${data?.period || month.value} 月度报告`)
      viewMode.value = 'detail'
    }
  } catch (e) {
    ElMessage.error(e.message || e.response?.data?.error || '生成失败，请稍后重试')
  }
}

async function select(period) {
  try {
    month.value = period
    viewMode.value = 'detail'
    await store.fetchOne(period)
  } catch (e) {
    ElMessage.error('加载报告失败')
  }
}

async function remove(period) {
  try {
    await ElMessageBox.confirm(`确定删除 ${period} 月度报告？`, '提示', {
      type: 'warning',
    })
    await store.remove(period)
    ElMessage.success('已删除')
  } catch (e) {
    if (e !== 'cancel') ElMessage.error('删除失败')
  }
}

onMounted(async () => {
  loadRecap()
  await store.fetchList()
  // 预载当前月的详细报告（若已存在），方便切到「详细报告」即看到
  const hit = store.list.find(r => r.period === month.value)
  if (hit) {
    try { await store.fetchOne(hit.period) } catch { /* 忽略 */ }
  }
})

// keep-alive 下切回本页时刷新列表 + 回顾卡：
//   - 若 store.stale=true（其它页改账触发 bus 通知），立即重拉无视节流；
//   - 否则 10 秒节流避免来回切页打无谓请求。
let _lastFetchAt = 0
onActivated(() => {
  if (!_lastFetchAt) {
    _lastFetchAt = Date.now() // 首次进入由 onMounted 并行拉取
    return
  }
  if (store.stale) {
    _lastFetchAt = Date.now()
    store.fetchList()
    loadRecap()
    return
  }
  const now = Date.now()
  if (now - _lastFetchAt < 10_000) return
  _lastFetchAt = now
  store.fetchList()
})
</script>

<style scoped>
.reports-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
  height: 100%;
  box-sizing: border-box;
}
.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.page-title { margin: 0; font-size: 20px; font-weight: 600; }
.header-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.reports-layout {
  display: grid;
  grid-template-columns: minmax(200px, 24%) minmax(0, 1fr);
  gap: 16px;
  flex: 1;
  min-height: 0;
}
.side-list {
  height: fit-content;
  max-height: calc(100vh - 160px);
  overflow-y: auto;
}
.empty {
  text-align: center;
  color: var(--color-text-muted, var(--color-text-muted));
  padding: 18px 0;
  font-size: 13px;
}
.period-row {
  display: grid;
  grid-template-columns: 1fr auto auto;
  gap: 8px;
  align-items: center;
  padding: 8px 6px;
  border-radius: 6px;
  cursor: pointer;
  transition: background 0.15s;
}
.period-row:hover { background: var(--color-surface-2); }
.period-row.active {
  background: var(--color-primary-light);
  border: 1px solid var(--color-primary);
}
.period-name { font-weight: 600; font-size: 14px; }
.period-time { font-size: 12px; color: var(--color-text-muted, var(--color-text-muted)); }
.main-pane { min-width: 0; }
.view-toggle { display: flex; justify-content: center; margin-bottom: 14px; }

@media (max-width: 1024px) {
  .reports-page { height: auto; }
  .side-list { max-height: 240px; }
  .side-list.vacant { order: 1; max-height: none; }
  .reports-layout { grid-template-columns: 1fr; }
}
</style>
