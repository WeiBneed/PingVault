<script setup lang="ts">
/**
 * 新增 / 编辑订阅弹窗：
 * 新增模式下顶部展示 18 个内置高频服务模板胶囊，点击一键回填名称、分类、金额、币种、
 * 「今天 + 周期」真实扣费日期与中文退订指引；兼容编辑已有订阅。
 */
import { computed, reactive, ref, watch } from 'vue'
import { createSubscription, fetchTemplates, updateSubscription } from '@/lib/api'
import { useToastStore } from '@/stores/toastStore'
import type { ServiceTemplateRead, SubscriptionRead } from '@/types/api'

const props = defineProps<{
  open: boolean
  initialData?: SubscriptionRead | null
}>()

const emit = defineEmits<{
  close: []
  saved: [sub: SubscriptionRead]
}>()

const toastStore = useToastStore()
const templates = ref<ServiceTemplateRead[]>([])
const templatesLoaded = ref(false)
const saving = ref(false)
const errorMsg = ref<string | null>(null)

const isEditMode = computed(() => Boolean(props.initialData))

const form = reactive({
  name: '',
  icon_code: '',
  category: 'AI 工具',
  amount: 20,
  currency: 'CNY',
  billing_cycle: 'monthly',
  next_billing_date: '',
  is_trial: false,
  cancel_guide: '',
  cancel_url: '',
  notes: '',
  template_key: null as string | null,
})

const CATEGORIES = ['AI 工具', '云服务', '影音娱乐', '效率工具', '开发服务', '其他']
const CURRENCIES = ['CNY', 'USD', 'EUR', 'HKD', 'JPY', 'GBP']

/** 按当前日期 + 计费周期推算默认真实扣费日期（YYYY-MM-DD）。 */
function computeDefaultNextDate(cycle: string): string {
  const now = new Date()
  const target = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  if (cycle === 'weekly') {
    target.setDate(target.getDate() + 7)
  } else if (cycle === 'quarterly') {
    target.setMonth(target.getMonth() + 3)
  } else if (cycle === 'yearly') {
    target.setFullYear(target.getFullYear() + 1)
  } else {
    target.setMonth(target.getMonth() + 1)
  }
  const y = target.getFullYear()
  const m = String(target.getMonth() + 1).padStart(2, '0')
  const d = String(target.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function resetForm(): void {
  errorMsg.value = null
  if (props.initialData) {
    const s = props.initialData
    form.name = s.name
    form.icon_code = s.icon_code
    form.category = s.category
    form.amount = s.amount
    form.currency = s.currency
    form.billing_cycle = s.billing_cycle
    form.next_billing_date = s.next_billing_date
    form.is_trial = s.is_trial
    form.cancel_guide = s.cancel_guide
    form.cancel_url = s.cancel_url
    form.notes = s.notes
    form.template_key = s.template_key
  } else {
    form.name = ''
    form.icon_code = ''
    form.category = 'AI 工具'
    form.amount = 20
    form.currency = 'CNY'
    form.billing_cycle = 'monthly'
    form.next_billing_date = computeDefaultNextDate('monthly')
    form.is_trial = false
    form.cancel_guide = ''
    form.cancel_url = ''
    form.notes = ''
    form.template_key = null
  }
}

async function ensureTemplates(): Promise<void> {
  if (templatesLoaded.value) return
  try {
    templates.value = await fetchTemplates()
    templatesLoaded.value = true
  } catch {
    // 模板拉取失败不影响手动填写
  }
}

function applyTemplate(tpl: ServiceTemplateRead): void {
  form.name = tpl.name
  form.icon_code = tpl.icon_code
  form.category = tpl.category
  form.amount = tpl.default_amount
  form.currency = tpl.currency
  form.billing_cycle = tpl.billing_cycle
  form.next_billing_date = computeDefaultNextDate(tpl.billing_cycle)
  form.cancel_guide = tpl.cancel_guide
  form.cancel_url = tpl.cancel_url
  form.template_key = tpl.key
}

async function handleSubmit(): Promise<void> {
  errorMsg.value = null
  if (!form.name.trim()) {
    errorMsg.value = '请填写服务名称'
    return
  }
  if (!form.amount || form.amount <= 0) {
    errorMsg.value = '扣费金额必须大于 0'
    return
  }
  if (!form.next_billing_date) {
    errorMsg.value = '请选择下次扣费日期'
    return
  }

  saving.value = true
  try {
    const payload = {
      name: form.name.trim(),
      icon_code: form.icon_code.trim() || undefined,
      category: form.category,
      amount: Number(form.amount),
      currency: form.currency,
      billing_cycle: form.billing_cycle,
      next_billing_date: form.next_billing_date,
      is_trial: form.is_trial,
      cancel_guide: form.cancel_guide.trim(),
      cancel_url: form.cancel_url.trim(),
      notes: form.notes.trim(),
      template_key: form.template_key,
    }

    const saved = props.initialData
      ? await updateSubscription(props.initialData.id, payload)
      : await createSubscription(payload)

    toastStore.push(
      props.initialData ? `已更新订阅「${saved.name}」` : `已新增订阅「${saved.name}」`,
      'success',
    )
    emit('saved', saved)
    emit('close')
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '保存订阅失败'
  } finally {
    saving.value = false
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      resetForm()
      if (!props.initialData) {
        void ensureTemplates()
      }
    }
  },
)
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 bg-black/65 backdrop-blur-xs z-50 flex items-center justify-center p-4"
      @click.self="emit('close')"
    >
      <div
        class="bg-slate-950/92 backdrop-blur-2xl border border-cyan-400/20 rounded-2xl w-full max-w-xl p-6 space-y-5 shadow-2xl max-h-[90vh] overflow-y-auto"
      >
        <div class="flex items-center justify-between">
          <div>
            <h3 class="font-bold text-base text-white">
              {{ isEditMode ? '编辑订阅服务' : '新增订阅服务' }}
            </h3>
            <p class="text-xs text-slate-400 mt-0.5">
              {{ isEditMode ? '修改扣费金额、日期或退订指引' : '点击内置模板一键回填退订指南，或手动填写' }}
            </p>
          </div>
          <button
            type="button"
            class="w-7 h-7 rounded-lg hover:bg-white/10 flex items-center justify-center text-xs text-slate-400"
            @click="emit('close')"
          >
            ✕
          </button>
        </div>

        <!-- 内置 18 个高频服务模板快选胶囊（仅新增模式显示） -->
        <div v-if="!isEditMode && templates.length > 0" class="space-y-1.5">
          <div class="text-[11px] text-slate-400">内置模板快选（18 项）</div>
          <div class="flex gap-2 overflow-x-auto pb-1.5">
            <button
              v-for="tpl in templates"
              :key="tpl.key"
              type="button"
              class="shrink-0 text-xs px-3 py-1.5 rounded-lg border transition"
              :class="
                form.template_key === tpl.key
                  ? 'bg-cyan-500/20 border-cyan-400/50 text-cyan-200 font-medium'
                  : 'border-white/12 bg-white/5 hover:border-cyan-400/40 text-slate-200'
              "
              @click="applyTemplate(tpl)"
            >
              {{ tpl.name }}
            </button>
          </div>
        </div>

        <form class="space-y-4 text-xs" @submit.prevent="handleSubmit">
          <div class="grid grid-cols-2 gap-3.5">
            <div class="col-span-2 sm:col-span-1">
              <label class="block text-slate-400 mb-1.5">服务名称 *</label>
              <input
                v-model="form.name"
                type="text"
                placeholder="例如：Cursor Pro"
                class="w-full px-3.5 py-2 rounded-xl border border-white/12 bg-slate-900/80 text-white focus:outline-none focus:border-cyan-400"
              />
            </div>

            <div class="col-span-2 sm:col-span-1">
              <label class="block text-slate-400 mb-1.5">分类</label>
              <select
                v-model="form.category"
                class="w-full px-3.5 py-2 rounded-xl border border-white/12 bg-slate-900/80 text-white focus:outline-none focus:border-cyan-400"
              >
                <option v-for="cat in CATEGORIES" :key="cat" :value="cat">{{ cat }}</option>
              </select>
            </div>

            <div>
              <label class="block text-slate-400 mb-1.5">扣费金额 *</label>
              <input
                v-model.number="form.amount"
                type="number"
                step="0.01"
                min="0.01"
                class="w-full px-3.5 py-2 rounded-xl border border-white/12 bg-slate-900/80 text-white focus:outline-none focus:border-cyan-400"
              />
            </div>

            <div>
              <label class="block text-slate-400 mb-1.5">币种</label>
              <select
                v-model="form.currency"
                class="w-full px-3.5 py-2 rounded-xl border border-white/12 bg-slate-900/80 text-white focus:outline-none focus:border-cyan-400"
              >
                <option v-for="cur in CURRENCIES" :key="cur" :value="cur">{{ cur }}</option>
              </select>
            </div>

            <div>
              <label class="block text-slate-400 mb-1.5">计费周期</label>
              <select
                v-model="form.billing_cycle"
                class="w-full px-3.5 py-2 rounded-xl border border-white/12 bg-slate-900/80 text-white focus:outline-none focus:border-cyan-400"
              >
                <option value="weekly">每周续费</option>
                <option value="monthly">每月续费</option>
                <option value="quarterly">每季续费</option>
                <option value="yearly">每年续费</option>
              </select>
            </div>

            <div>
              <label class="block text-slate-400 mb-1.5">下次扣费日期 *</label>
              <input
                v-model="form.next_billing_date"
                type="date"
                class="w-full px-3.5 py-2 rounded-xl border border-white/12 bg-slate-900/80 text-white focus:outline-none focus:border-cyan-400"
              />
            </div>

            <div class="col-span-2 flex items-center justify-between px-3.5 py-2.5 rounded-xl border border-white/10 bg-white/[0.03]">
              <div>
                <div class="text-slate-200 font-medium">处于免费试用期（Trial）</div>
                <div class="text-[11px] text-slate-400">到期未取消将自动转为正式周期计费</div>
              </div>
              <input v-model="form.is_trial" type="checkbox" class="w-4 h-4 accent-cyan-400 cursor-pointer" />
            </div>

            <div class="col-span-2">
              <label class="block text-slate-400 mb-1.5">退订指引（可选）</label>
              <textarea
                v-model="form.cancel_guide"
                rows="3"
                placeholder="例如：微信 → 我 → 服务 → 钱包 → 支付设置 → 自动续费"
                class="w-full px-3.5 py-2 rounded-xl border border-white/12 bg-slate-900/80 text-white focus:outline-none focus:border-cyan-400"
              />
            </div>

            <div class="col-span-2 sm:col-span-1">
              <label class="block text-slate-400 mb-1.5">官方退订链接（可选）</label>
              <input
                v-model="form.cancel_url"
                type="url"
                placeholder="https://..."
                class="w-full px-3.5 py-2 rounded-xl border border-white/12 bg-slate-900/80 text-white focus:outline-none focus:border-cyan-400"
              />
            </div>

            <div class="col-span-2 sm:col-span-1">
              <label class="block text-slate-400 mb-1.5">账号备注（区分多账号）</label>
              <input
                v-model="form.notes"
                type="text"
                placeholder="例如：个人主号 / 工作邮箱"
                class="w-full px-3.5 py-2 rounded-xl border border-white/12 bg-slate-900/80 text-white focus:outline-none focus:border-cyan-400"
              />
            </div>
          </div>

          <div
            v-if="errorMsg"
            class="px-3.5 py-2 rounded-xl bg-rose-500/15 border border-rose-400/35 text-rose-200"
          >
            {{ errorMsg }}
          </div>

          <div class="flex justify-end gap-2.5 pt-2">
            <button type="button" class="btn-secondary px-4 py-2 font-medium" @click="emit('close')">
              取消
            </button>
            <button type="submit" class="btn-primary px-5 py-2" :disabled="saving">
              {{ saving ? '保存中...' : '保存入库' }}
            </button>
          </div>
        </form>
      </div>
    </div>
  </Teleport>
</template>
