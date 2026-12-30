// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

import { clientMockFactory, getMock } from '../../__tests__/helpers/clientMock'
import { describePlanDrawerTabs } from '../../__tests__/helpers/planDrawerTabs'

vi.mock('../../api/client', () => clientMockFactory())

import NonpenPlanWorkflowDrawer from '../NonpenPlanWorkflowDrawer.vue'
import NonpenPlanInfoPanel from '../NonpenPlanInfoPanel.vue'
import { applyDictMeta } from '../../utils/colors'

function planFixture() {
  return {
    id: 9,
    plan_name: '商城系统漏扫基线',
    system_name: '商城系统',
    ticket_id: 'T-20260901-2',
    linked: false,
    items: {
      baseline: { status: 'testing', first_times: 1, retest_times: 0 },
      host: { status: 'ignored', first_times: 0, retest_times: 0 },
      web: { status: 'not_started', first_times: 0, retest_times: 0 },
    },
  }
}

describe('NonpenPlanWorkflowDrawer 漏扫流程抽屉', () => {
  beforeEach(() => {
    getMock.mockReset()
    getMock.mockImplementation(async (url: string) => {
      if (url === '/nonpen-plans/9') return { data: planFixture() }
      if (url === '/dict/test_type') return { data: [{ name: '基线扫描' }] }
      if (url === '/groups') return { data: [{ name: '安全部' }] }
      return { data: [] }
    })
  })

  function mountDrawer(props: Record<string, unknown> = {}) {
    return mount(NonpenPlanWorkflowDrawer, {
      props: { planId: 9, visible: true, ...props },
      global: { plugins: [ElementPlus] },
    })
  }

  // 标签与信息面板契约的 3 条用例与工单流程抽屉逐字同构，集中到共享 helper
  describePlanDrawerTabs({
    suite: 'NonpenPlanWorkflowDrawer 漏扫流程抽屉',
    infoPanel: NonpenPlanInfoPanel,
    detailUrl: '/nonpen-plans/9',
    defaultTabText: '商城系统',
    editTestId: 'nonpen-info-edit',
    mountDrawer,
  })

  it('测试流程以紧凑矩阵行渲染，忽略项行灰化但仍可取消忽略', async () => {
    applyDictMeta({
      vul_level: {}, vul_status: {}, asset_status: {}, url_tag: {},
      import_batch_status: {}, import_record_status: {}, export_job_status: {},
      colors: {
        vul_level: {}, vul_status: {}, vul_type: {}, testing_plan_status: {},
        asset_status: {}, url_tag: {}, nonpen_item: {},
        import_batch_status: {}, import_record_status: {}, export_job_status: {},
      },
      nonpen: {
        items: [
          { key: 'baseline', name: '基线扫描', desc: '配置基线核查' },
          { key: 'host', name: '主机漏洞扫描', desc: '端口漏洞' },
          { key: 'web', name: 'Web漏洞扫描', desc: 'Web 漏洞' },
        ],
        status: { not_started: '未开始', testing: '初测中', ignored: '忽略' },
        actions: { testing: ['done', 'ignore'], ignored: ['unignore'] },
        action_names: { done: '初测完成', ignore: '忽略', unignore: '取消忽略' },
      },
    } as never)
    const wrapper = mountDrawer()
    await flushPromises()

    const rows = wrapper.findAll('.matrix-row')
    expect(rows).toHaveLength(3)
    expect(wrapper.text()).toContain('测试项进度矩阵')
    expect(wrapper.text()).toContain('参与统计 2 / 3 项')
    expect(wrapper.find('.matrix-row-ignored [data-item-key="host"], [data-item-key="host"].matrix-row-ignored').exists()).toBe(true)
    const hostRow = wrapper.findAll('.matrix-row').find((r) => r.attributes('data-item-key') === 'host')
    expect(hostRow?.text()).toContain('取消忽略')
    wrapper.unmount()
  })
})
