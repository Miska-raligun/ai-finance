import { defineStore } from 'pinia'
import api from '@/api'
import bus from '@/event-bus'
import { pollJob } from '@/utils/aiJobs'

/**
 * 月度报告 Pinia store。
 *
 * 报告生成是后台作业（LLM 经常 1~3 分钟）：
 *   1. POST /api/reports/generate 立即返回 job_id（该月没数据时直接返回 done + content）
 *   2. 用通用的 pollJob 轮询 /api/ai-jobs/<id>
 *   3. done 后拉详情；failed 抛出作业里的原因
 */
export const useReportsStore = defineStore('reports', {
  state: () => ({
    list: [],
    current: null,
    loading: false,
    generating: false,
    /** 'pending' | 'running' | 'done' | 'failed' | '' */
    genStatus: '',
    genError: '',
    /** 本月回顾卡片数据（亮点 + 文案），按月即时拉取 */
    recap: null,
    recapLoading: false,
    /** 数据失效标记：其他页改账后置 true，ReportsView onActivated 检查并刷新。 */
    stale: false,
  }),

  actions: {
    /** 订阅一次跨页数据变更（store 实例只装载一次，handler 不重复）。 */
    _ensureBusSub() {
      if (this._busSubscribed) return
      this._busSubscribed = true
      const mark = () => { this.stale = true }
      bus.on('data:records', mark)
      bus.on('data:income', mark)
      bus.on('data:budgets', mark)
    },

    async fetchList() {
      this._ensureBusSub()
      const res = await api.get('/api/reports')
      this.list = res.data || []
      this.stale = false
    },

    async fetchRecap(month) {
      this._ensureBusSub()
      this.recapLoading = true
      try {
        const url = month ? `/api/reports/recap?month=${month}` : '/api/reports/recap'
        const res = await api.get(url)
        this.recap = res.data
        this.stale = false
        return res.data
      } finally {
        this.recapLoading = false
      }
    },

    async fetchOne(period) {
      this.loading = true
      try {
        const res = await api.get(`/api/reports/${period}`)
        this.current = res.data
        return res.data
      } finally {
        this.loading = false
      }
    },

    async generate(month, llm = null) {
      this.generating = true
      this.genStatus = ''
      this.genError = ''
      try {
        const url = month ? `/api/reports/generate?month=${month}` : '/api/reports/generate'
        const res = await api.post(url, { llm })
        const data = res.data || {}
        const period = data.period || month

        // 后端返回 done 表示无数据 / 已即时完成；否则进入轮询
        if (data.status === 'done' && data.content) {
          this.current = data
          this.genStatus = 'done'
          await this.fetchList()
          return data
        }

        this.genStatus = 'pending'
        const job = await pollJob(data.job_id, { onTick: (j) => { this.genStatus = j.status } })
        if (job.status !== 'done') {
          this.genError = job.error || '生成失败'
          throw new Error(this.genError)
        }
        await this.fetchOne(period)
        await this.fetchList()
        return this.current
      } finally {
        this.generating = false
      }
    },

    async remove(period) {
      await api.delete(`/api/reports/${period}`)
      if (this.current?.period === period) this.current = null
      await this.fetchList()
    },
  },
})
