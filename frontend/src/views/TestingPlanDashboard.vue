<template>
  <div class="plan-dashboard">
    <FilterToolbar>
      <el-date-picker
        v-model="dateRange"
        type="daterange"
        value-format="YYYY-MM-DD"
        class="!w-64 !grow-0 dashboard-date-range"
        start-placeholder="开始日期"
        end-placeholder="结束日期"
        @change="onFilterChange"
      />
      <el-select
        v-model="department"
        data-test="department-filter"
        filterable
        clearable
        placeholder="全部部门"
        class="!w-40"
        @change="onFilterChange"
      >
        <el-option v-for="item in filterOptions.departments" :key="item" :label="item" :value="item" />
      </el-select>
      <el-select
        v-model="testType"
        data-test="test-type-filter"
        filterable
        clearable
        placeholder="全部类型"
        class="!w-40"
        @change="onFilterChange"
      >
        <el-option v-for="item in filterOptions.test_types" :key="item" :label="item" :value="item" />
      </el-select>
      <el-select
        v-model="kind"
        data-test="kind-filter"
        class="!w-36"
        @change="onFilterChange"
      >
        <el-option label="全部工单" value="all" />
        <el-option label="仅渗透测试" value="only" />
        <el-option label="含联动漏扫" value="linked" />
      </el-select>
      <el-button v-if="hasActiveFilters" link type="primary" data-test="reset-filters" @click="resetFilters">
        重置筛选
      </el-button>
      <template #actions>
        <el-button data-test="export-data" :disabled="!hasAnyData" @click="exportCurrentData">
          <el-icon class="mr-1"><Download /></el-icon>导出当前数据
        </el-button>
      </template>
    </FilterToolbar>

    <div v-loading="loading" class="board-content">
      <section class="stats-grid" aria-label="工单核心指标">
        <StatCard
          label="工单总数"
          :value="data?.total ?? 0"
          :color="STAT_CARD_COLORS.green"
          icon-bg="var(--jade-a3)"
        >
          <template #icon><el-icon><Tickets /></el-icon></template>
          <template #meta>{{ totalNote }}</template>
        </StatCard>
        <StatCard
          :label="meanLabel"
          :value="meanValue"
          :color="STAT_CARD_COLORS.blue"
          icon-bg="var(--sky-a3)"
        >
          <template #icon><el-icon><Histogram /></el-icon></template>
          <template #meta>{{ meanNote }}</template>
        </StatCard>
        <StatCard
          :label="peakLabel"
          :value="peakValue"
          :color="STAT_CARD_COLORS.orange"
          icon-bg="var(--amber-a3)"
        >
          <template #icon><el-icon><TrendCharts /></el-icon></template>
          <template #meta>{{ peakNote }}</template>
        </StatCard>
        <StatCard
          label="近 30 天"
          :value="recentValue"
          :color="STAT_CARD_COLORS.violet"
          icon-bg="var(--violet-a3)"
        >
          <template #icon><el-icon><Clock /></el-icon></template>
          <template #meta>{{ recentNote }}</template>
        </StatCard>
      </section>

      <section class="panel trend-panel" aria-labelledby="plan-trend-title">
        <div class="panel-head trend-head">
          <div class="panel-title">
            <h2 id="plan-trend-title">工单提交趋势</h2>
            <span class="muted">按工单提起时间</span>
          </div>
          <div class="trend-controls">
            <div class="segmented" role="group" aria-label="时间粒度">
              <button
                v-for="item in GRANULARITY_OPTIONS"
                :key="item.value"
                type="button"
                :data-test="`granularity-${item.value}`"
                :class="{ active: granularity === item.value }"
                :aria-pressed="granularity === item.value"
                @click="setGranularity(item.value)"
              >
                {{ item.label }}
              </button>
            </div>
            <el-select
              v-model="dimension"
              data-test="dimension-select"
              class="control-select"
              aria-label="堆叠维度"
              @change="onDimensionChange"
            >
              <el-option label="按测试类型" value="test_type" />
              <el-option label="按所属部门" value="department" />
            </el-select>
            <el-select
              v-model="calc"
              data-test="calc-select"
              class="control-select"
              aria-label="趋势口径"
              @change="onCalcChange"
            >
              <el-option label="实际数量" value="actual" />
              <el-option label="分布平滑" value="smooth" />
            </el-select>
            <div class="segmented" role="group" aria-label="图表形式">
              <button
                v-for="item in DISPLAY_OPTIONS"
                :key="item.value"
                type="button"
                :data-test="`display-${item.value}`"
                :title="item.title"
                :aria-label="item.title"
                :class="{ active: display === item.value }"
                :aria-pressed="display === item.value"
                @click="setDisplay(item.value)"
              >
                {{ item.label }}
              </button>
            </div>
          </div>
        </div>

        <div class="chart-toolbar">
          <div v-if="data?.series.length" class="legend" aria-label="图例">
            <button
              v-for="(item, index) in data.series"
              :key="item.name"
              type="button"
              data-test="legend-chip"
              class="legend-chip"
              :class="{ off: isSeriesHidden(item.name) }"
              :title="`点击隐藏或显示${item.name}`"
              :aria-pressed="!isSeriesHidden(item.name)"
              @click="toggleSeries(item.name)"
            >
              <i class="dot" :style="{ '--dot-color': seriesColor(index, item.is_other) }"></i>
              <span>{{ item.name }}</span>
              <em>{{ fmtCount(item.total, 'actual') }}</em>
            </button>
          </div>
          <div class="chart-note">{{ chartNote }}</div>
        </div>

        <div class="chart-wrap">
          <div v-show="hasAnyData" ref="chartRef" class="chart-canvas" aria-label="工单提交趋势图"></div>
          <div v-if="!loading && !errorMessage && data && !hasAnyData" class="chart-state">
            <el-empty description="当前筛选下暂无工单" :image-size="72">
              <el-button data-test="empty-reset" @click="resetFilters">重置筛选</el-button>
            </el-empty>
          </div>
          <div v-if="errorMessage" class="chart-state">
            <el-empty :description="errorMessage" :image-size="72">
              <el-button type="primary" data-test="retry-button" @click="loadDashboard">重试</el-button>
            </el-empty>
          </div>
        </div>

        <div class="trend-footer">
          <div class="insight">
            <span class="tl-tag insight-tag">{{ insightTag }}</span>
            <div class="insight-copy">
              <template v-for="(segment, index) in insightSegments" :key="index">
                <strong v-if="segment.strong">{{ segment.text }}</strong>
                <span v-else>{{ segment.text }}</span>
              </template>
            </div>
          </div>
          <div class="meta-line">{{ metaText }}</div>
        </div>
      </section>

      <div class="grid-secondary">
        <section class="panel composition-panel" aria-labelledby="plan-composition-title">
          <div class="panel-head">
            <div class="panel-title">
              <h2 id="plan-composition-title">提交构成</h2>
              <span class="muted">{{ compositionSubtitle }}</span>
            </div>
          </div>
          <div class="panel-body">
            <div v-if="data?.series.length" class="bar-list">
              <button
                v-for="(item, index) in data.series"
                :key="item.name"
                type="button"
                class="bar-row"
                :class="{ static: item.is_other, selected: compositionSelected(item) }"
                :data-test="item.is_other ? undefined : 'composition-row'"
                :data-name="item.is_other ? undefined : item.name"
                :disabled="item.is_other"
                :title="item.is_other ? '其余分类合计' : `${compositionSelected(item) ? '取消筛选' : '筛选'} ${item.name}`"
                :aria-pressed="item.is_other ? undefined : compositionSelected(item)"
                @click="toggleCompositionFilter(item)"
              >
                <span class="bar-label">{{ item.name }}</span>
                <span class="bar-track">
                  <i
                    class="bar-fill"
                    :style="{
                      width: `${compositionWidth(item.total)}%`,
                      background: seriesColor(index, item.is_other),
                    }"
                  ></i>
                </span>
                <span class="bar-value">
                  <b class="num">{{ fmtCount(item.total, 'actual') }}</b>
                  <span class="bar-share">{{ compositionShare(item.total) }}%</span>
                </span>
              </button>
            </div>
            <el-empty v-else description="暂无构成数据" :image-size="60" />
          </div>
        </section>

        <section class="panel structure-panel" aria-labelledby="plan-structure-title">
          <div class="panel-head">
            <div class="panel-title">
              <h2 id="plan-structure-title">提交结构与数据质量</h2>
              <span class="muted">当前筛选</span>
            </div>
          </div>
          <div class="panel-body">
            <div class="structure-bar" aria-label="联动漏扫占比">
              <i
                :style="{
                  width: structure.total ? `${structureOnlyPct}%` : '100%',
                  background: structure.total ? solidColor('jade') : 'var(--slate-a4)',
                }"
              ></i>
              <i
                v-if="structure.total"
                :style="{ width: `${structureLinkedPct}%`, background: solidColor('sky') }"
              ></i>
            </div>
            <div class="structure-legend">
              <span>
                <i class="dot" :style="{ '--dot-color': solidColor('jade') }"></i>
                仅渗透测试 <b class="num">{{ structure.only }}</b>
              </span>
              <span>
                <i class="dot" :style="{ '--dot-color': solidColor('sky') }"></i>
                含联动漏扫 <b class="num">{{ structure.linked }}</b>
              </span>
            </div>
            <div class="metric-list">
              <div><span>工单总数</span><b class="num">{{ structure.total }}</b></div>
              <div><span>联动漏扫同单</span><b class="num">{{ structure.linked }}</b></div>
              <div>
                <span>测试类型未填写</span>
                <b class="num" :class="{ warn: structure.missing > 0 }">{{ structure.missing }}</b>
              </div>
              <div>
                <span>测试类型覆盖率</span>
                <b class="num" :class="{ warn: structure.coverage !== null && structure.coverage < 90 }">
                  {{ structure.coverage === null ? '-' : `${structure.coverage.toFixed(1)}%` }}
                </b>
              </div>
            </div>
            <p class="scope-note">仅统计渗透测试工单；联动漏扫同单不重复计数，纯漏扫与基线工单不纳入。</p>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { Clock, Download, Histogram, Tickets, TrendCharts } from '@element-plus/icons-vue'
import client from '../api/client'
import FilterToolbar from '../components/FilterToolbar.vue'
import StatCard from '../components/StatCard.vue'
import { useThemeStore } from '../stores/theme'
import { areaGradient, chartColorFor, chartNeutral, chartPalette, chartThemeName } from '../utils/chartTheme'
import { solidColor, STAT_CARD_COLORS } from '../utils/colors'
import { saveBlob } from '../utils/download'
import { fmtDate, fmtDateRange, fmtDateTime, fmtMonthDay } from '../utils/format'
import type {
  ApiErrorShape,
  PlanDashboard,
  PlanDashboardBucket,
  PlanDashboardCalc,
  PlanDashboardDimension,
  PlanDashboardDisplay,
  PlanDashboardGranularity,
  PlanDashboardKind,
  PlanDashboardSeries,
  QueryParams,
  TestingPlanFilterOptions,
} from '../types'

interface InsightSegment {
  text: string
  strong?: boolean
}

const GRANULARITY_OPTIONS: ReadonlyArray<{ value: PlanDashboardGranularity; label: string }> = [
  { value: 'month', label: '月' },
  { value: 'week', label: '周' },
  { value: 'day', label: '日' },
]
const GRANULARITIES: readonly PlanDashboardGranularity[] = ['month', 'week', 'day']
const DIMENSIONS: readonly PlanDashboardDimension[] = ['test_type', 'department']
const KINDS: readonly PlanDashboardKind[] = ['all', 'only', 'linked']
const CALCS: readonly PlanDashboardCalc[] = ['actual', 'smooth']
const DISPLAYS: readonly PlanDashboardDisplay[] = ['bar', 'area', 'area-unstacked']
// 图表形式：面积图两种口径共用一个入口，区别在系列是否堆叠
const DISPLAY_OPTIONS: ReadonlyArray<{
  value: PlanDashboardDisplay
  label: string
  title: string
}> = [
  { value: 'bar', label: '柱状', title: '堆叠柱状图' },
  { value: 'area', label: '堆叠面积', title: '堆叠面积图' },
  { value: 'area-unstacked', label: '面积', title: '面积图（各系列独立从 0 开始，不堆叠）' },
]

const route = useRoute()
const router = useRouter()
const theme = useThemeStore()

function queryText(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function pickAllowed<T extends string>(value: string, allowed: readonly T[], fallback: T): T {
  return (allowed as readonly string[]).includes(value) ? value as T : fallback
}

function isIsoDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const [year, month, day] = value.split('-').map(Number)
  const parsed = new Date(year, month - 1, day)
  return parsed.getFullYear() === year && parsed.getMonth() === month - 1 && parsed.getDate() === day
}

function initialDateRange(): [string, string] | null {
  const from = queryText(route.query.from)
  const to = queryText(route.query.to)
  if (!isIsoDate(from) || !isIsoDate(to)) return null
  return from <= to ? [from, to] : [to, from]
}

const filterOptions = ref<TestingPlanFilterOptions>({
  system_names: [],
  test_types: [],
  departments: [],
  testers: [],
})
const dateRange = ref<[string, string] | null>(initialDateRange())
const department = ref(queryText(route.query.department))
const testType = ref(queryText(route.query.test_type))
const kind = ref<PlanDashboardKind>(pickAllowed(queryText(route.query.kind), KINDS, 'all'))
const granularity = ref<PlanDashboardGranularity>(
  pickAllowed(queryText(route.query.granularity), GRANULARITIES, 'month'),
)
const dimension = ref<PlanDashboardDimension>(
  pickAllowed(queryText(route.query.dimension), DIMENSIONS, 'test_type'),
)
const calc = ref<PlanDashboardCalc>(pickAllowed(queryText(route.query.calc), CALCS, 'actual'))
const display = ref<PlanDashboardDisplay>(pickAllowed(queryText(route.query.display), DISPLAYS, 'bar'))

const data = ref<PlanDashboard | null>(null)
const monthlyData = ref<PlanDashboard | null>(null)
const snapshotAt = ref('')
const loading = ref(false)
const errorMessage = ref('')
const hiddenSeries = ref<string[]>([])
const chartRef = ref<HTMLElement>()
const chart = shallowRef<echarts.ECharts | null>(null)

const hasActiveFilters = computed(() => (
  dateRange.value !== null
  || department.value !== ''
  || testType.value !== ''
  || kind.value !== 'all'
))
const hasAnyData = computed(() => (
  data.value !== null && data.value.total > 0 && data.value.buckets.length > 0
))
const periodLabel = computed(() => (
  granularity.value === 'month' ? '月' : granularity.value === 'week' ? '周' : '日'
))
const totalNote = computed(() => (hasActiveFilters.value ? '当前筛选' : '区间内全部工单'))
const meanLabel = computed(() => `完整${periodLabel.value}均`)
const meanValue = computed(() => (
  data.value?.mean === null || data.value?.mean === undefined ? '-' : fmtAvg(data.value.mean)
))
const meanNote = computed(() => (
  data.value?.complete_periods
    ? `${data.value.complete_periods} 个完整${periodLabel.value}`
    : '完整期不足'
))
const peakLabel = computed(() => `峰值${periodLabel.value}`)
const peakValue = computed(() => (
  data.value?.peak_total === null || data.value?.peak_total === undefined
    ? '-'
    : `${fmtCount(data.value.peak_total, calc.value)} 单`
))
const peakNote = computed(() => {
  if (!data.value?.peak_label) return '暂无数据'
  return data.value.peak_label + (data.value.complete_periods ? '' : ' 不完整')
})
const recentValue = computed(() => `${data.value?.recent_30d ?? 0} 单`)
const recentNote = computed(() => (
  data.value && data.value.total > 0 ? `截至 ${fmtMonthDay(data.value.range_to)}` : '当前筛选'
))
const compositionSubtitle = computed(() => (
  dimension.value === 'test_type' ? '按测试类型' : '按所属部门'
))
const compositionMax = computed(() => Math.max(
  1,
  ...(data.value?.series ?? []).map((item) => item.total),
))
const structure = computed(() => {
  const total = data.value?.total ?? 0
  const linked = data.value?.linked_nonpen ?? 0
  const missing = data.value?.missing_test_type ?? 0
  return {
    total,
    linked,
    only: data.value?.only_penetration ?? total - linked,
    missing,
    coverage: total > 0 ? ((total - missing) / total) * 100 : null,
  }
})
const structureOnlyPct = computed(() => (
  structure.value.total ? (structure.value.only / structure.value.total) * 100 : 0
))
const structureLinkedPct = computed(() => (
  structure.value.total ? (structure.value.linked / structure.value.total) * 100 : 0
))
const insightTag = computed(() => (calc.value === 'smooth' ? '月度判读 分布' : '月度判读'))
const insightData = computed(() => (
  granularity.value === 'month' ? data.value : monthlyData.value
))
const insightSegments = computed<InsightSegment[]>(() => buildInsightSegments(
  insightData.value, calc.value,
))
const chartNote = computed(() => {
  const parts: string[] = []
  if (calc.value === 'smooth') parts.push('分布平滑：每单按 σ=7 天正态分布摊开，总量守恒')
  else if (granularity.value === 'day') parts.push('按日原始计数')
  else parts.push('按原始工单数统计')
  if (display.value === 'area-unstacked') parts.push('面积图：各类型独立从 0 开始（不堆叠）')
  if (data.value?.buckets.some((bucket) => bucket.partial)) parts.push('* 为不完整期')
  return parts.join('；')
})
const metaText = computed(() => {
  const current = data.value
  if (!current) return errorMessage.value ? '看板数据加载失败。' : ''
  const parts: string[] = []
  if (calc.value === 'smooth') parts.push('分布平滑：每单按 σ=7 天正态分布摊开，总量守恒')
  parts.push('数据源：在线接口')
  if (snapshotAt.value) parts.push(`快照 ${fmtDateTime(snapshotAt.value)}`)
  if (current.range_from && current.range_to) {
    parts.push(`覆盖区间 ${fmtDate(current.range_from)} 至 ${fmtDate(current.range_to)}`)
  }
  parts.push(`渗透工单 ${current.total} 个`)
  parts.push(`剔除纯漏扫/基线 ${current.excluded_nonpen} 个`)
  parts.push(`跳过 ${current.skipped} 条（缺提起时间）`)
  if (hasActiveFilters.value && dateRange.value?.length === 2) {
    parts.push(`当前筛选 ${fmtDate(dateRange.value[0])} 至 ${fmtDate(dateRange.value[1])}`)
  }
  return parts.join('；')
})

function fmtCount(value: number, mode: PlanDashboardCalc): string {
  if (mode !== 'smooth') return String(Math.round(value))
  if (Math.abs(value - Math.round(value)) < 0.005) return String(Math.round(value))
  const text = value >= 10 ? value.toFixed(1) : value.toFixed(2)
  return text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
}

function fmtAvg(value: number): string {
  if (Math.abs(value - Math.round(value)) < 0.05) return String(Math.round(value))
  return value.toFixed(1)
}

function fmtBand(value: number): string {
  const text = value >= 10 ? value.toFixed(1) : value.toFixed(2)
  return text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
}

function niceStep(raw: number): number {
  if (!Number.isFinite(raw) || raw <= 0) return 1
  const exponent = Math.floor(Math.log10(raw))
  const base = 10 ** exponent
  const factor = raw / base
  const nice = factor <= 1 ? 1 : factor <= 2.5 ? 2 : factor <= 5 ? 5 : 10
  return nice * base
}

function avg(values: number[]): number {
  if (!values.length) return 0
  return values.reduce((sum, value) => sum + value, 0) / values.length
}

function buildInsightSegments(current: PlanDashboard | null, mode: PlanDashboardCalc): InsightSegment[] {
  if (!current || current.total === 0) return [{ text: '当前筛选下暂无工单。' }]
  if (current.complete_periods < 3) {
    return [{ text: '完整月份不足 3 个，暂不做趋势判定。' }]
  }
  const complete = current.buckets.filter((bucket) => !bucket.partial)
  const mean = current.mean ?? 0
  const high = current.baseline_high ?? mean
  const sigma = Math.max(0, (high - mean) / 2)
  const peakTotal = current.peak_total ?? 0
  const peakLabel = current.peak_label ?? '-'
  const z = sigma > 0 ? (peakTotal - mean) / sigma : 0
  const peak: InsightSegment[] = [{ text: '峰值出现在 ' }, { text: peakLabel, strong: true }]
  if (z > 2) {
    peak.push({ text: `（${fmtCount(peakTotal, mode)} 单），超出常态上限 ${fmtBand(high)} 单，属单月异常尖峰` })
  } else if (z > 1) {
    peak.push({ text: `（${fmtCount(peakTotal, mode)} 单），略高于均值但未突破常态上限 ${fmtBand(high)} 单` })
  } else {
    peak.push({ text: `（${fmtCount(peakTotal, mode)} 单），未触及常态上限 ${fmtBand(high)} 单，未见单月异常` })
  }
  const take = Math.min(3, complete.length)
  const front = avg(complete.slice(0, take).map((bucket) => bucket.total))
  const back = avg(complete.slice(-take).map((bucket) => bucket.total))
  let trend: string
  if (!front && !back) {
    trend = '前段与近段均无提交，暂无明显趋势'
  } else if (!front) {
    trend = `前段无提交，近段 ${fmtCount(back, mode)} 单/月，新增提交主要出现在近段`
  } else {
    const pct = ((back - front) / front) * 100
    if (Math.abs(pct) < 12) {
      trend = `前段（${fmtCount(front, mode)} 单/月）与近段（${fmtCount(back, mode)} 单/月）基本持平，整体处于稳定水平`
    } else {
      trend = `前段 ${fmtCount(front, mode)} 单/月，近段 ${fmtCount(back, mode)} 单/月，`
        + `${pct > 0 ? '上升' : '下降'} ${Math.abs(pct).toFixed(0)}%`
        + (Math.abs(pct) >= 25
          ? '，更像需求节奏的趋势性变化，而非单期偶发'
          : '，幅度中等，建议结合专项活动、工单积压等因素判断')
    }
  }
  return [...peak, { text: `；${trend}。` }]
}

function apiParams(): QueryParams {
  const params: QueryParams = {
    granularity: granularity.value,
    dimension: dimension.value,
    kind: kind.value,
    calc: calc.value,
  }
  if (dateRange.value?.length === 2) {
    params.date_from = dateRange.value[0]
    params.date_to = dateRange.value[1]
  }
  if (department.value) params.department = department.value
  if (testType.value) params.test_type = testType.value
  return params
}

function syncUrl() {
  const query: Record<string, string> = {
    kind: kind.value,
    granularity: granularity.value,
    dimension: dimension.value,
    calc: calc.value,
    display: display.value,
  }
  if (dateRange.value?.length === 2) {
    query.from = dateRange.value[0]
    query.to = dateRange.value[1]
  }
  if (department.value) query.department = department.value
  if (testType.value) query.test_type = testType.value
  void router.replace({ query }).catch(() => undefined)
}

function errorText(error: unknown): string {
  const shape = error as ApiErrorShape
  const detail = shape?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (typeof shape?.message === 'string' && shape.message) return shape.message
  return '看板数据加载失败，请稍后重试'
}

async function loadDashboard() {
  loading.value = true
  errorMessage.value = ''
  const params = apiParams()
  try {
    const optionsRequest = client.get<TestingPlanFilterOptions>('/testing-plans/filter-options', {
      meta: { skipErrorPage: true },
    }).catch(() => null)
    const dashboardRequest = client.get<PlanDashboard>('/testing-plans/dashboard', {
      params,
      meta: { skipErrorPage: true },
    })
    const monthlyRequest = granularity.value === 'month'
      ? Promise.resolve(null)
      : client.get<PlanDashboard>('/testing-plans/dashboard', {
        params: { ...params, granularity: 'month' },
        meta: { skipErrorPage: true },
      }).catch(() => null)
    const [optionsResp, dashboardResp, monthlyResp] = await Promise.all([
      optionsRequest,
      dashboardRequest,
      monthlyRequest,
    ])
    if (optionsResp?.data) filterOptions.value = optionsResp.data
    data.value = dashboardResp.data
    monthlyData.value = granularity.value === 'month'
      ? dashboardResp.data
      : (monthlyResp?.data ?? null)
    snapshotAt.value = new Date().toISOString()
    await nextTick()
    renderChart()
  } catch (error) {
    data.value = null
    monthlyData.value = null
    disposeChart()
    errorMessage.value = errorText(error)
  } finally {
    loading.value = false
  }
}

function onFilterChange() {
  hiddenSeries.value = []
  syncUrl()
  void loadDashboard()
}

function setGranularity(value: PlanDashboardGranularity) {
  if (granularity.value === value) return
  granularity.value = value
  hiddenSeries.value = []
  syncUrl()
  void loadDashboard()
}

function onDimensionChange() {
  hiddenSeries.value = []
  syncUrl()
  void loadDashboard()
}

function onCalcChange() {
  hiddenSeries.value = []
  syncUrl()
  void loadDashboard()
}

function setDisplay(value: PlanDashboardDisplay) {
  if (display.value === value) return
  display.value = value
  syncUrl()
  renderChart()
}

function resetFilters() {
  dateRange.value = null
  department.value = ''
  testType.value = ''
  kind.value = 'all'
  hiddenSeries.value = []
  syncUrl()
  void loadDashboard()
}

function isSeriesHidden(name: string): boolean {
  return hiddenSeries.value.includes(name)
}

function toggleSeries(name: string) {
  const next = new Set(hiddenSeries.value)
  if (next.has(name)) next.delete(name)
  else next.add(name)
  const visible = (data.value?.series ?? []).filter((item) => !next.has(item.name))
  hiddenSeries.value = visible.length ? [...next] : []
  renderChart()
}

function compositionSelected(item: PlanDashboardSeries): boolean {
  if (item.is_other) return false
  return dimension.value === 'test_type'
    ? testType.value === item.name
    : department.value === item.name
}

function toggleCompositionFilter(item: PlanDashboardSeries) {
  if (item.is_other) return
  if (dimension.value === 'test_type') {
    testType.value = testType.value === item.name ? '' : item.name
  } else {
    department.value = department.value === item.name ? '' : item.name
  }
  hiddenSeries.value = []
  syncUrl()
  void loadDashboard()
}

function compositionWidth(total: number): number {
  return (total / compositionMax.value) * 100
}

function compositionShare(total: number): string {
  const all = data.value?.total ?? 0
  return all ? ((total / all) * 100).toFixed(1) : '0.0'
}

function seriesColor(index: number, isOther: boolean): string {
  if (isOther) return chartColorFor('sage', theme.dark)
  const palette = chartPalette(theme.dark)
  return palette[index % palette.length]
}

function bucketFullLabel(bucket: PlanDashboardBucket): string {
  if (granularity.value === 'month') return bucket.label
  if (granularity.value === 'week') return fmtDateRange(bucket.start, bucket.end)
  return fmtDate(bucket.start)
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (char) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[char] ?? char))
}

function tooltipDataIndex(params: unknown): number {
  const list = Array.isArray(params) ? params : [params]
  const first = list[0] as { dataIndex?: unknown } | undefined
  return typeof first?.dataIndex === 'number' ? first.dataIndex : 0
}

function tooltipBaselineHtml(bucket: PlanDashboardBucket, current: PlanDashboard): string {
  const bandVisible = !(granularity.value === 'day' && calc.value === 'actual')
  if (!bandVisible) return ''
  if (bucket.partial) return '<div class="pd-tt-sub">区间不完整，不参与基线计算</div>'
  if (current.mean === null || current.baseline_low === null || current.baseline_high === null) return ''
  const status = bucket.total > current.baseline_high
    ? ['hi', '高于常态上限']
    : bucket.total < current.baseline_low
      ? ['lo', '低于常态下限']
      : ['ok', '常态波动内']
  return `<div class="pd-tt-sub">常态 ${fmtBand(current.baseline_low)} ~ ${fmtBand(current.baseline_high)}`
    + `（均值 ${fmtBand(current.mean)}）</div>`
    + `<div class="pd-tt-status ${status[0]}">${status[1]}</div>`
}

function tooltipSeriesHtml(bucket: PlanDashboardBucket, current: PlanDashboard): string {
  const rows = current.series.map((item, index) => ({
    name: item.name,
    color: seriesColor(index, item.is_other),
    value: bucket.counts[item.name] ?? 0,
    hidden: isSeriesHidden(item.name),
  })).filter((row) => row.value > 0.004).sort((a, b) => b.value - a.value)
  if (!rows.length) return '<div class="pd-tt-sub">无提交</div>'
  return `<ul class="pd-tt-list">${rows.map((row) => (
    `<li class="${row.hidden ? 'off' : ''}">`
    + `<span><i class="pd-tt-dot" style="--dot-color:${row.color}"></i>${escapeHtml(row.name)}</span>`
    + `<b>${fmtCount(row.value, calc.value)}</b></li>`
  )).join('')}</ul>`
}

function tooltipHtml(index: number): string {
  const current = data.value
  const bucket = current?.buckets[index]
  if (!current || !bucket) return ''
  const tags = [
    calc.value === 'smooth' ? '<span class="pd-tt-tag">分布平滑</span>' : '',
    bucket.partial ? '<span class="pd-tt-tag">不完整</span>' : '',
  ].join('')
  const unit = calc.value === 'smooth' ? '单（期望）' : '单'
  return `<div class="pd-tt-title"><span>${escapeHtml(bucketFullLabel(bucket))}</span>${tags}</div>`
    + `<div class="pd-tt-total">${fmtCount(bucket.total, calc.value)}<span>${unit}</span></div>`
    + tooltipBaselineHtml(bucket, current)
    + tooltipSeriesHtml(bucket, current)
}

function tooltipFormatter(params: unknown): string {
  return tooltipHtml(tooltipDataIndex(params))
}

function disposeChart() {
  chart.value?.dispose()
  chart.value = null
}

function renderChart() {
  disposeChart()
  const element = chartRef.value
  const current = data.value
  if (!element || !current || !current.buckets.length) return
  const visible = current.series.filter((item) => !isSeriesHidden(item.name))
  if (!visible.length) return
  const neutral = chartNeutral(theme.dark)
  const palette = chartPalette(theme.dark)
  const jade = palette[0]
  const buckets = current.buckets
  const labels = buckets.map((bucket) => bucket.label + (bucket.partial ? '*' : ''))
  const stacked = display.value !== 'area-unstacked'
  // 均值线与常态带按「各系列之和」统计，独立面积口径的 y 轴是单系列量级，叠加上去会误导
  const bandVisible = !(granularity.value === 'day' && calc.value === 'actual')
  const hasBaseline = bandVisible
    && stacked
    && current.mean !== null
    && current.baseline_low !== null
    && current.baseline_high !== null
  // 堆叠口径下 y 轴上界看「各系列之和」，独立面积口径下看「单系列最大值」
  const maxBucket = Math.max(0, ...buckets.map((bucket) => (
    stacked
      ? visible.reduce((sum, item) => sum + (bucket.counts[item.name] ?? 0), 0)
      : Math.max(0, ...visible.map((item) => bucket.counts[item.name] ?? 0))
  )))
  const rawAxisMax = Math.max(
    1,
    maxBucket,
    hasBaseline ? (current.baseline_high ?? 0) : 0,
  )
  const axisStep = niceStep(rawAxisMax / 4)
  const axisMax = Math.ceil(rawAxisMax / axisStep) * axisStep
  const narrow = (element.clientWidth || 900) < 560
  const series: echarts.SeriesOption[] = []
  visible.forEach((item, visibleIndex) => {
    const globalIndex = Math.max(0, current.series.findIndex((seriesItem) => seriesItem.name === item.name))
    const color = seriesColor(globalIndex, item.is_other)
    const values = buckets.map((bucket) => bucket.counts[item.name] ?? 0)
    const option: echarts.BarSeriesOption | echarts.LineSeriesOption = display.value === 'bar'
      ? {
          name: item.name,
          type: 'bar',
          stack: 'total',
          barMaxWidth: 44,
          itemStyle: { color, borderRadius: [4, 4, 0, 0] },
          emphasis: { focus: 'series' },
          data: values,
        }
      : {
          name: item.name,
          type: 'line',
          ...(stacked ? { stack: 'total' } : {}),
          smooth: 0.25,
          symbol: 'none',
          lineStyle: { width: 1.6, color },
          itemStyle: { color },
          // 独立面积口径下填充更实一些，堆叠口径保持纵向渐变以区分层次
          areaStyle: stacked
            ? { color: areaGradient(color) }
            : { color, opacity: 0.18 },
          data: values,
        }
    if (visibleIndex === 0 && hasBaseline && current.baseline_low !== null && current.baseline_high !== null) {
      option.markArea = {
        silent: true,
        itemStyle: { color: jade, opacity: 0.08 },
        data: [[{ yAxis: current.baseline_low }, { yAxis: current.baseline_high }]],
      }
      option.markLine = {
        silent: true,
        symbol: 'none',
        lineStyle: { color: neutral.muted, width: 0.5, type: 'dashed' },
        label: {
          show: true,
          formatter: `均值 ${fmtBand(current.mean ?? 0)}`,
          color: neutral.muted,
          fontSize: 12,
          position: 'insideEndTop',
        },
        data: [{ yAxis: current.mean ?? 0 }],
      }
    }
    series.push(option)
  })
  const partialAreas: Array<[{ xAxis: number }, { xAxis: number }]> = []
  buckets.forEach((bucket, index) => {
    if (bucket.partial) partialAreas.push([{ xAxis: index - 0.5 }, { xAxis: index + 0.5 }])
  })
  if (partialAreas.length) {
    // 注意：这里不能用 type: 'bar' —— 同一分类下多个 bar 系列会按柱组平分带宽，
    // 即使 data 为空也会把真实堆叠柱挤到半格，柱心偏离日期刻度。line 不参与柱组布局。
    series.push({
      name: '__partial__',
      type: 'line',
      data: [],
      silent: true,
      tooltip: { show: false },
      markArea: {
        silent: true,
        itemStyle: { color: neutral.surface, opacity: 0.55 },
        data: partialAreas,
      },
    })
  }
  const instance = echarts.init(element, chartThemeName(theme.dark))
  instance.setOption({
    animationDuration: 0,
    animationDurationUpdate: 0,
    grid: {
      left: narrow ? 40 : 48,
      right: narrow ? 12 : 16,
      top: 28,
      bottom: narrow ? 32 : 36,
    },
    tooltip: {
      trigger: 'axis',
      confine: true,
      className: 'plan-dashboard-tooltip',
      axisPointer: { type: 'line', lineStyle: { color: neutral.split, width: 0.5 } },
      backgroundColor: neutral.surface,
      borderColor: neutral.split,
      borderWidth: 0.5,
      padding: [10, 14],
      textStyle: { color: neutral.text, fontSize: 12 },
      extraCssText: 'box-shadow: 0 8px 24px var(--slate-a7); border-radius: 8px;',
      formatter: tooltipFormatter,
    },
    xAxis: {
      type: 'category',
      data: labels,
      axisLine: { lineStyle: { color: neutral.split, width: 0.5 } },
      axisTick: { show: false },
      axisLabel: { color: neutral.muted, fontSize: 12, hideOverlap: true },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: axisMax,
      minInterval: calc.value === 'actual' ? 1 : 0,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: neutral.muted, fontSize: 12 },
      splitLine: { lineStyle: { color: neutral.split, width: 0.5, type: 'dashed' } },
    },
    series,
  })
  chart.value = instance
}

function csvCell(value: string): string {
  return /[",\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value
}

function exportCurrentData() {
  const current = data.value
  if (!current) return
  const header = ['期间', '完整性', ...current.series.map((item) => item.name), '合计']
  const rows = current.buckets.map((bucket) => [
    bucketFullLabel(bucket),
    bucket.partial ? '不完整' : '完整',
    ...current.series.map((item) => fmtCount(bucket.counts[item.name] ?? 0, calc.value)),
    fmtCount(bucket.total, calc.value),
  ])
  const csv = [header, ...rows]
    .map((row) => row.map((cell) => csvCell(String(cell))).join(','))
    .join('\r\n')
  const range = current.range_from && current.range_to
    ? `${current.range_from}_${current.range_to}`
    : '全部'
  saveBlob(
    new Blob([`\ufeff${csv}`], { type: 'text/csv;charset=utf-8' }),
    `工单看板_${range}.csv`,
  )
}

function onResize() {
  chart.value?.resize()
}

watch(() => theme.dark, async () => {
  await nextTick()
  renderChart()
})

onMounted(async () => {
  window.addEventListener('resize', onResize)
  await loadDashboard()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  disposeChart()
})
</script>

<style scoped>
.plan-dashboard {
  min-width: 0;
}
.board-content {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-height: 280px;
}
.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}
.stats-grid :deep(.tl-stat-card) {
  min-height: 112px;
  padding: 16px 18px;
}
.panel {
  min-width: 0;
  border: 0.5px solid var(--tl-border);
  border-radius: 10px;
  background: var(--tl-surface);
  box-shadow: var(--tl-shadow-card);
}
.panel-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  min-height: 50px;
  padding: 12px 18px;
  border-bottom: 0.5px solid var(--tl-border);
}
.panel-title {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}
.panel-title h2 {
  margin: 0;
  color: var(--tl-text-strong);
  font-size: 16px;
  font-weight: 600;
}
.muted {
  color: var(--tl-text-3);
  font-size: 12px;
}
.trend-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-left: auto;
}
.segmented {
  display: inline-flex;
  padding: 3px;
  border: 0.5px solid var(--tl-border);
  border-radius: 7px;
  background: var(--tl-surface-2);
}
.segmented button {
  min-height: 28px;
  padding: 3px 12px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--tl-text-2);
  font: inherit;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}
.segmented button.active {
  background: var(--tl-surface);
  color: var(--tl-primary-text);
  font-weight: 600;
  box-shadow: var(--tl-shadow-card);
}
.control-select {
  width: 140px;
}
.chart-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 14px;
  min-height: 36px;
  padding: 14px 18px 0;
}
.legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 16px;
}
.legend-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  border: 0.5px solid transparent;
  border-radius: 4px;
  background: transparent;
  color: var(--tl-text-2);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: background-color 250ms ease-out, color 250ms ease-out;
}
.legend-chip:hover {
  background: var(--tl-surface-2);
  color: var(--tl-text-strong);
}
.legend-chip em {
  color: var(--tl-text-3);
  font-style: normal;
  font-variant-numeric: tabular-nums;
}
.legend-chip.off {
  opacity: 0.45;
}
.legend-chip.off em {
  text-decoration: line-through;
}
.dot {
  width: 8px;
  height: 8px;
  flex: none;
  border-radius: 50%;
  background: var(--dot-color, var(--tl-text-3));
}
.chart-note {
  margin-left: auto;
  color: var(--tl-text-3);
  font-size: 12px;
}
.chart-wrap {
  position: relative;
  height: 380px;
  min-width: 0;
  margin: 10px 12px 0;
}
.chart-canvas {
  width: 100%;
  height: 100%;
}
.chart-state {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--tl-surface);
}
.trend-footer {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 10px;
  padding: 14px 18px 18px;
  border-top: 0.5px solid var(--tl-border);
}
.insight {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 14px 16px;
  border: 0.5px solid var(--tl-border);
  border-radius: 4px;
  background: var(--jade-a2);
  color: var(--tl-text-2);
  font-size: 14px;
  line-height: 1.7;
}
.insight-tag {
  flex: none;
  margin-top: 2px;
  border: 0.5px solid var(--jade-a6);
  background: var(--jade-a3);
  color: var(--tl-brand-on-soft);
}
.insight-copy {
  min-width: 0;
}
.insight-copy strong {
  color: var(--tl-text-strong);
  font-weight: 600;
}
.meta-line {
  color: var(--tl-text-3);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.grid-secondary {
  display: grid;
  grid-template-columns: minmax(0, 1.25fr) minmax(320px, 0.75fr);
  gap: 14px;
}
.panel-body {
  padding: 16px 18px;
}
.bar-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0 -8px;
}
.bar-row {
  display: grid;
  grid-template-columns: 116px minmax(0, 1fr) 84px;
  align-items: center;
  gap: 12px;
  width: 100%;
  margin: 0;
  padding: 6px 8px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--tl-text-2);
  font: inherit;
  font-size: 14px;
  text-align: left;
  cursor: pointer;
  transition: background-color 250ms ease-out;
}
.bar-row:hover {
  background: var(--tl-surface-2);
}
.bar-row.selected {
  background: var(--jade-a3);
}
.bar-row.selected .bar-label {
  color: var(--tl-brand-on-soft);
}
.bar-row.static {
  cursor: default;
}
.bar-row.static:hover {
  background: transparent;
}
.bar-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.bar-track {
  height: 12px;
  overflow: hidden;
  border-radius: 4px;
  background: var(--tl-surface-2);
}
.bar-fill {
  display: block;
  height: 100%;
  border-radius: 4px;
  transition: width 250ms ease-out;
}
.bar-value {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
.bar-value b {
  color: var(--tl-text-strong);
  font-weight: 500;
}
.bar-share {
  width: 44px;
  color: var(--tl-text-3);
  text-align: right;
}
.structure-bar {
  display: flex;
  height: 10px;
  margin-bottom: 12px;
  overflow: hidden;
  border-radius: 4px;
  background: var(--tl-surface-2);
}
.structure-bar i {
  display: block;
  height: 100%;
}
.structure-legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 18px;
  margin-bottom: 14px;
  color: var(--tl-text-2);
  font-size: 12px;
}
.structure-legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.structure-legend b {
  color: var(--tl-text-strong);
  font-weight: 500;
}
.metric-list {
  border-top: 0.5px solid var(--tl-border);
}
.metric-list > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 0;
  border-bottom: 0.5px solid var(--tl-border);
  color: var(--tl-text-2);
  font-size: 14px;
}
.metric-list > div:last-child {
  border-bottom: 0;
}
.metric-list b {
  color: var(--tl-text-strong);
  font-weight: 500;
}
.metric-list b.warn {
  color: var(--amber-11);
}
.scope-note {
  margin: 12px 0 0;
  color: var(--tl-text-3);
  font-size: 12px;
  line-height: 1.7;
}

:global(.plan-dashboard-tooltip .pd-tt-title) {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  color: var(--tl-text-3);
}
:global(.plan-dashboard-tooltip .pd-tt-tag) {
  display: inline-flex;
  align-items: center;
  min-height: 18px;
  padding: 0 6px;
  border: 0.5px solid var(--tl-border);
  border-radius: 4px;
  background: var(--tl-surface-2);
  color: var(--tl-text-3);
}
:global(.plan-dashboard-tooltip .pd-tt-total) {
  margin-top: 2px;
  color: var(--tl-text-strong);
  font-size: 16px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
:global(.plan-dashboard-tooltip .pd-tt-total span) {
  margin-left: 4px;
  color: var(--tl-text-3);
  font-size: 12px;
  font-weight: 400;
}
:global(.plan-dashboard-tooltip .pd-tt-sub) {
  color: var(--tl-text-3);
}
:global(.plan-dashboard-tooltip .pd-tt-status) {
  display: inline-block;
  margin: 4px 0 2px;
  padding: 1px 8px;
  border: 0.5px solid var(--tl-border);
  border-radius: 4px;
}
:global(.plan-dashboard-tooltip .pd-tt-status.hi) {
  border-color: var(--amber-a6);
  background: var(--amber-a3);
  color: var(--amber-11);
}
:global(.plan-dashboard-tooltip .pd-tt-status.lo) {
  border-color: var(--sky-a6);
  background: var(--sky-a3);
  color: var(--sky-11);
}
:global(.plan-dashboard-tooltip .pd-tt-status.ok) {
  border-color: var(--jade-a6);
  background: var(--jade-a3);
  color: var(--jade-11);
}
:global(.plan-dashboard-tooltip .pd-tt-list) {
  margin: 8px 0 0;
  padding: 8px 0 0;
  border-top: 0.5px solid var(--tl-border);
  list-style: none;
}
:global(.plan-dashboard-tooltip .pd-tt-list li) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 2px 0;
}
:global(.plan-dashboard-tooltip .pd-tt-list li.off) {
  opacity: 0.45;
}
:global(.plan-dashboard-tooltip .pd-tt-list li span) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
:global(.plan-dashboard-tooltip .pd-tt-list li b) {
  flex: none;
  color: var(--tl-text-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
:global(.plan-dashboard-tooltip .pd-tt-dot) {
  width: 8px;
  height: 8px;
  flex: none;
  border-radius: 50%;
  background: var(--dot-color, var(--tl-text-3));
}

@media (max-width: 1180px) {
  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .grid-secondary {
    grid-template-columns: 1fr;
  }
  .trend-controls {
    margin-left: 0;
  }
}

@media (max-width: 760px) {
  .board-content {
    gap: 12px;
  }
  .stats-grid {
    gap: 10px;
  }
  .stats-grid :deep(.tl-stat-card) {
    min-height: 104px;
    padding: 14px;
  }
  .panel-head {
    padding: 12px 14px;
  }
  .chart-toolbar {
    padding: 12px 14px 0;
  }
  .chart-wrap {
    height: 320px;
    margin: 6px 0 0;
  }
  .trend-footer {
    padding: 12px 14px 14px;
  }
  .insight {
    padding: 12px 14px;
  }
  .bar-row {
    grid-template-columns: 92px minmax(0, 1fr) 76px;
  }
  .control-select {
    flex: 1 1 120px;
    width: auto;
  }
  .dashboard-date-range {
    width: 100% !important;
    flex: 1 1 100%;
  }
}

@media (max-width: 420px) {
  .insight {
    flex-direction: column;
    gap: 6px;
  }
  .insight-tag {
    margin-top: 0;
  }
}
</style>
