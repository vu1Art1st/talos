// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'

import { clientMockFactory, getMock } from '../../__tests__/helpers/clientMock'
import { expectMountSmoke } from '../../__tests__/helpers/viewSmoke'

// mock 路由：报告 ID 来自路由参数。组件经 useAuthStore → stores/auth.ts → router/index.ts
// 间接依赖 createRouter/createWebHistory，故用 importOriginal 保留真实导出、仅覆盖 hook。
vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({ params: { id: '1' }, path: '/reports/1', fullPath: '/reports/1', query: {} }),
    useRouter: () => ({
      push: vi.fn().mockResolvedValue(undefined),
      replace: vi.fn().mockResolvedValue(undefined),
      back: vi.fn(),
    }),
    // 离页守卫需要真实路由上下文；冒烟用例只验证渲染与加载，故替换为 no-op
    onBeforeRouteLeave: vi.fn(),
  }
})

// mock 导出任务 composable：报告编辑器对它仅有提交/轮询调用，冒烟无需真实行为
vi.mock('../../composables/useExportJobs', () => ({
  useExportJobs: () => ({
    fetchJobs: vi.fn(async () => []),
    submitExport: vi.fn(async () => true),
    downloadJob: vi.fn(),
    removeExportJob: vi.fn(),
  }),
}))

// mock axios client：报告详情返回最小可渲染结构，其余接口返回空数据
vi.mock('../../api/client', () => clientMockFactory())

import type { ReportDetail } from '../../types'
import ReportEditor from '../ReportEditor.vue'

function reportFixture() {
  return {
    id: 1, title: '商城系统渗透测试报告', project_name: '商城系统', customer: '',
    author: '邢博宇、管理员、许宁安', test_start: '', test_end: '', target_ip: '',
    revision: 0, version: 1, actual_mandays: 0, testing_plan_id: null,
    sections: [{ id: 1, order: 0, title: '测试结论', content_html: '<p>结论</p>', vul_id: null }],
  }
}

function metaFixture() {
  return {
    vul_type: {}, vul_level: {}, vul_status: {}, vul_source: {}, vul_layer: {},
    asset_sec_level: {}, asset_status: {}, system_type: [], url_tag: {},
    testing_plan_status: {}, import_batch_status: {},
    import_record_status: {}, export_job_status: {}, permissions: [],
    colors: {
      vul_level: {}, vul_status: {}, vul_type: {}, testing_plan_status: {},
      asset_status: {}, url_tag: {}, nonpen_item: {},
      import_batch_status: {}, import_record_status: {}, export_job_status: {},
    },
    nonpen: { items: [], status: {}, actions: {}, action_names: {} },
  }
}

describe('ReportEditor 视图', () => {
  beforeEach(() => {
    getMock.mockReset()
    getMock.mockImplementation(async (url: string) => {
      if (url === '/reports/1') return { data: reportFixture() }
      if (url === '/meta') return { data: metaFixture() }
      return { data: [] }
    })
  })

  afterEach(() => {
    // 视图的导出轮询 setInterval 需随用例清理，避免泄漏到其它用例
    vi.clearAllTimers()
  })

  it('挂载不抛错，首屏加载报告详情并渲染章节标题', async () => {
    const wrapper = await expectMountSmoke({
      mountView: () => mount(ReportEditor, {
        global: {
          plugins: [ElementPlus, createPinia()],
          // 富文本/漏洞录入等重子组件替换为占位，冒烟只验证编辑器自身
          stubs: {
            RichEditor: { template: '<div class="rich-stub" />' },
            VulnFormPanel: { template: '<div class="vuln-stub" />' },
            VulnRetestPanel: { template: '<div class="retest-stub" />' },
            FilePreviewDialog: { template: '<div class="file-preview-stub" />' },
          },
        },
      }),
      expectedUrls: ['/reports/1'],
      expectedTexts: ['测试结论', '已保存'],
    })
    wrapper.unmount()
  })

  it('报告作者只读展示自动结果，不再加载用户选项', async () => {
    const wrapper = mount(ReportEditor, {
      global: {
        plugins: [ElementPlus, createPinia()],
        stubs: {
          RichEditor: { template: '<div class="rich-stub" />' },
          VulnFormPanel: { template: '<div class="vuln-stub" />' },
          VulnRetestPanel: { template: '<div class="retest-stub" />' },
          FilePreviewDialog: { template: '<div class="file-preview-stub" />' },
        },
      },
    })
    await flushPromises()

    const authorInput = wrapper.find('input[readonly]')
    expect(authorInput.exists()).toBe(true)
    expect((authorInput.element as HTMLInputElement).value).toBe('邢博宇、管理员、许宁安')
    expect(getMock.mock.calls.some(([url]) => url === '/users/options')).toBe(false)
    wrapper.unmount()
  })
  it('初测报告展示快照「未修复」状态且不渲染实时复测面板', async () => {
    getMock.mockImplementation(async (url: string) => {
      if (url === '/reports/1') return { data: reportFixture() }
      if (url === '/reports/1/vuln-states') {
        return {
          data: [{
            vul_id: 77, status: 10, is_retest: false, vul_type: 1, level: 20,
            display_status_label: '未修复', snapshot_frozen: true, can_edit: false,
          }],
        }
      }
      if (url === '/meta') return { data: metaFixture() }
      return { data: [] }
    })
    const rep: ReportDetail = reportFixture()
    rep.sections = [{ id: 2, order: 0, title: 'SQL注入', content_html: '<p>正文</p>', vul_id: 77 }]
    getMock.mockImplementation(async (url: string) => {
      if (url === '/reports/1') return { data: rep }
      if (url === '/reports/1/vuln-states') {
        return { data: [{ vul_id: 77, status: 10, is_retest: false, vul_type: 1, level: 20, display_status_label: '未修复', snapshot_frozen: true }] }
      }
      if (url === '/meta') return { data: metaFixture() }
      return { data: [] }
    })
    const wrapper = mount(ReportEditor, {
      global: {
        plugins: [ElementPlus, createPinia()],
        stubs: {
          RichEditor: { template: '<div class="rich-stub" />' },
          VulnRetestPanel: { template: '<div class="retest-stub" />' },
          FilePreviewDialog: { template: '<div class="file-preview-stub" />' },
        },
      },
    })
    await flushPromises()
    expect(wrapper.find('.retest-stub').exists()).toBe(false)
    expect(wrapper.text()).toContain('未修复')
    wrapper.unmount()
  })

  it('已冻结复测报告显示冻结快照说明且只读复测内容，不显示实时操作面板', async () => {
    const rep: ReportDetail = { ...reportFixture(), title: '商城系统渗透测试复测报告', snapshot_frozen: true }
    rep.sections = [{ id: 3, order: 0, title: '越权访问', content_html: '<p>正文</p>', vul_id: 88 }]
    getMock.mockImplementation(async (url: string) => {
      if (url === '/reports/1') return { data: rep }
      if (url === '/reports/1/vuln-states') {
        return {
          data: [{
            vul_id: 88, status: 50, is_retest: true, display_status_label: '复测未通过',
            retest_html: '<p>本轮验证未通过</p>', snapshot_frozen: true,
          }],
        }
      }
      if (url === '/meta') return { data: metaFixture() }
      return { data: [] }
    })
    const wrapper = mount(ReportEditor, {
      global: {
        plugins: [ElementPlus, createPinia()],
        stubs: {
          RichEditor: { template: '<div class="rich-stub" />' },
          VulnRetestPanel: { template: '<div class="retest-stub" />' },
          FilePreviewDialog: { template: '<div class="file-preview-stub" />' },
        },
      },
    })
    await flushPromises()
    expect(wrapper.find('.retest-stub').exists()).toBe(false)
    expect(wrapper.text()).toContain('本轮验证未通过')
    expect(wrapper.text()).toContain('已冻结快照')
    wrapper.unmount()
  })
})
