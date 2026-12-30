import { createRouter, createWebHistory } from 'vue-router'

// 聊天历史和输入组件仅在进入聊天页时加载。
import LoginView from '../views/LoginView.vue'
import HomeView from '../views/HomeView.vue'
const ChatView = () => import('../views/ChatView.vue')
const LedgerView = () => import('../views/LedgerView.vue')
const InvestmentView = () => import('../views/InvestmentView.vue')
const ReportsView = () => import('../views/ReportsView.vue')
const AdminView = () => import('../views/AdminView.vue')
const TravelView = () => import('../views/TravelView.vue')
// 公开分享页:无需登录,不渲染应用外壳
const PublicTripView = () => import('../views/PublicTripView.vue')

const routes = [
  { path: '/', redirect: '/login' },
  { path: '/login', component: LoginView },
  { path: '/home', name: 'HomeView', component: HomeView },
  { path: '/chat', name: 'ChatView', component: ChatView },
  { path: '/ledger', component: LedgerView },
  { path: '/investment', component: InvestmentView },
  { path: '/reports', component: ReportsView },
  { path: '/travel', component: TravelView },
  { path: '/s/:token', component: PublicTripView },
  { path: '/admin', component: AdminView }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

export default router
