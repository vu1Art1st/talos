// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { describe, expect, it } from 'vitest'

import ImportTesterConfirmPanel from '../ImportTesterConfirmPanel.vue'
import type {
  ImportTesterPreviewGroup,
  ImportTesterSelection,
} from '../../types'

function groupsFixture(): ImportTesterPreviewGroup[] {
  return [
    {
      plan_id: 10,
      ticket_id: 'T-1',
      system_name: '商城系统',
      will_create_plan: false,
      batch_ids: [1, 2],
      existing_testers: [{ id: 1, username: 'admin', realname: '管理员' }],
      candidates: [
        { id: 2, username: 'u2', realname: '候选甲', batch_ids: [1] },
        { id: 3, username: 'u3', realname: '候选乙', batch_ids: [1, 2] },
      ],
      unmatched_names: ['不存在人员'],
    },
    {
      plan_id: 20,
      ticket_id: 'T-2',
      system_name: '空认领系统',
      will_create_plan: false,
      batch_ids: [3],
      existing_testers: [],
      candidates: [],
      unmatched_names: [],
    },
    {
      plan_id: null,
      ticket_id: '',
      system_name: '待建系统',
      will_create_plan: true,
      batch_ids: [4],
      existing_testers: [],
      candidates: [{ id: 4, username: 'u4', realname: '候选丙', batch_ids: [4] }],
      unmatched_names: [],
    },
  ]
}

function panelApi(wrapper: ReturnType<typeof mount>) {
  return wrapper.vm as unknown as {
    buildSelections: () => ImportTesterSelection[]
  }
}

describe('ImportTesterConfirmPanel', () => {
  it('展示已有/无认领者与候选，默认全选并支持取消部分人员', async () => {
    const wrapper = mount(ImportTesterConfirmPanel, {
      props: { groups: groupsFixture() },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('工单 T-1 - 商城系统')
    expect(wrapper.text()).toContain('管理员')
    expect(wrapper.text()).toContain('当前工单无认领者')
    expect(wrapper.text()).toContain('确认时将新建工单，当前无认领者')
    expect(wrapper.text()).toContain('以下姓名未匹配到系统账号，不会新增为认领者：不存在人员')
    expect(panelApi(wrapper).buildSelections()).toEqual([
      { batch_id: 1, user_ids: [2, 3] },
      { batch_id: 2, user_ids: [3] },
      { batch_id: 4, user_ids: [4] },
    ])

    const checkboxes = wrapper.findAll('input[type="checkbox"]')
    expect(checkboxes.length).toBe(3)
    await checkboxes[0].setValue(false)
    await flushPromises()

    expect(panelApi(wrapper).buildSelections()).toEqual([
      { batch_id: 1, user_ids: [3] },
      { batch_id: 2, user_ids: [3] },
      { batch_id: 4, user_ids: [4] },
    ])
    wrapper.unmount()
  })
})
