<script setup lang="ts">
/**
 * 右侧滑出毛玻璃抽屉通用容器：
 * 支持 ESC 键关闭、半透明遮罩点击关闭与平滑滑入/滑出过渡动画。
 */
import { onBeforeUnmount, onMounted } from 'vue'

const props = withDefaults(
  defineProps<{
    open: boolean
    widthClass?: string
  }>(),
  {
    widthClass: 'w-[420px] max-w-full',
  },
)

const emit = defineEmits<{
  close: []
}>()

function handleKeydown(e: KeyboardEvent): void {
  if (props.open && e.key === 'Escape') {
    emit('close')
  }
}

onMounted(() => {
  window.addEventListener('keydown', handleKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown)
})
</script>

<template>
  <Teleport to="body">
    <Transition
      enter-active-class="transition-opacity duration-200 ease-out"
      enter-from-class="opacity-0"
      enter-to-class="opacity-100"
      leave-active-class="transition-opacity duration-200 ease-in"
      leave-from-class="opacity-100"
      leave-to-class="opacity-0"
    >
      <div
        v-if="open"
        class="fixed inset-0 bg-black/60 backdrop-blur-xs z-40"
        @click="emit('close')"
      />
    </Transition>

    <Transition
      enter-active-class="transition-transform duration-300 ease-out"
      enter-from-class="translate-x-full"
      enter-to-class="translate-x-0"
      leave-active-class="transition-transform duration-250 ease-in"
      leave-from-class="translate-x-0"
      leave-to-class="translate-x-full"
    >
      <aside
        v-if="open"
        class="fixed top-0 right-0 h-full bg-slate-950/90 backdrop-blur-2xl border-l border-cyan-400/15 z-50 p-7 flex flex-col justify-between shadow-2xl overflow-y-auto"
        :class="widthClass"
      >
        <div class="space-y-6">
          <slot />
        </div>

        <div class="pt-5 mt-6 border-t border-white/10 flex items-center justify-between gap-3">
          <slot name="footer" />
          <button
            type="button"
            class="btn-secondary text-xs px-4 py-2 font-medium ml-auto"
            @click="emit('close')"
          >
            关闭抽屉
          </button>
        </div>
      </aside>
    </Transition>
  </Teleport>
</template>
