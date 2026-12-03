/**
 * 右下角轻量全局通知队列（AppToast）状态管理。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'

export type ToastVariant = 'info' | 'success' | 'warning' | 'error'

export interface ToastMessage {
  id: number
  message: string
  variant: ToastVariant
}

export const useToastStore = defineStore('toast', () => {
  const items = ref<ToastMessage[]>([])
  let nextId = 1

  /** 推入一条通知并在指定毫秒后自动消失（durationMs <= 0 表示常驻直到手动关闭）。 */
  function push(message: string, variant: ToastVariant = 'info', durationMs = 3600): void {
    const id = nextId++
    items.value.push({ id, message, variant })
    if (durationMs > 0) {
      window.setTimeout(() => {
        dismiss(id)
      }, durationMs)
    }
  }

  function dismiss(id: number): void {
    items.value = items.value.filter((item) => item.id !== id)
  }

  return {
    items,
    push,
    dismiss,
  }
})
