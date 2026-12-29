// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

import { clientMockFactory, getMock, postMock } from '../../__tests__/helpers/clientMock'

vi.mock('../../api/client', () => clientMockFactory())

vi.mock('../RichEditor.vue', () => ({
  default: {
    name: 'RichEditor',
    props: ['modelValue'],
    emits: ['update:modelValue', 'update:json'],
    template: '<textarea class="rich-editor-stub" :value="modelValue" />',
  },
}))

import VulnRetestPanel from '../VulnRetestPanel.vue'

describe('VulnRetestPanel 复测结论面板', () => {
  beforeEach(() => {
    getMock.mockReset()
    postMock.mockReset()
    getMock.mockImplementation(async (url: string) => {
      if (url.endsWith('/retests')) {
        return {
          data: [{
            id: 10, vul_id: 1, title: '第一轮复测', content_html: '<p>已修复</p>',
            round_id: 5, conclusion: 'fixed', username: 'admin', create_time: '2026-12-29T10:00:00',
          }],
        }
      }
      return {
        data: {
          id: 1, testing_plan_id: 9, status: 60, can_edit: true,
          can_retest: true, retest_action: 'revoke', active_round_id: 5, retest_html: '',
        },
      }
    })
    document.body.innerHTML = ''
  })

  it('提交结论弹窗通过 append-to-body 挂载到 document.body', async () => {
    getMock.mockImplementation(async (url: string) => {
      if (url.endsWith('/retests')) return { data: [] }
      return {
        data: { id: 1, testing_plan_id: 9, status: 55, can_retest: true, retest_action: 'submit', active_round_id: 5 },
      }
    })
    const wrapper = mount(VulnRetestPanel, {
      props: { vulId: 1 },
      global: { plugins: [ElementPlus] },
      attachTo: document.body,
    })
    await flushPromises()

    const btn = wrapper.findAll('button').find((b) => b.text().includes('提交本轮复测结论'))
    expect(btn).toBeTruthy()
    await btn!.trigger('click')
    await flushPromises()

    const overlay = document.body.querySelector('.el-overlay')
    expect(overlay).toBeTruthy()
    expect(document.body.textContent).toContain('验证详情')
    expect(wrapper.element.contains(overlay!)).toBe(false)
    expect(document.body.contains(overlay!)).toBe(true)
    wrapper.unmount()
  })

  it('结论记录不展示删除按钮，撤销时调用 revoke 接口', async () => {
    postMock.mockResolvedValue({ data: { id: 10, revoked_at: '2026-12-29T11:00:00' } })
    const wrapper = mount(VulnRetestPanel, {
      props: { vulId: 1 },
      global: { plugins: [ElementPlus] },
      attachTo: document.body,
    })
    await flushPromises()

    expect(wrapper.text()).toContain('已修复')
    expect(wrapper.findAll('button').some((b) => b.text() === '删除')).toBe(false)
    const revokeBtn = wrapper.findAll('button').find((b) => b.text() === '撤销本次复测结论')
    expect(revokeBtn).toBeTruthy()
    await revokeBtn!.trigger('click')
    await flushPromises()

    const textarea = document.body.querySelector('.el-dialog textarea') as HTMLTextAreaElement
    textarea.value = '误点修复'
    textarea.dispatchEvent(new Event('input'))
    await flushPromises()
    const confirm = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.el-dialog button'))
      .find((b) => b.textContent?.includes('确认撤销'))
    confirm!.click()
    await flushPromises()

    expect(postMock).toHaveBeenCalledWith(
      '/vulns/1/retest-conclusions/10/revoke',
      { reason: '误点修复' },
    )
    wrapper.unmount()
  })

  it('无可操作权限时只读展示，不提供提交入口', async () => {
    getMock.mockImplementation(async (url: string) => {
      if (url.endsWith('/retests')) return { data: [] }
      return { data: { id: 2, testing_plan_id: 9, status: 55, can_edit: false, can_retest: false } }
    })
    const wrapper = mount(VulnRetestPanel, {
      props: { vulId: 2 },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('复测结论须由本工单已认领')
    expect(wrapper.findAll('button').some((b) => b.text().includes('提交本轮复测结论'))).toBe(false)
    wrapper.unmount()
  })
  it('readonly 模式下不显示提交结论、撤销结论与删除按钮', async () => {
    const wrapper = mount(VulnRetestPanel, {
      props: { vulId: 1, readonly: true },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    const texts = wrapper.findAll('button').map((b) => b.text())
    expect(texts.some((x) => x.includes('提交本轮复测结论') || x.includes('撤销') || x.includes('删除'))).toBe(false)
    expect(wrapper.text()).toContain('第一轮复测')
    wrapper.unmount()
  })
})
