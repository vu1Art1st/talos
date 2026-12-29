<template>
  <div class="space-y-3">
    <FilterToolbar>
      <div class="tl-search-field">
        <el-input v-model="search" placeholder="搜索报告标题 / 测试系统" clearable
                  @keyup.enter="load(1)" @clear="load(1)">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
      </div>
      <template #actions>
        <el-button :disabled="!selected.length" :loading="batchDownloading" class="btn-min" @click="batchDownload">
          <el-icon class="mr-1"><Download /></el-icon>批量下载（{{ selected.length }}）
        </el-button>
        <el-button v-if="auth.hasPerm('import:manage')" class="btn-min" @click="router.push('/reports/imports')">
          <el-icon class="mr-1"><Upload /></el-icon>Word 导入
        </el-button>
        <el-button type="primary" class="btn-min" @click="fromVulnsVisible = true">
          <el-icon class="mr-1"><MagicStick /></el-icon>从漏洞生成
        </el-button>
        <el-button class="btn-min" @click="createBlank">
          <el-icon class="mr-1"><Plus /></el-icon>新建空白报告
        </el-button>
      </template>
    </FilterToolbar>

    <div v-loading="loading" class="mobile-record-list flex flex-col gap-2 md:hidden">
      <div v-for="row in items" :key="row.id" class="mobile-record-card">
        <button class="mobile-record-title" type="button" @click="router.push(`/reports/${row.id}`)">
          {{ row.title }}
        </button>
        <div class="mobile-record-meta">
          <span>{{ row.project_name || '未填写测试系统' }}</span>
          <span class="tl-tag" :style="retestStateSoftStyle(row.retest_state)">{{ retestStateName(row.retest_state) }}</span>
          <span>{{ row.author || '-' }}</span>
          <span>{{ fmtDateTime(row.update_time) }}</span>
        </div>
        <div class="mobile-record-actions">
          <el-button link type="primary" @click="router.push(`/reports/${row.id}`)">编辑</el-button>
          <el-button v-if="row.testing_plan_id && !row.ticket_id" link type="primary"
                     @click="openBindPlan(row)">关联工单</el-button>
          <el-button v-if="row.testing_plan_id" link type="warning" @click="openRetestDialog(row)">发起复测</el-button>
          <el-popconfirm title="确认删除该报告？" @confirm="remove(row.id)">
            <template #reference><el-button link type="danger">删除</el-button></template>
          </el-popconfirm>
        </div>
      </div>
      <el-empty v-if="!loading && !items.length" description="暂无报告" :image-size="64" />
      <TlPagination v-model:page="page" v-model:size="size" :total="total"
                    @page-change="load" @size-change="onSizeChange" />
    </div>

    <el-card shadow="never" body-style="padding: 0 0 12px" class="hidden md:block">
    <el-table ref="tableRef" v-loading="loading" :data="items" stripe @sort-change="onSortChange"
              @selection-change="onSelectionChange" @expand-change="onExpandChange"
              row-key="id" class="report-table">
      <el-table-column type="selection" width="40" reserve-selection />
      <el-table-column type="expand" width="1">
        <template #default="{ row }">
          <div class="px-6 py-2">
            <div v-if="exportJobs[row.id]?.length" class="flex flex-col gap-1">
              <div v-for="job in exportJobs[row.id]" :key="job.id" class="flex items-center gap-2 text-xs">
                <span class="uppercase font-mono text-gray-400">{{ job.fmt }}</span>
                <span class="tl-tag" :style="exportJobSoftStyle(job.status)">{{ exportJobName(job.status) }}</span>
                <el-tooltip v-if="job.status === 'failed'" :content="job.error || '生成失败'">
                  <el-icon :color="exportJobColor('failed')"><WarningFilled /></el-icon>
                </el-tooltip>
                <span class="text-gray-500 truncate">{{ job.title || row.title }}</span>
                <span class="text-gray-400">{{ fmtDateTime(job.create_time) }}</span>
                <div class="flex-1" />
                <!-- has_file=false 为导入报告自动生成的导出记录（无实际文件），不提供下载 -->
                <el-button v-if="job.status === 'done' && job.has_file" size="small" type="primary" link
                           @click="downloadJob(job)">下载</el-button>
                <el-popconfirm v-if="job.status !== 'pending' && job.status !== 'running'"
                               title="确认删除该导出记录？文件将一并移除" width="240"
                               @confirm="removeExportJob(row, job)">
                  <template #reference>
                    <el-button size="small" type="danger" link>删除</el-button>
                  </template>
                </el-popconfirm>
              </div>
            </div>
            <div v-else class="text-xs text-gray-400">
              {{ exportLoading[row.id] ? '加载中…' : '暂无导出记录' }}
            </div>
          </div>
        </template>
      </el-table-column>
      <el-table-column type="index" label="序号" width="64"
                       :index="(i: number) => (page - 1) * size + i + 1" />
      <el-table-column prop="title" label="报告标题" min-width="220" sortable="custom" show-overflow-tooltip>
        <template #default="{ row }">
          <span class="block w-full truncate cursor-pointer"
                :title="row.title"
                :style="expandedIds.has(row.id) ? { color: 'var(--el-color-primary)' } : {}"
                @click.stop="toggleExpand(row)">{{ row.title }}</span>
        </template>
      </el-table-column>
      <el-table-column label="关联工单" width="180" show-overflow-tooltip>
        <template #default="{ row }">
          <template v-if="row.ticket_id">
            <span class="font-mono">{{ row.ticket_id }}</span>
            <span class="text-gray-400 ml-2">{{ row.ticket_system_name || '未填写' }}</span>
          </template>
          <span v-else class="text-gray-400">-</span>
        </template>
      </el-table-column>
      <el-table-column prop="project_name" label="测试系统" width="160" show-overflow-tooltip sortable="custom" />
      <el-table-column label="复测状态" width="110">
        <template #default="{ row }">
          <!-- 未发起复测 / 复测中 / 复测完成（后端按源报告关联与章节漏洞闭环派生） -->
          <span class="tl-tag" :style="retestStateSoftStyle(row.retest_state)">
            {{ retestStateName(row.retest_state) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column prop="author" label="作者" width="120" sortable="custom" />
      <el-table-column prop="create_time" label="生成时间" width="170" sortable="custom">
        <template #default="{ row }">{{ fmtDateTime(row.create_time) }}</template>
      </el-table-column>
      <el-table-column prop="update_time" label="更新时间" width="170" sortable="custom">
        <template #default="{ row }">{{ fmtDateTime(row.update_time) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="220" fixed="right" class-name="op-col">
        <template #default="{ row }">
          <el-button size="small" type="primary" link @click="router.push(`/reports/${row.id}`)">编辑</el-button>
          <el-button v-if="row.testing_plan_id && !row.ticket_id" size="small" type="primary" link
                     @click="openBindPlan(row)">关联工单</el-button>
          <el-button v-if="row.testing_plan_id" size="small" type="warning" link @click="openRetestDialog(row)">
            发起复测
          </el-button>
          <el-popconfirm title="确认删除该报告？" @confirm="remove(row.id)">
            <template #reference>
              <el-button size="small" type="danger" link>删除</el-button>
            </template>
          </el-popconfirm>
        </template>
      </el-table-column>
      <template #empty>
        <el-empty description="暂无报告，可从漏洞生成或新建空白报告" :image-size="80" />
      </template>
    </el-table>

    <div class="px-4">
      <TlPagination v-model:page="page" v-model:size="size" :total="total"
                    @page-change="load" @size-change="onSizeChange" />
    </div>
  </el-card>
  </div>

  <el-dialog
             :close-on-click-modal="false" v-model="fromVulnsVisible" title="从漏洞记录生成报告" width="640px">
    <el-form label-width="90px">
      <el-form-item label="关联渗透测试工单">
        <el-select v-model="genPlanId" clearable filterable class="w-full"
                   placeholder="可选，关联后联动计划状态" @change="onPlanChange">
          <el-option v-for="p in plans" :key="p.id" :label="p.system_name" :value="p.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="报告标题">
        <el-input v-model="genTitle" placeholder="例如：XX系统渗透测试报告" />
      </el-form-item>
      <el-form-item label="选择漏洞">
        <el-select v-model="genVulIds" multiple filterable class="w-full" placeholder="可多选">
          <el-option v-for="v in vulns" :key="v.id" :label="v.title" :value="v.id" />
        </el-select>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="fromVulnsVisible = false">取消</el-button>
      <el-button type="primary" :disabled="!genTitle || !genVulIds.length" @click="generate">生成</el-button>
    </template>
  </el-dialog>

  <StartRetestDialog
    v-model:visible="retestDialogVisible" :plan-id="retestPlanId" :src-report-id="retestReportId"
    @started="onRetestBatchStarted" @focus-current="onRetestBatchStarted"
  />
  <el-dialog v-model="bindVisible" title="关联报告到渗透测试工单" width="480px"
             :close-on-click-modal="false">
    <div class="space-y-3">
      <div class="text-sm text-gray-400">{{ bindReport?.title }}</div>
      <el-select v-model="bindPlanId" filterable class="w-full" placeholder="选择目标工单">
        <el-option v-for="p in plans.filter((item) => item.id !== bindReport?.testing_plan_id)"
                   :key="p.id" :label="planLabel(p)" :value="p.id" />
      </el-select>
      <div class="text-xs text-gray-400">
        关联后将同时迁移该报告下的漏洞，并清理无引用的导入自动工单。
      </div>
    </div>
    <template #footer>
      <el-button @click="bindVisible = false">取消</el-button>
      <el-button type="primary" :disabled="!bindPlanId" :loading="binding" @click="submitBindPlan">
        确认关联
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import dayjs from 'dayjs'
import client from '../api/client'
import FilterToolbar from '../components/FilterToolbar.vue'
import TlPagination from '../components/TlPagination.vue'
import StartRetestDialog from '../components/StartRetestDialog.vue'
import { useExportJobs } from '../composables/useExportJobs'
import { useListPage } from '../composables/useListPage'
import { useAuthStore } from '../stores/auth'
import { showTocNotice } from '../utils/tocNotice'
import {
  exportJobColor,
  exportJobName,
  exportJobSoftStyle,
  retestStateName,
  retestStateSoftStyle,
} from '../utils/colors'
import { fmtDateTime } from '../utils/format'
import type { BatchExportResult, ExportJob, Items, ReportListItem, TestingPlan, Vuln } from '../types'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const { items, total, page, size, search, loading, load, onSortChange, onSizeChange } = useListPage<ReportListItem>('/reports')
const {
  confirmBatchExportWarnings,
  downloadJob,
  downloadZip,
  fetchJobs,
  removeExportJob: deleteExportJob,
} = useExportJobs()
const fromVulnsVisible = ref(false)
const genTitle = ref('')
const genVulIds = ref<number[]>([])
const genPlanId = ref<number | null>(null)
const vulns = ref<Vuln[]>([])
const plans = ref<TestingPlan[]>([])
const bindVisible = ref(false)
const bindReport = ref<ReportListItem | null>(null)
const bindPlanId = ref<number | null>(null)
const binding = ref(false)
const selected = ref<ReportListItem[]>([])
const batchDownloading = ref(false)
const tableRef = ref()
// 当前展开行的 id 集合（用于标题着色提示，弥补无独立展开箭头后的可发现性）
const expandedIds = ref(new Set<number>())
// 报告导出版本历史（展开行懒加载）：{reportId: ExportJob[]}
const exportJobs = ref<Record<number, ExportJob[]>>({})
const exportLoading = ref<Record<number, boolean>>({})

function onSelectionChange(rows: ReportListItem[]) {
  selected.value = rows
}

// 导出任务：下载/删除走 useExportJobs，列表缓存结构留在本页（按报告展开懒加载）
// 懒加载该报告的导出历史版本列表（展开行时调用，已有缓存则跳过）
async function loadExportJobs(reportId: number) {
  if (exportJobs.value[reportId]?.length) return
  exportLoading.value[reportId] = true
  try {
    exportJobs.value[reportId] = await fetchJobs(reportId)
  } finally {
    exportLoading.value[reportId] = false
  }
}

async function onExpandChange(row: ReportListItem, expandedRows: ReportListItem[]) {
  expandedIds.value = new Set(expandedRows.map((r) => r.id))
  if (expandedRows.some((r) => r.id === row.id)) await loadExportJobs(row.id)
}

// 点击报告标题展开/收起该行导出记录（替代原独立展开箭头列）
function toggleExpand(row: ReportListItem) {
  tableRef.value?.toggleRowExpansion(row)
}

async function removeExportJob(row: ReportListItem, job: ExportJob) {
  await deleteExportJob(job.id)
  exportJobs.value[row.id] = (exportJobs.value[row.id] || []).filter((j) => j.id !== job.id)
}

async function fetchJobStatus(jobIds: string) {
  const { data } = await client.get<ExportJob[]>('/reports/export-jobs/status', { params: { job_ids: jobIds } })
  return data
}

async function batchDownload() {
  const ids = selected.value.map((r) => r.id)
  if (!ids.length) return
  batchDownloading.value = true
  try {
    if (!(await confirmBatchExportWarnings(ids))) return
    const { data } = await client.post<BatchExportResult[]>('/reports/batch-export', { report_ids: ids, fmt: 'docx' })
    if (!data.length) {
      ElMessage.warning('未找到可导出的报告')
      return
    }
    const jobIds = data.map((j) => j.job_id).join(',')
    for (let i = 0; i < 120; i++) {
      const all: ExportJob[] = await fetchJobStatus(jobIds)
      if (all.some((j) => j.status === 'pending' || j.status === 'running')) {
        await new Promise((r) => setTimeout(r, 1500))
        continue
      }
      const done = all.filter((j) => j.status === 'done')
      if (done.length < all.length) {
        ElMessage.warning(`部分报告导出失败（${all.length - done.length} 份），已跳过失败项`)
      }
      if (done.length) {
        await downloadZip(jobIds)
        // 目录域为占位：提示用户手动更新域或打开 WPS/Word 自动更新（可勾选不再显示）
        if (done.some((j) => j.fmt === 'docx' && !j.toc_auto_updated)) {
          showTocNotice()
        }
      } else ElMessage.error('所选报告均导出失败，请检查后重试')
      return
    }
    ElMessage.error('导出超时，请稍后重试')
  } finally {
    batchDownloading.value = false
  }
}



const retestDialogVisible = ref(false)
const retestPlanId = ref<number | null>(null)
const retestReportId = ref<number | null>(null)

function openRetestDialog(row: ReportListItem) {
  retestPlanId.value = row.testing_plan_id ?? null
  retestReportId.value = row.id
  retestDialogVisible.value = true
}

async function onRetestBatchStarted() {
  retestDialogVisible.value = false
  await load()
}

async function createBlank() {
  const { data } = await client.post('/reports', { title: '未命名报告', sections: [] })
  router.push(`/reports/${data.id}`)
}

async function generate() {
  // 相似性检查：基础信息与所选漏洞最后编辑时间与历史报告完全一致时，需用户确认继续
  try {
    const { data } = await client.post<{ similar?: boolean }>('/reports/similarity-check', {
      title: genTitle.value,
      vul_ids: genVulIds.value,
      testing_plan_id: genPlanId.value,
    })
    if (data.similar) {
      const ok = await ElMessageBox.confirm(
        `检测到与历史报告《${genTitle.value}》高度相似（标题、所选漏洞及漏洞最后编辑时间均未变化），是否仍要继续生成？`,
        '生成高度相似报告',
        { confirmButtonText: '仍要生成', cancelButtonText: '取消', type: 'warning' },
      ).then(() => true).catch(() => false)
      if (!ok) return
    }
  } catch {
    // 检查接口异常时不阻断生成流程
  }
  const resp = await client.post('/reports/from-vulns', {
    title: genTitle.value,
    vul_ids: genVulIds.value,
    testing_plan_id: genPlanId.value,
  })
  ElMessage.success('报告已生成')
  fromVulnsVisible.value = false
  router.push(`/reports/${resp.data.id}`)
}

async function remove(id: number) {
  await client.delete(`/reports/${id}`)
  ElMessage.success('删除成功')
  await load()
}

/** 加载工单下拉选项：请求失败由 client 拦截器统一提示，此处仅置空，
 *  不伪造成功响应（避免把「请求失败」显示成「工单为空」，审计 C-2） */
async function loadPlanOptions() {
  const resp = await client.get<Items<TestingPlan>>('/testing-plans', { params: { size: 100 } }).catch(() => null)
  plans.value = resp?.data?.items ?? []
}

function planLabel(plan: TestingPlan): string {
  return [plan.ticket_id, plan.system_name].filter(Boolean).join(' - ') || `工单 #${plan.id}`
}

async function openBindPlan(row: ReportListItem) {
  bindReport.value = row
  bindPlanId.value = null
  if (!plans.value.length) await loadPlanOptions()
  bindVisible.value = true
}

async function submitBindPlan() {
  if (!bindReport.value || !bindPlanId.value || binding.value) return
  binding.value = true
  try {
    await client.put(`/reports/${bindReport.value.id}/testing-plan`, {
      testing_plan_id: bindPlanId.value,
      revision: bindReport.value.revision ?? 0,
    })
    ElMessage.success('报告已重新关联工单')
    bindVisible.value = false
    await load()
  } finally {
    binding.value = false
  }
}

// 选中计划后：漏洞列表改为该计划关联漏洞并默认全选，标题预填
async function onPlanChange(planId: number | null) {
  if (!planId) {
    const { data } = await client.get<Items<Vuln>>('/vulns', { params: { size: 100 } })
    vulns.value = data.items
    return
  }
  const { data } = await client.get<Items<Vuln>>('/vulns', { params: { testing_plan_id: planId, size: 100 } })
  vulns.value = data.items
  genVulIds.value = data.items.map((v) => v.id)
  const plan = plans.value.find((p) => p.id === planId)
  // 需求8：自动命名「yyyymmdd+测试系统名称+渗透测试报告」
  if (plan && !genTitle.value) genTitle.value = `${dayjs().format('YYYYMMDD')}${plan.system_name}渗透测试报告`
}

watch(fromVulnsVisible, async (v) => {
  if (!v) return
  if (!vulns.value.length) {
    const { data } = await client.get<Items<Vuln>>('/vulns', { params: { size: 100 } })
    vulns.value = data.items
  }
  if (!plans.value.length) await loadPlanOptions()
})

onMounted(async () => {
  // 字典注册表注入：直接刷新/直达本页时也保证导出状态等标签有名称与色值（幂等，store 内有缓存）
  await auth.fetchMeta().catch(() => undefined)
  await load(1)
  // 从测试计划「生成报告」进入：自动打开对话框并预选计划
  const genPlan = Number(route.query.gen_plan)
  if (genPlan) {
    fromVulnsVisible.value = true
    await loadPlanOptions()
    genPlanId.value = genPlan
    await onPlanChange(genPlan)
  }
})
</script>

<style scoped>
/* 隐藏展开箭头列：改为点击报告标题展开，展开内容仍由 type="expand" 列承载 */
.report-table :deep(.el-table__expand-column) { padding: 0; }
.report-table :deep(.el-table__expand-column .cell) { padding: 0; }
.report-table :deep(.el-table__expand-icon) { display: none; }
.mobile-record-list {
  width: 100%;
}
.mobile-record-card {
  padding: 14px;
  border: 0.5px solid var(--tl-border);
  border-radius: 8px;
  background: var(--tl-surface);
}
.mobile-record-title {
  width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--tl-text-strong);
  font: inherit;
  font-weight: 500;
  text-align: left;
}
.mobile-record-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  margin-top: 8px;
  color: var(--tl-text-2);
  font-size: 12px;
}
.mobile-record-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 8px;
}
</style>
