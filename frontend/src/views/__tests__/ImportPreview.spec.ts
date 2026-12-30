// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createPinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  clientMockFactory,
  getMock,
  postMock,
} from '../../__tests__/helpers/clientMock'

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({ params: { id: '1' }, path: '/reports/imports/1', fullPath: '/reports/imports/1' }),
    useRouter: () => ({
      push: vi.fn().mockResolvedValue(undefined),
      replace: vi.fn().mockResolvedValue(undefined),
    }),
  }
})

vi.mock('../../api/client', () => clientMockFactory())

import ImportPreview from '../ImportPreview.vue'

const DialogStub = {
  props: ['modelValue', 'title'],
  template: '<div v-if="modelValue"><h2>{{ title }}</h2><slot /><slot name="footer" /></div>',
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

describe('ImportPreview 认领者确认', () => {
  beforeEach(() => {
    getMock.mockReset()
    postMock.mockReset()
    getMock.mockImplementation(async (url: string) => {
      if (url === '/meta') return { data: metaFixture() }
      if (url === '/assets' || url === '/reports' || url === '/testing-plans') {
        return { data: { items: [], total: 0 } }
      }
      if (url === '/imports/1') {
        return {
          data: {
            batch: {
              id: 1,
              filename: '商城系统报告.docx',
              status: 'parsed',
              doc_kind: 'report',
              meta_json: { system_name: '商城系统' },
            },
            records: [{
              id: 10,
              status: 'parsed',
              title: '测试漏洞',
              level: 30,
              vul_type: 75,
              affected_url: '',
            }],
          },
        }
      }
      if (url === '/imports/level-mismatches') return { data: [] }
      if (url === '/imports/1/duplicate-report') return { data: { duplicate: false } }
      return { data: [] }
    })
    postMock.mockImplementation(async (url: string) => {
      if (url === '/imports/tester-preview') {
        return {
          data: {
            groups: [{
              plan_id: null,
              ticket_id: '',
              system_name: '商城系统',
              will_create_plan: true,
              batch_ids: [1],
              existing_testers: [],
              candidates: [{ id: 2, username: 'u2', realname: '候选甲', batch_ids: [1] }],
              unmatched_names: [],
            }],
          },
        }
      }
      if (url === '/imports/1/confirm') return { data: { msg: '确认成功' } }
      return { data: {} }
    })
  })

  it('确认前展示认领者弹窗并提交勾选人员', async () => {
    const wrapper = mount(ImportPreview, {
      global: {
        plugins: [ElementPlus, createPinia()],
        stubs: { 'el-dialog': DialogStub, Back: true },
      },
    })
    await flushPromises()

    const confirmButton = wrapper.findAll('button').find((button) => button.text().includes('确认入库'))
    expect(confirmButton).toBeTruthy()
    await confirmButton!.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('确认工单认领者')
    expect(wrapper.text()).toContain('确认时将新建工单，当前无认领者')
    expect(wrapper.text()).toContain('候选甲')

    const dialogConfirm = wrapper.findAll('button')
      .filter((button) => button.text().includes('确认入库'))
      .at(-1)
    await dialogConfirm!.trigger('click')
    await flushPromises()

    const submitCall = postMock.mock.calls.find(([url]) => url === '/imports/1/confirm')
    expect(submitCall).toBeTruthy()
    expect(submitCall?.[1]).toMatchObject({
      record_ids: [10],
      tester_user_ids: [2],
    })
    wrapper.unmount()
  })

  it('关联报告下拉仅展示与当前批次工单及初测/复测类型匹配的报告', async () => {
    getMock.mockImplementation(async (url: string) => {
      if (url === '/meta') return { data: metaFixture() }
      if (url === '/assets') return { data: { items: [], total: 0 } }
      if (url === '/testing-plans') return { data: { items: [{ id: 5, system_name: '商城系统' }], total: 1 } }
      if (url === '/reports') {
        return {
          data: {
            items: [
              { id: 21, title: '商城系统渗透测试报告', testing_plan_id: 5 },
              { id: 22, title: '商城系统渗透测试复测报告', testing_plan_id: 5 },
              { id: 23, title: '其他系统渗透测试报告', testing_plan_id: 9 },
            ],
            total: 3,
          },
        }
      }
      if (url === '/imports/1') {
        return {
          data: {
            batch: {
              id: 1, filename: '20261220商城系统渗透测试复测报告.docx', status: 'parsed',
              doc_kind: 'report', meta_json: { system_name: '商城系统', is_retest: true },
            },
            records: [{ id: 10, status: 'parsed', title: '测试漏洞', level: 30, vul_type: 75, affected_url: '' }],
          },
        }
      }
      if (url === '/imports/level-mismatches') return { data: [] }
      if (url === '/imports/1/duplicate-report') return { data: { duplicate: false } }
      return { data: [] }
    })
    const wrapper = mount(ImportPreview, {
      global: { plugins: [ElementPlus, createPinia()], stubs: { 'el-dialog': DialogStub, Back: true } },
    })
    await flushPromises()

    const vm = wrapper.vm as unknown as { planId: number | null; compatibleReports: Array<{ id: number }> }
    expect(vm.compatibleReports.map((r) => r.id)).toEqual([22])
    vm.planId = 5
    await flushPromises()
    expect(vm.compatibleReports.map((r) => r.id)).toEqual([22])
    wrapper.unmount()
  })
})
