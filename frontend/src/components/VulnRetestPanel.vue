<template>
  <div v-loading="loading" class="space-y-3">
    <!-- 历史无结构化记录的复测 HTML 回退展示 -->
    <div v-if="!records.length && fallbackHtml" class="rounded border border-[var(--tl-border)] p-3">
      <div class="mb-1 text-xs text-gray-500">历史复测内容</div>
      <div class="rich-content text-sm" v-html="safeHtml(fallbackHtml)" />
    </div>

    <el-empty v-if="!records.length && !fallbackHtml" description="暂无复测记录" :image-size="60" />

    <div v-for="rec in records" :key="rec.id"
         class="rounded border border-[var(--tl-border)] p-3" :class="{ 'opacity-70': rec.revoked_at }">
      <div class="flex items-center gap-2 flex-wrap">
        <span class="font-medium text-sm" :class="{ 'line-through': rec.revoked_at }">{{ titleOf(rec) }}</span>
        <span v-if="rec.conclusion" class="tl-tag" :style="rec.conclusion === 'fixed' ? fixedStyle : unfixedStyle">
          {{ rec.conclusion === 'fixed' ? '已修复' : '复测未通过' }}
        </span>
        <span v-if="rec.revoked_at" class="tl-tag" :style="revokedStyle">已撤销</span>
        <span class="text-xs text-gray-400">{{ rec.username }}（{{ fmtDateTime(rec.create_time) }}）</span>
        <div class="flex-1" />
        <el-button
          v-if="!readonly && canRevokeRecord(rec)" size="small" type="warning" plain
          @click="openRevoke(rec)"
        >撤销结论</el-button>
        <el-popconfirm v-if="!readonly && canEditPlainNote(rec)" title="确认删除该历史复测备注？" @confirm="removeRecord(rec)">
          <template #reference><el-button size="small" type="danger" link>删除</el-button></template>
        </el-popconfirm>
      </div>
      <div class="rich-content text-sm mt-2" :class="{ 'line-through': rec.revoked_at }"
           v-html="safeHtml(rec.content_html)" />
      <div v-if="rec.revoked_at" class="mt-2 text-xs text-red-600">
        撤销原因：{{ rec.revoke_reason || '未填写' }}
      </div>
    </div>

    <div class="flex items-center gap-2 flex-wrap">
      <el-button
        v-if="!readonly && canSubmitConclusion" type="primary" :disabled="!activeRoundId"
        @click="conclusionVisible = true"
      >提交本轮复测结论</el-button>
      <el-button
        v-else-if="!readonly && activeRevokeTarget" type="warning" plain
        @click="openRevoke(activeRevokeTarget)"
      >撤销本次复测结论</el-button>
      <span v-else-if="!readonly && vul && vul.testing_plan_id && vul.status === 55" class="text-xs text-gray-400">
        复测结论须由本工单已认领且具备审核权限的成员提交
      </span>
      <slot name="actions" />
    </div>

    <RetestConclusionDialog
      v-model:visible="conclusionVisible" :vul-id="vulId" :round-id="activeRoundId"
      @submitted="onConclusionDone"
    />
    <el-dialog
      v-model="revokeVisible" title="撤销本次复测结论" width="480px"
      :close-on-click-modal="false" append-to-body
    >
      <p class="text-sm mb-3">撤销后该漏洞将退回「复测中」，若本轮因此未闭环，轮次与工单将自动重开。原结论及撤销原因保留在记录中。</p>
      <el-input v-model="revokeReason" type="textarea" :rows="3" maxlength="500"
                placeholder="请填写撤销原因（必填）" />
      <template #footer>
        <el-button @click="revokeVisible = false">取消</el-button>
        <el-button type="danger" :loading="revoking" :disabled="!revokeReason.trim()" @click="submitRevoke">确认撤销</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import dayjs from 'dayjs'
import client from '../api/client'
import RetestConclusionDialog from './RetestConclusionDialog.vue'
import { fmtDateTime } from '../utils/format'
import { safeHtml } from '../utils/html'
import { softStyle } from '../utils/colors'
import type { RetestRecord, Vuln } from '../types'

// 统一复测结论面板：工单抽屉、报告编辑器、漏洞详情共用同一套提交/撤销逻辑，全部就地完成。
const props = withDefaults(defineProps<{ vulId: number; readonly?: boolean }>(), { readonly: false })
const emit = defineEmits<{
  (e: 'changed', count: number): void
  (e: 'status-changed', status: number): void
}>()

const records = ref<RetestRecord[]>([])
const vul = ref<Vuln | null>(null)
const loading = ref(false)
const fallbackHtml = ref('')
const conclusionVisible = ref(false)
const revokeVisible = ref(false)
const revokeReason = ref('')
const revoking = ref(false)
const revokeTargetId = ref<number | null>(null)

const fixedStyle = softStyle('jade')
const unfixedStyle = softStyle('red')
const revokedStyle = softStyle('sage')

const activeRoundId = computed(() => vul.value?.active_round_id ?? null)
const canSubmitConclusion = computed(() => {
  if (!vul.value || !activeRoundId.value) return false
  if (vul.value.retest_action) return vul.value.retest_action === 'submit'
  return vul.value.can_retest === true || vul.value.can_edit === true && vul.value.status === 55
})

const activeRevokeTarget = computed(() => {
  if (!activeRoundId.value || !vul.value) return null
  if (vul.value.retest_action && vul.value.retest_action !== 'revoke') return null
  if (!vul.value.retest_action && vul.value.retest_action !== undefined && !vul.value.can_retest) return null
  return records.value.find((r) =>
    r.round_id === activeRoundId.value && r.conclusion && !r.revoked_at) ?? null
})

function canRevokeRecord(rec: RetestRecord): boolean {
  return Boolean(
    activeRevokeTarget.value && activeRevokeTarget.value.id === rec.id,
  )
}

function canEditPlainNote(rec: RetestRecord): boolean {
  return !rec.conclusion && !vul.value?.testing_plan_id && vul.value?.can_edit === true
}

function titleOf(rec: RetestRecord): string {
  if ((rec.title || '').trim()) return rec.title!.trim()
  const sameDay = records.value.filter((r) =>
    !r.title?.trim() && r.create_time && dayjs(r.create_time).format('YYMMDD') ===
      (rec.create_time ? dayjs(rec.create_time).format('YYMMDD') : ''))
  const idx = sameDay.findIndex((r) => r.id === rec.id)
  const key = rec.create_time ? dayjs(rec.create_time).format('YYMMDD') : ''
  return idx <= 0 ? `复测记录${key}` : `复测记录${key}-${idx}`
}

async function load() {
  loading.value = true
  try {
    const [recordResp, vulResp] = await Promise.all([
      client.get<RetestRecord[]>(`/vulns/${props.vulId}/retests`),
      client.get<Vuln>(`/vulns/${props.vulId}`),
    ])
    records.value = recordResp.data
    vul.value = vulResp.data
    fallbackHtml.value = recordResp.data.length ? '' : (vulResp.data?.retest_html || '')
  } finally {
    loading.value = false
  }
}

watch(() => props.vulId, load, { immediate: true })

function onConclusionDone(rec: RetestRecord) {
  emit('changed', records.value.length + 1)
  emit('status-changed', rec.conclusion === 'fixed' ? 60 : 50)
  void load()
}

function openRevoke(rec: RetestRecord) {
  revokeTargetId.value = rec.id
  revokeReason.value = ''
  revokeVisible.value = true
}

async function submitRevoke() {
  if (!revokeTargetId.value || !revokeReason.value.trim()) return
  revoking.value = true
  try {
    await client.post(
      `/vulns/${props.vulId}/retest-conclusions/${revokeTargetId.value}/revoke`,
      { reason: revokeReason.value.trim() },
    )
    revokeVisible.value = false
    ElMessage.success('已撤销本次复测结论，漏洞退回复测中')
    emit('changed', records.value.length)
    emit('status-changed', 55)
    await load()
  } finally {
    revoking.value = false
  }
}

async function removeRecord(rec: RetestRecord) {
  await client.delete(`/vulns/${props.vulId}/retests/${rec.id}`)
  ElMessage.success('复测备注已删除')
  emit('changed', records.value.length)
  await load()
}

defineExpose({ recordCount: () => records.value.length })
</script>
