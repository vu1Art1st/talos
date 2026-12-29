<template>
  <div class="space-y-3">
    <!-- 筛选工具栏（FilterToolbar 统一容器：弹性搜索 + 右侧按钮组） -->
    <FilterToolbar>
      <div class="tl-search-field">
        <el-input v-model="search" placeholder="搜索标题 / 系统 / URL" clearable
                  @keyup.enter="reload" @clear="reload">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
      </div>
      <!-- 筛选：多组筛选条件收纳为单个下拉弹窗，勾选后实时联动列表与统计 -->
      <el-popover :visible="filterVisible" trigger="manual" placement="bottom-start" :width="680">
        <template #reference>
          <span ref="filterTriggerRef" class="inline-flex">
            <el-button :type="activeFilterCount ? 'primary' : 'default'"
                       @click="filterVisible = !filterVisible">
              <el-icon class="mr-1"><Filter /></el-icon>筛选
              <span v-if="activeFilterCount" class="filter-count">{{ activeFilterCount }}</span>
            </el-button>
          </span>
        </template>
        <div ref="filterPanelRef" class="vuln-filter-panel">
          <div class="grid grid-cols-2 gap-x-4 gap-y-3">
            <div>
              <div class="filter-label">状态</div>
              <el-select v-model="query.statuses" placeholder="全部" clearable multiple collapse-tags
                         class="w-full" @change="reload">
                <el-option v-for="(name, code) in meta?.vul_status" :key="code" :label="name" :value="Number(code)" />
              </el-select>
            </div>
            <div>
              <div class="filter-label">等级</div>
              <el-select v-model="query.levels" placeholder="全部" clearable multiple collapse-tags
                         class="w-full" @change="reload">
                <el-option v-for="(name, code) in meta?.vul_level" :key="code" :label="name" :value="Number(code)" />
              </el-select>
            </div>
            <div>
              <div class="filter-label">类型</div>
              <el-select v-model="query.vul_types" placeholder="全部" clearable filterable multiple collapse-tags
                         class="w-full" @change="reload">
                <el-option v-for="(name, code) in meta?.vul_type" :key="code" :label="name" :value="Number(code)" />
              </el-select>
            </div>
            <div>
              <div class="filter-label">系统类型</div>
              <el-select v-model="query.system_types" placeholder="全部" clearable filterable multiple collapse-tags
                         class="w-full" @change="reload">
                <el-option v-for="st in (meta?.system_type ?? [])" :key="st" :label="st" :value="st" />
              </el-select>
            </div>
            <div>
              <div class="filter-label">测试类型</div>
              <el-select v-model="query.test_types" placeholder="全部" clearable filterable multiple collapse-tags
                         class="w-full" @change="reload">
                <el-option v-for="t in testTypes" :key="t" :label="t" :value="t" />
              </el-select>
            </div>
            <div>
              <div class="filter-label">选择资产</div>
              <el-select v-model="query.asset_ids" placeholder="全部" clearable filterable remote multiple collapse-tags
                         :remote-method="searchAssets" :loading="assetLoading" class="w-full" @change="reload">
                <el-option v-for="a in assetOptions" :key="a.id" :label="a.label" :value="a.id" />
              </el-select>
            </div>
            <div>
              <div class="filter-label">归属部门</div>
              <el-select v-model="query.departments" placeholder="全部" clearable filterable multiple collapse-tags
                         class="w-full" @change="reload">
                <el-option v-for="d in departments" :key="d" :label="d" :value="d" />
              </el-select>
            </div>
            <div>
              <div class="filter-label">录入时间</div>
              <el-date-picker v-model="query.dateRange" type="daterange" unlink-panels
                              range-separator="至" start-placeholder="开始" end-placeholder="结束"
                              value-format="YYYY-MM-DD" class="w-full" @change="reload" />
            </div>
            <div>
              <div class="filter-label">SLA 状态</div>
              <el-select v-model="query.sla_state" placeholder="全部" clearable class="w-full" @change="reload">
                <el-option v-for="o in slaStateOpts" :key="o.value" :label="o.label" :value="o.value" />
              </el-select>
            </div>
          </div>
          <div class="flex items-center justify-between mt-3 pt-3" style="border-top:  0.5px solid var(--tl-border)">
            <el-checkbox v-model="query.mine" @change="reload">只看我提交的</el-checkbox>
            <el-button size="small" text type="primary" @click="resetFilters">重置筛选</el-button>
          </div>
        </div>
      </el-popover>
      <template #actions>
        <el-button v-if="auth.hasPerm('vuln:manage') && selected.length" type="danger" class="btn-min" @click="batchRemove">
          <el-icon class="mr-1"><Delete /></el-icon>删除选中 ({{ selected.length }})
        </el-button>
        <el-button :loading="exporting" :disabled="exporting || !total" class="btn-min"
                   @click="exportExcel(filterParams(), sort, selected.map((row) => row.id))">
          <el-icon class="mr-1"><Download /></el-icon>
          {{ selected.length ? `导出选中 (${selected.length})` : '导出 Excel' }}
        </el-button>
        <el-button v-if="auth.hasPerm('vuln:submit')" type="primary" class="btn-min" @click="router.push('/vulns/new')">
          <el-icon class="mr-1"><Plus /></el-icon>提交漏洞
        </el-button>
      </template>
    </FilterToolbar>

    <!-- 统计概览（可折叠，与筛选联动） -->
    <el-collapse v-model="statsOpen" class="tl-collapse mb-3">
      <el-collapse-item name="stats">
        <template #title>
          <span class="tl-collapse-title">
            <span class="tl-collapse-title__main">统计概览</span>
            <span class="tl-collapse-title__sub">（与筛选条件联动实时更新）</span>
          </span>
        </template>
        <div v-loading="statsLoading" class="px-2">
          <!-- 数据卡片：总数 / 4 等级 / 已修复 / 修复率（StatCard v2，色源走 colors.ts） -->
          <div class="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-3 mb-4">
            <StatCard label="漏洞总数" :color="STAT_CARD_COLORS.blue" :value="stats?.total ?? 0" />
            <StatCard v-for="lv in levelCards" :key="lv.code" :label="lv.label" :color="lv.color" :value="levelCount(lv.code)" />
            <StatCard label="已修复" :color="STAT_CARD_COLORS.green" :value="fixedCount" />
            <StatCard label="修复率" :color="STAT_CARD_COLORS.blue" :value="`${fixRate}%`" />
          </div>

          <!-- Excel 风格交叉透视表：行=部门→系统，列=等级×修复状态 -->
          <div class="flex flex-wrap items-center gap-2 mb-2">
            <span class="text-sm font-semibold">漏洞统计透视表</span>
            <span class="text-xs text-gray-400">
              （与上方筛选条件联动；按部门→系统分行，按等级×修复状态分列）
            </span>
            <div class="flex flex-wrap items-center gap-1 ml-auto">
              <span v-if="query.test_types.length" class="ktag">测试类型：{{ query.test_types.join('、') }}</span>
              <span v-if="query.departments.length" class="ktag">部门：{{ query.departments.join('、') }}</span>
              <span v-if="query.levels.length" class="ktag">等级：{{ query.levels.map(l => levelName(l)).join('、') }}</span>
              <span v-if="query.dateRange && query.dateRange.length === 2" class="ktag">
                录入：{{ query.dateRange[0] }} ~ {{ query.dateRange[1] }}
              </span>
            </div>
          </div>
            <div class="max-w-[1300px] mx-auto">
            <el-table :data="pivotTableData" stripe border :max-height="520" :fit="false"
                      :span-method="pivotSpanMethod" show-summary
                      :summary-method="pivotSummaryMethod"
                      class="pivot-table">
              <!-- 行头：部门 / 系统 / 系统类型 -->
              <el-table-column prop="department" label="部门" width="110" fixed />
              <el-table-column prop="asset_name" label="系统" width="130" show-overflow-tooltip />
              <el-table-column prop="system_type" label="系统类型" width="120" show-overflow-tooltip />
              <!-- 合计列 -->
              <el-table-column label="漏洞总数" width="80" align="center">
                <template #default="{ row }"><span class="num font-medium">{{ row.total }}</span></template>
              </el-table-column>
              <el-table-column label="已修复总数" width="90" align="center">
                <template #default="{ row }"><span class="num" :style="{ color: STAT_CARD_COLORS.green }">{{ row.fixed_total }}</span></template>
              </el-table-column>
              <el-table-column label="总修复率" width="80" align="center">
                <template #default="{ row }"><span class="num">{{ row.fix_rate }}%</span></template>
              </el-table-column>
              <!-- 等级 × 修复状态 子列组 -->
              <el-table-column v-for="lv in levelPivotCols" :key="lv.code" :label="lv.label">
                <el-table-column :label="'数量'" width="56" align="center">
                  <template #default="{ row }">
                    <span class="num" :style="{ color: lv.color, fontWeight: row.levels[lv.code]?.count ? 600 : 400 }">
                      {{ row.levels[lv.code]?.count ?? 0 }}
                    </span>
                  </template>
                </el-table-column>
                <el-table-column label="已修复" width="58" align="center">
                  <template #default="{ row }"><span class="num" :style="{ color: STAT_CARD_COLORS.green }">{{ row.levels[lv.code]?.fixed ?? 0 }}</span></template>
                </el-table-column>
                <el-table-column label="未修复" width="58" align="center">
                  <template #default="{ row }"><span class="num" :style="{ color: STAT_CARD_COLORS.red }">{{ row.levels[lv.code]?.unfixed ?? 0 }}</span></template>
                </el-table-column>
              </el-table-column>
              <template #empty>
                <el-empty description="暂无统计数据" :image-size="80" />
              </template>
            </el-table>
            </div>
        </div>
      </el-collapse-item>
    </el-collapse>

    <div v-loading="loading" class="mobile-record-list flex flex-col gap-2 md:hidden">
      <div v-for="row in items" :key="row.id" class="mobile-record-card" @click="router.push(`/vulns/${row.id}`)">
        <div class="flex items-start gap-2">
          <div class="min-w-0 flex-1 font-medium">{{ row.title }}</div>
          <span class="dot-tag shrink-0" :style="levelDotStyle(row.level)">
            <i></i>{{ meta?.vul_level?.[row.level] ?? row.level }}
          </span>
        </div>
        <div class="mobile-record-meta">
          <span class="dot-tag" :style="statusDotStyle(row.status, row.is_retest)">
            <i></i>{{ statusLabel(row.status, row.is_retest, meta?.vul_status) }}
          </span>
          <span>{{ row.department || '-' }}</span>
          <span>{{ fmtDateTime(row.submit_time) }}</span>
        </div>
        <div v-if="row.due_at" class="mobile-record-meta">
          <span>修复时限 {{ fmtDateTime(row.due_at) }}</span>
          <span>{{ slaStateMeta(row.sla_state).label }}</span>
          <span>{{ fmtSlaRemaining(row.sla_remaining_hours) }}</span>
        </div>
        <div class="mobile-record-actions">
          <el-button v-if="row.can_edit" link type="primary" @click.stop="openEditVuln(row)">编辑</el-button>
          <el-popconfirm v-if="canDeleteVuln(row)" title="确认删除该漏洞？删除后不可恢复" width="220" @confirm="removeVuln(row)">
            <template #reference>
              <el-button link type="danger" @click.stop>删除</el-button>
            </template>
          </el-popconfirm>
        </div>
      </div>
      <el-empty v-if="!loading && !items.length" description="暂无漏洞记录" :image-size="64" />
      <TlPagination v-model:page="page" v-model:size="size" :total="total"
                    @page-change="load" @size-change="onSizeChange" />
    </div>

    <!-- 桌面漏洞列表 -->
    <el-card shadow="never" body-style="padding: 0 0 12px" class="hidden md:block">
      <el-table v-loading="loading" :data="items" stripe @row-click="(row: Vuln) => router.push(`/vulns/${row.id}`)"
               class="cursor-pointer" @selection-change="(rows: Vuln[]) => (selected = rows)"
                @sort-change="onSortChange">
        <!-- 勾选同时服务管理员批量删除与所有查看者的选中导出 -->
        <el-table-column type="selection" width="40" />
        <el-table-column type="index" label="序号" width="64" :index="(i: number) => (page - 1) * size + i + 1" />
        <el-table-column prop="title" label="漏洞名称" min-width="240" show-overflow-tooltip sortable="custom" />
        <el-table-column prop="level" label="等级" width="90" sortable="custom">
          <template #default="{ row }">
            <span class="dot-tag" :style="levelDotStyle(row.level)"><i></i>{{ meta?.vul_level?.[row.level] ?? row.level }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="vul_type" label="类型" width="150" sortable="custom">
          <template #default="{ row }"><span class="ktag">{{ meta?.vul_type?.[row.vul_type] ?? '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="100" sortable="custom">
          <template #default="{ row }">
            <span class="dot-tag" :style="statusDotStyle(row.status, row.is_retest)">
              <i></i>{{ statusLabel(row.status, row.is_retest, meta?.vul_status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="漏洞来源" width="130" show-overflow-tooltip>
          <template #default="{ row }">
            <span>{{ sourceLabel(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="关联资产" width="150" show-overflow-tooltip>
          <template #default="{ row }">
            {{ (row.assets ?? []).map((a: { name: string }) => a.name).join('、') || '-' }}
          </template>
        </el-table-column>
        <el-table-column label="归属部门" width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.department || '-' }}</template>
        </el-table-column>
        <el-table-column prop="submit_time" label="提交时间" width="170" sortable="custom">
          <template #default="{ row }"><span class="num">{{ fmtDateTime(row.submit_time) }}</span></template>
        </el-table-column>
        <!-- P1-1 SLA：截止时间与剩余/逾期（与看板、导出、开放 API 同一判定） -->
        <el-table-column label="修复时限" width="200">
          <template #default="{ row }">
            <div v-if="row.due_at" class="flex flex-col gap-0.5">
              <span class="num text-xs">{{ fmtDateTime(row.due_at) }}</span>
              <span class="dot-tag" :style="dotStyle(slaStateMeta(row.sla_state).color)">
                <i></i>
                <span>{{ slaStateMeta(row.sla_state).label }}</span>
                <span class="text-gray-400">{{ fmtSlaRemaining(row.sla_remaining_hours) }}</span>
              </span>
            </div>
            <span v-else class="text-xs text-gray-400">-</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right" class-name="op-col">
          <template #default="{ row }">
            <el-tooltip v-if="!row.can_edit" content="仅已认领该渗透测试工单的账号可编辑该漏洞" placement="top">
              <span>
                <el-button size="small" type="primary" link disabled>编辑</el-button>
              </span>
            </el-tooltip>
            <el-button v-else size="small" type="primary" link @click.stop="openEditVuln(row)">
              编辑
            </el-button>
            <el-popconfirm v-if="canDeleteVuln(row)" title="确认删除该漏洞？删除后不可恢复" width="220"
                           @confirm="removeVuln(row)">
              <template #reference>
                <el-button size="small" type="danger" link @click.stop>删除</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无漏洞记录，点击「提交漏洞」开始录入" :image-size="80" />
        </template>
      </el-table>

      <div class="px-4">
        <TlPagination v-model:page="page" v-model:size="size" :total="total"
                      @page-change="load" @size-change="onSizeChange" />
      </div>
    </el-card>
    <VulnFormDialog v-model:visible="editDialogVisible" :edit-id="editingVulnId" @saved="onEditSaved" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import client from '../api/client'
import FilterToolbar from '../components/FilterToolbar.vue'
import VulnFormDialog from '../components/VulnFormDialog.vue'
import StatCard from '../components/StatCard.vue'
import TlPagination from '../components/TlPagination.vue'
import { useAssetSelect } from '../composables/useAssetSelect'
import { useClickOutside } from '../composables/useClickOutside'
import { useDictOptions } from '../composables/useDictOptions'
import { useListPage } from '../composables/useListPage'
import { useVulnExport } from '../composables/useVulnExport'
import { useAuthStore } from '../stores/auth'
import {
  dotStyle, levelColor, levelDotStyle, levelName, slaStateMeta, slaStateOptions,
  STAT_CARD_COLORS, statusDotStyle, statusLabel,
} from '../utils/colors'
import { fmtDateTime, fmtSlaRemaining } from '../utils/format'
import type { QueryParams, Vuln, VulnForm, VulnPivotRow, VulnStats } from '../types'

const auth = useAuthStore()
const router = useRouter()
const meta = ref<Record<string, Record<number, string>> | null>(null)
const selected = ref<Vuln[]>([])
const query = reactive({
  statuses: [], levels: [], vul_types: [], system_types: [], test_types: [],
  asset_ids: [], departments: [], dateRange: [],
  sla_state: '',
  mine: false,
})
const { items, total, page, size, search, sort, loading, load, onSortChange, onSizeChange } =
  useListPage<Vuln>('/vulns', { extraParams: filterParams })
const { exporting, exportExcel } = useVulnExport()

const slaStateOpts = computed(() => slaStateOptions())
const filterVisible = ref(false)
const filterTriggerRef = ref<HTMLElement>()
const filterPanelRef = ref<HTMLElement>()

// 面板内的下拉与日期浮层会 teleport 到 body；放行这些子浮层，避免点击选项时误关整个筛选面板。
useClickOutside(
  [filterTriggerRef, filterPanelRef],
  filterVisible,
  () => { filterVisible.value = false },
  { ignoreSelectors: ['.el-popper'] },
)

// 已启用的筛选维度数（用于「筛选」按钮徽标）
const activeFilterCount = computed(() => {
  let n = 0
  if (query.statuses.length) n++
  if (query.levels.length) n++
  if (query.vul_types.length) n++
  if (query.system_types.length) n++
  if (query.test_types.length) n++
  if (query.asset_ids.length) n++
  if (query.departments.length) n++
  if (query.dateRange && query.dateRange.length === 2) n++
  if (query.sla_state) n++
  if (query.mine) n++
  return n
})

// 一键清空所有筛选条件（保留搜索关键字与分页状态）
function resetFilters() {
  query.statuses = []
  query.levels = []
  query.vul_types = []
  query.system_types = []
  query.test_types = []
  query.asset_ids = []
  query.departments = []
  query.dateRange = []
  query.sla_state = ''
  query.mine = false
  reload()
}

// ---------- 筛选数据源：测试类型 / 部门 / 资产远程搜索（composables） ----------
const { testTypes, departments, loadTestTypes, loadDepartments } = useDictOptions()
const { assetOptions, assetLoading, assetCache, assetLabel, searchAssets: searchAssetsRaw } = useAssetSelect()

// 资产下拉：远程搜索，并把已选资产合并进选项（保证多选回显）
function searchAssets(keyword = '') {
  return searchAssetsRaw(keyword, query.asset_ids)
}

// ---------- 统计概览（顶部 7 张数据卡片） ----------
// 默认闭合（与渗透测试工单/漏扫基线工单的统计概览一致），用户可手动展开
const statsOpen = ref<string[]>([])

const stats = ref<VulnStats | null>(null)
const statsLoading = ref(false)
const levelCards = [
  { code: 10, label: '严重', color: levelColor(10) },
  { code: 20, label: '高危', color: levelColor(20) },
  { code: 30, label: '中危', color: levelColor(30) },
  { code: 40, label: '低危', color: levelColor(40) },
]
// 漏洞来源展示：关联渗透测试工单 → 恒为「渗透测试工单」；否则取可选来源值（未选择显示 -）
const sourceLabel = (row: Vuln) =>
  row.testing_plan_id ? '渗透测试工单' : (meta.value?.vul_source?.[row.source ?? 0] ?? '-')

const levelCount = (code: number) => stats.value?.by_level?.find((x) => x.level === code)?.count ?? 0
const fixedCount = computed(() => stats.value?.by_fix_status?.find((x) => x.key === 'fixed')?.count ?? 0)
const fixRate = computed(() => {
  const t = stats.value?.total ?? 0
  return t ? Math.round((fixedCount.value / t) * 1000) / 10 : 0
})

// 多选字段统一走逗号分隔字符串下发（与后端 _parse_*_list 对齐）
function filterParams(): QueryParams {
  const p: QueryParams = {
    search: search.value || undefined,
    mine: query.mine,
  }
  if (query.statuses.length) p.statuses = query.statuses.join(',')
  if (query.levels.length) p.levels = query.levels.join(',')
  if (query.vul_types.length) p.vul_types = query.vul_types.join(',')
  if (query.system_types.length) p.system_types = query.system_types.join(',')
  if (query.test_types.length) p.test_types = query.test_types.join(',')
  if (query.departments.length) p.departments = query.departments.join(',')
  if (query.asset_ids.length) p.asset_ids = query.asset_ids.join(',')
  if (query.dateRange && query.dateRange.length === 2) {
    p.submit_time_from = query.dateRange[0]
    p.submit_time_to = query.dateRange[1]
  }
  if (query.sla_state) p.sla_state = query.sla_state
  return p
}

async function loadStats() {
  statsLoading.value = true
  try {
    const { data } = await client.get<VulnStats>('/vulns/stats', { params: filterParams() })
    stats.value = data
  } finally {
    statsLoading.value = false
  }
}

// ---------- Excel 风格交叉透视表 ----------
const levelPivotCols = [
  { code: 10, label: '严重漏洞', color: levelColor(10) },
  { code: 20, label: '高危漏洞', color: levelColor(20) },
  { code: 30, label: '中危漏洞', color: levelColor(30) },
  { code: 40, label: '低危漏洞', color: levelColor(40) },
]

const pivotTableData = computed(() => stats.value?.pivot?.rows ?? [])

// 「部门」列合并：同一部门的连续行合并
const pivotDeptSpans = computed(() => {
  const spans: Record<number, number> = {}
  const rows = pivotTableData.value
  let i = 0
  while (i < rows.length) {
    let j = i + 1
    while (j < rows.length && rows[j].department === rows[i].department) j++
    spans[i] = j - i
    i = j
  }
  return spans
})

function pivotSpanMethod({ row, rowIndex, columnIndex }: { row?: VulnPivotRow | null; rowIndex: number; columnIndex: number }) {
  // 仅对第0列（部门）做合并
  if (columnIndex !== 0) return
  // 合计行（row 为 undefined 或超出数据行）不参与合并，避免隐藏「合计」文本
  if (!row || rowIndex >= pivotTableData.value.length) return
  const rowspan = pivotDeptSpans.value[rowIndex]
  return rowspan ? { rowspan, colspan: 1 } : { rowspan: 0, colspan: 0 }
}

// 合计行自定义方法（show-summary 触发）
function pivotSummaryMethod({ columns }: { columns: unknown[]; data: VulnPivotRow[] }) {
  const t = stats.value?.pivot?.totals
  if (!t) return []
  const sums: (string | number)[] = ['合计', '', '', t.total, t.fixed_total, `${t.fix_rate}%`]
  for (const lv of levelPivotCols) {
    const L = t.levels[lv.code]
    sums.push(L.count, L.fixed, L.unfixed)
  }
  // 补齐列数（el-table 可能传入比定义多的内部列）
  while (sums.length < columns.length) sums.push('')
  return sums
}

// ---------- 列表加载（骨架走 useListPage，reload 联动统计概览） ----------
async function reload() {
  await Promise.all([load(1), loadStats()])
}

async function batchRemove() {
  const ids = selected.value.map((v) => v.id)
  await ElMessageBox.confirm(`确认删除选中的 ${ids.length} 个漏洞？删除后不可恢复`, '批量删除', {
    type: 'warning', confirmButtonText: '删除', confirmButtonClass: 'el-button--danger',
  })
  await client.post('/vulns/batch-delete', { ids })
  ElMessage.success(`已删除 ${ids.length} 个漏洞`)
  // 当前页被删空时回退一页
  const remainPages = Math.max(1, Math.ceil((total.value - ids.length) / size.value))
  await reload()
  await load(Math.min(page.value, remainPages))
}

// ---------- 行内编辑 / 删除 ----------
// 删除按钮可见性：与后端单删口径逐条对齐（漏洞管理员可删任意漏洞；其余须为提交人本人，
// 与后端 `_check_vul_delete_access` 的「未关联工单：提交人；关联工单：认领者」一致——
// 认领者不在此列的原因是无法从列表行数据判定工单认领关系，认领者可在工单流程抽屉删除）
function canDeleteVuln(row: Vuln) {
  return auth.hasPerm('vuln:manage') || row.submitter_id === auth.user?.id
}

async function removeVuln(row: Vuln) {
  await client.delete(`/vulns/${row.id}`)
  ElMessage.success('漏洞已删除')
  // 当前页被删空时回退一页（与批量删除同口径）
  const remainPages = Math.max(1, Math.ceil((total.value - 1) / size.value))
  await reload()
  await load(Math.min(page.value, remainPages))
}

const editDialogVisible = ref(false)
const editingVulnId = ref<number | null>(null)

function openEditVuln(row: Vuln) {
  editingVulnId.value = row.id
  editDialogVisible.value = true
}

async function onEditSaved(_vulns: VulnForm[]) {
  editDialogVisible.value = false
  await reload()
}

onMounted(async () => {
  meta.value = await auth.fetchMeta()
  await Promise.all([reload(), loadTestTypes(), loadDepartments(), searchAssets()])
})
</script>

<style scoped>
.mobile-record-list {
  width: 100%;
}
.mobile-record-card {
  padding: 14px;
  border: 0.5px solid var(--tl-border);
  border-radius: 8px;
  background: var(--tl-surface);
}
.mobile-record-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin-top: 8px;
  color: var(--tl-text-2);
  font-size: 12px;
}
.mobile-record-actions {
  display: flex;
  justify-content: flex-end;
  gap: 4px;
  margin-top: 8px;
}
/* 筛选弹窗：字段小标签（统计卡/勾选卡/折叠标题样式已上提 style.css 全局共用） */
.filter-label {
  font-size: 12px;
  color: var(--tl-text-3);
  margin-bottom: 4px;
}
/* 录入时间（daterange）在 Element Plus 中默认固定 350px（由 --el-date-editor-width 变量驱动），
   与其他下拉框（w-full 撑满列宽）宽度不一致；覆盖变量使其同宽。
   项目关闭了 Tailwind preflight，日期框保持浏览器默认 content-box，左右 10px 内边距会
   在 width:100% 之外再撑出 20px 溢出面板，必须显式回归 border-box */
.vuln-filter-panel :deep(.el-date-editor--daterange) {
  --el-date-editor-width: 100%;
  box-sizing: border-box;
  width: 100%;
}
</style>
