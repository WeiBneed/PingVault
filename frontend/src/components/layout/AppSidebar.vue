<script setup lang="ts">
/**
 * 左侧深海毛玻璃导航栏：
 * 提供 5 大核心路由切换、异常探针/待审批收件箱实时计数徽章，以及底部 Local-First 存活状态牌。
 */
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import {
  Activity,
  CreditCard,
  Inbox,
  LayoutDashboard,
  Radar,
  Settings,
} from 'lucide-vue-next'
import { useAppStore } from '@/stores/appStore'

const route = useRoute()
const appStore = useAppStore()

const navItems = computed(() => [
  {
    to: '/',
    label: '总览大盘',
    icon: LayoutDashboard,
    badge: null as number | null,
    badgeClass: '',
  },
  {
    to: '/subscriptions',
    label: '订阅账单',
    icon: CreditCard,
    badge: appStore.badges.active_subscriptions,
    badgeClass: 'bg-white/10 text-slate-200',
    alwaysShowBadge: true,
  },
  {
    to: '/probes',
    label: '资产探针',
    icon: Activity,
    badge: appStore.badges.warning_probes,
    badgeClass: 'bg-amber-500/20 text-amber-300 font-semibold',
    alwaysShowBadge: false,
  },
  {
    to: '/inbox',
    label: '待确认导入',
    icon: Inbox,
    badge: appStore.badges.pending_inbox,
    badgeClass: 'bg-rose-500/20 text-rose-300 font-semibold',
    alwaysShowBadge: false,
  },
  {
    to: '/settings',
    label: '通知与设置',
    icon: Settings,
    badge: null as number | null,
    badgeClass: '',
  },
])

function isActive(path: string): boolean {
  if (path === '/') return route.path === '/'
  return route.path.startsWith(path)
}
</script>

<template>
  <aside class="w-64 shrink-0 glass-sidebar flex flex-col justify-between p-5 select-none">
    <div class="space-y-7">
      <!-- Brand -->
      <RouterLink to="/" class="flex items-center gap-3 px-1 group">
        <div
          class="relative w-10 h-10 rounded-2xl flex items-center justify-center bg-gradient-to-br from-cyan-500/25 to-indigo-500/25 border border-cyan-400/35 text-cyan-300 shadow-lg shadow-cyan-500/10"
        >
          <Radar class="w-5 h-5" />
          <span
            class="radar-dot absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-cyan-400 ring-2 ring-slate-950"
          />
        </div>
        <div>
          <div class="font-bold text-sm tracking-tight text-white flex items-center gap-1.5">
            <span>PingVault</span>
            <span
              class="text-[11px] px-1.5 py-0.5 rounded-md bg-cyan-500/15 text-cyan-300 border border-cyan-400/25 font-mono"
            >
              {{ appStore.isLightLiquidTheme ? 'Glass' : 'Abyss' }}
            </span>
          </div>
          <div class="text-xs text-slate-400">本地资产与配额金库</div>
        </div>
      </RouterLink>

      <!-- Navigation -->
      <nav class="space-y-1.5 text-sm">
        <RouterLink
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="w-full flex items-center justify-between px-3.5 py-2.5 rounded-xl text-left transition"
          :class="
            isActive(item.to)
              ? 'nav-active'
              : 'text-slate-400 border border-transparent hover:bg-white/5 hover:text-slate-100'
          "
        >
          <span class="flex items-center gap-2.5">
            <component :is="item.icon" class="w-4 h-4" />
            <span>{{ item.label }}</span>
          </span>
          <span
            v-if="item.badge !== null && (item.alwaysShowBadge || item.badge > 0)"
            class="text-xs font-mono px-2 py-0.5 rounded-full"
            :class="item.badgeClass"
          >
            {{ item.badge }}
          </span>
        </RouterLink>
      </nav>
    </div>

    <!-- Local-First & Live Health Badge -->
    <div class="glass-panel rounded-2xl p-3.5 space-y-1.5 text-xs">
      <div class="flex items-center justify-between font-medium text-slate-200">
        <span class="flex items-center gap-2">
          <span
            class="w-2 h-2 rounded-full"
            :class="
              appStore.health?.status === 'ok'
                ? 'bg-emerald-400'
                : appStore.healthChecking
                  ? 'bg-cyan-400'
                  : 'bg-rose-400'
            "
          />
          <span>Local-First</span>
        </span>
        <span class="font-mono text-slate-400">
          {{ appStore.health?.status === 'ok' ? `v${appStore.health.version}` : 'SQLite' }}
        </span>
      </div>
      <div class="text-slate-400 leading-relaxed">
        AES-256-GCM 加密 · {{ appStore.isLightLiquidTheme ? '清爽液态玻璃' : '暗夜海洋毛玻璃' }}
      </div>
    </div>
  </aside>
</template>
