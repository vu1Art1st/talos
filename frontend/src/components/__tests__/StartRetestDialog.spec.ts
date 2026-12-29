// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

import { clientMockFactory, getMock, postMock } from '../../__tests__/helpers/clientMock'

vi.mock('../../api/client', () => clientMockFactory())
vi.mock('../../stores/auth', () => ({
  useAuthStore: () => ({ user: { id: 1 }, hasPerm: () => true }),
}))

import StartRetestDialog from '../StartRetestDialog.vue'

describe('StartRetestDialog 分叉与快照预选', () => {
  beforeEach(() => {
    getMock.mockReset()
    postMock.mockReset()
    document.body.innerHTML = ''
    getMock.mockImplementation(async (url: string) => {
      if (url === '/testing-plans/9') {
        return {
          data: {
            id: 9, status: 65, testers: [{ id: 1 }],
            retest_rounds: [
              { id: 1, round_no: 1, done_time: '2026-12-01', report_id: 101, src_report_id: 100 },
              { id: 2, round_no: 2, done_time: '2026-12-05', report_id: 102, src_report_id: 101 },
              { id: 3, round_no: 3, done_time: '2026-12-10', report_id: 103, src_report_id: 102 },
            ],
          },
        }
      }
      if (url.endsWith('/retest-baseline-candidates')) {
        return {
          data: [
            { vul_id: 11, title: '漏洞A', baseline_status: 60, baseline_status_label: '已修复', baseline_is_retest: true, live_status: 10 },
            { vul_id: 12, title: '漏洞B', baseline_status: 50, baseline_status_label: '复测未通过', baseline_is_retest: true, live_status: 60 },
          ],
        }
      }
      return { data: [] }
    })
  })

  it('从第 2 轮报告发起时读取基准快照候选并默认勾选未闭环项，提交传基准所选漏洞与源报告 ID', async () => {
    postMock.mockResolvedValue({ data: { round_id: 4, round_no: 4, report_id: 104, report_title: '新报告', vul_ids: [12] } })
    const wrapper = mount(StartRetestDialog, {
      props: { visible: true, planId: 9, srcReportId: 102 },
      global: { plugins: [ElementPlus] },
      attachTo: document.body,
    })
    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })
    await flushPromises()

    expect(getMock.mock.calls.some(([u]) => String(u).includes('/reports/102/retest-baseline-candidates'))).toBe(true)
    expect(document.body.textContent!).toContain('复测未通过')
    expect(document.body.textContent!).toContain('当前实时状态')
    expect(document.body.textContent!).toContain('将从所选历史轮次分叉发起复测')
    // 基准默认只勾选 1 个未闭环项
    const submitBtn = Array.from(document.querySelectorAll<HTMLButtonElement>('.el-dialog__footer button')).find((b) => b.textContent?.includes('发起复测'))
    expect(submitBtn?.textContent).toContain('（1）')

    submitBtn!.click()
    await flushPromises()
    const call = postMock.mock.calls.find(([u]) => u === '/testing-plans/9/retest-batches')
    expect(call?.[1]).toEqual({ target_vul_ids: [12], src_report_id: 102 })
    wrapper.unmount()
  })
})
