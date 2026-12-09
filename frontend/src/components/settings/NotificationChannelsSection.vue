<script setup lang="ts">
/**
 * 设置中心分区 ①：通知渠道管理（工程规范 §2.2 SettingsPage / §5.5 notifications）：
 * - 支持原生操作系统桌面弹窗（Windows Toast / macOS 通知中心 / Linux D-Bus，零配置免密钥）、
 *   飞书 Webhook、钉钉 Webhook（含可选 `SEC...` HMAC 加签密钥）、SMTP 邮件渠道的新增与编辑；
 * - 编辑态敏感字段（Webhook URL / 加签密钥 / SMTP 密码）留空自动保持数据库既有密文不覆盖；
 * - 每条渠道卡片提供启停开关、编辑、删除与「发送测试消息」（内联显示响应耗时或具体上游失败原因）。
 */
import {
  Bell,
  CheckCircle2,
  Monitor,
  Pencil,
  Plus,
  Send,
  ShieldAlert,
  Trash2,
  X,
} from 'lucide-vue-next'
import { computed, reactive, ref } from 'vue'
import {
  ApiClientError,
  createNotificationChannel,
  deleteNotificationChannel,
  isTauriDesktopRuntime,
  testNotificationChannel,
  updateNotificationChannel,
} from '@/lib/api'
import { useToastStore } from '@/stores/toastStore'
import type { NotificationChannelRead, NotificationChannelType } from '@/types/api'

const props = defineProps<{
  channels: NotificationChannelRead[]
}>()

const emit = defineEmits<{
  reload: []
}>()

const toastStore = useToastStore()

const formOpen = ref(false)
const editingChannel = ref<NotificationChannelRead | null>(null)
const saving = ref(false)
const formError = ref<string | null>(null)
const ssrfInlineError = ref<string | null>(null)

// 每张渠道卡片独立的连通性测试状态与内联反馈
const testingIds = reactive(new Set<number>())
const testFeedbackMap = reactive<
  Record<number, { ok: boolean; message: string }>
>({})

const form = reactive({
  channel_type: 'desktop' as NotificationChannelType,
  name: '',
  is_enabled: true,
  sound: true,
  webhook_url: '',
  secret: '',
  clear_secret: false,
  host: 'smtp.qq.com',
  port: 465,
  username: '',
  password: '',
  from_addr: '',
  to_addr: '',
  use_tls: true,
})

const isEditMode = computed(() => Boolean(editingChannel.value))
const hasDesktopChannel = computed(() =>
  props.channels.some((ch) => ch.channel_type === 'desktop'),
)

const CHANNEL_LABELS: Record<string, string> = {
  desktop: '原生系统弹窗',
  feishu: '飞书机器人',
  dingtalk: '钉钉机器人',
  smtp: 'SMTP 邮件',
}

function defaultChannelName(type: NotificationChannelType): string {
  if (type === 'desktop') return '本机系统桌面通知'
  if (type === 'feishu') return '飞书止损提醒群'
  if (type === 'dingtalk') return '钉钉告警群'
  return '个人告警邮箱'
}

function handleChannelTypeChange(): void {
  if (!isEditMode.value) {
    form.name = defaultChannelName(form.channel_type)
  }
  formError.value = null
  ssrfInlineError.value = null
}

function openCreateForm(type: NotificationChannelType = 'desktop'): void {
  editingChannel.value = null
  formError.value = null
  ssrfInlineError.value = null
  form.channel_type = type
  form.name = defaultChannelName(type)
  form.is_enabled = true
  form.sound = true
  form.webhook_url = ''
  form.secret = ''
  form.clear_secret = false
  form.host = 'smtp.qq.com'
  form.port = 465
  form.username = ''
  form.password = ''
  form.from_addr = ''
  form.to_addr = ''
  form.use_tls = true
  formOpen.value = true
}

function openEditForm(ch: NotificationChannelRead): void {
  editingChannel.value = ch
  formError.value = null
  ssrfInlineError.value = null
  form.channel_type = (ch.channel_type as NotificationChannelType) || 'feishu'
  form.name = ch.name
  form.is_enabled = ch.is_enabled
  form.webhook_url = ''
  form.secret = ''
  form.clear_secret = false

  const mf = ch.masked_fields || {}
  form.sound = mf.sound === undefined ? true : Boolean(mf.sound)
  form.host = String(mf.host ?? 'smtp.qq.com')
  form.port = Number(mf.port ?? 465)
  form.username = String(mf.username ?? '')
  form.password = ''
  form.from_addr = String(mf.from_addr ?? '')
  form.to_addr = String(mf.to_addr ?? '')
  form.use_tls = mf.use_tls === undefined ? true : Boolean(mf.use_tls)
  formOpen.value = true
}

function closeForm(): void {
  formOpen.value = false
  editingChannel.value = null
  formError.value = null
  ssrfInlineError.value = null
}

function buildConfigPayload(): Record<string, unknown> {
  if (form.channel_type === 'desktop') {
    return { sound: form.sound }
  }
  if (form.channel_type === 'feishu') {
    return { webhook_url: form.webhook_url.trim() }
  }
  if (form.channel_type === 'dingtalk') {
    return {
      webhook_url: form.webhook_url.trim(),
      secret: form.secret.trim(),
      clear_secret: form.clear_secret,
    }
  }
  return {
    host: form.host.trim(),
    port: Number(form.port),
    username: form.username.trim(),
    password: form.password,
    from_addr: form.from_addr.trim() || form.username.trim(),
    to_addr: form.to_addr.trim(),
    use_tls: form.use_tls,
  }
}

async function requestBrowserNotificationPermissionIfNeeded(): Promise<void> {
  if (isTauriDesktopRuntime()) return
  if (typeof window !== 'undefined' && 'Notification' in window) {
    if (Notification.permission === 'default') {
      try {
        await Notification.requestPermission()
      } catch {
        // 忽略受限上下文权限请求异常
      }
    }
  }
}

async function handleQuickEnableDesktopPopup(): Promise<void> {
  if (saving.value || hasDesktopChannel.value) return
  saving.value = true
  try {
    await requestBrowserNotificationPermissionIfNeeded()
    await createNotificationChannel({
      channel_type: 'desktop',
      name: '本机系统桌面通知',
      config: { sound: true },
      is_enabled: true,
    })
    toastStore.push('已开启本机原生操作系统级桌面弹窗通知', 'success')
    emit('reload')
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '开启系统弹窗失败', 'error')
  } finally {
    saving.value = false
  }
}

async function handleSaveChannel(): Promise<void> {
  formError.value = null
  ssrfInlineError.value = null

  if (!form.name.trim()) {
    formError.value = '请填写通知渠道名称'
    return
  }
  if (!isEditMode.value) {
    if (
      (form.channel_type === 'feishu' || form.channel_type === 'dingtalk') &&
      !form.webhook_url.trim()
    ) {
      formError.value = '新建机器人渠道必须填写 Webhook URL'
      return
    }
    if (form.channel_type === 'smtp' && (!form.host.trim() || !form.to_addr.trim())) {
      formError.value = 'SMTP 渠道必须填写服务器主机与收件人邮箱'
      return
    }
  }

  saving.value = true
  try {
    if (form.channel_type === 'desktop') {
      await requestBrowserNotificationPermissionIfNeeded()
    }
    const cfg = buildConfigPayload()
    if (isEditMode.value && editingChannel.value) {
      await updateNotificationChannel(editingChannel.value.id, {
        name: form.name.trim(),
        config: cfg,
        is_enabled: form.is_enabled,
      })
      toastStore.push(`已更新通知渠道「${form.name.trim()}」`, 'success')
    } else {
      await createNotificationChannel({
        channel_type: form.channel_type,
        name: form.name.trim(),
        config: cfg,
        is_enabled: form.is_enabled,
      })
      toastStore.push(`已添加通知渠道「${form.name.trim()}」`, 'success')
    }
    closeForm()
    emit('reload')
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'SSRF_BLOCKED') {
      ssrfInlineError.value = err.message
      toastStore.push(err.message, 'error', 5000)
    } else {
      const msg = err instanceof Error ? err.message : '保存通知渠道失败'
      formError.value = msg
      toastStore.push(msg, 'error')
    }
  } finally {
    saving.value = false
  }
}

async function handleToggleEnabled(ch: NotificationChannelRead): Promise<void> {
  try {
    await updateNotificationChannel(ch.id, { is_enabled: !ch.is_enabled })
    toastStore.push(
      `已${!ch.is_enabled ? '启用' : '暂停'}渠道「${ch.name}」`,
      'info',
      2400,
    )
    emit('reload')
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '切换渠道状态失败', 'error')
  }
}

async function handleDeleteChannel(ch: NotificationChannelRead): Promise<void> {
  if (!window.confirm(`确认删除通知渠道「${ch.name}」吗？`)) return
  try {
    await deleteNotificationChannel(ch.id)
    delete testFeedbackMap[ch.id]
    toastStore.push(`已删除渠道「${ch.name}」`, 'info')
    emit('reload')
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '删除渠道失败', 'error')
  }
}

async function handleSendTest(ch: NotificationChannelRead): Promise<void> {
  if (testingIds.has(ch.id)) return
  testingIds.add(ch.id)
  delete testFeedbackMap[ch.id]

  try {
    if (ch.channel_type === 'desktop') {
      await requestBrowserNotificationPermissionIfNeeded()
    }
    const res = await testNotificationChannel(ch.id)
    testFeedbackMap[ch.id] = {
      ok: true,
      message:
        ch.channel_type === 'desktop'
          ? `测试弹窗已投递（耗时 ${res.latency_ms}ms），请留意屏幕角落系统通知中心`
          : `测试推送成功（耗时 ${res.latency_ms}ms），请查看对应群聊或收件箱`,
    }
    toastStore.push(`「${ch.name}」测试消息发送成功 (${res.latency_ms}ms)`, 'success')
  } catch (err) {
    const reason = err instanceof Error ? err.message : '测试消息发送失败'
    testFeedbackMap[ch.id] = {
      ok: false,
      message: reason,
    }
    toastStore.push(reason, 'error', 5200)
  } finally {
    testingIds.delete(ch.id)
  }
}
</script>

<template>
  <section class="glass-panel rounded-2xl p-6 space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 class="font-bold text-sm text-white flex items-center gap-2">
          <Bell class="w-4 h-4 text-cyan-300" />
          <span>通知渠道管理（NotificationAdapter）</span>
        </h2>
        <p class="text-xs text-slate-400 mt-0.5">
          支持本机原生系统弹窗（托盘后台可弹）、飞书卡片、钉钉机器人（可选 SEC 加签）与 SMTP 邮件，自动 24h / 6h 冷却去重
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <button
          v-if="!hasDesktopChannel"
          type="button"
          class="text-xs px-3 py-1.5 rounded-xl border border-cyan-400/35 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/25 font-medium inline-flex items-center gap-1 transition"
          :disabled="saving"
          @click="handleQuickEnableDesktopPopup"
        >
          <Monitor class="w-3.5 h-3.5" />
          <span>一键开启系统弹窗</span>
        </button>
        <button
          type="button"
          class="btn-secondary text-xs px-3 py-1.5 inline-flex items-center gap-1"
          @click="openCreateForm('feishu')"
        >
          <Plus class="w-3.5 h-3.5" />
          <span>添加飞书</span>
        </button>
        <button
          type="button"
          class="btn-secondary text-xs px-3 py-1.5 inline-flex items-center gap-1"
          @click="openCreateForm('dingtalk')"
        >
          <Plus class="w-3.5 h-3.5" />
          <span>添加钉钉</span>
        </button>
        <button
          type="button"
          class="btn-secondary text-xs px-3 py-1.5 inline-flex items-center gap-1"
          @click="openCreateForm('smtp')"
        >
          <Plus class="w-3.5 h-3.5" />
          <span>添加邮件</span>
        </button>
      </div>
    </div>

    <!-- Inline Create / Edit Drawer-style Panel -->
    <form
      v-if="formOpen"
      class="p-4 rounded-xl border border-cyan-400/25 bg-slate-950/75 space-y-3.5 text-xs"
      @submit.prevent="handleSaveChannel"
    >
      <div class="flex items-center justify-between">
        <div class="font-semibold text-cyan-200">
          {{ isEditMode ? `编辑渠道：${editingChannel?.name}` : `新建${CHANNEL_LABELS[form.channel_type]}推送渠道` }}
        </div>
        <button
          type="button"
          class="p-1 rounded text-slate-400 hover:text-white"
          @click="closeForm"
        >
          <X class="w-3.5 h-3.5" />
        </button>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div>
          <label class="block text-slate-400 mb-1">渠道类型</label>
          <select
            v-model="form.channel_type"
            :disabled="isEditMode"
            class="w-full px-3 py-2 rounded-lg border border-white/15 bg-slate-900/80 text-white disabled:opacity-60"
            @change="handleChannelTypeChange"
          >
            <option value="desktop">本机原生系统弹窗（Windows / macOS / Linux）</option>
            <option value="feishu">飞书自定义机器人</option>
            <option value="dingtalk">钉钉自定义机器人</option>
            <option value="smtp">SMTP 邮件推送</option>
          </select>
        </div>

        <div>
          <label class="block text-slate-400 mb-1">渠道显示名称 *</label>
          <input
            v-model="form.name"
            type="text"
            maxlength="64"
            placeholder="例如：本机系统桌面通知"
            class="w-full px-3 py-2 rounded-lg border border-white/15 bg-slate-900/80 text-white focus:outline-none focus:border-white/40"
          />
        </div>
      </div>

      <!-- Native OS Desktop Popup Fields -->
      <template v-if="form.channel_type === 'desktop'">
        <div class="p-3 rounded-lg border border-cyan-400/20 bg-cyan-500/[0.06] space-y-2 text-slate-300">
          <div class="text-cyan-200 font-medium">
            零外部依赖 · 100% 本地系统级投递
          </div>
          <p class="text-[11px] text-slate-400 leading-relaxed">
            无需申请任何第三方 Webhook 或邮箱授权码。即使点击右上角关闭按钮将 PingVault 最小化隐藏在系统托盘，
            后台巡检触发订阅临期、API 余额见底或异常暴涨时，也会直接通过 Windows 通知中心 / macOS Notification Center / Linux D-Bus 弹出原生桌面提醒。
          </p>
          <label class="inline-flex items-center gap-2 text-slate-200 cursor-pointer pt-0.5">
            <input v-model="form.sound" type="checkbox" class="rounded border-white/20 bg-slate-900" />
            <span>弹出通知时播放操作系统默认提示音</span>
          </label>
        </div>
      </template>

      <!-- Feishu / DingTalk Fields -->
      <template v-else-if="form.channel_type === 'feishu' || form.channel_type === 'dingtalk'">
        <div class="p-3 rounded-lg border border-cyan-400/20 bg-cyan-500/[0.06] space-y-1 text-[11px] text-slate-300 leading-relaxed">
          <div class="font-medium text-cyan-200">
            {{ form.channel_type === 'feishu' ? '飞书自定义机器人配置指引' : '钉钉自定义机器人配置指引' }}
          </div>
          <div v-if="form.channel_type === 'feishu'">
            • 在飞书群「设置 → 群机器人 → 添加自定义机器人」复制 Webhook；若开启安全设置「自定义关键词」，请填入 <code class="px-1 rounded bg-white/10 text-cyan-200">PingVault</code>（所有推送标题均自动携带）。
          </div>
          <div v-else>
            • 在钉钉群「群设置 → 智能群助手 → 自定义机器人」复制 Webhook；安全设置选「加签」则填下方 <code class="px-1 rounded bg-white/10 text-cyan-200">SEC...</code> 密钥，选「自定义关键词」则留空密钥并在钉钉填入关键词 <code class="px-1 rounded bg-white/10 text-cyan-200">PingVault</code>。
          </div>
        </div>

        <div>
          <div class="flex items-center justify-between mb-1">
            <label class="text-slate-400">Webhook URL {{ isEditMode ? '' : '*' }}</label>
            <span
              v-if="isEditMode && editingChannel?.masked_fields?.webhook_url_mask"
              class="font-mono text-[11px] text-slate-400"
            >
              已存：{{ editingChannel.masked_fields.webhook_url_mask }}
            </span>
          </div>
          <input
            v-model="form.webhook_url"
            type="password"
            autocomplete="new-password"
            :placeholder="
              isEditMode
                ? '留空保持原加密 Webhook 不变'
                : form.channel_type === 'feishu'
                  ? 'https://open.feishu.cn/open-apis/bot/v2/hook/...'
                  : 'https://oapi.dingtalk.com/robot/send?access_token=...'
            "
            class="w-full px-3 py-2 rounded-lg border bg-slate-900/80 text-white font-mono focus:outline-none"
            :class="ssrfInlineError ? 'border-rose-500 ring-2 ring-rose-500/20' : 'border-white/15 focus:border-white/40'"
            @input="ssrfInlineError = null"
          />
        </div>

        <div v-if="form.channel_type === 'dingtalk'" class="space-y-1.5">
          <div class="flex items-center justify-between">
            <label class="text-slate-400">钉钉可选加签密钥（SEC 开头，留空走关键词【PingVault】模式）</label>
            <span
              v-if="isEditMode && editingChannel?.masked_fields?.secret_mask"
              class="font-mono text-[11px] text-emerald-300"
            >
              当前加签：{{ editingChannel.masked_fields.secret_mask }}
            </span>
          </div>
          <input
            v-model="form.secret"
            type="password"
            autocomplete="new-password"
            :placeholder="isEditMode ? '留空保持原加签配置不变，填 SEC... 则更新' : '可选：SECxxxxxxxxxxxxxxxx'"
            class="w-full px-3 py-2 rounded-lg border border-white/15 bg-slate-900/80 text-white font-mono focus:outline-none focus:border-white/40"
          />
          <label
            v-if="isEditMode && editingChannel?.masked_fields?.has_secret"
            class="inline-flex items-center gap-1.5 text-[11px] text-slate-400 cursor-pointer"
          >
            <input v-model="form.clear_secret" type="checkbox" class="rounded border-white/20 bg-slate-900" />
            <span>清除已保存的 SEC 加签密钥（切换回纯关键词模式）</span>
          </label>
        </div>
      </template>

      <!-- SMTP Fields -->
      <template v-else>
        <div class="p-3 rounded-lg border border-cyan-400/20 bg-cyan-500/[0.06] space-y-1 text-[11px] text-slate-300 leading-relaxed">
          <div class="font-medium text-cyan-200">常见邮箱填写指引（防断连）</div>
          <div>
            • <strong>QQ / 163 / 126 个人邮箱</strong>：必须填写 <strong>16 位 SMTP 授权码</strong>（非邮箱登录密码！在网页邮箱「设置 → 账号与安全 → 开启 POP3/SMTP 服务」获取，去掉空格粘贴），推荐端口 <code class="px-1 rounded bg-white/10">465</code> 并勾选 SSL。
          </div>
          <div>
            • <strong>Gmail / 企业邮箱 / 自建邮局</strong>：填写应用专用密码（App Password）或邮箱登录密码；如开启代理，建议将 SMTP 域名设为直连。
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div class="sm:col-span-2">
            <label class="block text-slate-400 mb-1">SMTP 服务器主机 *</label>
            <input
              v-model="form.host"
              type="text"
              placeholder="smtp.qq.com"
              class="w-full px-3 py-2 rounded-lg border bg-slate-900/80 text-white font-mono focus:outline-none"
              :class="ssrfInlineError ? 'border-rose-500 ring-2 ring-rose-500/20' : 'border-white/15 focus:border-white/40'"
              @input="ssrfInlineError = null"
            />
          </div>
          <div>
            <label class="block text-slate-400 mb-1">端口 *</label>
            <input
              v-model.number="form.port"
              type="number"
              min="1"
              max="65535"
              class="w-full px-3 py-2 rounded-lg border border-white/15 bg-slate-900/80 text-white font-mono focus:outline-none focus:border-white/40"
            />
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label class="block text-slate-400 mb-1">登录账号 (Username)</label>
            <input
              v-model="form.username"
              type="text"
              placeholder="your_name@qq.com"
              class="w-full px-3 py-2 rounded-lg border border-white/15 bg-slate-900/80 text-white font-mono focus:outline-none focus:border-white/40"
            />
          </div>
          <div>
            <label class="block text-slate-400 mb-1">授权码 / 密码</label>
            <input
              v-model="form.password"
              type="password"
              autocomplete="new-password"
              :placeholder="isEditMode ? '留空保持原密码不变' : '填写邮箱客户端授权码'"
              class="w-full px-3 py-2 rounded-lg border border-white/15 bg-slate-900/80 text-white font-mono focus:outline-none focus:border-white/40"
            />
          </div>
          <div>
            <label class="block text-slate-400 mb-1">发件人邮箱 (From) *</label>
            <input
              v-model="form.from_addr"
              type="email"
              placeholder="your_name@qq.com"
              class="w-full px-3 py-2 rounded-lg border border-white/15 bg-slate-900/80 text-white font-mono focus:outline-none focus:border-white/40"
            />
          </div>
          <div>
            <label class="block text-slate-400 mb-1">收件人邮箱 (To) *</label>
            <input
              v-model="form.to_addr"
              type="email"
              placeholder="receive@example.com"
              class="w-full px-3 py-2 rounded-lg border border-white/15 bg-slate-900/80 text-white font-mono focus:outline-none focus:border-white/40"
            />
          </div>
        </div>

        <label class="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
          <input v-model="form.use_tls" type="checkbox" class="rounded border-white/20 bg-slate-900" />
          <span>启用 SSL / STARTTLS 加密连接</span>
        </label>
      </template>

      <div v-if="ssrfInlineError" class="flex items-center gap-1.5 text-rose-400 font-medium">
        <ShieldAlert class="w-4 h-4 shrink-0" />
        <span>{{ ssrfInlineError }}</span>
      </div>
      <div v-if="formError" class="text-rose-300">{{ formError }}</div>

      <div class="flex items-center justify-between pt-2 border-t border-white/10">
        <label class="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
          <input v-model="form.is_enabled" type="checkbox" class="rounded border-white/20 bg-slate-900" />
          <span>保存后立即启用推送</span>
        </label>
        <div class="flex items-center gap-2">
          <button type="button" class="btn-secondary px-3 py-1.5 text-xs" @click="closeForm">
            取消
          </button>
          <button type="submit" class="btn-primary px-4 py-1.5 text-xs" :disabled="saving">
            {{ saving ? '保存中...' : '保存通知渠道' }}
          </button>
        </div>
      </div>
    </form>

    <!-- Channel List -->
    <div
      v-if="props.channels.length === 0 && !formOpen"
      class="rounded-xl border border-dashed border-white/12 bg-white/[0.02] p-5 text-center text-xs text-slate-400 space-y-2.5"
    >
      <div>尚未配置任何告警推送渠道。推荐直接开启零配置的本机原生系统弹窗，或接入飞书 / 钉钉 / 邮件通知。</div>
      <div>
        <button
          type="button"
          class="px-3.5 py-1.5 rounded-xl border border-cyan-400/35 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/25 font-medium inline-flex items-center gap-1.5 transition"
          :disabled="saving"
          @click="handleQuickEnableDesktopPopup"
        >
          <Monitor class="w-3.5 h-3.5" />
          <span>一键开启原生系统桌面弹窗</span>
        </button>
      </div>
    </div>

    <div v-else class="space-y-3 text-xs">
      <div
        v-for="ch in props.channels"
        :key="ch.id"
        class="p-4 rounded-xl border border-white/10 bg-white/[0.03] space-y-2.5"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <span
              class="px-2 py-0.5 rounded font-medium"
              :class="
                ch.channel_type === 'desktop'
                  ? 'bg-cyan-500/20 text-cyan-200 border border-cyan-400/25'
                  : 'bg-white/10 text-slate-200'
              "
            >
              {{ CHANNEL_LABELS[ch.channel_type] ?? ch.channel_type }}
            </span>
            <span class="font-semibold text-white">{{ ch.name }}</span>
            <span
              v-if="ch.masked_fields?.has_valid_credentials === false"
              class="px-2 py-0.5 rounded bg-rose-500/20 text-rose-300"
            >
              需重新填写凭证
            </span>
          </div>

          <button
            type="button"
            class="px-2.5 py-0.5 rounded-full font-semibold transition"
            :class="
              ch.is_enabled
                ? 'bg-emerald-500/18 text-emerald-300 hover:bg-emerald-500/25'
                : 'bg-slate-700/60 text-slate-400 hover:bg-slate-700'
            "
            @click="handleToggleEnabled(ch)"
          >
            {{ ch.is_enabled ? '● 已启用' : '○ 已停用' }}
          </button>
        </div>

        <div class="px-3 py-2 rounded-lg border border-white/8 bg-slate-950/60 font-mono text-slate-400 break-all">
          {{ ch.config_mask }}
        </div>

        <!-- Inline Test Result / Upstream Failure Reason (工程规范 §7.2 NOTIFICATION_SEND_FAILED) -->
        <div
          v-if="testFeedbackMap[ch.id]"
          class="px-3 py-2 rounded-lg border flex items-start gap-2"
          :class="
            testFeedbackMap[ch.id]?.ok
              ? 'border-emerald-400/30 bg-emerald-500/10 text-emerald-200'
              : 'border-rose-500/35 bg-rose-500/12 text-rose-200'
          "
        >
          <CheckCircle2 v-if="testFeedbackMap[ch.id]?.ok" class="w-4 h-4 shrink-0 mt-0.5 text-emerald-400" />
          <ShieldAlert v-else class="w-4 h-4 shrink-0 mt-0.5 text-rose-400" />
          <span class="break-words">{{ testFeedbackMap[ch.id]?.message }}</span>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
          <button
            type="button"
            class="btn-secondary px-3 py-1.5 font-medium inline-flex items-center gap-1.5"
            :disabled="testingIds.has(ch.id)"
            @click="handleSendTest(ch)"
          >
            <Send class="w-3.5 h-3.5" />
            <span>{{ testingIds.has(ch.id) ? '发送测试中...' : ch.channel_type === 'desktop' ? '弹出系统测试通知' : '发送测试消息' }}</span>
          </button>

          <div class="flex items-center gap-1.5">
            <button
              type="button"
              class="btn-secondary px-2.5 py-1.5 inline-flex items-center gap-1"
              @click="openEditForm(ch)"
            >
              <Pencil class="w-3.5 h-3.5" />
              <span>编辑</span>
            </button>
            <button
              type="button"
              class="px-2.5 py-1.5 rounded-lg border border-white/10 bg-white/[0.04] text-slate-300 hover:text-rose-300 hover:border-rose-400/30 hover:bg-rose-500/10 inline-flex items-center gap-1 transition"
              @click="handleDeleteChannel(ch)"
            >
              <Trash2 class="w-3.5 h-3.5" />
              <span>删除</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
