// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'

const { setOptionMock, mockGet, chartInstances } = vi.hoisted(() => ({
  setOptionMock: vi.fn(),
  mockGet: vi.fn(),
  chartInstances: { list: [] as unknown[] },
}))

vi.mock('echarts', () => ({
  init: () => {
    const inst = { setOption: setOptionMock, resize: vi.fn(), dispose: vi.fn() }
    chartInstances.list.push(inst)
    return inst
  },
}))
vi.mock('../../api/client', () => ({ default: { get: mockGet } }))
vi.mock('../../stores/theme', () => ({ useThemeStore: () => ({ dark: false }) }))

import { applyDictMeta } from '../../utils/colors'
import { usePlanStats } from '../usePlanStats'

describe('usePlanStats 月度漏洞图表', () => {
  beforeEach(() => {
    setOptionMock.mockReset()
    mockGet.mockReset()
    localStorage.clear()
    applyDictMeta({
      vul_level: { 10: '严重', 20: '高危', 30: '中危', 40: '低危' },
      vul_status: {}, asset_status: {}, url_tag: {},
      import_batch_status: {}, import_record_status: {}, export_job_status: {},
      colors: {
        vul_level: { 10: 'red', 20: 'orange', 30: 'amber', 40: 'sky' },
        vul_status: {}, vul_type: {}, testing_plan_status: {},
        asset_status: {}, url_tag: {}, nonpen_item: {},
        import_batch_status: {}, import_record_status: {}, export_job_status: {},
      },
      nonpen: { items: [], status: {}, actions: {}, action_names: {} },
    } as never)
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('按月图表渲染超/高/中/低四色等级柱与总量折线', async () => {
    mockGet.mockResolvedValue({
      data: {
        vulns_by_month: [
          { month: '2026-11', count: 11, critical: 2, high: 4, medium: 3, low: 2 },
          { month: '2026-12', count: 5, critical: 1, high: 2, medium: 1, low: 1 },
        ],
      },
    })
    const api = usePlanStats(() => ({}))
    api.statsPanel.value = ['stats']
    await api.loadStats()

    const host = document.createElement('div')
    document.body.appendChild(host)
    ;(api.monthChartRef as ReturnType<typeof ref>).value = host
    api.renderMonthChart()
    await nextTick()

    expect(setOptionMock).toHaveBeenCalled()
    const option = setOptionMock.mock.calls.at(-1)?.[0]
    const names = option.series.map((s: { name: string }) => s.name)
    expect(names).toEqual(['严重', '高危', '中危', '低危', '总量'])
    expect(option.series[0].type).toBe('bar')
    expect(option.series[0].data).toEqual([2, 1])
    expect(option.series[4].type).toBe('line')
    expect(option.series[4].data).toEqual([11, 5])
    api.disposeChart()
  })
})
