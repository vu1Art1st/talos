// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

import { clientMockFactory, getMock, putMock } from '../../__tests__/helpers/clientMock'
import { describePlanPanelCommon } from '../../__tests__/helpers/planPanelCommon'

vi.mock('../../api/client', () => clientMockFactory())

import NonpenPlanInfoPanel from '../NonpenPlanInfoPanel.vue'
import { applyDictMeta } from '../../utils/colors'
import type { NonpenPlan } from '../../types'

function planFixture(overrides: Partial<NonpenPlan> = {}): NonpenPlan {
  return {
    id: 9,
    plan_name: '商城系统漏扫基线',
    system_name: '商城系统',
    department: '安全部',
    test_type: '基线扫描',
    ticket_id: 'T-20260901-2',
    ticket_id_manual: '',
    ticket_time: '2026-08-30',
    receive_time: '2026-09-01',
    detail: '扫描范围：生产网',
    asset_ids: [],
    asset_names: [],
    test_items: [],
    items: {
      baseline: { status: 'testing', first_times: 1, retest_times: 0 },
      host: { status: 'ignored', first_times: 0, retest_times: 0 },
      web: { status: 'not_started', first_times: 0, retest_times: 0 },
    },
    ...overrides,
  }
}

describe('NonpenPlanInfoPanel 漏扫工单信息面板', () => {
  beforeEach(() => {
    // 测试项/状态名由 /meta 注册表下发；这里注入最小字典，验证信息面板按状态渲染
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
          { key: 'baseline', name: '基线扫描', desc: '' },
          { key: 'host', name: '主机扫描', desc: '' },
          { key: 'web', name: 'Web扫描', desc: '' },
        ],
        status: { not_started: '未开始', testing: '初测中', ignored: '已忽略' },
        actions: {},
        action_names: {},
      },
    })
    getMock.mockReset()
    putMock.mockReset()
    getMock.mockImplementation(async (url: string) => {
      if (url === '/dict/test_type') return { data: [{ name: '基线扫描' }] }
      if (url === '/groups') return { data: [{ name: '安全部' }] }
      if (url.startsWith('/assets/')) {
        return { data: { id: Number(url.split('/').pop()), name: '资产A', department: '安全部' } }
      }
      return { data: [] }
    })
  })

  function mountPanel(mode: 'view' | 'create' | 'edit', plan: NonpenPlan | null = planFixture()) {
    return mount(NonpenPlanInfoPanel, {
      props: { mode, plan },
      global: { plugins: [ElementPlus] },
    })
  }

  // 只读渲染与编辑保存契约与工单信息面板逐字同构，集中到共享 helper
  describePlanPanelCommon({
    suite: 'NonpenPlanInfoPanel 漏扫工单信息面板',
    readOnlyTexts: ['商城系统', 'T-20260901-2', '初测中'],
    editTestId: 'nonpen-info-edit',
    saveTestId: 'nonpen-info-save',
    putUrl: '/nonpen-plans/9',
    readonlyFields: ['items', 'linked'],
    editedSystemName: '商城系统V2',
    putResponse: () => planFixture({ system_name: '商城系统V2' }),
    mountPanel,
  })

  it('新增模式缺少测试系统或工单来源时不提交', async () => {
    const wrapper = mountPanel('create', null)
    await flushPromises()

    await wrapper.find('[data-test="nonpen-info-save"]').trigger('click')
    await flushPromises()
    expect(putMock).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('只读模式按基础信息 / 时间节点概览 / 资产说明分区渲染并展示三张测试项卡片', async () => {
    const wrapper = mountPanel('view')
    await flushPromises()

    expect(wrapper.text()).toContain('基础信息')
    expect(wrapper.text()).toContain('时间节点与执行概览')
    expect(wrapper.text()).toContain('关联资产与说明')
    expect(wrapper.text()).toContain('参与统计 2 / 3 项')
    expect(wrapper.findAllComponents({ name: 'StatCard' }).length).toBe(3)
    wrapper.unmount()
  })

  it('新增表单使用轻分组单卡并标注各测试项纳入统计 / 忽略', async () => {
    const wrapper = mountPanel('create', null)
    await flushPromises()

    expect(wrapper.find('.form-single-card').exists()).toBe(true)
    expect(wrapper.text()).toContain('基础信息')
    expect(wrapper.text()).toContain('扫描测试项')
    const vm = wrapper.vm as unknown as { form: { test_items: string[] } }
    vm.form.test_items = ['baseline']
    await flushPromises()
    expect(wrapper.text()).toContain('纳入统计')
    wrapper.unmount()
  })
})
