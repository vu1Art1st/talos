<template>
  <el-dialog
    :model-value="visible" title="提交本轮复测结论" width="640px"
    :close-on-click-modal="false" append-to-body
    @update:model-value="emit('update:visible', $event)" @open="resetForm"
  >
    <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
      <el-form-item label="复测结论" prop="conclusion">
        <el-segmented
          v-model="form.conclusion" :options="conclusionOptions" class="w-full"
          :disabled="submitting"
        />
      </el-form-item>
      <el-form-item label="验证详情" prop="content_html">
        <RichEditor v-model="form.content_html" />
      </el-form-item>
      <el-form-item label="标题（选填）" prop="title">
        <el-input v-model="form.title" placeholder="留空则按提交日期生成" maxlength="255" clearable />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button :disabled="submitting" @click="emit('update:visible', false)">取消</el-button>
      <el-button type="primary" :loading="submitting" @click="submit">提交结论</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import type { FormInstance, FormRules } from 'element-plus'
import { ElMessage } from 'element-plus'
import client from '../api/client'
import RichEditor from './RichEditor.vue'
import type { RetestRecord } from '../types'

const props = defineProps<{
  visible: boolean
  vulId: number
  roundId: number | null
}>()
const emit = defineEmits<{
  (e: 'update:visible', value: boolean): void
  (e: 'submitted', record: RetestRecord): void
}>()

const formRef = ref<FormInstance>()
const submitting = ref(false)
const form = reactive<{ conclusion: 'fixed' | 'unfixed'; content_html: string; title: string }>({
  conclusion: 'fixed',
  content_html: '',
  title: '',
})
const conclusionOptions = [
  { label: '已修复', value: 'fixed' },
  { label: '复测未通过', value: 'unfixed' },
]

function hasMeaningfulContent(html: string): boolean {
  return Boolean(html.replace(/<[^>]+>/g, '').trim() || html.includes('<img'))
}

const rules = computed<FormRules>(() => ({
  conclusion: [{ required: true, message: '请选择复测结论', trigger: 'change' }],
  content_html: [{
    validator: (_rule: unknown, value: string, cb: (e?: Error) => void) => {
      cb(hasMeaningfulContent(value || '') ? undefined : new Error('请填写本轮复测验证详情'))
    },
    trigger: ['blur', 'change'],
  }],
}))

function resetForm() {
  form.conclusion = 'fixed'
  form.content_html = ''
  form.title = ''
  formRef.value?.clearValidate()
}

async function submit() {
  const ok = await formRef.value?.validate().catch(() => false)
  if (!ok || !props.roundId) {
    if (!props.roundId) ElMessage.error('未找到当前复测轮次，请刷新后重试')
    return
  }
  submitting.value = true
  try {
    const { data } = await client.post<RetestRecord>(`/vulns/${props.vulId}/retest-conclusions`, {
      round_id: props.roundId,
      conclusion: form.conclusion,
      content_html: form.content_html,
      title: form.title.trim() || null,
    })
    ElMessage.success(`复测结论已提交（${form.conclusion === 'fixed' ? '已修复' : '复测未通过'}）`)
    emit('submitted', data)
    emit('update:visible', false)
  } finally {
    submitting.value = false
  }
}
</script>
