/** 和 Anon 对话的前端侧:记账聊天和投资顾问共用这一份。
 *
 *  回复在后端作业里边生成边写(见 backend/services/assistant.py)。这里提交拿到
 *  job_id,然后每隔一小会儿问一次"第 N 个字之后又写了什么",拿到就追加到气泡里,
 *  看起来是一个字一个字出来的。每个 HTTP 请求都是一瞬间的事:不占服务器的
 *  工作线程,也不会撞 Nginx / Cloudflare 的超时。
 */
import api from '@/api'
import { decoratePending } from '@/composables/usePendingCards'

const POLL_MS = 600
const MAX_NET_ERRORS = 5          // 轮询时网络抖几下不算失败

async function submit({ channel, message, file, llm }) {
  if (file) {
    const form = new FormData()
    form.append('image', file)
    form.append('channel', channel)
    return (await api.post('/api/chat/image', form)).data.job_id
  }
  return (await api.post('/api/chat/async', { message, channel, llm })).data.job_id
}

/**
 * 发一条消息(或一张图),把回复写进 reply 这个气泡对象。
 *
 * reply 需要是 reactive 的,这里会维护它的:
 *   content           回复正文(边生成边追加,结束时以最终结果为准)
 *   _streaming        还在生成
 *   _status           正文出来之前的进度提示("正在查账…")
 *   pending_*         待确认卡片(记账 / 资产 / 目标)
 *   _retryFile        图片处理失败时留着原图,方便点"重试"
 *
 * @param {{channel: 'ledger'|'invest', message?: string, file?: File, llm?: object}} req
 * @param {object} reply
 * @param {() => void} [onChange] 每次有新内容时调用(滚动到底之类)
 */
export async function askAnon(req, reply, onChange = () => {}) {
  reply.content = ''
  reply._streaming = true
  reply._status = req.file ? '正在上传图片…' : ''
  reply._retryFile = null
  let received = 0
  let netErrors = 0
  try {
    const jobId = await submit(req)
    for (;;) {
      await new Promise(r => setTimeout(r, POLL_MS))
      let job
      try {
        job = (await api.get(`/api/chat/jobs/${jobId}`, { params: { since: received }, silent: true })).data
        netErrors = 0
      } catch (e) {
        if (e?.response?.status === 404) throw new Error('任务已失效（可能服务刚重启），请重新发送')
        if (++netErrors >= MAX_NET_ERRORS) throw new Error('网络不稳定，没能拿到回复，请稍后再试')
        continue
      }

      if (job.length > received) {
        reply.content += job.text
        received = job.length
        onChange()
      } else if (job.step && !received) {
        reply._status = job.step
      }
      if (job.meta && Object.keys(job.meta).length) {
        decoratePending(job.meta, reply, { keepState: true })
        onChange()
      }

      if (job.status === 'done') {
        const result = job.result || {}
        reply.content = result.reply || reply.content || '⚠️ 暂时无法回复'
        decoratePending(result, reply, { keepState: true })
        return result
      }
      if (job.status === 'failed') throw new Error(job.error || '生成失败，请稍后再试')
      if (job.status === 'cancelled') throw new Error('已取消')
    }
  } catch (e) {
    const msg = e?.response?.data?.error || e?.message || '网络异常，请稍后重试'
    // 和服务端存进聊天记录的写法一致(services/assistant.py _with_error),刷新前后看到的一样
    reply.content += (reply.content ? '\n\n' : '') + `⚠️ 出错了：${msg}`
    if (req.file) reply._retryFile = req.file
    return null
  } finally {
    reply._streaming = false
    reply._status = ''
    onChange()
  }
}
