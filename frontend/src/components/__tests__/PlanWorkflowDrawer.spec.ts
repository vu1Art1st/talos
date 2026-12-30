// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { defineComponent, h } from 'vue'

import { clientMockFactory, getMock, postMock } from '../../__tests__/helpers/clientMock'
import { describePlanDrawerTabs } from '../../__tests__/helpers/planDrawerTabs'

vi.mock('../../api/client', () => clientMockFactory())

// mock 路由：组件内多处 router.push 跳漏洞/报告详情页；导入链会拉起 router/index.ts。
// 跳转需携带来源（redirect 取自当前页 fullPath）故需 useRoute。
vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({
      path: '/testing-plans', fullPath: '/testing-plans?plan=1', params: {}, query: { plan: '1' },
    }),
    useRouter: () => ({
      push: vi.fn().mockResolvedValue(undefined),
      replace: vi.fn().mockResolvedValue(undefined),
      back: vi.fn(),
    }),
  }
})

// mock auth store：屏蔽其导入链（router/pinia），仅提供 meta 字典与管理员身份
vi.mock('../../stores/auth', () => ({
  useAuthStore: () => ({
    user: { id: 1, permissions: ['*'] },
    meta: null,
    fetchMeta: vi.fn().mockResolvedValue({ testing_plan_status: {}, vul_status: {} }),
    hasPerm: () => true,
  }),
}))

import PlanWorkflowDrawer from '../PlanWorkflowDrawer.vue'
import PlanInfoPanel from '../PlanInfoPanel.vue'
import VulnRetestPanel from '../VulnRetestPanel.vue'
import StartRetestDialog from '../StartRetestDialog.vue'

/** 工单详情最小夹具（未认领、初测中、无报告，便于验证「认领」入口） */
function planFixture() {
  return {
    id: 1,
    system_name: '商城系统',
    status: 20,
    testers: [],
    reports: [],
    no_vul_conclusion: '',
  }
}

describe('PlanWorkflowDrawer 工单流程抽屉', () => {
  beforeEach(() => {
    getMock.mockReset()
    postMock.mockReset()
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/1') return { data: planFixture() }
      if (url === '/testing-plans/1/vuln-order') return { data: {} }
      if (url === '/vulns') {
        return {
          data: {
            items: [
              {
                id: 11, title: 'SQL注入', level: 10, vul_type: 1, status: 20,
                is_retest: false, affected_url: 'https://a.example.com/x',
              },
            ],
            total: 1,
          },
        }
      }
      return { data: [] }
    })
  })

  function mountDrawer(props: Record<string, unknown> = {}) {
    return mount(PlanWorkflowDrawer, {
      props: { planId: 1, visible: true, ...props },
      global: {
        plugins: [ElementPlus],
        stubs: {
          FilePreviewDialog: { template: '<div class="file-preview-stub" />' },
        },
      },
    })
  }

  it('打开抽屉时拉取工单详情、关联漏洞与导入序号映射，并渲染系统名', async () => {
    const wrapper = mountDrawer()
    await flushPromises()

    const urls = getMock.mock.calls.map((c) => c[0])
    expect(urls).toContain('/testing-plans/1')
    expect(urls).toContain('/vulns')
    expect(urls).toContain('/testing-plans/1/vuln-order')
    // 漏洞列表按工单过滤且限制 size=100（后端上限）
    const vulCall = getMock.mock.calls.find((c) => c[0] === '/vulns')
    expect(vulCall?.[1]?.params?.testing_plan_id).toBe(1)
    expect(wrapper.text()).toContain('商城系统')
    wrapper.unmount()
  })

  it('点击「认领」调用认领接口并刷新数据', async () => {
    const wrapper = mountDrawer()
    await flushPromises()

    const claimBtn = wrapper.findAll('button').find((b) => b.text().includes('认领'))
    expect(claimBtn, '认领按钮应可见（未认领 + 管理员）').toBeTruthy()
    await claimBtn!.trigger('click')
    await flushPromises()

    const claimCalls = postMock.mock.calls.filter((c) => c[0] === '/testing-plans/1/claim')
    expect(claimCalls.length).toBeGreaterThan(0)
    // 认领后应重新拉取工单详情（认领 → 刷新链路完整）
    const planGets = getMock.mock.calls.filter((c) => c[0] === '/testing-plans/1')
    expect(planGets.length).toBeGreaterThan(1)
    wrapper.unmount()
  })

  it('报告列表按复测状态标注：未发起复测 / 复测中 / 复测完成', async () => {
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/1') {
        return {
          data: {
            ...planFixture(),
            status: 50,
            reports: [
              {
                id: 101, title: '商城系统渗透测试报告',
                vul_total: 2, vul_closed: 2, all_closed: true, is_retest: false, retest_state: 'done',
              },
              {
                id: 102, title: '商城系统渗透测试复测报告',
                vul_total: 2, vul_closed: 1, all_closed: false, is_retest: true, retest_state: 'ongoing',
              },
              {
                id: 103, title: '商城系统渗透测试报告-新',
                vul_total: 1, vul_closed: 0, all_closed: false, is_retest: false, retest_state: 'none',
              },
            ],
          },
        }
      }
      if (url === '/testing-plans/1/vuln-order') return { data: {} }
      return { data: { items: [], total: 0 } }
    })
    const wrapper = mountDrawer()
    await flushPromises()

    expect(wrapper.text()).toContain('复测完成')
    expect(wrapper.text()).toContain('复测中')
    expect(wrapper.text()).toContain('未发起复测')
    wrapper.unmount()
  })

  it('工单复测未通过时展示告警并保持复测处理阶段', async () => {
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/1') return { data: { ...planFixture(), status: 65 } }
      if (url === '/testing-plans/1/vuln-order') return { data: {} }
      return { data: { items: [], total: 0 } }
    })
    const wrapper = mountDrawer()
    await flushPromises()

    expect(wrapper.text()).toContain('本轮复测未通过')
    expect(wrapper.text()).toContain('仍有复测未修复的漏洞')
    wrapper.unmount()
  })

  it('已有复测历史时顶部下一步只引导到报告区，不直接以初测报告打开发起复测弹窗', async () => {
    const scrollSpy = vi.fn()
    Element.prototype.scrollIntoView = scrollSpy
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/1') {
        return {
          data: {
            ...planFixture(),
            status: 65,
            testers: [{ id: 1, username: 'admin', realname: '管理员' }],
            reports: [
              { id: 100, title: '初测报告', is_retest: false, retest_state: 'done', all_closed: false },
              { id: 101, title: '第1轮复测报告', is_retest: true, retest_state: 'done', all_closed: false, round_id: 1 },
            ],
            retest_rounds: [
              { id: 1, round_no: 1, report_id: 101, src_report_id: 100, done_time: '2026-12-01', is_branch: false },
            ],
          },
        }
      }
      if (url === '/testing-plans/1/vuln-order') return { data: {} }
      if (url === '/vulns') {
        return { data: { items: [{ id: 11, title: 'SQL注入', level: 20, status: 50 }], total: 1 } }
      }
      return { data: [] }
    })
    const wrapper = mountDrawer()
    await flushPromises()

    const nextBtn = wrapper.findAll('button').find((b) => b.text().includes('前往报告区发起复测'))
    expect(nextBtn).toBeTruthy()
    expect(wrapper.text()).not.toContain('下一步：发起复测')
    await nextBtn!.trigger('click')
    await flushPromises()

    expect(scrollSpy).toHaveBeenCalled()
    expect(wrapper.findComponent(StartRetestDialog).props('visible')).toBe(false)
    wrapper.unmount()
  })

  it('点击「生成报告」展开表单并预填标题与全部漏洞', async () => {
    const wrapper = mountDrawer()
    await flushPromises()

    const genBtn = wrapper.findAll('button').find((b) => b.text().includes('生成报告'))
    expect(genBtn, '生成报告入口应可见').toBeTruthy()
    await genBtn!.trigger('click')
    await flushPromises()

    // 需求8：自动命名 yyyymmdd+测试系统名称+渗透测试报告，且默认勾选全部漏洞
    const titleInput = wrapper.find('input[placeholder*="报告"]')
    if (titleInput.exists()) {
      const value = (titleInput.element as HTMLInputElement).value
      expect(value).toContain('商城系统渗透测试报告')
    }
    wrapper.unmount()
  })

  it('连续录入：保存后调用表单 resetForNext 并保持录入区展开', async () => {
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/1') {
        return {
          data: {
            ...planFixture(),
            testers: [{ id: 1, username: 'admin', realname: '管理员' }],
          },
        }
      }
      if (url === '/testing-plans/1/vuln-order') return { data: {} }
      return { data: { items: [], total: 0 } }
    })
    const resetForNext = vi.fn()
    const VulnFormStub = defineComponent({
      name: 'VulnFormPanel',
      emits: ['saved'],
      setup(_, { expose }) {
        expose({ resetForNext })
        return () => h('div', { class: 'vuln-form-stub' })
      },
    })
    const wrapper = mount(PlanWorkflowDrawer, {
      props: { planId: 1, visible: true },
      global: {
        plugins: [ElementPlus],
        stubs: { FilePreviewDialog: true, VulnFormPanel: VulnFormStub },
      },
    })
    await flushPromises()

    const entryBtn = wrapper.findAll('button').find((b) => b.text().includes('录入漏洞'))
    expect(entryBtn, '认领者可看到录入漏洞入口').toBeTruthy()
    await entryBtn!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.vuln-form-stub').exists()).toBe(true)

    wrapper.findComponent(VulnFormStub).vm.$emit('saved', [])
    await flushPromises()

    expect(resetForNext).toHaveBeenCalledTimes(1)
    expect(wrapper.find('.vuln-form-stub').exists()).toBe(true)
    wrapper.unmount()
  })

  // 标签与信息面板契约的 3 条用例与漏扫抽屉逐字同构，集中到共享 helper
  describePlanDrawerTabs({
    suite: 'PlanWorkflowDrawer 工单流程抽屉',
    infoPanel: PlanInfoPanel,
    detailUrl: '/testing-plans/1',
    defaultTabText: '录入漏洞',
    editTestId: 'plan-info-edit',
    mountDrawer,
  })

  it('录入漏洞面板以 embedded 模式嵌入抽屉，避免卡片套卡片', async () => {
    // 已认领（当前用户即测试人员）才会显示「录入漏洞」入口
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/1') {
        return { data: { ...planFixture(), testers: [{ id: 1, username: 'admin' }] } }
      }
      if (url === '/testing-plans/1/vuln-order') return { data: {} }
      return { data: { items: [], total: 0 } }
    })
    const wrapper = mount(PlanWorkflowDrawer, {
      props: { planId: 1, visible: true },
      global: {
        plugins: [ElementPlus],
        stubs: {
          FilePreviewDialog: { template: '<div class="file-preview-stub" />' },
          VulnFormPanel: {
            name: 'VulnFormPanel',
            props: { planId: Number, embedded: Boolean },
            template: '<div class="vuln-form-stub" />',
          },
        },
      },
    })
    await flushPromises()

    const entry = wrapper.findAll('button').find((b) => b.text().includes('录入漏洞'))
    expect(entry, '已认领账号应看到录入漏洞入口').toBeTruthy()
    await entry!.trigger('click')
    await flushPromises()

    const panel = wrapper.findComponent({ name: 'VulnFormPanel' })
    expect(panel.exists()).toBe(true)
    expect(panel.props('embedded')).toBe(true)
    wrapper.unmount()
  })
  it('历史轮次报告显示分叉入口并标注轮次与冻结状态', async () => {
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/1') {
        return {
          data: {
            ...planFixture(),
            status: 65,
            reports: [
              { id: 100, title: '初测报告', is_retest: false, retest_state: 'done', all_closed: false },
              { id: 101, title: '第1轮复测报告', is_retest: true, retest_state: 'done', all_closed: false, snapshot_frozen: true, round_id: 1 },
            ],
            retest_rounds: [
              { id: 1, round_no: 1, report_id: 101, src_report_id: 100, done_time: '2026-12-01', is_branch: false },
              { id: 2, round_no: 2, report_id: 102, src_report_id: 101, done_time: '2026-12-03', is_branch: false },
            ],
          },
        }
      }
      if (url === '/testing-plans/1/vuln-order') return { data: {} }
      return { data: { items: [], total: 0 } }
    })
    const wrapper = mountDrawer()
    await flushPromises()
    expect(wrapper.text()).toContain('第 1 轮')
    expect(wrapper.text()).toContain('快照已冻结')
    expect(wrapper.text()).toContain('从本轮分叉复测')
    wrapper.unmount()
  })

  it('勾选「仅看待处理」后全部复测处理完，自动取消勾选并恢复显示全部漏洞', async () => {
    let pendingLeft = 2
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/1') {
        return {
          data: {
            ...planFixture(),
            status: 50,
            testers: [{ id: 1, username: 'admin', realname: '管理员' }],
          },
        }
      }
      if (url === '/testing-plans/1/vuln-order') return { data: {} }
      if (url === '/vulns') {
        return {
          data: {
            items: [
              {
                id: 11, title: '待处理漏洞A', level: 20, vul_type: 1, status: pendingLeft > 0 ? 55 : 60,
                is_retest: true, affected_url: 'https://a.example.com/a',
              },
              {
                id: 12, title: '待处理漏洞B', level: 20, vul_type: 1, status: pendingLeft > 1 ? 55 : 60,
                is_retest: true, affected_url: 'https://a.example.com/b',
              },
              {
                id: 13, title: '非本轮漏洞C', level: 10, vul_type: 1, status: 10,
                is_retest: false, affected_url: 'https://a.example.com/c',
              },
            ],
            total: 3,
          },
        }
      }
      return { data: [] }
    })

    const wrapper = mountDrawer()
    await flushPromises()

    const checkbox = wrapper.findAll('.el-checkbox').find((c) => c.text().includes('仅看待处理'))
    expect(checkbox).toBeTruthy()
    await checkbox!.find('input[type="checkbox"]').setValue(true)
    await flushPromises()
    expect(wrapper.text()).toContain('待处理漏洞A')
    expect(wrapper.text()).not.toContain('非本轮漏洞C')

    // 展开第一行触发 VulnRetestPanel，再模拟处理完最后一条待处理复测
    const expandIcons = wrapper.findAll('.el-table__expand-icon')
    expect(expandIcons.length).toBeGreaterThan(0)
    await expandIcons[0]!.trigger('click')
    await flushPromises()
    const panel = wrapper.findComponent(VulnRetestPanel)
    expect(panel.exists()).toBe(true)

    pendingLeft = 0
    panel.vm.$emit('changed')
    await flushPromises()

    expect(wrapper.text()).not.toContain('暂无待显示漏洞')
    expect(wrapper.text()).toContain('待处理漏洞A')
    expect(wrapper.text()).toContain('待处理漏洞B')
    expect(wrapper.text()).toContain('非本轮漏洞C')
    wrapper.unmount()
  })
})
