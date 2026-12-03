<script setup lang="ts">
import { RefreshCw } from 'lucide-vue-next'
import { useAppStore } from '@/stores/appStore'

const appStore = useAppStore()
</script>

<template>
  <div class="space-y-6 fade-up">
    <div class="glass-panel rounded-2xl p-6 flex flex-wrap items-center justify-between gap-4">
      <div class="space-y-1.5">
        <div class="flex items-center gap-2.5">
          <h2 class="text-base font-bold text-white">SubRadar 底座就绪（M0 Smoke Test）</h2>
          <span
            class="text-xs px-2.5 py-0.5 rounded-full font-mono"
            :class="
              appStore.health?.status === 'ok'
                ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-400/30'
                : appStore.healthChecking
                  ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-400/30'
                  : 'bg-rose-500/20 text-rose-300 border border-rose-400/30'
            "
          >
            {{
              appStore.health?.status === 'ok'
                ? 'API 已连通'
                : appStore.healthChecking
                  ? '探活中...'
                  : 'API 未连通'
            }}
          </span>
        </div>
        <p class="text-xs text-slate-400">
          深海常驻动态背景层、SQLite WAL 数据库、AES-256-GCM 密钥底座与 SSRF 防护已初始化完成。
        </p>
      </div>

      <button
        type="button"
        class="btn-secondary text-xs px-3.5 py-2 flex items-center gap-1.5 font-medium"
        :disabled="appStore.healthChecking"
        @click="appStore.checkHealth()"
      >
        <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': appStore.healthChecking }" />
        <span>刷新连通校验</span>
      </button>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-3 gap-5">
      <div class="glass-panel rounded-2xl p-5 space-y-1.5">
        <div class="text-xs text-slate-400">后端健康状态 (/api/v1/health)</div>
        <div class="text-lg font-bold font-mono text-white">
          {{ appStore.health?.status ?? (appStore.healthError ? 'offline' : 'checking') }}
        </div>
        <div class="text-xs text-slate-400">
          {{ appStore.healthError ?? 'FastAPI + SQLAlchemy 2.0 Async' }}
        </div>
      </div>

      <div class="glass-panel rounded-2xl p-5 space-y-1.5">
        <div class="text-xs text-slate-400">后台调度器 (APScheduler)</div>
        <div class="text-lg font-bold font-mono text-white">
          {{
            appStore.health
              ? appStore.health.scheduler_running
                ? 'RUNNING'
                : 'STOPPED'
              : '--'
          }}
        </div>
        <div class="text-xs text-slate-400">单进程内存互斥锁保护</div>
      </div>

      <div class="glass-panel rounded-2xl p-5 space-y-1.5">
        <div class="text-xs text-slate-400">基准时区与版本</div>
        <div class="text-lg font-bold font-mono text-white">
          {{ appStore.health?.timezone ?? 'Asia/Shanghai' }}
        </div>
        <div class="text-xs text-slate-400">
          SubRadar v{{ appStore.health?.version ?? '1.0.0' }}
        </div>
      </div>
    </div>
  </div>
</template>
