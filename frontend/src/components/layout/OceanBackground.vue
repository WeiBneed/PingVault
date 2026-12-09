<script setup lang="ts">
/**
 * 全屏液态玻璃（Liquid Glass）/ 动态海浪 / 自定义背景常驻渲染层：
 * - 挂载于 App.vue 根节点（RouterView 外部），保证全站 5 大路由切页零重载、光影与视频零断流；
 * - 默认激活清爽通透的「液态玻璃（Liquid Glass）」模式：提供 3 套内置明亮清爽壁纸模板
 *   （冰川晴空 Glacial Sky / 薄荷冰晶 Mint Breeze / 暮云紫晶 Twilight Crystal）+ 实时动态流体焦散折射层；
 * - 同时保留经典深海暗夜（Abyss Ocean）及本地自定义图片/视频上传兼容，并遵循省电开关与系统减少动态效果偏好。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { resolveBackendUrl } from '@/lib/api'
import { useAppStore } from '@/stores/appStore'
import type { ThemePreset } from '@/types/api'

const PRESET_WALLPAPER_MAP: Record<ThemePreset, string> = {
  glacial_sky: '/assets/bg_liquid_glacial.jpg',
  mint_breeze: '/assets/bg_liquid_mint.jpg',
  twilight_crystal: '/assets/bg_liquid_twilight.jpg',
  abyss_ocean: '/assets/bg_midnight_ocean.jpg',
}

const appStore = useAppStore()
const videoRef = ref<HTMLVideoElement | null>(null)
const reducedMotion = ref(false)
let mediaQuery: MediaQueryList | null = null

const isVideoMode = computed(() => {
  if (appStore.appearance.power_save || reducedMotion.value) {
    return false
  }
  return Boolean(appStore.appearance.bg_mode === 'custom_video' && appStore.appearance.custom_bg_url)
})

const showLiquidCaustics = computed(() => {
  if (appStore.appearance.power_save || reducedMotion.value) {
    return false
  }
  return appStore.appearance.bg_mode === 'liquid_glass' || appStore.appearance.bg_mode === 'video'
})

const videoSrc = computed(() => {
  if (appStore.appearance.bg_mode === 'custom_video' && appStore.appearance.custom_bg_url) {
    return resolveBackendUrl(appStore.appearance.custom_bg_url)
  }
  return ''
})

const activeStaticUrl = computed(() => {
  if (appStore.appearance.bg_mode === 'custom_image' && appStore.appearance.custom_bg_url) {
    return resolveBackendUrl(appStore.appearance.custom_bg_url)
  }
  if (appStore.appearance.bg_mode === 'video' || appStore.appearance.bg_mode === 'static') {
    return '/assets/bg_midnight_ocean.jpg'
  }
  return PRESET_WALLPAPER_MAP[appStore.appearance.theme_preset] ?? '/assets/bg_liquid_glacial.jpg'
})

const staticBgStyle = computed(() => {
  const ratio = (appStore.appearance.brightness / 100).toFixed(2)
  return {
    backgroundImage: `url('${activeStaticUrl.value}')`,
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
    <!-- 实时动态液态玻璃折射流光层（60fps GPU 合成变换，零视频体积负担，省电模式自动静默） -->
    <div v-if="showLiquidCaustics" class="liquid-caustics-stage">
      <div class="liquid-orb liquid-orb-a" />
      <div class="liquid-orb liquid-orb-b" />
      <div class="liquid-specular-sheen" />
    </div>

    <video
      v-show="isVideoMode"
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
