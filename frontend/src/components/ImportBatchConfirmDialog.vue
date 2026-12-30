<template>
  <el-dialog
    :model-value="modelValue"
    :close-on-click-modal="false"
    :title="step === 'options' ? '批量关联工单并确认' : '确认工单认领者'"
    width="640px"
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
  >
    <template v-if="step === 'options'">
      <div class="flex flex-wrap items-center gap-3">
        <el-select v-model="planId" filterable clearable placeholder="关联渗透测试工单（可选）"
                   class="flex-1 min-w-40" size="small">
          <el-option v-for="p in plans" :key="p.id" :label="planLabel(p)" :value="p.id" />
        </el-select>
        <el-select v-model="assetId" filterable clearable placeholder="入库到已有资产（可选）"
                   class="flex-1 min-w-40" size="small">
          <el-option v-for="a in filteredAssets" :key="a.id" :label="a.name" :value="a.id" />
        </el-select>
      </div>
      <div class="mt-3 text-xs text-gray-400 leading-5">
        将一次性确认所选 {{ batchIds.length }} 个批次并自动生成报告；所选批次的全部已解析记录将入库，
        同一工单下相同名称的漏洞自动去重合并。未选择工单时按系统名自动匹配/创建计划与资产。
      </div>
    </template>
    <ImportTesterConfirmPanel v-else ref="testerPanelRef" :groups="testerGroups" />
    <template #footer>
      <el-button :disabled="submitting" @click="handleCancel">
        {{ step === 'options' ? '取消' : '返回' }}
      </el-button>
      <el-button type="primary" :loading="submitting" @click="step === 'options' ? submit() : confirmTesters()">
        确认入库
      </el-button>
    </template>
  </el-dialog>

  <!-- 等级不一致：批量入库前强制确认一次（明细见 ImportLevelMismatchDialog） -->
  <ImportLevelMismatchDialog
    v-model="mismatchVisible"
    :items="mismatchItems"
    show-batch
    confirm-text="确认入库"
    cancel-text="返回核对"
    :loading="submitting"
    @confirm="onMismatchConfirm"
  />
</template>

<script lang="ts">
export interface BatchConfirmResult {
  confirmed: number
  skipped: number
  failed: number
  report_ids: number[]
  details: { batch_id: number; filename: string; status: string; detail: string }[]
}
</script>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import client from '../api/client'
import ImportLevelMismatchDialog from './ImportLevelMismatchDialog.vue'
import ImportTesterConfirmPanel from './ImportTesterConfirmPanel.vue'
import { usePlanAssetLink } from '../composables/usePlanAssetLink'
import type {
  Asset,
  ImportLevelMismatch,
  ImportTesterPreviewGroup,
  ImportTesterSelection,
  Items,
  TestingPlan,
} from '../types'

const props = defineProps<{
  modelValue: boolean
  batchIds: number[]
}>()
const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'success', result: BatchConfirmResult): void
}>()

const plans = ref<TestingPlan[]>([])
const assets = ref<Asset[]>([])
const submitting = ref(false)
const step = ref<'options' | 'testers'>('options')
const testerGroups = ref<ImportTesterPreviewGroup[]>([])
const testerPanelRef = ref<InstanceType<typeof ImportTesterConfirmPanel> | null>(null)
// 等级不一致提醒：批量入库前先检查并强制确认一次
const mismatchItems = ref<ImportLevelMismatch[]>([])
const mismatchVisible = ref(false)
const { planId, assetId, planLabel, filteredAssets } = usePlanAssetLink(
  () => plans.value,
  () => assets.value,
)

async function loadOptions() {
  const [{ data: assetPage }, { data: planPage }] = await Promise.all([
    client.get<Items<Asset>>('/assets', { params: { size: 100 } }),
    // 无专项权限时静默降级为不可关联计划（与预览确认页行为一致）
    client.get<Items<TestingPlan>>('/testing-plans', { params: { size: 100 } })
      .catch(() => ({ data: { items: [] } })),
  ])
  assets.value = assetPage.items
  plans.value = planPage.items
}

async function submit() {
  if (!props.batchIds.length || submitting.value) return
  // 入库前先检查等级不一致记录；命中则弹窗强制确认一次后再入库
  submitting.value = true
  try {
    const { data } = await client.get<ImportLevelMismatch[]>('/imports/level-mismatches', {
      params: { batch_ids: props.batchIds.join(',') },
    })
    if (data.length) {
      mismatchItems.value = data
      mismatchVisible.value = true
      return
    }
    await prepareTesters()
  } finally {
    submitting.value = false
  }
}

async function onMismatchConfirm() {
  mismatchVisible.value = false
  submitting.value = true
  try {
    await prepareTesters()
  } finally {
    submitting.value = false
  }
}

async function prepareTesters() {
  const { data } = await client.post<{ groups: ImportTesterPreviewGroup[] }>('/imports/tester-preview', {
    batch_ids: props.batchIds,
    testing_plan_id: planId.value,
  })
  if (data.groups.length) {
    testerGroups.value = data.groups
    step.value = 'testers'
    return
  }
  await doSubmit([])
}

async function confirmTesters() {
  if (submitting.value) return
  const selections = testerPanelRef.value?.buildSelections() ?? []
  submitting.value = true
  try {
    await doSubmit(selections)
  } finally {
    submitting.value = false
  }
}

async function doSubmit(selections: ImportTesterSelection[], allowDuplicate = false) {
  const { data } = await client.post('/imports/batch-confirm', {
    batch_ids: props.batchIds,
    testing_plan_id: planId.value,
    asset_id: assetId.value,
    tester_selections: selections,
    allow_duplicate: allowDuplicate,
  })
  const result = data as BatchConfirmResult
  // 若失败原因包含「相同报告 / 重复报告」查重拦截，允许用户一次性确认后继续导入
  if (!allowDuplicate && result.failed > 0) {
    const dupItems = result.details.filter(
      (d) => d.status === 'failed' && /相同报告|重复报告/.test(d.detail || ''),
    )
    if (dupItems.length) {
      const retry = await ElMessageBox.confirm(
        `有 ${dupItems.length} 个批次与历史上传过的报告内容重复（相同系统、日期、轮次与漏洞集合）。是否忽略重复提示并继续确认入库？`,
        '重复报告确认',
        { confirmButtonText: '继续导入', cancelButtonText: '取消', type: 'warning' },
      ).then(() => true).catch(() => false)
      if (retry) {
        await doSubmit(selections, true)
        return
      }
    }
  }
  emit('success', result)
}

function handleCancel() {
  if (step.value === 'testers') {
    step.value = 'options'
    return
  }
  emit('update:modelValue', false)
}

watch(
  () => props.modelValue,
  async (v) => {
    if (!v) return
    step.value = 'options'
    testerGroups.value = []
    if (!plans.value.length || !assets.value.length) await loadOptions()
  },
  { immediate: true },
)
</script>
