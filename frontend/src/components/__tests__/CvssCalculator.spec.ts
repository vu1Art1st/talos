// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import CvssCalculator from '../CvssCalculator.vue'

const LEGACY_VECTOR = 'CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H'

describe('CvssCalculator', () => {
  it('默认折叠 CVSS 4.0 的 11 项基础指标', async () => {
    const wrapper = mount(CvssCalculator, {
      props: { vector: '', score: 0 },
      global: { plugins: [ElementPlus] },
    })

    expect(wrapper.text()).toContain('CVSS 4.0')
    expect(wrapper.text()).toContain('请完整选择 11 项指标后计算评分')
    expect(wrapper.findAll('.el-select')).toHaveLength(11)
    expect(wrapper.find('.cvss-metrics-panel').isVisible()).toBe(false)
    expect(wrapper.text()).toContain('展开指标')

    const expand = wrapper.findAll('button').find((button) => button.text().includes('展开指标'))
    await expand!.trigger('click')

    expect(wrapper.find('.cvss-metrics-panel').isVisible()).toBe(true)
    expect(wrapper.text()).toContain('收起指标')

    const collapse = wrapper.findAll('button').find((button) => button.text().includes('收起指标'))
    expect(collapse!.attributes('aria-expanded')).toBe('true')
    await collapse!.trigger('click')

    expect(collapse!.attributes('aria-expanded')).toBe('false')
    expect(wrapper.text()).toContain('展开指标')
    wrapper.unmount()
  })

  it('从整句粘贴内容自动识别并填充 11 项指标', async () => {
    const wrapper = mount(CvssCalculator, {
      props: { vector: '', score: 0 },
      global: { plugins: [ElementPlus] },
    })
    const vector = 'CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:N/SC:N/SI:N/SA:N'

    await wrapper.find('.cvss-vector-input input').setValue(`该漏洞评分为 ${vector}，请复核。`)
    await wrapper.vm.$nextTick()

    expect(wrapper.text()).toContain('已识别并填充 11 项指标')
    expect(wrapper.text()).toContain('9.3')
    expect(wrapper.emitted('update:vector')?.at(-1)).toEqual([vector])
    expect(wrapper.emitted('update:score')?.at(-1)).toEqual([9.3])
    wrapper.unmount()
  })

  it('无法识别时显示内联错误且不覆盖现有向量', async () => {
    const vector = 'CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:N/SC:N/SI:N/SA:N'
    const wrapper = mount(CvssCalculator, {
      props: { vector, score: 9.3 },
      global: { plugins: [ElementPlus] },
    })

    await wrapper.find('.cvss-vector-input input').setValue('CVSS:4.0/AV:N/AC:L')
    const button = wrapper.findAll('button').find((item) => item.text().includes('识别填充'))
    await button!.trigger('click')

    expect(wrapper.text()).toContain('未识别到完整的 CVSS 4.0 基础向量')
    expect(wrapper.emitted('update:vector')).toBeUndefined()
    wrapper.unmount()
  })

  it('存量 CVSS 3.1 只读展示，不自动覆盖原向量和评分', async () => {
    const wrapper = mount(CvssCalculator, {
      props: { vector: LEGACY_VECTOR, score: 9.8 },
      global: { plugins: [ElementPlus] },
    })

    expect(wrapper.text()).toContain('存量 CVSS 3.1')
    expect(wrapper.text()).toContain('9.8')
    expect(wrapper.emitted('update:vector')).toBeUndefined()
    expect(wrapper.emitted('update:score')).toBeUndefined()
    wrapper.unmount()
  })

  it('显式切换后清空旧向量，交由用户重新选择 CVSS 4.0 指标', async () => {
    const wrapper = mount(CvssCalculator, {
      props: { vector: LEGACY_VECTOR, score: 9.8 },
      global: { plugins: [ElementPlus] },
    })

    const upgrade = wrapper.findAll('button').find((button) => button.text().includes('按 CVSS 4.0 重新评分'))
    expect(upgrade).toBeTruthy()
    await upgrade!.trigger('click')

    const vectorEvents = wrapper.emitted('update:vector')
    const scoreEvents = wrapper.emitted('update:score')
    expect(vectorEvents?.[vectorEvents.length - 1]).toEqual([''])
    expect(scoreEvents?.[scoreEvents.length - 1]).toEqual([0])
    expect(wrapper.text()).toContain('请完整选择 11 项指标后计算评分')
    wrapper.unmount()
  })
})
