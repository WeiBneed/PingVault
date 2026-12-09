<script setup lang="ts">
/**
 * 页面 5：通知、AI 模型、深海外观自定义与数据备份设置中心（工程规范 §2.2 SettingsPage / §5.5 / prototype.html L1007-L1059）：
 * 划分为 4 个职责清晰的毛玻璃分区卡片：
 * ① 通知渠道管理（NotificationChannelsSection：飞书 / 钉钉可选 SEC 加签 / SMTP 邮件 + 测试发送）；
 * ② 全局告警策略（订阅提前提醒天数、新建域名/SSL 默认预警初值天数、冷却时长、动态暴涨倍数）；
 * ③ AI 视觉模型配置（OpenAI 兼容 Base URL、Model、API Key 掩码回显、保存与连通性测试延迟反馈 + SSRF 拦截提示）；
 * ④ 外观自定义与数据安全（AppearanceBackupSection：动/静海浪、魔数上传图片/视频、40%~115% 实时亮度滑块、省电开关、Demo/脱敏备份恢复/RESET 清空）。
 */
import { Bot, CheckCircle2, Cpu, ShieldAlert, Sliders } from 'lucide-vue-next'
import { onMounted, reactive, ref } from 'vue'
import AppearanceBackupSection from '@/components/settings/AppearanceBackupSection.vue'
import NotificationChannelsSection from '@/components/settings/NotificationChannelsSection.vue'
import {
  ApiClientError,
  fetchNotificationChannels,
  fetchSettings,
  testAiConnectivity,
  updateSettings,
} from '@/lib/api'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'
import type { NotificationChannelRead } from '@/types/api'

const appStore = useAppStore()
const toastStore = useToastStore()

const loading = ref(false)
const channels = ref<NotificationChannelRead[]>([])

// 分区 ②：全局告警策略表单
const savingPolicy = ref(false)
const policyForm = reactive({
  sub_remind_days_text: '7, 3',
  default_infra_remind_days: 14,
  cooldown_hours: 24,
  default_spike_multiplier: 3.0,
})

// 分区 ③：AI 视觉模型配置表单
const savingAi = ref(false)
const testingAi = ref(false)
const aiBaseUrlSsrfError = ref<string | null>(null)
const aiTestFeedback = ref<{ ok: boolean; message: string } | null>(null)

const aiForm = reactive({
  ai_base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
  ai_model: 'qwen-vl-plus',
  ai_api_key: '',
  ai_api_key_mask: '',
  ai_configured: false,
})

async function loadAllSettingsData(): Promise<void> {
  loading.value = true
  try {
    const [settingsSnap, chList] = await Promise.all([
      fetchSettings(),
      fetchNotificationChannels(),
    ])

    appStore.applySettingsSnapshot(settingsSnap)
    channels.value = chList

    policyForm.sub_remind_days_text = settingsSnap.sub_remind_days.join(', ')
    policyForm.default_infra_remind_days = settingsSnap.default_infra_remind_days
    policyForm.cooldown_hours = settingsSnap.cooldown_hours
    policyForm.default_spike_multiplier = settingsSnap.default_spike_multiplier

    aiForm.ai_base_url = settingsSnap.ai_base_url
    aiForm.ai_model = settingsSnap.ai_model
    aiForm.ai_api_key = ''
    aiForm.ai_api_key_mask = settingsSnap.ai_api_key_mask
    aiForm.ai_configured = settingsSnap.ai_configured
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '读取系统设置失败', 'error')
  } finally {
    loading.value = false
  }
}

function parseRemindDaysInput(raw: string): number[] {
  const nums = raw
    .split(/[,，\s]+/)
    .map((token) => Number.parseInt(token.trim(), 10))
    .filter((n) => Number.isFinite(n) && n >= 0 && n <= 90)
  const uniqueSorted = Array.from(new Set(nums)).sort((a, b) => b - a)
  return uniqueSorted.length > 0 ? uniqueSorted : [7, 3]
}

async function handleSaveAlertPolicy(): Promise<void> {
  savingPolicy.value = true
  try {
    const remindDays = parseRemindDaysInput(policyForm.sub_remind_days_text)
    const updated = await updateSettings({
      sub_remind_days: remindDays,
      default_infra_remind_days: Number(policyForm.default_infra_remind_days),
      cooldown_hours: Number(policyForm.cooldown_hours),
      default_spike_multiplier: Number(policyForm.default_spike_multiplier),
    })
    appStore.applySettingsSnapshot(updated)
    policyForm.sub_remind_days_text = updated.sub_remind_days.join(', ')
    toastStore.push('全局告警与止损策略已保存生效', 'success')
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '保存告警策略失败', 'error')
  } finally {
    savingPolicy.value = false
  }
}

async function handleSaveAiConfig(): Promise<void> {
  aiBaseUrlSsrfError.value = null
  aiTestFeedback.value = null
  savingAi.value = true
  try {
    const updated = await updateSettings({
      ai_base_url: aiForm.ai_base_url.trim(),
      ai_model: aiForm.ai_model.trim(),
      ai_api_key: aiForm.ai_api_key.trim(),
    })
    appStore.applySettingsSnapshot(updated)
    aiForm.ai_api_key = ''
    aiForm.ai_api_key_mask = updated.ai_api_key_mask
    aiForm.ai_configured = updated.ai_configured
    toastStore.push('AI 视觉模型配置已加密保存', 'success')
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'SSRF_BLOCKED') {
      aiBaseUrlSsrfError.value = err.message
      toastStore.push(err.message, 'error', 5200)
    } else {
      toastStore.push(err instanceof Error ? err.message : '保存 AI 配置失败', 'error')
    }
  } finally {
    savingAi.value = false
  }
}

async function handleTestAiModel(): Promise<void> {
  aiBaseUrlSsrfError.value = null
  aiTestFeedback.value = null
  testingAi.value = true
  try {
    const res = await testAiConnectivity({
      base_url: aiForm.ai_base_url.trim(),
      model: aiForm.ai_model.trim(),
      api_key: aiForm.ai_api_key.trim() || undefined,
    })
    aiTestFeedback.value = {
      ok: true,
      message: `模型连通性测试通过：${res.model}（响应延迟 ${res.latency_ms}ms）`,
    }
    toastStore.push(`模型连通性测试通过 (${res.latency_ms}ms)`, 'success')
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'SSRF_BLOCKED') {
      aiBaseUrlSsrfError.value = err.message
      toastStore.push(err.message, 'error', 5200)
    } else {
      const msg = err instanceof Error ? err.message : '视觉模型连通性测试失败'
      aiTestFeedback.value = { ok: false, message: msg }
      toastStore.push(msg, 'error', 5000)
    }
  } finally {
    testingAi.value = false
  }
}

onMounted(() => {
  void loadAllSettingsData()
})
</script>

<template>
  <div class="space-y-6 fade-up">
    <!-- Top Grid: Section 1 (Notifications) + Right Column (Section 2 Alert Policy & Section 3 AI Model) -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
      <!-- 分区 ①：通知渠道管理 -->
      <NotificationChannelsSection
        :channels="channels"
        @reload="loadAllSettingsData"
      />

      <div class="space-y-6">
        <!-- 分区 ③：AI 视觉模型配置 -->
        <section class="glass-panel rounded-2xl p-6 space-y-5">
          <div class="flex items-start justify-between gap-2">
            <div>
              <h2 class="font-bold text-sm text-white flex items-center gap-2">
                <Bot class="w-4 h-4 text-cyan-300" />
                <span>AI 视觉模型配置（OpenAI 兼容协议）</span>
              </h2>
              <p class="text-xs text-slate-400 mt-0.5">
                仅用于截图批量提取订阅，支持通义千问 Qwen-VL / GPT-4o / Gemini / 本地 Ollama
              </p>
            </div>
            <span
              class="text-xs px-2.5 py-0.5 rounded-full font-medium shrink-0"
              :class="
                aiForm.ai_configured
                  ? 'bg-emerald-500/18 text-emerald-300'
                  : 'bg-slate-700/60 text-slate-400'
              "
            >
              {{ aiForm.ai_configured ? '● 已就绪' : '未配置密钥' }}
            </span>
          </div>

          <form class="space-y-3.5 text-xs" @submit.prevent="handleSaveAiConfig">
            <div>
              <label class="block text-slate-400 mb-1.5">API Base URL</label>
              <input
                v-model="aiForm.ai_base_url"
                type="text"
                placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1"
                class="w-full px-3 py-2 rounded-xl border bg-slate-950/60 text-slate-200 font-mono focus:outline-none"
                :class="
                  aiBaseUrlSsrfError
                    ? 'border-rose-500 ring-2 ring-rose-500/20'
                    : 'border-white/12 focus:border-white/40'
                "
                @input="aiBaseUrlSsrfError = null"
              />
              <div
                v-if="aiBaseUrlSsrfError"
                class="flex items-start gap-1.5 pt-1 text-rose-400 font-medium"
                role="alert"
              >
                <ShieldAlert class="w-4 h-4 shrink-0 mt-0.5" />
                <span>{{ aiBaseUrlSsrfError }}</span>
              </div>
            </div>

            <div>
              <label class="block text-slate-400 mb-1.5">视觉模型名称 (Model)</label>
              <input
                v-model="aiForm.ai_model"
                type="text"
                placeholder="qwen-vl-plus"
                class="w-full px-3 py-2 rounded-xl border border-white/12 bg-slate-950/60 text-slate-200 font-mono focus:outline-none focus:border-white/40"
              />
              <p class="text-[11px] text-slate-400 mt-1 leading-relaxed">
                常用参考：阿里云百炼填 <code class="px-1 rounded bg-white/10">qwen-vl-plus</code>；OpenRouter 填 <code class="px-1 rounded bg-white/10">openai/gpt-4o-mini</code>；本机 Ollama 填 <code class="px-1 rounded bg-white/10">http://127.0.0.1:11434/v1</code>（需选择支持图片识别的视觉模型）。
              </p>
            </div>

            <div>
              <div class="flex items-center justify-between mb-1.5">
                <label class="text-slate-400">API Key（AES-256-GCM 本地加密）</label>
                <span v-if="aiForm.ai_api_key_mask" class="font-mono text-[11px] text-slate-400">
                  已存密钥：{{ aiForm.ai_api_key_mask }}
                </span>
              </div>
              <input
                v-model="aiForm.ai_api_key"
                type="password"
                autocomplete="new-password"
                :placeholder="
                  aiForm.ai_configured
                    ? '留空保持原加密密钥不变，输入新密钥则覆盖'
                    : '粘贴 sk-xxxxxxxxxxxxxxxx'
                "
                class="w-full px-3 py-2 rounded-xl border border-white/12 bg-slate-950/60 text-slate-200 font-mono focus:outline-none focus:border-white/40"
              />
            </div>

            <div
              v-if="aiTestFeedback"
              class="px-3 py-2 rounded-xl border flex items-start gap-2"
              :class="
                aiTestFeedback.ok
                  ? 'border-emerald-400/30 bg-emerald-500/10 text-emerald-200'
                  : 'border-rose-500/35 bg-rose-500/12 text-rose-200'
              "
            >
              <CheckCircle2 v-if="aiTestFeedback.ok" class="w-4 h-4 shrink-0 mt-0.5 text-emerald-400" />
              <ShieldAlert v-else class="w-4 h-4 shrink-0 mt-0.5 text-rose-400" />
              <span class="break-words">{{ aiTestFeedback.message }}</span>
            </div>

            <div class="flex flex-wrap items-center gap-2.5 pt-1">
              <button
                type="submit"
                class="btn-primary px-4 py-2 text-xs"
                :disabled="savingAi"
              >
                {{ savingAi ? '加密保存中...' : '保存 AI 配置' }}
              </button>

              <button
                type="button"
                class="btn-secondary px-3.5 py-2 text-xs font-medium inline-flex items-center gap-1.5"
                :disabled="testingAi"
                @click="handleTestAiModel"
              >
                <Cpu class="w-3.5 h-3.5" />
                <span>{{ testingAi ? '连通性探测中...' : '测试模型连通性' }}</span>
              </button>
            </div>
          </form>
        </section>

        <!-- 分区 ②：全局告警策略 -->
        <section class="glass-panel rounded-2xl p-6 space-y-5">
          <div>
            <h2 class="font-bold text-sm text-white flex items-center gap-2">
              <Sliders class="w-4 h-4 text-amber-300" />
              <span>全局告警与止损策略</span>
            </h2>
            <p class="text-xs text-slate-400 mt-0.5">
              每日 <code class="text-cyan-200">09:00</code>（及启动后 30 秒补扫）自动扫描订阅临期；暴涨告警固定缩短为 6 小时冷却
            </p>
          </div>

          <form class="space-y-3.5 text-xs" @submit.prevent="handleSaveAlertPolicy">
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div>
                <label class="block text-slate-400 mb-1.5">
                  订阅提前提醒天数（逗号分隔，试用自动附带 3, 1, 0）
                </label>
                <input
                  v-model="policyForm.sub_remind_days_text"
                  type="text"
                  placeholder="7, 3"
                  class="w-full px-3 py-2 rounded-xl border border-white/12 bg-slate-950/60 text-white font-mono focus:outline-none focus:border-white/40"
                />
              </div>

              <div>
                <label class="block text-slate-400 mb-1.5">
                  新建域名 / SSL 默认预警初值（天）
                </label>
                <input
                  v-model.number="policyForm.default_infra_remind_days"
                  type="number"
                  min="1"
                  max="365"
                  class="w-full px-3 py-2 rounded-xl border border-white/12 bg-slate-950/60 text-white font-mono focus:outline-none focus:border-white/40"
                />
              </div>

              <div>
                <label class="block text-slate-400 mb-1.5">常规告警冷却抑制窗口（小时）</label>
                <input
                  v-model.number="policyForm.cooldown_hours"
                  type="number"
                  min="1"
                  max="720"
                  class="w-full px-3 py-2 rounded-xl border border-white/12 bg-slate-950/60 text-white font-mono focus:outline-none focus:border-white/40"
                />
              </div>

              <div>
                <label class="block text-slate-400 mb-1.5">动态暴涨触发倍数（相对 7 日均值）</label>
                <input
                  v-model.number="policyForm.default_spike_multiplier"
                  type="number"
                  min="1.5"
                  max="50"
                  step="0.5"
                  class="w-full px-3 py-2 rounded-xl border border-white/12 bg-slate-950/60 text-white font-mono focus:outline-none focus:border-white/40"
                />
              </div>
            </div>

            <div class="pt-1">
              <button
                type="submit"
                class="btn-primary px-4 py-2 text-xs"
                :disabled="savingPolicy || loading"
              >
                {{ savingPolicy ? '保存中...' : '保存告警策略' }}
              </button>
            </div>
          </form>
        </section>
      </div>
    </div>

    <!-- 分区 ④：外观自定义与数据安全 -->
    <AppearanceBackupSection @data-changed="loadAllSettingsData" />
  </div>
</template>
