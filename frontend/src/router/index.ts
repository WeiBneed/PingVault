import { createRouter, createWebHistory } from 'vue-router'
import DashboardPage from '@/pages/DashboardPage.vue'
import SubscriptionsPage from '@/pages/SubscriptionsPage.vue'
import ProbesPage from '@/pages/ProbesPage.vue'
import InboxPage from '@/pages/InboxPage.vue'
import SettingsPage from '@/pages/SettingsPage.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'dashboard',
      component: DashboardPage,
      meta: { title: '总览大盘' },
    },
    {
      path: '/subscriptions',
      name: 'subscriptions',
      component: SubscriptionsPage,
      meta: { title: '订阅账单' },
    },
    {
      path: '/probes',
      name: 'probes',
      component: ProbesPage,
      meta: { title: '资产探针与 API 监控' },
    },
    {
      path: '/inbox',
      name: 'inbox',
      component: InboxPage,
      meta: { title: '待确认导入' },
    },
    {
      path: '/settings',
      name: 'settings',
      component: SettingsPage,
      meta: { title: '通知与系统设置' },
    },
  ],
})

export default router
