<script setup lang="ts">
/**
 * 荧光电流旋转边框容器：
 * - variant === 'none' 时退化为普通毛玻璃面板（严禁在普通健康卡片上滥用）；
 * - warn（琥珀橙粉）/ danger（珊瑚深红）/ cyan（仅用于探针扫描中态）激活 3s 匀速旋转边框。
 */
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    variant?: 'none' | 'warn' | 'danger' | 'cyan'
  }>(),
  {
    variant: 'none',
  },
)

const wrapClass = computed(() => {
  if (props.variant === 'warn') return 'electric-wrap electric-warn'
  if (props.variant === 'danger') return 'electric-wrap electric-danger'
  if (props.variant === 'cyan') return 'electric-wrap electric-cyan'
  return ''
})
</script>

<template>
  <div v-if="variant === 'none'" class="glass-panel rounded-2xl">
    <slot />
  </div>
  <div v-else :class="wrapClass">
    <div class="electric-inner">
      <slot />
    </div>
  </div>
</template>
