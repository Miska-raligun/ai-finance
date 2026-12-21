<template>
  <el-card>
    <template #header>
      <div class="header-row">
        <span>💬 AI 投资顾问</span>
        <div class="actions">
          <el-button size="small" :loading="loading" @click="analyzePortfolio">一键诊断持仓</el-button>
          <el-button size="small" text type="danger" @click="clear">清空对话</el-button>
        </div>
      </div>
    </template>

    <div class="disclaimer">
      ⚠️ AI 给出的内容仅供参考，不构成具体投资建议，请结合自身情况谨慎决策。
    </div>

    <div ref="scrollRef" class="messages">
      <div v-if="!messages.length" class="empty">
        你可以问我："我的持仓风险高吗？""有什么再平衡建议？""怎么达成我的理财目标？"
        <br /><br />
        💡 也可以上传持仓截图或目标截图，Anon 会自动识别并生成待确认的入库卡。
      </div>
      <div
        v-for="(m, i) in messages"
        :key="i"
        :class="['msg-wrapper', m.role]"
      >
        <div class="bubble" :class="m.role">
          <div class="bubble-role">{{ m.role === 'user' ? '你' : 'Anon' }}</div>
          <img v-if="m.image" :src="m.image" class="msg-image" />
          <div v-if="m.content || m._streaming" class="bubble-content">
            <ChatText :content="m.content" :streaming="!!m._streaming" :status="m._status" />
          </div>
          <el-button v-if="m._retryFile" size="small" plain :disabled="loading" @click="retry(m)">
            🔄 重试识别
          </el-button>
        </div>
        <template v-if="m.pending_assets && m.pending_assets.length">
          <PendingAssetCard
            v-for="(rec, ai) in m.pending_assets"
            :key="`a${i}-${ai}`"
            :rec="rec"
            @cancel="rec._state = 'cancelled'"
            @confirm="confirmAsset(rec)"
          />
        </template>
        <template v-if="m.pending_goals && m.pending_goals.length">
          <PendingGoalCard
            v-for="(rec, gi) in m.pending_goals"
            :key="`g${i}-${gi}`"
            :rec="rec"
            @cancel="rec._state = 'cancelled'"
            @confirm="confirmGoal(rec)"
          />
        </template>
      </div>
    </div>

    <div class="composer">
      <input
        ref="imageInput"
        type="file"
        accept="image/jpeg,image/png,image/webp"
        style="display:none"
        @change="handleImageSelect"
      />
      <el-button
        class="img-upload-btn"
        :disabled="loading"
        :title="'上传持仓 / 目标截图识别'"
        @click="imageInput?.click()"
      >📷</el-button>
      <el-input
        v-model="draft"
        type="textarea"
        :rows="2"
        :disabled="loading"
        placeholder="问问 Anon 关于你的投资组合或目标（Enter 发送，Shift+Enter 换行）"
        @keydown.enter.exact.prevent="send"
      />
      <el-button type="primary" :loading="loading" @click="send">发送</el-button>
    </div>
  </el-card>
</template>

<script setup>
import { ref, reactive, nextTick, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '@/api'
import { useUserStore } from '@/stores/user'
import PendingAssetCard from '@/components/PendingAssetCard.vue'
import PendingGoalCard from '@/components/PendingGoalCard.vue'
import ChatText from '@/components/ChatText.vue'
import { askAnon } from '@/utils/chatJob'
import { usePendingCards } from '@/composables/usePendingCards'

// 投资顾问就是 Anon 的「invest」对话:和记账聊天同一个助手、同一套接口,
// 聊天记录存在服务端,刷新后还在
const CHANNEL = 'invest'

const userStore = useUserStore()
const { confirmAsset, confirmGoal } = usePendingCards()

const messages = ref([])
const draft = ref('')
const loading = ref(false)
const scrollRef = ref(null)
const imageInput = ref(null)

function scrollToBottom() {
  nextTick(() => {
    if (scrollRef.value) scrollRef.value.scrollTop = scrollRef.value.scrollHeight
  })
}

onMounted(async () => {
  try {
    const res = await api.get('/api/chat/history', { params: { channel: CHANNEL } })
    messages.value = res.data || []
    scrollToBottom()
  } catch { /* 拿不到历史不影响提问 */ }
})

async function ask(req, userBubble) {
  if (loading.value) return
  messages.value.push(userBubble)
  loading.value = true
  const reply = reactive({ role: 'assistant', content: '' })
  messages.value.push(reply)
  scrollToBottom()
  await askAnon({ channel: CHANNEL, llm: userStore.llmPayload, ...req }, reply, scrollToBottom)
  loading.value = false
}

function send() {
  const text = draft.value.trim()
  if (!text || loading.value) return
  draft.value = ''
  ask({ message: text }, { role: 'user', content: text })
}

function analyzePortfolio() {
  const text = '帮我诊断一下当前的投资组合'
  ask({ message: text }, { role: 'user', content: text })
}

async function clear() {
  try {
    await ElMessageBox.confirm('清空投资顾问的聊天记录？', '提示', { type: 'warning' })
  } catch { return }
  await api.delete('/api/chat/history', { params: { channel: CHANNEL } })
  messages.value = []
}

async function retry(m) {
  if (loading.value) return
  loading.value = true
  await askAnon({ channel: CHANNEL, file: m._retryFile }, m, scrollToBottom)
  loading.value = false
}

function handleImageSelect(e) {
  const file = e.target.files[0]
  e.target.value = ''
  if (!file) return
  if (file.size > 10 * 1024 * 1024) {
    ElMessage.error('图片大小不能超过 10MB')
    return
  }
  ask({ file }, { role: 'user', content: '', image: URL.createObjectURL(file) })
}
</script>

<style scoped>
.header-row {
  display: flex; justify-content: space-between; align-items: center; width: 100%;
}
.actions { display: flex; gap: 6px; }
.disclaimer {
  margin-bottom: 10px;
  padding: 8px 12px;
  background: #FFF7ED;
  color: #9A3412;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.6;
}
.messages {
  height: 360px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 6px 2px;
}
.empty {
  color: var(--color-text-muted);
  text-align: center;
  margin: auto 0;
  font-size: 13px;
}
.bubble {
  max-width: 86%;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 14px;
  line-height: 1.6;
  word-break: break-word;
}
.bubble.user {
  align-self: flex-end;
  background: var(--color-primary);
  color: #fff;
}
.bubble.assistant {
  align-self: flex-start;
  background: var(--color-primary-light);
  color: var(--color-text);
  border: 1px solid var(--color-border);
}
.bubble-role {
  font-size: 11px;
  opacity: 0.7;
  margin-bottom: 4px;
}

.msg-wrapper {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-width: 86%;
}
.msg-wrapper.user { align-self: flex-end; align-items: flex-end; }
.msg-wrapper.assistant { align-self: flex-start; align-items: flex-start; }
.msg-image {
  max-width: 160px;
  max-height: 160px;
  border-radius: 8px;
  margin-top: 4px;
  display: block;
}

.composer {
  display: flex;
  gap: 8px;
  margin-top: 12px;
  align-items: flex-end;
}
.composer .el-textarea { flex: 1; }
.img-upload-btn {
  flex-shrink: 0;
  padding: 0;
  width: 38px;
  height: 38px;
  border-radius: 50%;
  font-size: 16px;
}
</style>
