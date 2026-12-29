// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'

vi.mock('../../api/client', () => ({
  default: { get: vi.fn(), post: vi.fn() },
}))

import { visibleVulnTransitions } from '../usePlanVulnFlow'

const transitions = [
  { status: 55, name: '复测中' },
  { status: 60, name: '已修复' },
  { status: 20, name: '已忽略' },
]

describe('usePlanVulnFlow', () => {
  it('任何工单状态都不在单漏洞流转中提供 55/60（批次发起与结论提交专属）', () => {
    expect(visibleVulnTransitions(transitions, 65).map((item) => item.status)).toEqual([20])
    expect(visibleVulnTransitions(transitions, 50).map((item) => item.status)).toEqual([20])
  })

  it('保留非批次豁免流转选项', () => {
    const exemption = [{ status: 35, name: '暂不处理' }]
    expect(visibleVulnTransitions(exemption, 50)).toEqual(exemption)
  })
})
