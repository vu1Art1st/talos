<template>
  <el-dialog
    :model-value="visible" :title="editId ? '编辑漏洞' : '录入漏洞'" width="800px" top="6vh"
    :close-on-click-modal="false" append-to-body :before-close="onBeforeClose"
    @update:model-value="emit('update:visible', $event)" @closed="onClosed"
  >
    <VulnFormPanel
      v-if="visible" :key="dialogKey" ref="panelRef"
      :edit-id="editId" :plan-id="planId" :report-id="reportId" :report-revision="reportRevision"
      :embedded="true" :show-retest-section="false"
      @saved="onSaved" @report-updated="onReportUpdated"
    >
      <template #actions-right>
        <el-button @click="requestClose">取消</el-button>
      </template>
    </VulnFormPanel>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import type { ReportDetail, VulnForm } from '../types'
import VulnFormPanel from './VulnFormPanel.vue'

const props = defineProps<{
  visible: boolean
  editId?: number | null
  planId?: number | null
  reportId?: number | null
  reportRevision?: number
}>()
const emit = defineEmits<{
  (e: 'update:visible', value: boolean): void
  (e: 'saved', vulns: VulnForm[]): void
  (e: 'report-updated', report: ReportDetail): void
}>()

const panelRef = ref<InstanceType<typeof VulnFormPanel>>()
const dialogKey = computed(() => `${props.editId ?? 'new'}-${props.reportId ?? ''}`)
const submitted = ref(false)

function requestClose() {
  void confirmDiscard().then((ok) => {
    if (ok) emit('update:visible', false)
  })
}

function onBeforeClose(done: () => void) {
  void confirmDiscard().then((ok) => {
    if (!ok) return
    done()
    emit('update:visible', false)
  })
}

async function confirmDiscard(): Promise<boolean> {
  if (submitted.value) return true
  try {
    await ElMessageBox.confirm(
      '表单内容尚未保存，确定关闭并放弃本次修改吗？',
      '未保存的修改',
      { confirmButtonText: '放弃修改', cancelButtonText: '继续编辑', type: 'warning' },
    )
    return true
  } catch {
    return false
  }
}

function onSaved(vulns: VulnForm[]) {
  submitted.value = true
  emit('saved', vulns)
  emit('update:visible', false)
}

function onReportUpdated(report: unknown) {
  submitted.value = true
  emit('report-updated', report as ReportDetail)
  emit('update:visible', false)
}

function onClosed() {}
</script>
