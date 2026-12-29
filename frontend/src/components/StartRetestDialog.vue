<template>
  <el-dialog
    :model-value="visible" title="发起复测" width="680px"
    :close-on-click-modal="false" append-to-body
    @update:model-value="emit('update:visible', $event)" @open="load"
  >
    <div v-loading="loading">
      <el-alert
        v-if="activeRound" type="info" :closable="false" show-icon class="mb-3"
        :title="`第 ${activeRound.round_no} 轮复测正在进行中`"
      >
        <template #default>
          同一工单同一时刻仅允许一轮复测。可直接前往处理本轮结论，无需重复发起。
        </template>
      </el-alert>
      <template v-else>
        <el-alert
          v-if="isBranch" type="warning" :closable="false" show-icon class="mb-3"
          title="将从所选历史轮次分叉发起复测"
        >
          <template #default>
            默认按源报告快照的未闭环状态预选，可同时对照右侧实时状态勾选。新轮次与源报告互不影响，不会改动源报告内容。
          </template>
        </el-alert>
        <div v-else class="mb-3 text-sm text-gray-600">
          默认纳入源报告快照中未闭环的漏洞进行本轮复测；新报告保留全部章节供核对，已修复项保持原状态。
        </div>
        <el-table
          ref="tableRef" :data="candidates" size="small" row-key="vul_id" max-height="340"
          @selection-change="(rows: RetestBaselineCandidate[]) => (selected = rows)"
        >
          <el-table-column type="selection" width="40" :selectable="selectable" />
          <el-table-column prop="title" label="漏洞名称" min-width="220" show-overflow-tooltip />
          <el-table-column :label="isBranch ? '源报告基准状态' : '基准状态'" width="130">
            <template #default="{ row }">
              <span class="tl-tag" :style="statusSoftStyleWithRetest(row.baseline_status, row.baseline_is_retest)">
                {{ row.baseline_status_label || statusName(row.baseline_status) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="当前实时状态" width="120">
            <template #default="{ row }">
              <span :class="{ 'text-amber-600 font-medium': row.live_status !== row.baseline_status }">
                {{ statusName(row.live_status) }}
              </span>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-if="!loading && !candidates.length" description="该源报告暂无可进入复测的漏洞" :image-size="70" />
      </template>
    </div>
    <template #footer>
      <el-button @click="emit('update:visible', false)">取消</el-button>
      <el-button v-if="activeRound" type="primary" @click="emit('focus-current', activeRound.id)">
        去处理本轮复测
      </el-button>
      <el-button
        v-else type="danger" :loading="submitting" :disabled="!selected.length"
        @click="submit"
      >
        {{ planInfo?.is_claimed ? `发起复测（${selected.length}）` : '认领并发起复测' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import type { TableInstance } from 'element-plus'
import { ElMessage } from 'element-plus'
import client from '../api/client'
import { useAuthStore } from '../stores/auth'
import { statusName, statusSoftStyleWithRetest } from '../utils/colors'
import type { RetestBaselineCandidate, RetestBatchResult, RetestRound, TestingPlan } from '../types'

const props = defineProps<{
  visible: boolean
  planId: number | null
  srcReportId?: number | null
}>()
const emit = defineEmits<{
  (e: 'update:visible', value: boolean): void
  (e: 'started', result: RetestBatchResult): void
  (e: 'focus-current', roundId: number): void
}>()

const loading = ref(false)
const submitting = ref(false)
const candidates = ref<RetestBaselineCandidate[]>([])
const selected = ref<RetestBaselineCandidate[]>([])
const activeRound = ref<RetestRound | null>(null)
const rounds = ref<RetestRound[]>([])
const planInfo = ref<{ id: number; status: number; is_claimed?: boolean } | null>(null)
const auth = useAuthStore()
const tableRef = ref<TableInstance>()

const isBranch = computed(() => {
  if (!props.srcReportId || !rounds.value.length) return false
  const sorted = [...rounds.value].sort((a, b) => b.round_no - a.round_no)
  const latestReportId = sorted[0]?.report_id
  return Boolean(latestReportId && latestReportId !== props.srcReportId && rounds.value.some((r) => r.report_id))
})

function selectable(row: RetestBaselineCandidate): boolean {
  if (row.baseline_status !== 60) return true
  return isBranch.value
}

async function load() {
  if (!props.planId) return
  loading.value = true
  activeRound.value = null
  candidates.value = []
  selected.value = []
  try {
    const { data } = await client.get<TestingPlan>(`/testing-plans/${props.planId}`)
    planInfo.value = {
      id: data.id ?? props.planId, status: data.status,
      is_claimed: data.testers?.some((u) => u.id === auth.user?.id) ?? false,
    }
    rounds.value = data.retest_rounds ?? []
    activeRound.value = rounds.value.find((r) => !r.done_time) ?? null
    if (!activeRound.value) {
      if (props.srcReportId) {
        const cr = await client.get<RetestBaselineCandidate[]>(
          `/testing-plans/${props.planId}/reports/${props.srcReportId}/retest-baseline-candidates`,
        )
        candidates.value = cr.data
      } else {
        const vr = await client.get<{ items: { id: number; title: string; status: number; is_retest?: boolean }[] }>(
          '/vulns', { params: { testing_plan_id: props.planId, size: 100 } },
        )
        candidates.value = vr.data.items
          .filter((v) => ![20, 35, 60].includes(v.status))
          .map((v) => ({
            vul_id: v.id, title: v.title, baseline_status: v.status,
            baseline_status_label: statusName(v.status), baseline_is_retest: v.is_retest ?? false,
            live_status: v.status,
          }))
      }
      selected.value = candidates.value.filter((c) => c.baseline_status !== 60)
      await nextTick()
      for (const row of selected.value) tableRef.value?.toggleRowSelection(row, true)
    }
  } finally {
    loading.value = false
  }
}

async function submit() {
  if (!props.planId || !selected.value.length) return
  submitting.value = true
  try {
    if (!planInfo.value?.is_claimed) {
      await client.post(`/testing-plans/${props.planId}/claim`)
    }
    const { data } = await client.post<RetestBatchResult>(
      `/testing-plans/${props.planId}/retest-batches`,
      {
        target_vul_ids: selected.value.map((v) => v.vul_id),
        src_report_id: props.srcReportId ?? null,
      },
    )
    ElMessage.success(`已发起第 ${data.round_no} 轮复测，${data.vul_ids.length} 个漏洞进入复测中`)
    emit('started', data)
    emit('update:visible', false)
  } finally {
    submitting.value = false
  }
}
</script>
