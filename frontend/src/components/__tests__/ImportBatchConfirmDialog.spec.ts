// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ElMessageBox } from 'element-plus'

vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<typeof import('element-plus')>()
  return { ...actual, ElMessageBox: { ...actual.ElMessageBox, confirm: vi.fn() } }
})

import {
  clientMockFactory,
  getMock,
  postMock,
} from '../../__tests__/helpers/clientMock'

vi.mock('../../api/client', () => clientMockFactory())

import ImportBatchConfirmDialog from '../ImportBatchConfirmDialog.vue'

const DialogStub = {
  props: ['modelValue', 'title'],
  template: '<div v-if="modelValue"><h2>{{ title }}</h2><slot /><slot name="footer" /></div>',
}

function previewGroups() {
  return [{
    plan_id: 10,
    ticket_id: 'T-1',
    system_name: '商城系统',
    will_create_plan: false,
    batch_ids: [11],
    existing_testers: [{ id: 1, username: 'admin', realname: '管理员' }],
    candidates: [{ id: 2, username: 'u2', realname: '候选甲', batch_ids: [11] }],
    unmatched_names: [],
  }]
}

describe('ImportBatchConfirmDialog', () => {
  beforeEach(() => {
    getMock.mockReset()
    postMock.mockReset()
    getMock.mockImplementation(async (url: string) => {
      if (url === '/assets' || url === '/testing-plans') {
        return { data: { items: [], total: 0 } }
      }
      return { data: [] }
    })
    postMock.mockImplementation(async (url: string) => {
      if (url === '/imports/level-mismatches') return { data: [] }
      if (url === '/imports/tester-preview') return { data: { groups: previewGroups() } }
      if (url === '/imports/batch-confirm') {
        return {
          data: {
            confirmed: 1,
            skipped: 0,
            failed: 0,
            report_ids: [101],
            details: [],
          },
        }
      }
      return { data: {} }
    })
  })

  it('确认前进入认领者步骤，并按批次提交勾选人员', async () => {
    const wrapper = mount(ImportBatchConfirmDialog, {
      props: { modelValue: true, batchIds: [11] },
      global: {
        plugins: [ElementPlus],
        stubs: { 'el-dialog': DialogStub },
      },
    })
    await flushPromises()

    const firstAction = wrapper.findAll('button').find((button) => button.text().includes('确认入库'))
    expect(firstAction).toBeTruthy()
    await firstAction!.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('确认工单认领者')
    expect(wrapper.text()).toContain('当前认领者')
    expect(wrapper.text()).toContain('候选甲')

    const confirmAction = wrapper.findAll('button').find((button) => button.text().includes('确认入库'))
    await confirmAction!.trigger('click')
    await flushPromises()

    const submitCall = postMock.mock.calls.find(([url]) => url === '/imports/batch-confirm')
    expect(submitCall).toBeTruthy()
    expect(submitCall?.[1]).toMatchObject({
      batch_ids: [11],
      tester_selections: [{ batch_id: 11, user_ids: [2] }],
    })
    wrapper.unmount()
  })

  it('批量确认遇业务指纹重复时询问用户，确认后以 allow_duplicate 重提', async () => {
    const confirmMock = vi.mocked(ElMessageBox.confirm)
    confirmMock.mockResolvedValue('confirm' as never)
    let calls = 0
    postMock.mockImplementation(async (url: string) => {
      if (url === '/imports/tester-preview') return { data: { groups: [] } }
      if (url === '/imports/batch-confirm') {
        calls += 1
        if (calls === 1) {
          return {
            data: {
              confirmed: 0, skipped: 0, failed: 1, report_ids: [],
              details: [{ batch_id: 11, filename: 'a.docx', status: 'failed', detail: '检测到历史上传过相同报告' }],
            },
          }
        }
        return { data: { confirmed: 1, skipped: 0, failed: 0, report_ids: [101], details: [] } }
      }
      return { data: {} }
    })

    const wrapper = mount(ImportBatchConfirmDialog, {
      props: { modelValue: true, batchIds: [11] },
      global: { plugins: [ElementPlus], stubs: { 'el-dialog': DialogStub } },
    })
    await flushPromises()
    const btn = wrapper.findAll('button').find((b) => b.text().includes('确认入库'))
    await btn!.trigger('click')
    await flushPromises()

    expect(calls).toBe(2)
    const submits = postMock.mock.calls.filter(([u]) => u === '/imports/batch-confirm')
    expect(submits[0]?.[1]).toMatchObject({ allow_duplicate: false })
    expect(submits[1]?.[1]).toMatchObject({ allow_duplicate: true })
    expect(wrapper.emitted('success')?.[0]?.[0]).toMatchObject({ confirmed: 1 })
    wrapper.unmount()
  })
})
