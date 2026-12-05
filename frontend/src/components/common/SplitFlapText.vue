<script setup lang="ts">
/**
 * 机械分割翻页数字组件（Split-Flap）：
 * 仅对数值发生变化的字符位重新触发 480ms 3D X 轴翻转动画（45ms 错峰延迟），避免整串重渲染闪烁。
 */
import { computed, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    value: string | number
    variant?: 'normal' | 'warn' | 'danger'
    size?: 'sm' | 'md' | 'lg' | 'xl'
  }>(),
  {
    variant: 'normal',
    size: 'lg',
  },
)

const sizeClass = computed(() => {
  switch (props.size) {
    case 'sm':
      return 'text-xs'
    case 'md':
      return 'text-base'
    case 'xl':
      return 'text-2xl'
    default:
      return 'text-lg'
  }
})

const variantClass = computed(() => {
  if (props.variant === 'warn') return 'flap-warn'
  if (props.variant === 'danger') return 'flap-danger'
  return ''
})

const chars = computed(() => String(props.value).split(''))
const charEpochs = ref<number[]>(chars.value.map(() => 1))

// 仅当某一位字符实际发生变化时递增该位的 epoch，从而仅重播变化位的翻转动画
watch(
  chars,
  (nextChars, prevChars = []) => {
    const nextEpochs = nextChars.map((ch, idx) => {
      const prevEpoch = charEpochs.value[idx] ?? 0
      if (prevChars[idx] !== ch) {
        return prevEpoch + 1
      }
      return prevEpoch || 1
    })
    charEpochs.value = nextEpochs
  },
  { immediate: true },
)

function isCompactSlot(ch: string): boolean {
  return ch === '.' || ch === ',' || ch === ' ' || ch === '/'
}
</script>

<template>
  <span class="flap-group" :class="sizeClass">
    <span
      v-for="(ch, idx) in chars"
      :key="`${idx}-${charEpochs[idx] ?? 1}`"
      class="flap-char flap-animate"
      :class="isCompactSlot(ch) ? 'flap-dot' : variantClass"
      :style="{ animationDelay: `${idx * 45}ms` }"
    >
      {{ ch }}
    </span>
  </span>
</template>
