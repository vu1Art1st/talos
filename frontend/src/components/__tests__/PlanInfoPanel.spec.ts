// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'

import { clientMockFactory, getMock, postMock, putMock } from '../../__tests__/helpers/clientMock'
import { describePlanPanelCommon } from '../../__tests__/helpers/planPanelCommon'
import { applyDictMeta } from '../../utils/colors'

vi.mock('../../api/client', () => clientMockFactory())

const authState = vi.hoisted(() => ({ id: 1, permissions: ['*'] as string[] }))
vi.mock('../../stores/auth', () => ({
  useAuthStore: () => ({
    user: { id: authState.id, permissions: authState.permissions },
    meta: null,
    fetchMeta: vi.fn().mockResolvedValue({}),
    hasPerm: () => true,
  }),
}))

import PlanInfoPanel from '../PlanInfoPanel.vue'
import type { TestingPlan } from '../../types'

function planFixture(overrides: Partial<TestingPlan> = {}): TestingPlan {
  return {
    id: 7,
    plan_name: '商城系统渗透测试计划',
    system_name: '商城系统',
    test_type: '黑盒',
    department: '安全部',
    receive_time: '2026-09-01',
    ticket_time: '2026-08-30',
    ticket_id_manual: '',
    ticket_id: 'T-20260901-1',
    first_test_done_time: '',
    retest_notice_time: '',
    retest_done_time: '',
    status: 20,
    asset_ids: [],
    stat_critical: 0,
    stat_high: 0,
    stat_medium: 0,
    stat_low: 0,
    est_mandays: 1,
    actual_mandays: 1,
    actual_mandays_override: false,
    create_nonpen: false,
    nonpen_test_items: [],
    target_urls: [],
    detail: '',
    testers: [{ id: 1, username: 'admin' }],
    vuls: [],
    reports: [],
    retest_rounds: [],
    retest_round_count: 0,
    ...overrides,
  }
}

describe('PlanInfoPanel 工单信息面板', () => {
  beforeEach(() => {
    authState.permissions = ['*']
    // 测试项卡片由 /meta 下发的字典渲染（组件不持镜像数据），这里补最小 meta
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
          { key: 'baseline', name: '基线扫描', desc: '基线' },
          { key: 'host', name: '主机漏洞扫描', desc: '主机' },
          { key: 'web', name: 'Web漏洞扫描', desc: 'Web' },
        ],
        status: {}, actions: {}, action_names: {},
      },
    } as never)
    getMock.mockReset()
    postMock.mockReset()
    putMock.mockReset()
    getMock.mockImplementation(async (url: string) => {
      if (url === '/dict/test_type') return { data: [{ name: '黑盒' }] }
      if (url === '/groups') return { data: [{ name: '安全部' }] }
      if (url.startsWith('/assets/')) {
        return { data: { id: Number(url.split('/').pop()), name: '资产A', department: '安全部' } }
      }
      return { data: [] }
    })
  })

  function mountPanel(mode: 'view' | 'create' | 'edit', plan: TestingPlan | null = planFixture()) {
    return mount(PlanInfoPanel, {
      props: { mode, plan },
      global: { plugins: [ElementPlus] },
    })
  }

  it('无操作权限时只读模式不显示编辑入口', async () => {
    authState.permissions = []
    const wrapper = mountPanel('view', planFixture({ testers: [] }))
    await flushPromises()

    expect(wrapper.find('[data-test="plan-info-edit"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('只读模式按基础信息 / 时间节点 / 资产目标 / 漏洞投入分区渲染', async () => {
    const wrapper = mountPanel('view', planFixture({
      stat_critical: 2, stat_high: 6, stat_medium: 8, stat_low: 2,
      est_mandays: 6, actual_mandays: 5.5, retest_round_count: 3,
      target_urls: ['https://sso.example.com'],
      detail: '覆盖统一认证与单点登录',
    }))
    await flushPromises()

    const text = wrapper.text()
    for (const section of ['基础信息', '时间节点', '关联资产与目标', '漏洞与投入']) {
      expect(text).toContain(section)
    }
    expect(text).toContain('复测轮数：3 轮')
    expect(text).toContain('https://sso.example.com')
    expect(text).toContain('覆盖统一认证与单点登录')
    expect(wrapper.findAllComponents({ name: 'ElCard' }).length).toBe(4)
    wrapper.unmount()
  })

  it('新增表单以轻分组单卡渲染基础归属、时间工作量、漏洞统计与目标说明分组', async () => {
    const wrapper = mountPanel('create', null)
    await flushPromises()

    expect(wrapper.find('.form-single-card').exists()).toBe(true)
    const text = wrapper.text()
    for (const sec of ['基础与归属', '时间与工作量', '漏洞等级统计', '漏扫基线与目标说明']) {
      expect(text).toContain(sec)
    }
    wrapper.unmount()
  })

  // 只读渲染与编辑保存契约与漏扫信息面板逐字同构，集中到共享 helper
  describePlanPanelCommon({
    suite: 'PlanInfoPanel 工单信息面板',
    readOnlyTexts: ['商城系统', 'T-20260901-1'],
    editTestId: 'plan-info-edit',
    saveTestId: 'plan-info-save',
    putUrl: '/testing-plans/7',
    readonlyFields: ['testers', 'vuls', 'reports'],
    editedSystemName: '商城系统V2',
    putResponse: () => planFixture({ system_name: '商城系统V2' }),
    mountPanel,
  })

  it('编辑态状态默认只读，输入确认文本后解锁并提交强制修改标记', async () => {
    const prompt = vi.spyOn(ElMessageBox, 'prompt').mockResolvedValue({
      value: '我确认修改', action: 'confirm',
    } as never)
    putMock.mockResolvedValue({ data: planFixture({ status: 65 }) })
    const wrapper = mountPanel('edit', planFixture({ vuls: [{ id: 11 } as never] }))
    await flushPromises()

    const findStatusSelect = () => wrapper.findAllComponents({ name: 'ElSelect' })
      .find((select) => select.attributes('data-test') === 'plan-status-select')
    expect(findStatusSelect()?.props('disabled')).toBe(true)
    await wrapper.find('[data-test="plan-force-status"]').trigger('click')
    await flushPromises()

    const options = prompt.mock.calls[0]?.[2] as { inputValidator: (v: string) => boolean | string }
    expect(options.inputValidator('错误文本')).toContain('我确认修改')
    expect(options.inputValidator('我确认修改')).toBe(true)
    expect(findStatusSelect()?.props('disabled')).toBe(false)

    const vm = wrapper.vm as unknown as { form: TestingPlan }
    vm.form.status = 65
    await wrapper.find('[data-test="plan-info-save"]').trigger('click')
    await flushPromises()

    const [, body] = putMock.mock.calls[0] as [string, Record<string, unknown>]
    expect(body.force_status).toBe(true)
    expect(body.force_status_confirmation).toBe('我确认修改')
    prompt.mockRestore()
    wrapper.unmount()
  })

  // ---- 新增态必填约束与「无漏扫基线」排他机制 ----
  //
  // 为什么只断言「规则已挂载 + 字段级校验结果」，而不是点保存后断言未提交：
  // jsdom 下 element-plus 的 form.validate() 会静默通过（字段级 validate 拒绝值却是 undefined，
  // 表单层吞掉了），真实浏览器已实测会拦截并逐项提示（见 e2e/ 手工验证）。业务代码按真实
  // 运行时语义编写，单测这里只锁「规则挂在哪些字段上」「字段级校验给出的提示」，不为单测环境
  // 改业务实现。

  function fillRequired(vm: { form: TestingPlan }) {
    Object.assign(vm.form, {
      plan_name: '商城系统渗透测试计划',
      system_name: '商城系统',
      test_type: '黑盒',
      department: '安全部',
      ticket_time: '2026-08-30',
      receive_time: '2026-09-01',
      asset_ids: [1],
      est_mandays: 1,
    })
  }

  type RuleValidator = (
    rule: unknown, value: unknown, callback: (err?: Error) => void,
  ) => void

  /** 取表单实际生效的规则（与运行时同一份），用于断言挂载与逐条驱动 */
  function rulesOf(wrapper: ReturnType<typeof mountPanel>): Record<string, Array<{
    required?: boolean
    message?: string
    validator?: RuleValidator
  }>> {
    const form = wrapper.findComponent({ name: 'ElForm' })
    return form.props('rules') as never
  }

  /** 驱动某字段的自定义 validator，返回提示文案；无错误返回 true */
  function runValidator(
    wrapper: ReturnType<typeof mountPanel>,
    prop: string,
    value: unknown,
  ): true | string {
    const rule = rulesOf(wrapper)[prop]?.find((r) => typeof r.validator === 'function')
    expect(rule, `字段 ${prop} 应挂载自定义 validator`).toBeTruthy()
    let message: true | string = true
    rule!.validator!(undefined, value, (err?: Error) => {
      if (err) message = err.message
    })
    return message
  }

  /** 该字段是否被标为必填（必填星号即由此渲染） */
  function requiredLabels(wrapper: ReturnType<typeof mountPanel>): unknown[] {
    return wrapper.findAllComponents({ name: 'ElFormItem' })
      .filter((item) => item.classes().includes('is-required'))
      .map((item) => item.props('label'))
  }

  /** jsdom 下 el-radio-button 需驱动内部 input 的 change 才能绑定 v-model */
  async function chooseNonpen(
    wrapper: ReturnType<typeof mountPanel>,
    choice: 'create' | 'none',
  ) {
    await wrapper.find(`[data-test="nonpen-choice-${choice}"] input`).trigger('change')
    await flushPromises()
  }

  it('新增态把必填规则挂到图示字段上（未填即拦截）', async () => {
    const wrapper = mountPanel('create', null)
    await flushPromises()

    // 必填星号：图示勾选的字段全部标为必填
    const labels = requiredLabels(wrapper)
    for (const label of ['计划名称', '关联资产', '测试系统', '测试类型', '所属部门',
      '工单提起', '需求接收', '预估人天', '漏扫基线']) {
      expect(labels, `「${label}」应标为必填`).toContain(label)
    }
    // 规则本身：这些字段在新增态一律 required
    const rules = rulesOf(wrapper)
    for (const prop of ['plan_name', 'asset_ids', 'system_name', 'test_type',
      'department', 'ticket_time', 'receive_time', 'est_mandays', 'create_nonpen']) {
      expect(rules[prop]?.some((r) => r.required), `${prop} 应挂必填规则`).toBe(true)
    }
    // 预估人天默认 0 与「未填写」不可区分：0 必须被拒
    expect(runValidator(wrapper, 'est_mandays', 0)).toContain('预估人天')
    expect(runValidator(wrapper, 'est_mandays', 1.5)).toBe(true)
    // 漏扫基线未二选一即拒
    expect(runValidator(wrapper, 'create_nonpen', false)).toContain('漏扫基线')
    wrapper.unmount()
  })

  it('编辑态不挂新增必填规则，存量缺字段工单仍可保存', async () => {
    const wrapper = mountPanel('edit', planFixture({
      plan_name: '', test_type: '', department: '', ticket_time: '',
      receive_time: '', asset_ids: [], est_mandays: 0,
    }))
    await flushPromises()

    // 编辑态只剩既有的「测试系统」必填，新增态的其余约束一律不挂
    expect(requiredLabels(wrapper)).toEqual(['测试系统'])
    const rules = rulesOf(wrapper)
    for (const prop of ['plan_name', 'asset_ids', 'test_type', 'department',
      'ticket_time', 'receive_time', 'est_mandays', 'create_nonpen']) {
      expect(rules[prop], `编辑态不应给 ${prop} 挂规则`).toBeUndefined()
    }
    wrapper.unmount()
  })

  it('漏扫基线必须二选一；选「无漏扫基线」后放行且不带联动参数', async () => {
    postMock.mockResolvedValue({ data: planFixture({ id: 9 }) })
    const wrapper = mountPanel('create', null)
    await flushPromises()
    const vm = wrapper.vm as unknown as { form: TestingPlan }
    fillRequired(vm)
    await flushPromises()

    // 其余必填项已填，仅剩「漏扫基线」未选 → 仍被拒
    expect(runValidator(wrapper, 'create_nonpen', false)).toContain('漏扫基线')
    expect(wrapper.text()).toContain('请选择是否需要同步创建漏扫基线工单')

    await chooseNonpen(wrapper, 'none')
    expect(runValidator(wrapper, 'create_nonpen', false)).toBe(true)
    await wrapper.find('[data-test="plan-info-save"]').trigger('click')
    await flushPromises()

    expect(postMock).toHaveBeenCalledTimes(1)
    const [, body] = postMock.mock.calls[0] as [string, Record<string, unknown>]
    expect(body.create_nonpen).toBe(false)
    expect(body.nonpen_test_items).toEqual([])
    expect(wrapper.text()).toContain('已确认本工单无需漏扫基线')
    wrapper.unmount()
  })

  it('选「创建漏扫基线工单」后必须至少勾一个测试项，且与「无漏扫基线」互斥', async () => {
    postMock.mockResolvedValue({ data: planFixture({ id: 9 }) })
    const wrapper = mountPanel('create', null)
    await flushPromises()
    const vm = wrapper.vm as unknown as { form: TestingPlan }
    fillRequired(vm)
    await flushPromises()

    await chooseNonpen(wrapper, 'create')
    // 选「创建」但未勾测试项 → 被拒
    expect(wrapper.findAll('.test-item-check').length).toBeGreaterThan(0)
    expect(runValidator(wrapper, 'nonpen_test_items', [])).toContain('非渗透测试项')

    await wrapper.findAll('.test-item-check')[0].trigger('click')
    await flushPromises()
    expect(runValidator(wrapper, 'nonpen_test_items', vm.form.nonpen_test_items)).toBe(true)
    await wrapper.find('[data-test="plan-info-save"]').trigger('click')
    await flushPromises()
    expect(postMock).toHaveBeenCalledTimes(1)
    const [, body] = postMock.mock.calls[0] as [string, Record<string, unknown>]
    expect(body.create_nonpen).toBe(true)
    expect(body.nonpen_test_items).toHaveLength(1)

    // 切到「无漏扫基线」后测试项被清空且区块收起
    await chooseNonpen(wrapper, 'none')
    expect(wrapper.findAll('.test-item-check')).toHaveLength(0)
    expect(vm.form.create_nonpen).toBe(false)
    expect(vm.form.nonpen_test_items).toEqual([])
    wrapper.unmount()
  })
})
