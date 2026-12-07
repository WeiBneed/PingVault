<script setup lang="ts">
/**
 * 全屏深海动态视频 / 静态插画 / 自定义背景常驻层：
 * 挂载于 App.vue 根节点（RouterView 外部），保证 SPA 切页零重载、视频零断流；
 * 自动监听标签页可见性（visibilitychange）与系统减少动态效果偏好以节省 GPU 功耗。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { resolveBackendUrl } from '@/lib/api'
import { useAppStore } from '@/stores/appStore'

const appStore = useAppStore()
const videoRef = ref<HTMLVideoElement | null>(null)
const reducedMotion = ref(false)
let mediaQuery: MediaQueryList | null = null

const isVideoMode = computed(() => {
  if (appStore.appearance.power_save || reducedMotion.value) {
    return false
  }
  return appStore.appearance.bg_mode === 'video' || appStore.appearance.bg_mode === 'custom_video'
})

const videoSrc = computed(() => {
  if (appStore.appearance.bg_mode === 'custom_video' && appStore.appearance.custom_bg_url) {
    return resolveBackendUrl(appStore.appearance.custom_bg_url)
  }
  return '/assets/bg_night_sea.mp4'
})

const staticBgStyle = computed(() => {
  const ratio = (appStore.appearance.brightness / 100).toFixed(2)
  const bgUrl =
    appStore.appearance.bg_mode === 'custom_image' && appStore.appearance.custom_bg_url
      ? resolveBackendUrl(appStore.appearance.custom_bg_url)
      : '/assets/bg_midnight_ocean.jpg'

  return {
    backgroundImage: `url('${bgUrl}')`,
    filter: isVideoMode.value ? undefined : `brightness(${ratio})`,
  }
})

const videoStyle = computed(() => {
  const ratio = (appStore.appearance.brightness / 100).toFixed(2)
  return {
    opacity: isVideoMode.value ? '1' : '0',
    filter: `brightness(${ratio}) contrast(1.04) saturate(1.0)`,
  }
})

/** 根据当前背景模式、省电开关与页面前后台可见性同步控制视频播放或暂停。 */
function syncVideoPlayback(): void {
  const el = videoRef.value
  if (!el) return

  if (!isVideoMode.value || document.hidden) {
    el.pause()
  } else {
    el.play().catch(() => {
      // 忽略浏览器首帧自动播放受限或缓冲未就绪异常
    })
  }
}

function handleVisibilityChange(): void {
  syncVideoPlayback()
}

function handleMotionPreferenceChange(e: MediaQueryListEvent): void {
  reducedMotion.value = e.matches
  syncVideoPlayback()
}

watch([isVideoMode, videoSrc], () => {
  syncVideoPlayback()
})

onMounted(() => {
  if (typeof window !== 'undefined' && 'matchMedia' in window) {
    mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    reducedMotion.value = mediaQuery.matches
    mediaQuery.addEventListener('change', handleMotionPreferenceChange)
  }
  document.addEventListener('visibilitychange', handleVisibilityChange)
  syncVideoPlayback()
})

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  mediaQuery?.removeEventListener('change', handleMotionPreferenceChange)
})
</script>

<template>
  <div class="ocean-bg" :style="staticBgStyle" aria-hidden="true">
    <video
      ref="videoRef"
      class="ocean-video"
      :src="videoSrc"
      :style="videoStyle"
      poster="/assets/bg_midnight_ocean.jpg"
      autoplay
      loop
      muted
      playsinline
    />
    <div class="ocean-vignette" />
  </div>
</template>
