<template>
  <el-drawer :model-value="visible" size="75%" direction="rtl" :destroy-on-close="true"
             :before-close="onBeforeClose" @update:model-value="onVisibleChange">
    <template #header>
      <div class="flex items-center gap-3">
        <span class="text-base font-semibold">漏扫基线工单：{{ plan?.system_name || '' }}</span>
        <span v-if="plan" class="font-mono text-sm" style="color: var(--el-color-primary)">
          {{ plan.ticket_id || '-' }}
        </span>
        <span v-if="plan?.linked" class="linked-badge">联动</span>
      </div>
    </template>

    <div v-if="plan" v-loading="loading">
      <el-tabs v-model="activeTab" :before-leave="onTabBeforeLeave">
        <el-tab-pane label="工单信息" name="info" lazy>
          <NonpenPlanInfoPanel ref="infoPanelRef" :mode="infoMode" :plan="plan"
                               @request-edit="infoMode = 'edit'"
                               @saved="onInfoSaved" @cancel="infoMode = 'view'" />
        </el-tab-pane>

        <el-tab-pane label="测试流程" name="flow">
          <div class="flex flex-col gap-3.5">
            <el-card shadow="never" body-style="padding: 0">
              <template #header>
                <div class="flex items-center justify-between flex-wrap gap-2">
                  <span>测试项进度矩阵</span>
                  <span class="text-xs font-normal" style="color: var(--tl-text-3)">
                    参与统计 {{ activeItems.length }} / {{ nonpenItems().length }} 项
                    ，初测累计 {{ totalFirstTimes }} 次，复测累计 {{ totalRetestTimes }} 次
                  </span>
                </div>
              </template>

              <!-- 紧凑矩阵行：左名称与状态，中五段进度条，右流转操作 -->
              <div v-for="t in nonpenItems()" :key="t.key"
                   class="matrix-row"
                   :class="{ 'matrix-row-ignored': isIgnored(t.key) }"
                   :data-item-key="t.key">
                <div class="min-w-0">
                  <div class="font-semibold" style="color: var(--tl-text-strong)">{{ t.name }}</div>
                  <div class="text-xs mt-0.5 mb-1.5 truncate" style="color: var(--tl-text-3)" :title="t.desc">
                    {{ t.desc }}
                  </div>
                  <span class="tl-tag" :style="softStyle(nonpenItemMeta(statusOf(t.key)).color)">
                    {{ nonpenItemMeta(statusOf(t.key)).label }}
                  </span>
                </div>

                <div class="min-w-0">
                  <template v-if="!isIgnored(t.key)">
                    <div class="progress-seg" role="progressbar" :aria-label="`${t.name}进度`">
                      <div v-for="s in FLOW_STATES" :key="s.key" class="seg"
                           :class="stepClass(t.key, s.key) === 'done' ? 'done' : stepClass(t.key, s.key) === 'current' ? 'cur' : ''" />
                    </div>
                    <div class="flex justify-between flex-wrap gap-2 text-xs mt-2" style="color: var(--tl-text-3)">
                      <span>初测 {{ itemOf(t.key).first_times ?? 0 }} 次 / 复测 {{ itemOf(t.key).retest_times ?? 0 }} 次</span>
                      <span v-if="statusOf(t.key) === 'retest_done'">已完成全部阶段</span>
                      <span v-else :style="{ color: 'var(--amber-11)' }">当前：{{ currentStageLabel(t.key) }}</span>
                    </div>
                  </template>
                  <span v-else class="text-xs" style="color: var(--tl-text-3)">已忽略，不参与统计与闭环判定</span>
                </div>

                <div class="matrix-actions">
                  <el-button v-for="action in actionsOf(t.key)" :key="action" size="small"
                             :type="buttonType(action)"
                             :plain="action !== 'ignore' && action !== 'unignore' && action !== 'direct_done' && action !== 'fail'"
                             :disabled="acting === action"
                             @click="doAction(t.key, action)">
                    {{ nonpenActionLabel(action) }}
                  </el-button>
                </div>
              </div>
            </el-card>

            <div class="matrix-summary-bar">
              <span>进度：{{ retestDoneCount }} / {{ activeItems.length }} 项已复测完成</span>
              <span style="color: var(--tl-text-3)">未忽略测试项全部达到「复测完成」后闭环</span>
            </div>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { ElMessage } from 'element-plus'
import client from '../api/client'
import { nonpenActionLabel, nonpenActions, nonpenItemMeta, nonpenItems, softStyle } from '../utils/colors'
import type { NonpenPlan, PlanDrawerTab } from '../types'
import NonpenPlanInfoPanel from './NonpenPlanInfoPanel.vue'

const props = defineProps<{ visible: boolean; planId: number | null; tab?: PlanDrawerTab }>()
const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'update:tab', v: PlanDrawerTab): void
  (e: 'changed'): void
}>()

const plan = ref<NonpenPlan | null>(null)
const infoPanelRef = ref<InstanceType<typeof NonpenPlanInfoPanel>>()
const infoMode = ref<'view' | 'edit'>('view')
// 路由离开统一走信息面板的离开判定
onBeforeRouteLeave(() => infoPanelRef.value?.confirmLeave?.() ?? true)
// URL（列表页 query）是标签唯一真源；组件内只做受控转发
const activeTab = computed<PlanDrawerTab>({
  get: () => props.tab ?? 'flow',
  set: (v) => emit('update:tab', v),
})

const loading = ref(false)
const acting = ref('')

const FLOW_STATES = [
  { key: 'not_started', label: '未开始' },
  { key: 'testing', label: '初测中' },
  { key: 'wait_retest', label: '初测完成' },
  { key: 'retesting', label: '复测中' },
  { key: 'retest_done', label: '复测完成' },
]

function onVisibleChange(v: boolean) {
  emit('update:visible', v)
}

/** 关闭抽屉前统一走信息面板的离开判定（无修改直接放行） */
async function onBeforeClose(done: () => void) {
  const ok = await (infoPanelRef.value?.confirmLeave?.() ?? true)
  if (!ok) return
  infoMode.value = 'view'
  done()
}

/** 标签切换前统一走离开判定，编辑态有改动时先补存/确认放弃 */
async function onTabBeforeLeave() {
  if (activeTab.value !== 'info') return true
  const ok = await (infoPanelRef.value?.confirmLeave?.() ?? true)
  if (!ok) return false
  infoMode.value = 'view'
  return true
}

async function onInfoSaved() {
  infoMode.value = 'view'
  await load()
  emit('changed')
}

const itemOf = (key: string) => plan.value?.items?.[key] ?? { status: 'not_started', first_times: 0, retest_times: 0 }
const statusOf = (key: string) => itemOf(key).status || 'not_started'
const isIgnored = (key: string) => statusOf(key) === 'ignored'
const activeItems = computed(() => nonpenItems().filter((t) => !isIgnored(t.key)))
const retestDoneCount = computed(() =>
  activeItems.value.filter((t) => statusOf(t.key) === 'retest_done').length)
const totalFirstTimes = computed(() =>
  activeItems.value.reduce((sum, t) => sum + (itemOf(t.key).first_times ?? 0), 0))
const totalRetestTimes = computed(() =>
  activeItems.value.reduce((sum, t) => sum + (itemOf(t.key).retest_times ?? 0), 0))
function currentStageLabel(itemKey: string): string {
  const st = FLOW_STATES.find((s) => s.key === statusOf(itemKey))
  return st?.label ?? nonpenItemMeta(statusOf(itemKey)).label
}

// 忽略项仅提供「取消忽略」；「复测完成」仅提供置回未开始
const actionsOf = (key: string) => {
  const st = statusOf(key)
  if (st === 'ignored') return ['unignore']
  return nonpenActions(st)
}

function stepClass(itemKey: string, stateKey: string): string {
  const st = statusOf(itemKey)
  if (st === 'retest_done') return 'done'
  const idx = FLOW_STATES.findIndex((s) => s.key === st)
  const curIdx = FLOW_STATES.findIndex((s) => s.key === stateKey)
  if (curIdx < idx) return 'done'
  if (curIdx === idx) return 'current'
  return ''
}

function buttonType(action: string) {
  if (action === 'ignore') return 'danger'
  if (action === 'fail' || action === 'direct_done') return 'warning'
  if (action === 'unignore' || action === 'reset') return 'info'
  return 'primary'
}

async function doAction(itemKey: string, action: string) {
  if (!props.planId) return
  acting.value = action
  try {
    if (action === 'ignore') {
      await client.post(`/nonpen-plans/${props.planId}/items/${itemKey}/ignore`, { ignored: true })
    } else if (action === 'unignore') {
      await client.post(`/nonpen-plans/${props.planId}/items/${itemKey}/ignore`, { ignored: false })
      ElMessage.success('已取消忽略，测试项恢复为未开始（次数已清零）')
    } else {
      await client.post(`/nonpen-plans/${props.planId}/items/${itemKey}/transition`, { action })
    }
    await load()
    emit('changed')
  } finally {
    acting.value = ''
  }
}

async function load() {
  if (!props.planId) return
  loading.value = true
  try {
    const { data } = await client.get<NonpenPlan>(`/nonpen-plans/${props.planId}`)
    plan.value = data
  } finally {
    loading.value = false
  }
}

// 打开时加载（组件常驻，需监听 visible/planId 变化触发刷新，避免首次挂载时 planId 为空导致空白）
watch(
  () => [props.visible, props.planId] as const,
  async ([visible]) => {
    if (!visible || !props.planId) return
    infoMode.value = 'view'
    plan.value = null
    await load()
  },
  { immediate: true },
)
</script>

<style scoped>
.matrix-row {
  display: grid;
  grid-template-columns: 210px minmax(0, 1fr) auto;
  gap: 16px;
  align-items: center;
  padding: 14px 16px;
  border-bottom: 0.5px solid var(--tl-border);
}
.matrix-row:last-child {
  border-bottom: 0;
}
.matrix-row-ignored {
  background: var(--tl-surface-2);
}
.matrix-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}
.matrix-actions .el-button {
  margin-left: 0;
}
.progress-seg {
  display: flex;
  gap: 4px;
  align-items: center;
}
.seg {
  height: 6px;
  flex: 1;
  border-radius: 4px;
  background: var(--tl-surface-3);
}
.seg.done {
  background: var(--el-color-primary);
}
.seg.cur {
  background: var(--amber-9);
}
.matrix-summary-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 12px 14px;
  border: 0.5px solid var(--el-color-primary-light-5);
  border-radius: 8px;
  background: var(--el-color-primary-light-9);
  font-size: 12px;
}

@media (max-width: 900px) {
  .matrix-row {
    grid-template-columns: 1fr;
    gap: 10px;
  }
  .matrix-actions {
    justify-content: flex-start;
  }
}
</style>
