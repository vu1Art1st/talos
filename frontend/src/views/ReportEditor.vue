<template>
  <!-- 需求4：小屏内容滚动与页面滚动分离 —— 页面整体不滚动，内容区/侧栏各自滚动 -->
  <div v-if="report" class="report-editor flex min-h-0 flex-col gap-4 xl:h-full xl:flex-row">
    <div ref="contentScrollRef" class="report-editor__content flex-1 min-h-0 overflow-y-auto space-y-4 pr-1">
      <el-card shadow="never">
        <template #header>
          <div class="flex items-center justify-between flex-wrap gap-2">
            <div class="flex items-center gap-2">
              <!-- 原路返回：从工单流程抽屉进入时回到抽屉，常规进入时回到报告列表 -->
              <el-button size="small" class="!mr-1" data-test="report-back" @click="onBack">
                <el-icon class="mr-1"><ArrowLeft /></el-icon>返回
              </el-button>
              <span>报告信息</span>
            </div>
            <!-- 保存状态常驻 badge：色点 + 状态文案 + 最后保存时间，明暗两态可见 -->
            <div class="flex items-center gap-2" data-test="report-save-state">
              <span class="inline-block w-2 h-2 rounded-full shrink-0" :style="{ background: saveStateColor }" />
              <span class="text-xs" :style="{ color: saveStateColor }">{{ saveStateLabel }}</span>
              <span v-if="lastSavedAt" class="text-xs text-gray-400">
                {{ fmtTime(lastSavedAt) }}
              </span>
              <span class="text-xs text-gray-400">v{{ report.version }}</span>
            </div>
          </div>
        </template>
        <el-form label-width="90px" size="default">
          <el-form-item label="报告标题">
            <el-input v-model="report.title" data-test="report-title"
                      placeholder="标准名称（邮件、台账）-测试系统（网页）" @input="markDirty" />
          </el-form-item>
          <div class="grid grid-cols-1 md:grid-cols-2">
            <el-form-item label="测试系统">
              <el-input v-model="report.project_name" @input="markDirty" />
            </el-form-item>
            <el-form-item label="归属单位">
              <el-input v-model="report.customer" placeholder="默认留空，如为非集成系统在此输入被测单位名称" @input="markDirty" />
            </el-form-item>
            <el-form-item label="报告作者">
              <el-input :model-value="report.author" readonly />
            </el-form-item>
            <el-form-item label="测试周期">
              <el-date-picker v-model="testRange" type="daterange" value-format="YYYY-MM-DD"
                              range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期"
                              unlink-panels class="!w-full" />
            </el-form-item>
            <el-form-item label="实际人天">
              <span class="text-sm">{{ actualMandays }} 天</span>
            </el-form-item>
            <el-form-item label="被测系统IP">
              <el-input v-model="report.target_ip" placeholder="导出时填入测试目标表" @input="markDirty" />
            </el-form-item>
            <el-form-item label="被测测试账号">
              <el-input v-model="report.test_account" placeholder="导出时填入测试目标表" @input="markDirty" />
            </el-form-item>
          </div>
        </el-form>
      </el-card>

      <el-card v-for="(sec, i) in sections" :key="sec.id ?? `n${i}`" :id="`section-${i}`"
               shadow="never" class="scroll-mt-4">
        <template #header>
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-gray-400">{{ i + 1 }}.</span>
            <el-input v-model="sec.title" placeholder="章节标题" class="section-title-input w-full max-w-[320px]" size="small" @input="markDirty" />
            <span v-if="sec.vul_id" class="ktag">关联漏洞</span>
            <div class="flex-1" />
            <el-button size="small" :disabled="i === 0" @click="move(i, -1)">上移</el-button>
            <el-button size="small" :disabled="i === sections.length - 1" @click="move(i, 1)">下移</el-button>
            <el-button size="small" type="danger" plain @click="removeSection(i)">删除</el-button>
          </div>
        </template>
        <!-- 关联漏洞信息：只读标签展示，资料编辑与结论处理全部在本页就地完成 -->
        <div v-if="sec.vul_id && vulnStates[sec.vul_id]" class="mb-3 flex flex-wrap items-center gap-3 text-sm">
          <span class="text-gray-500">漏洞类型</span>
          <span class="ktag">{{ meta?.vul_type?.[vulnStates[sec.vul_id].vul_type ?? 0] ?? '-' }}</span>
          <span class="text-gray-500 ml-2">等级</span>
          <span class="tl-tag" :style="levelSoftStyle(vulnStates[sec.vul_id].level ?? 30)">
            {{ meta?.vul_level?.[vulnStates[sec.vul_id].level ?? 0] ?? '-' }}
          </span>
          <span class="text-gray-500 ml-2">状态</span>
          <span class="tl-tag" :style="statusSoftStyleWithRetest(vulnStates[sec.vul_id].status, vulnStates[sec.vul_id].is_retest)">
            {{ navStatusLabel(vulnStates[sec.vul_id]) }}
          </span>
          <span v-if="vulnStates[sec.vul_id].snapshot_frozen && isRetestReport" class="tl-tag" :style="softStyle('sage')">已冻结快照</span>
          <div class="flex-1" />
          <el-button v-if="vulnStates[sec.vul_id].can_edit" size="small" link type="primary"
                     @click="openEditSectionVuln(sec.vul_id)">编辑漏洞资料</el-button>
          <el-button size="small" link type="primary" @click="syncSectionFromVuln(sec)">同步最新资料到本章</el-button>
        </div>
        <RichEditor v-model="sec.content_html"
                    @update:modelValue="markDirty"
                    @update:json="(j: unknown) => { sec.content_json = j; markDirty() }" />

        <!-- 初测报告按出具时快照展示，不展示后续复测记录；进行中复测报告可就地提交/撤销本轮结论 -->
        <div v-if="sec.vul_id && isRetestReport" class="mt-4">
          <div v-if="isSnapshotFrozen" class="mb-2 text-xs text-gray-500">
            本轮复测已结束，以下为该轮结束时的复测结论快照；后续轮次记录请到最新复测批次查看。
          </div>
          <template v-if="isSnapshotFrozen">
            <div v-if="vulnStates[sec.vul_id]?.retest_html" class="rounded border border-[var(--tl-border)] p-3">
              <div class="mb-1 text-xs text-gray-500">本轮结束时复测详情</div>
              <div class="rich-content text-sm" v-html="safeHtml(vulnStates[sec.vul_id].retest_html || '')" />
            </div>
            <div v-else class="text-xs text-gray-400">本轮无附加复测说明</div>
          </template>
          <VulnRetestPanel
            v-else :key="`${report?.id}-${sec.vul_id}`" :vul-id="sec.vul_id" @changed="onRetestChanged"
          />
        </div>
      </el-card>

    </div>

    <!-- 侧栏：小屏时置于底部且独立滚动，大屏固定右侧随内容区独立滚动 -->
    <div class="report-editor__side xl:w-[300px] xl:shrink-0 space-y-4 max-h-[45vh] xl:max-h-none xl:h-full xl:min-h-0 xl:overflow-y-auto">
      <!-- 章节导航：点击快速跳转到对应漏洞编辑区域 -->
      <el-card shadow="never">
        <template #header>
          <div class="flex items-center justify-between">
            <span>章节导航</span>
            <!-- 快速定位：一键滚动正文区到页面顶部/底部 -->
            <div class="flex items-center gap-0.5">
              <el-tooltip content="滚动到顶部" placement="top">
                <el-button link size="small" class="!px-1" @click="scrollContentTo('top')">
                  <el-icon><ArrowUp /></el-icon>
                </el-button>
              </el-tooltip>
              <el-tooltip content="滚动到底部" placement="top">
                <el-button link size="small" class="!px-1" @click="scrollContentTo('bottom')">
                  <el-icon><ArrowDown /></el-icon>
                </el-button>
              </el-tooltip>
            </div>
          </div>
        </template>
        <el-empty v-if="!sections.length" description="暂无章节" :image-size="80" />
        <div v-else ref="navScrollRef" class="max-h-72 overflow-y-auto -mx-1" @dragend="onDragEnd">
          <template v-for="(sec, i) in sections" :key="sec.id ?? `n${i}`">
            <!-- 拖拽指示线：标记目标插入位置 -->
            <div v-if="dropLineIndex === i" class="mx-2 h-0.5 rounded-full bg-brand-500"></div>
            <div class="flex items-center gap-2 px-2 py-1.5 rounded text-sm select-none"
                 :class="{
                   'bg-brand-50 text-brand-600': activeSection === i && dragIndex !== i,
                   'text-gray-600': activeSection !== i || dragIndex === i,
                   'cursor-pointer': dragIndex !== i,
                   'cursor-grabbing opacity-40': dragIndex === i,
                   'bg-gray-100': overIndex === i && dragIndex !== i && dragIndex !== null,
                 }"
                 :draggable="dragIndex === null || dragIndex === i"
                 @click="scrollToSection(i)"
                 @dragstart="onDragStart(i, $event)"
                 @dragover.prevent="onDragOver(i, $event)"
                 @dragenter="onDragEnter(i)"
                 @dragleave="onDragLeave(i, $event)"
                 @drop.prevent="onDrop()">
              <span class="shrink-0" :class="dragIndex !== null ? 'text-gray-300' : 'text-gray-400'">{{ i + 1 }}.</span>
              <el-icon v-if="dragIndex !== null" class="shrink-0 text-gray-300" :size="12"><Rank /></el-icon>
              <span class="truncate flex-1" :title="sec.title">{{ sec.title || '未命名章节' }}</span>
              <span v-if="sec.vul_id && vulnStates[sec.vul_id]" class="tl-tag shrink-0"
                    :style="navStatusStyle(vulnStates[sec.vul_id])">
                {{ navStatusLabel(vulnStates[sec.vul_id]) }}
              </span>
            </div>
          </template>
          <div v-if="dropLineIndex === sections.length" class="mx-2 h-0.5 rounded-full bg-brand-500"></div>
        </div>
      </el-card>

      <el-card shadow="never">
        <template #header>操作</template>
        <div class="space-y-2">
          <el-button type="primary" class="w-full" data-test="report-save"
                     :loading="saving" @click="saveManual">保存报告</el-button>
          <el-button v-if="canSubmitVuln" class="w-full !ml-0" @click="openCreateVulnForReport">录入漏洞并加入报告</el-button>
          <el-button v-if="report?.testing_plan_id" class="w-full !ml-0" @click="retestDialogVisible = true">发起复测</el-button>
          <el-divider class="!my-3" />
          <el-button class="w-full" data-test="report-export-word" @click="doExport('docx')">
            <el-icon class="mr-1"><Document /></el-icon>导出 Word
          </el-button>
        </div>
      </el-card>

      <el-card shadow="never">
        <template #header>导出记录</template>
        <el-empty v-if="!jobs.length" description="暂无导出" :image-size="80" />
        <div v-for="job in jobs" :key="job.id" class="py-2 text-sm border-b border-gray-100 last:border-0">
          <div class="truncate text-gray-700" :title="job.title || report.title">
            {{ job.title || report.title }}
          </div>
          <div class="flex items-center gap-2 mt-1">
            <span class="uppercase font-mono text-xs text-gray-400">{{ job.fmt }}</span>
            <span class="tl-tag" :style="exportJobSoftStyle(job.status)">{{ exportJobName(job.status) }}</span>
            <el-tooltip v-if="job.status === 'failed'" :content="job.error || '生成失败'">
              <el-icon :color="exportJobColor('failed')"><WarningFilled /></el-icon>
            </el-tooltip>
            <div class="flex-1" />
            <!-- has_file=false 为导入报告自动生成的导出记录（无实际文件），仅展示状态与时间，不提供预览/下载 -->
            <el-button v-if="job.status === 'done' && job.has_file" size="small" type="primary" link
                       @click="previewRef?.open(`/reports/exports/${job.id}/preview`, `${job.title || report.title}.docx`)">预览</el-button>
            <el-button v-if="job.status === 'done' && job.has_file" size="small" type="primary"
                       link class="!ml-0" data-test="report-download" @click="download(job)">下载</el-button>
            <el-popconfirm v-if="job.status === 'done' || job.status === 'failed'"
                           title="确认删除该导出记录及报告文件？" @confirm="removeJob(job)">
              <template #reference>
                <el-button size="small" type="danger" link class="!ml-0">删除</el-button>
              </template>
            </el-popconfirm>
          </div>
        </div>
      </el-card>
    </div>
  </div>

  <!-- 首屏加载占位：避免数据未到时的空白闪现 -->
  <div v-else v-loading="true" class="h-64" element-loading-text="加载中..." />

  <FilePreviewDialog ref="previewRef" />

  <VulnFormDialog
    v-model:visible="vulnFormVisible" :edit-id="editingVulnId"
    :plan-id="report?.testing_plan_id ?? null" :report-id="editingVulnId ? null : report?.id"
    :report-revision="report?.revision" @saved="onVulnFormSaved" @report-updated="onReportUpdated"
  />
  <StartRetestDialog
    v-model:visible="retestDialogVisible" :plan-id="report?.testing_plan_id ?? null" :src-report-id="report?.id ?? null"
    @started="onReportRetestStarted" @focus-current="onReportRetestStarted"
  />
</template>

<style scoped>
@media (max-width: 1279px) {
  .report-editor {
    height: auto;
    min-height: 100%;
  }

  .report-editor__content {
    overflow: visible;
    padding-right: 0;
  }

  .report-editor__side {
    max-height: none;
  }
}

@media (max-width: 767px) {
  .report-editor :deep(.el-form-item) {
    display: block;
  }

  .report-editor :deep(.el-form-item__label) {
    width: 100% !important;
    justify-content: flex-start;
    margin-bottom: 4px;
    text-align: left;
  }

  .report-editor :deep(.el-form-item__content) {
    margin-left: 0 !important;
  }

  .section-title-input {
    max-width: none;
  }
}
</style>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown, ArrowLeft, ArrowUp } from '@element-plus/icons-vue'
import dayjs from 'dayjs'
import client from '../api/client'
import type { ExportFormat, ExportJob, ReportDetail, ReportSection, Vuln, VulnState } from '../types'
import { fmtTime } from '../utils/format'
import RichEditor from '../components/RichEditor.vue'
import FilePreviewDialog from '../components/FilePreviewDialog.vue'
import VulnFormDialog from '../components/VulnFormDialog.vue'
import VulnRetestPanel from '../components/VulnRetestPanel.vue'
import StartRetestDialog from '../components/StartRetestDialog.vue'
import { useAuthStore } from '../stores/auth'
import { useExportJobs } from '../composables/useExportJobs'
import { AUTOSAVE_STATE_LABEL, useAutosave } from '../composables/useAutosave'
import { goBack } from '../composables/useNavBack'
import { registerUnsavedGuard } from '../utils/unsavedGuard'
import {
  exportJobColor,
  exportJobName,
  exportJobSoftStyle,
  isRetestFailed,
  levelSoftStyle,
  statusColor,
  statusLabel,
  statusName,
  statusSoftStyle,
  statusSoftStyleWithRetest,
  softStyle,
} from '../utils/colors'
import { safeHtml } from '../utils/html'
import type { AutosaveState } from '../composables/useAutosave'


const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

// 原路返回：redirect 参数（工单流程抽屉进入时携带）或站内历史优先，兜底报告中心
function onBack() {
  void goBack(router, route, '/reports')
}
const { fetchJobs, submitExport, downloadJob, removeExportJob: deleteExportJob } = useExportJobs()
const report = ref<ReportDetail | null>(null)
// 章节列表：显式给出元素类型，避免 `v-for` 的索引退化为 `string | number`（E-5 类型门禁暴露）
const sections = computed<ReportSection[]>(() => report.value?.sections ?? [])
const meta = ref<Record<string, Record<number, string>> | null>(null)
const jobs = ref<ExportJob[]>([])
const previewRef = ref<InstanceType<typeof FilePreviewDialog>>()
// 报告编辑页「录入漏洞」：与测试流程录入漏洞完全一致（VulnFormPanel），预关联本报告测试计划
const vulnFormVisible = ref(false)
// 关联漏洞状态与复测详情，key 为 vul_id
const vulnStates = ref<Record<number, VulnState>>({})

// 报告快照口径：初测报告恒显示「未修复」；复测报告优先使用后端快照标签
const isRetestReport = computed(() => String(report.value?.title ?? '').includes('复测'))
const isSnapshotFrozen = computed(() => isRetestReport.value && Boolean(report.value?.snapshot_frozen))

function navStatusLabel(state: VulnState) {
  if (state.display_status_label) return state.display_status_label
  if (!isRetestReport.value) return statusName(10)
  if (isRetestFailed(state.status, state.is_retest)) return '复测未通过'
  return statusLabel(state.status, state.is_retest)
}
function navStatusStyle(state: VulnState) {
  if (!isRetestReport.value) return statusSoftStyle(10)
  return statusSoftStyleWithRetest(state.status, state.is_retest)
}
let jobTimer: number | undefined

// 自动保存状态机（P0-5）：3 秒防抖自动保存 + 统一离页判定（路由离开 / 退出登录 / 关标签页）
const {
  state: saveState, saving, hasUnsaved, lastSavedAt, markDirty, saveNow, markSaved, confirmLeave, dispose: disposeAutosave,
} = useAutosave({
  save: doSave,
  // 409 冲突不静默覆盖：由用户选择「加载最新 / 继续编辑」
  isConflict: (err) => (err as { response?: { status?: number } })?.response?.status === 409,
  onConflict: async () => {
    await ElMessageBox.confirm(
      '报告已被他人修改，是否加载最新版本？（当前未保存修改将丢弃，选择「继续编辑」可保留本地内容）',
      '版本冲突',
      { confirmButtonText: '加载最新', cancelButtonText: '继续编辑', type: 'warning' },
    ).then(load).catch(() => undefined)
  },
})
const saveStateLabel = computed(() => AUTOSAVE_STATE_LABEL[saveState.value])
// 保存状态色点：与状态语义一一对应（saved 薄荷绿、dirty 琥珀、saving 蓝、failed 红、conflict 橙）
const SAVE_STATE_COLORS: Record<AutosaveState, string> = {
  saved: 'var(--el-color-success)',
  dirty: 'var(--el-color-warning)',
  saving: 'var(--el-color-primary)',
  failed: 'var(--el-color-danger)',
  conflict: 'var(--orange-11)',
}
const saveStateColor = computed(() => SAVE_STATE_COLORS[saveState.value])
// 退出登录 / 切换账号走同一守卫（路由离开在下方 onBeforeRouteLeave 中复用同一判定）
const unregisterGuard = registerUnsavedGuard(confirmLeave)

// 测试周期：日期范围选择器与 test_start / test_end 字符串字段互转
const testRange = computed<[string, string] | null>({
  get: () => (report.value?.test_start || report.value?.test_end)
    ? [report.value.test_start, report.value.test_end] as [string, string]
    : null,
  set: (v: [string, string] | null) => {
    if (!report.value) return
    report.value.test_start = v?.[0] ?? ''
    report.value.test_end = v?.[1] ?? ''
    markDirty()
  },
})

// 实际人天：结束日期 - 开始日期 + 1（含首尾；系统自动计算，随用户手动修改的时间联动）
const actualMandays = computed(() => {
  const start = report.value?.test_start
  const end = report.value?.test_end
  if (!start || !end) return 0
  const diff = dayjs(end).diff(dayjs(start), 'day')
  return diff >= 0 ? diff + 1 : 0
})

async function loadVulnStates() {
  const { data } = await client.get<VulnState[]>(`/reports/${route.params.id}/vuln-states`)
  const map: Record<number, VulnState> = {}
  for (const v of data) {
    map[v.vul_id] = { ...v }
  }
  vulnStates.value = map
}

const retestDialogVisible = ref(false)
const editingVulnId = ref<number | null>(null)
const canSubmitVuln = computed(() => auth.hasPerm('vuln:submit'))

function openEditSectionVuln(vulId: number) {
  editingVulnId.value = vulId
  vulnFormVisible.value = true
}

async function openCreateVulnForReport() {
  if (!report.value) return
  if (hasUnsaved.value && !(await saveNow())) return
  editingVulnId.value = null
  vulnFormVisible.value = true
}

async function syncSectionFromVuln(sec: ReportSection) {
  if (!sec.vul_id) return
  try {
    await ElMessageBox.confirm(
      '将用漏洞档案中的最新标题、URL、描述、证明与修复建议覆盖本章正文，自定义的章节措辞会被替换，是否继续？',
      '同步漏洞资料到本章',
      { confirmButtonText: '确认同步', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  const { data: vul } = await client.get<Vuln>(`/vulns/${sec.vul_id}`)
  sec.title = vul.title
  const urls = (vul.affected_url || '').split('\n').map((u) => u.trim()).filter(Boolean)
  const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const parts = [
    `<p><strong>测试状态：</strong>${vul.is_retest ? '复测' : '初测'}</p>`,
    `<p><strong>漏洞等级：</strong>${meta.value?.vul_level?.[vul.level] ?? vul.level}</p>`,
    `<p><strong>漏洞链接：</strong>${urls.length ? urls.map(esc).join('<br/>') : '-'}</p>`,
  ]
  if (vul.description_html) parts.push(`<p><strong>漏洞描述：</strong></p>${vul.description_html}`)
  if (vul.reproduce_html) parts.push(`<p><strong>漏洞证明：</strong></p>${vul.reproduce_html}`)
  if (vul.solution_html) parts.push(`<p><strong>修复建议：</strong></p>${vul.solution_html}`)
  sec.content_html = parts.join('')
  markDirty()
  await loadVulnStates()
}

// 章节导航：点击跳转到对应章节编辑区域
const activeSection = ref<number | null>(null)
// 拖拽排序状态：当前拖拽项索引 / 悬停目标项索引 / 指示线插入位置 / 拖拽结束抑制一次点击
const dragIndex = ref<number | null>(null)
const overIndex = ref<number | null>(null)
const dropLineIndex = ref<number | null>(null)
const navScrollRef = ref<HTMLElement | null>(null)
let suppressClick = false

function scrollToSection(i: number) {
  // 拖拽结束瞬间浏览器可能补发 click，丢弃以免误跳转
  if (suppressClick) { suppressClick = false; return }
  activeSection.value = i
  document.getElementById(`section-${i}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// 章节导航快速定位：正文滚动区一键滚到顶部/底部
const contentScrollRef = ref<HTMLElement | null>(null)

function scrollContentTo(pos: 'top' | 'bottom') {
  const el = contentScrollRef.value
  if (!el) return
  el.scrollTo({ top: pos === 'top' ? 0 : el.scrollHeight, behavior: 'smooth' })
}

function onDragStart(i: number, e: DragEvent) {
  dragIndex.value = i
  overIndex.value = null
  dropLineIndex.value = null
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', String(i))
  }
}

function onDragOver(i: number, e: DragEvent) {
  if (dragIndex.value === null || dragIndex.value === i) return
  const el = e.currentTarget as HTMLElement
  const rect = el.getBoundingClientRect()
  // 落在目标项上半则插到其前，否则插到其后；并换算为移除拖拽项后的数组位置
  let line = e.clientY < rect.top + rect.height / 2 ? i : i + 1
  if (dragIndex.value < line) line -= 1
  dropLineIndex.value = line
  // 靠近导航列表上下边缘时自动滚动，便于把章节拖到列表两端之外的位置
  const sc = navScrollRef.value
  if (sc) {
    const scRect = sc.getBoundingClientRect()
    if (e.clientY < scRect.top + 24) sc.scrollTop -= 8
    else if (e.clientY > scRect.bottom - 24) sc.scrollTop += 8
  }
}

function onDragEnter(i: number) {
  if (dragIndex.value === null || dragIndex.value === i) return
  overIndex.value = i
}

function onDragLeave(i: number, e: DragEvent) {
  // dragleave 在子元素间移动会频繁触发，仅当真正离开当前项时清除高亮
  const to = e.relatedTarget as Node | null
  if (!to || !(e.currentTarget as HTMLElement).contains(to)) {
    if (overIndex.value === i) overIndex.value = null
  }
}

function onDrop() {
  const from = dragIndex.value
  const line = dropLineIndex.value
  if (from !== null && line !== null && line !== from && report.value) {
    const arr = report.value.sections
    const [item] = arr.splice(from, 1)
    // 插入到 line 处（deleteCount=0），仅移动不删除任何其他章节
    arr.splice(line, 0, item)
    // 同步修正章节导航高亮索引，使其仍指向原章节
    const a = activeSection.value
    if (a !== null) {
      if (a === from) {
        activeSection.value = line
      } else {
        let na = a
        if (from < na) na -= 1
        if (line <= na) na += 1
        activeSection.value = na
      }
    }
    markDirty()
  }
  onDragEnd()
}

function onDragEnd() {
  dragIndex.value = null
  overIndex.value = null
  dropLineIndex.value = null
  suppressClick = true
  window.setTimeout(() => { suppressClick = false }, 0)
}

async function load() {
  const { data } = await client.get<ReportDetail>(`/reports/${route.params.id}`)
  data.sections.sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
  report.value = data
  // 服务端内容已同步到本地：状态机回到「已保存」（含冲突后选择「加载最新」的路径）
  markSaved()
  await Promise.all([loadJobs(), loadVulnStates()])
}

async function loadJobs() {
  jobs.value = await fetchJobs(route.params.id as string)
}

async function removeJob(job: ExportJob) {
  await deleteExportJob(job.id)
  await loadJobs()
}

/** 实际保存动作：只负责发请求与回填服务端结果，状态由 useAutosave 统一维护。 */
async function doSave() {
  if (!report.value) return
  const body = {
    ...report.value,
    sections: report.value.sections.map((s, i) => ({ ...s, order: i })),
  }
  // skipErrorPage：保存失败（5xx）不得整页跳错误页 —— 那会清空编辑上下文、本地草稿随之丢失。
  // 失败态由状态机展示（「保存失败，请重试」）+ 拦截器轻提示承载（P0-5）。
  const { data } = await client.put<ReportDetail>(
    `/reports/${report.value.id}`, body, { meta: { skipErrorPage: true } },
  )
  data.sections.sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
  report.value = data
  // 保存可能触发新关联漏洞自动进入修复中，同步刷新状态
  await loadVulnStates()
}

/** 手动保存按钮：仅在确认保存成功时提示（失败状态由状态机展示 + 拦截器提示）。 */
async function saveManual() {
  if (await saveNow()) ElMessage.success('保存成功')
}

function removeSection(i: number) {
  if (!report.value) return
  report.value.sections.splice(i, 1)
  // 同步修正导航高亮索引，保持与拖拽排序共用同一套索引
  const a = activeSection.value
  if (a === i) activeSection.value = null
  else if (a !== null && a > i) activeSection.value = a - 1
  markDirty()
}

function move(i: number, dir: number) {
  if (!report.value) return
  const arr = report.value.sections
  ;[arr[i], arr[i + dir]] = [arr[i + dir], arr[i]]
  // 同步修正导航高亮索引
  const a = activeSection.value
  if (a === i) activeSection.value = i + dir
  else if (a === i + dir) activeSection.value = i
  markDirty()
}

// 复测记录变更（新增/编辑/删除/状态调整）后刷新漏洞状态，保持侧栏状态标签与字段下拉框同步
async function onRetestChanged() {
  await loadVulnStates()
}

async function onVulnFormSaved() {
  vulnFormVisible.value = false
  await loadVulnStates()
}

async function onReportUpdated(data: ReportDetail) {
  data.sections.sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
  report.value = data
  markSaved()
  vulnFormVisible.value = false
  await loadVulnStates()
  ElMessage.success('漏洞已加入当前报告章节')
}

async function onReportRetestStarted() {
  retestDialogVisible.value = false
  await loadVulnStates()
}

async function doExport(fmt: ExportFormat = 'docx') {
  // 导出前先落库（导出走服务端报告内容）；保存失败时中止导出，避免导出旧内容
  if (hasUnsaved.value && !(await saveNow())) return
  if (!report.value) return
  const ok = await submitExport(route.params.id as string, fmt, report.value.title)
  if (ok) await loadJobs()
}

function download(job: ExportJob) {
  if (!report.value) return
  downloadJob(job, report.value.title)
}

onMounted(async () => {
  await load()
  meta.value = await auth.fetchMeta()
  jobTimer = window.setInterval(() => {
    if (jobs.value.some((j) => j.status === 'pending' || j.status === 'running')) loadJobs()
  }, 2000)
})

watch(() => route.params.id, async (next, prev) => {
  if (!next || next === prev) return
  if (hasUnsaved.value && !(await confirmLeave())) return
  report.value = null
  vulnStates.value = {}
  await load()
})

// 路由离开（含浏览器返回 / 站内跳转）：与登出、关标签页共用同一判定
onBeforeRouteLeave(() => confirmLeave())

onBeforeUnmount(() => {
  unregisterGuard()
  disposeAutosave()
  window.clearInterval(jobTimer)
})
</script>
