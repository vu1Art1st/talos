// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'

import { clientMockFactory, getMock } from '../../__tests__/helpers/clientMock'
import type { PlanDashboard, TestingPlanFilterOptions } from '../../types'

const { chartOptions, routeQuery, replaceMock } = vi.hoisted(() => ({
  chartOptions: [] as Array<Record<string, unknown>>,
  routeQuery: {} as Record<string, string>,
  replaceMock: vi.fn(async () => undefined),
}))

vi.mock('echarts', () => ({
  init: () => ({
    setOption: (option: Record<string, unknown>) => { chartOptions.push(option) },
    resize: vi.fn(),
    dispose: vi.fn(),
  }),
  registerTheme: vi.fn(),
  graphic: { LinearGradient: class {} },
}))

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({
      query: routeQuery,
      path: '/testing-plans/dashboard',
      fullPath: '/testing-plans/dashboard',
    }),
    useRouter: () => ({ replace: replaceMock, push: vi.fn() }),
  }
})

vi.mock('../../api/client', () => clientMockFactory())

import TestingPlanDashboard from '../TestingPlanDashboard.vue'

const storage = new Map<string, string>()
vi.stubGlobal('localStorage', {
  getItem: (key: string) => storage.get(key) ?? null,
  setItem: (key: string, value: string) => storage.set(key, value),
  removeItem: (key: string) => storage.delete(key),
})

function optionsFixture(): TestingPlanFilterOptions {
  return {
    system_names: ['核心业务系统'],
    test_types: ['系统变更', '加电上线', '未填写'],
    departments: ['数智化部', '产品事业部'],
    testers: [],
  }
}

function dashboardFixture(overrides: Partial<PlanDashboard> = {}): PlanDashboard {
  return {
    granularity: 'month',
    dimension: 'test_type',
    calc: 'actual',
    range_from: '2026-01-01',
    range_to: '2026-04-30',
    series: [
      { name: '系统变更', total: 8, is_other: false },
      { name: '加电上线', total: 4, is_other: false },
      { name: '未填写', total: 2, is_other: false },
    ],
    buckets: [
      {
        key: '2026-01', label: '2026-01', start: '2026-01-01', end: '2026-02-01',
        partial: false, total: 4, counts: { 系统变更: 3, 加电上线: 1, 未填写: 0 },
      },
      {
        key: '2026-02', label: '2026-02', start: '2026-02-01', end: '2026-03-01',
        partial: false, total: 5, counts: { 系统变更: 3, 加电上线: 1, 未填写: 1 },
      },
      {
        key: '2026-03', label: '2026-03', start: '2026-03-01', end: '2026-04-01',
        partial: false, total: 3, counts: { 系统变更: 1, 加电上线: 1, 未填写: 1 },
      },
      {
        key: '2026-04', label: '2026-04', start: '2026-04-01', end: '2026-05-01',
        partial: true, total: 2, counts: { 系统变更: 1, 加电上线: 1, 未填写: 0 },
      },
    ],
    total: 14,
    complete_periods: 3,
    mean: 4,
    baseline_low: 0,
    baseline_high: 8,
    peak_label: '2026-02',
    peak_total: 5,
    recent_30d: 6,
    only_penetration: 9,
    linked_nonpen: 5,
    missing_test_type: 2,
    skipped: 1,
    excluded_nonpen: 3,
    ...overrides,
  }
}

function emptyFixture(): PlanDashboard {
  return dashboardFixture({
    range_from: '',
    range_to: '',
    series: [],
    buckets: [],
    total: 0,
    complete_periods: 0,
    mean: null,
    baseline_low: null,
    baseline_high: null,
    peak_label: null,
    peak_total: null,
    recent_30d: 0,
    only_penetration: 0,
    linked_nonpen: 0,
    missing_test_type: 0,
  })
}

function mountDashboard(): VueWrapper {
  return mount(TestingPlanDashboard, {
    global: { plugins: [ElementPlus, createPinia()] },
  })
}

function visibleChartSeries(option: Record<string, unknown> | undefined): Array<{ name: string }> {
  const series = (option?.series as Array<{ name: string }> | undefined) ?? []
  return series.filter((item) => item.name !== '__partial__')
}

function lastDashboardCall(): [string, { params?: Record<string, unknown> }] | undefined {
  return getMock.mock.calls
    .filter((call) => call[0] === '/testing-plans/dashboard')
    .at(-1) as [string, { params?: Record<string, unknown> }] | undefined
}

function lastDashboardCallForGranularity(
  granularity: string,
): [string, { params?: Record<string, unknown> }] | undefined {
  return getMock.mock.calls
    .filter((call) => (
      call[0] === '/testing-plans/dashboard'
      && (call[1] as { params?: Record<string, unknown> } | undefined)?.params?.granularity === granularity
    ))
    .at(-1) as [string, { params?: Record<string, unknown> }] | undefined
}

describe('TestingPlanDashboard 工单看板', () => {
  beforeEach(() => {
    chartOptions.length = 0
    for (const key of Object.keys(routeQuery)) delete routeQuery[key]
    getMock.mockReset()
    replaceMock.mockReset()
    replaceMock.mockResolvedValue(undefined)
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/filter-options') return { data: optionsFixture() }
      if (url === '/testing-plans/dashboard') return { data: dashboardFixture() }
      return { data: [] }
    })
  })

  it('首屏并行请求筛选候选与看板聚合', async () => {
    let resolveOptions!: (value: { data: TestingPlanFilterOptions }) => void
    let resolveDashboard!: (value: { data: PlanDashboard }) => void
    const optionsPromise = new Promise<{ data: TestingPlanFilterOptions }>((resolve) => {
      resolveOptions = resolve
    })
    const dashboardPromise = new Promise<{ data: PlanDashboard }>((resolve) => {
      resolveDashboard = resolve
    })
    getMock.mockImplementation((url: string) => (
      url === '/testing-plans/filter-options' ? optionsPromise : dashboardPromise
    ))

    const wrapper = mountDashboard()
    await Promise.resolve()
    expect(getMock).toHaveBeenCalledTimes(2)
    expect(getMock).toHaveBeenCalledWith(
      '/testing-plans/filter-options',
      expect.objectContaining({ meta: { skipErrorPage: true } }),
    )
    expect(getMock).toHaveBeenCalledWith(
      '/testing-plans/dashboard',
      expect.objectContaining({ meta: { skipErrorPage: true } }),
    )

    resolveOptions({ data: optionsFixture() })
    resolveDashboard({ data: dashboardFixture() })
    await flushPromises()
    expect(wrapper.text()).toContain('工单提交趋势')
    expect(chartOptions.length).toBeGreaterThan(0)
    const yAxis = chartOptions.at(-1)?.yAxis as { max?: number } | undefined
    expect(yAxis?.max).toBeGreaterThanOrEqual(8)
    wrapper.unmount()
  })

  it('读取 URL 状态并在筛选变化时同步参数与地址栏', async () => {
    routeQuery.department = '数智化部'
    routeQuery.granularity = 'week'
    routeQuery.dimension = 'department'
    routeQuery.calc = 'smooth'
    routeQuery.display = 'area'
    const wrapper = mountDashboard()
    await flushPromises()

    const initial = lastDashboardCallForGranularity('week')
    expect(initial?.[1].params).toMatchObject({
      department: '数智化部',
      granularity: 'week',
      dimension: 'department',
      calc: 'smooth',
    })

    const selects = wrapper.findAllComponents({ name: 'ElSelect' })
    selects[0].vm.$emit('update:modelValue', '产品事业部')
    selects[0].vm.$emit('change', '产品事业部')
    await flushPromises()
    expect(lastDashboardCallForGranularity('week')?.[1].params).toMatchObject({ department: '产品事业部' })
    expect(replaceMock).toHaveBeenLastCalledWith({
      query: expect.objectContaining({
        department: '产品事业部',
        granularity: 'week',
        dimension: 'department',
        calc: 'smooth',
        display: 'area',
      }),
    })

    await wrapper.find('[data-test="granularity-day"]').trigger('click')
    await flushPromises()
    expect(lastDashboardCallForGranularity('day')?.[1].params).toMatchObject({ granularity: 'day' })
    wrapper.unmount()
  })

  it('新增的面积视图不堆叠：各系列独立从 0 起算，y 轴上界取单系列最大值', async () => {
    routeQuery.display = 'area-unstacked'
    const wrapper = mountDashboard()
    await flushPromises()

    const option = chartOptions.at(-1)
    const series = visibleChartSeries(option) as Array<{
      type?: string
      stack?: string
      areaStyle?: unknown
      markArea?: unknown
      markLine?: unknown
    }>
    expect(series).toHaveLength(3)
    for (const item of series) {
      expect(item.type).toBe('line')
      expect(item.stack).toBeUndefined()
      expect(item.areaStyle).toBeTruthy()
      // 均值线与常态带按总量统计，独立面积口径下不再叠加，避免与单系列量级混淆
      expect(item.markArea).toBeUndefined()
      expect(item.markLine).toBeUndefined()
    }
    // 堆叠口径下最大值是 5（3+1+1），独立口径下最大值是 3
    const yAxis = option?.yAxis as { max?: number } | undefined
    expect(yAxis?.max).toBeLessThan(5)
    expect(wrapper.text()).toContain('各类型独立从 0 开始')
    wrapper.unmount()
  })

  it('面积视图按钮切换后同步地址栏并重绘图表', async () => {
    const wrapper = mountDashboard()
    await flushPromises()

    await wrapper.find('[data-test="display-area-unstacked"]').trigger('click')
    await flushPromises()
    expect(replaceMock).toHaveBeenLastCalledWith({
      query: expect.objectContaining({ display: 'area-unstacked' }),
    })
    const series = visibleChartSeries(chartOptions.at(-1)) as Array<{ stack?: string; markLine?: unknown }>
    expect(series.every((item) => item.stack === undefined)).toBe(true)
    expect(series.every((item) => item.markLine === undefined)).toBe(true)

    // 堆叠面积仍保留 stack，供老书签与既有口径使用
    await wrapper.find('[data-test="display-area"]').trigger('click')
    await flushPromises()
    const stacked = visibleChartSeries(chartOptions.at(-1)) as Array<{ stack?: string; markLine?: unknown }>
    expect(stacked.every((item) => item.stack === 'total')).toBe(true)
    // 堆叠口径下总量均值线仍然保留
    expect(stacked.some((item) => item.markLine !== undefined)).toBe(true)
    wrapper.unmount()
  })

  it('柱状图下不完整期遮罩不参与柱组，堆叠柱不会被挤离刻度中心', async () => {
    const wrapper = mountDashboard()
    await flushPromises()

    const option = chartOptions.at(-1)
    const series = (option?.series as Array<{
      name: string
      type?: string
      stack?: string
      markArea?: unknown
    }> | undefined) ?? []
    const overlay = series.find((item) => item.name === '__partial__')
    expect(overlay, '存在不完整期时应挂载遮罩系列').toBeTruthy()
    // 同分类下多个 bar 系列会按柱组平分带宽（即使 data 为空），柱心会偏离日期刻度
    expect(overlay!.type).not.toBe('bar')
    expect(overlay!.markArea).toBeTruthy()
    const bars = series.filter((item) => item.type === 'bar')
    expect(bars.length).toBeGreaterThan(0)
    expect(bars.every((item) => item.stack === 'total')).toBe(true)
    wrapper.unmount()
  })

  it('空态展示重置筛选并清空当前条件', async () => {
    routeQuery.department = '数智化部'
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/filter-options') return { data: optionsFixture() }
      if (url === '/testing-plans/dashboard') return { data: emptyFixture() }
      return { data: [] }
    })
    const wrapper = mountDashboard()
    await flushPromises()

    expect(wrapper.text()).toContain('当前筛选下暂无工单')
    await wrapper.find('[data-test="empty-reset"]').trigger('click')
    await flushPromises()
    expect(lastDashboardCall()?.[1].params).not.toHaveProperty('department')
    expect(replaceMock).toHaveBeenLastCalledWith({
      query: expect.not.objectContaining({ department: '数智化部' }),
    })
    wrapper.unmount()
  })

  it('图例可逐项隐藏，隐藏全部系列时自动恢复全部显示', async () => {
    const wrapper = mountDashboard()
    await flushPromises()
    expect(visibleChartSeries(chartOptions.at(-1))).toHaveLength(3)

    const chips = wrapper.findAll('[data-test="legend-chip"]')
    await chips[0].trigger('click')
    expect(visibleChartSeries(chartOptions.at(-1))).toHaveLength(2)
    expect(chips[0].classes()).toContain('off')

    await chips[1].trigger('click')
    expect(visibleChartSeries(chartOptions.at(-1))).toHaveLength(1)
    await chips[2].trigger('click')
    expect(visibleChartSeries(chartOptions.at(-1))).toHaveLength(3)
    expect(wrapper.findAll('[data-test="legend-chip"].off')).toHaveLength(0)
    wrapper.unmount()
  })

  it('点击构成分类条下钻并再次点击取消筛选', async () => {
    const wrapper = mountDashboard()
    await flushPromises()
    const row = wrapper.find('[data-test="composition-row"][data-name="系统变更"]')
    expect(row.exists()).toBe(true)

    await row.trigger('click')
    await flushPromises()
    expect(lastDashboardCall()?.[1].params).toMatchObject({ test_type: '系统变更' })
    expect(replaceMock).toHaveBeenLastCalledWith({
      query: expect.objectContaining({ test_type: '系统变更' }),
    })

    await wrapper.find('[data-test="composition-row"][data-name="系统变更"]').trigger('click')
    await flushPromises()
    expect(lastDashboardCall()?.[1].params).not.toHaveProperty('test_type')
    wrapper.unmount()
  })

  it('接口失败在趋势面板内显示错误并可重试', async () => {
    let dashboardCalls = 0
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/filter-options') return { data: optionsFixture() }
      if (url === '/testing-plans/dashboard') {
        dashboardCalls += 1
        if (dashboardCalls === 1) throw new Error('看板接口失败')
        return { data: dashboardFixture() }
      }
      return { data: [] }
    })
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('看板接口失败')

    await wrapper.find('[data-test="retry-button"]').trigger('click')
    await flushPromises()
    expect(dashboardCalls).toBe(2)
    expect(wrapper.text()).not.toContain('看板接口失败')
    expect(chartOptions.length).toBeGreaterThan(0)
    wrapper.unmount()
  })
})
