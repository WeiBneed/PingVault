<script setup lang="ts">
import { useToastStore, type ToastVariant } from '@/stores/toastStore'

const toastStore = useToastStore()

function dotClass(variant: ToastVariant): string {
  switch (variant) {
    case 'error':
      return 'bg-rose-400'
    case 'warning':
      return 'bg-amber-400'
    case 'success':
      return 'bg-emerald-400'
    default:
      return 'bg-cyan-400'
  }
}
</script>

<template>
  <div class="fixed bottom-6 right-6 z-50 flex flex-col gap-2.5 max-w-sm pointer-events-none">
    <div
      v-for="item in toastStore.items"
      :key="item.id"
      class="pointer-events-auto bg-slate-950/92 backdrop-blur-xl border border-cyan-400/25 rounded-2xl px-4 py-3.5 text-xs shadow-2xl text-slate-100 fade-up"
    >
      <div class="flex items-start gap-2.5">
        <span class="w-2 h-2 rounded-full mt-1 shrink-0" :class="dotClass(item.variant)" />
        <div class="leading-relaxed flex-1">{{ item.message }}</div>
        <button
          type="button"
          class="text-slate-500 hover:text-slate-200 transition ml-1"
          @click="toastStore.dismiss(item.id)"
        >
          ✕
        </button>
      </div>
    </div>
  </div>
</template>
