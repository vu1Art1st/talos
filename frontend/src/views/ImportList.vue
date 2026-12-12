<template>
  <el-card shadow="never">
    <div class="flex items-center gap-2 mb-3">
      <el-upload ref="uploadRef" :auto-upload="false" multiple accept=".docx" :on-change="onFileChange"
                 :on-remove="onFileRemove" :on-exceed="onFileExceed" :limit="20" :file-list="fileList"
                 drag class="!flex-1">
        <el-icon class="mr-1"><Upload /></el-icon>选择报告文件（可多选）
        <div class="mt-1 text-xs text-gray-400">支持 .docx，单次最多 20 份</div>
      </el-upload>
      <div class="flex flex-col gap-1 upload-actions">
        <el-button type="primary" class="w-full" :disabled="!fileList.length || uploading" @click="doUpload" :loading="uploading">
          <el-icon class="mr-1"><Upload /></el-icon>{{ uploading ? `上传中 ${uploaded}/${fileList.length}` : `开始上传（${fileList.length} 份）` }}
        </el-button>
        <el-button class="w-full" @click="downloadTemplate" :disabled="uploading">
          <el-icon class="mr-1"><Download /></el-icon>下载导入模板
        </el-button>
        <el-button :disabled="!selected.length" @click="batchDialogVisible = true">
          <el-icon class="mr-1"><Link /></el-icon>批量关联工单并确认（{{ selected.length }}）
        </el-button>
      </div>
    </div>
    <el-table v-loading="loading" :data="items" stripe @sort-change="onSortChange"
              @selection-change="onSelectionChange">
      <el-table-column type="selection" width="40" :selectable="(row: ImportBatch) => row.status === 'parsed'" />
      <el-table-column type="index" label="序号" width="64"
                       :index="(i: number) => (page - 1) * size + i + 1" />
      <el-table-column prop="filename" label="文件名" min-width="220" show-overflow-tooltip sortable="custom" />
      <el-table-column prop="status" label="状态" width="120" sortable="custom">
        <template #default="{ row }">
          <span class="dot-tag" :style="dotStyle(importStatusMeta(row.status).color)">
            <i></i>{{ importStatusMeta(row.status).label }}
          </span>
        </template>
      </el-table-column>
      <el-table-column prop="total" label="解析条数" width="120" sortable="custom" />
      <el-table-column label="失败原因" min-width="140" show-overflow-tooltip>
        <template #default="{ row }">{{ row.error || '-' }}</template>
      </el-table-column>
      <el-table-column prop="create_time" label="上传时间" width="170" sortable="custom">
        <template #default="{ row }">{{ fmtDateTime(row.create_time) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="280" fixed="right" class-name="op-col">
        <template #default="{ row }">
          <el-button size="small" type="primary" link :disabled="row.status === 'parsing' || row.status === 'pending'"
                     @click="router.push(`/reports/imports/${row.id}`)">预览确认</el-button>
          <el-button size="small" type="primary" link @click="previewRef?.open(`/imports/${row.id}/preview`, row.filename)">预览</el-button>
          <!-- P1-5：只重试失败记录（批次解析失败时整批重建），保留原批次审计链 -->
          <el-button v-if="row.status !== 'confirmed'" size="small" link :loading="retrying === row.id"
                     @click="retryFailed(row)">重试失败</el-button>
          <el-button size="small" link @click="downloadResult(row)">结果报告</el-button>
          <el-popconfirm title="确认删除该批次？" @confirm="removeBatch(row.id)">
            <template #reference>
              <el-button size="small" type="danger" link>删除</el-button>
            </template>
          </el-popconfirm>
        </template>
      </el-table-column>
      <template #empty>
        <el-empty description="暂无导入记录，上传 Word 文档开始解析" :image-size="80" />
      </template>
    </el-table>

    <div class="px-4">
      <TlPagination v-model:page="page" v-model:size="size" :total="total"
                    @page-change="load" @size-change="onSizeChange" />
    </div>
  </el-card>

  <FilePreviewDialog ref="previewRef" />
  <ImportBatchConfirmDialog v-model="batchDialogVisible" :batch-ids="selectedIds"
                            @success="onBatchConfirmSuccess" />
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import client from '../api/client'
import type { UploadFile, UploadUserFile } from 'element-plus'
import ImportBatchConfirmDialog, { type BatchConfirmResult } from '../components/ImportBatchConfirmDialog.vue'
import FilePreviewDialog from '../components/FilePreviewDialog.vue'
import TlPagination from '../components/TlPagination.vue'
import { useListPage } from '../composables/useListPage'
import { saveBlob } from '../utils/download'
import { dotStyle, importStatusMeta } from '../utils/colors'
import { fmtDateTime } from '../utils/format'
import type { ApiErrorShape, ImportBatch, ImportDuplicateReport } from '../types'

const router = useRouter()
const previewRef = ref<InstanceType<typeof FilePreviewDialog>>()
const uploadRef = ref()
const fileList = ref<UploadUserFile[]>([])
const uploading = ref(false)
const uploaded = ref(0)
let timer: number | undefined

const { items, total, page, size, loading, load, onSortChange, onSizeChange } = useListPage<ImportBatch>('/imports')
// 批量关联工单并确认
const batchDialogVisible = ref(false)
const selected = ref<ImportBatch[]>([])
const selectedIds = computed(() => selected.value.map((r) => r.id))

function onSelectionChange(rows: ImportBatch[]) {
  selected.value = rows
}

// 批量确认成功回调：刷新列表 → 汇总提示（失败明细）
async function onBatchConfirmSuccess(data: BatchConfirmResult) {
  batchDialogVisible.value = false
  selected.value = []
  await load()
  const { confirmed, skipped, failed } = data
  if (failed > 0) {
    const lines = data.details
      .filter((d) => d.status === 'failed')
      .map((d) => `- ${d.filename || `批次#${d.batch_id}`}：${d.detail}`)
    await ElMessageBox.alert(lines.join('\n'), `确认完成：成功 ${confirmed} 个 / 跳过 ${skipped} 个 / 失败 ${failed} 个`, {
      type: 'warning',
      confirmButtonText: '知道了',
    })
  } else if (skipped > 0) {
    ElMessage.warning(`确认完成：成功 ${confirmed} 个批次，跳过 ${skipped} 个（无可入库记录）`)
  } else {
    ElMessage.success(`确认完成：成功 ${confirmed} 个批次，已关联工单并生成报告`)
  }
}

function onFileChange(file: UploadFile) {
  if (file.status === 'ready') fileList.value.push(file)
}

function onFileRemove(file: UploadFile) {
  fileList.value = fileList.value.filter((f) => f.uid !== file.uid)
}

function onFileExceed() {
  ElMessage.warning('单次最多上传 20 份报告')
}

async function doUpload() {
  if (!fileList.value.length || uploading.value) return
  uploading.value = true
  uploaded.value = 0
  const total = fileList.value.length
  let failed = 0
  let skipped = 0
  try {
    for (const f of fileList.value) {
      // 仅 'ready' 的文件会入列（此时必有 raw）；异常态直接跳过，避免把 undefined 塞进 FormData
      if (!f.raw) continue
      const form = new FormData()
      form.append('file', f.raw)
      try {
        await client.post('/imports', form)
      } catch (e) {
        const err = e as ApiErrorShape
        const detail = err?.response?.data?.detail
        if (err?.response?.status === 409 && detail && typeof detail === 'object') {
          const duplicate = detail as ImportDuplicateReport
          const when = duplicate.create_time ? fmtDateTime(duplicate.create_time) : '此前'
          const target = duplicate.report_deleted ? '对应报告已删除' : `对应报告 #${duplicate.report_id ?? '-'} 仍存在`
          const proceed = await ElMessageBox.confirm(
            `检测到 ${when} 已上传过相同文件「${duplicate.filename || f.name}」，${target}。是否继续上传？`,
            '重复报告',
            { confirmButtonText: '继续上传', cancelButtonText: '取消', type: 'warning' },
          ).then(() => true).catch(() => false)
          if (!proceed) {
            skipped++
          } else {
            try {
              const retryForm = new FormData()
              retryForm.append('file', f.raw)
              await client.post('/imports', retryForm, { params: { allow_duplicate: true } })
            } catch (retryError) {
              failed++
              const retryErr = retryError as ApiErrorShape
              ElMessage.error(`「${f.name}」上传失败：${retryErr?.response?.data?.detail || retryErr?.message || '未知错误'}`)
            }
          }
        } else {
          failed++
          ElMessage.error(`「${f.name}」上传失败：${detail || err?.message || '未知错误'}`)
        }
      }
      uploaded.value++
    }
    if (failed || skipped) {
      ElMessage.warning(`上传完成：成功 ${total - failed - skipped} 份，跳过 ${skipped} 份，失败 ${failed} 份`)
    } else {
      ElMessage.success(`成功上传 ${total} 份报告，后台解析中`)
    }
    fileList.value = []
    uploadRef.value?.clearFiles()
    await load(1)
  } finally {
    uploading.value = false
    uploaded.value = 0
  }
}

async function downloadTemplate() {
  const resp = await client.get<Blob>('/imports/template', { responseType: 'blob' })
  saveBlob(resp.data, '漏洞导入模板.docx')
}

async function removeBatch(id: number) {
  await client.delete(`/imports/${id}`)
  ElMessage.success('删除成功')
  await load()
}

// ---------- P1-5 数据治理 ----------
const retrying = ref<number | null>(null)

async function retryFailed(row: ImportBatch) {
  retrying.value = row.id
  try {
    const { data } = await client.post<{ msg: string; resolved: number; still_failed: number }>(
      `/imports/${row.id}/retry-failed`,
    )
    ElMessage[data.still_failed ? 'warning' : 'success'](data.msg || '重试完成')
    await load()
  } finally {
    retrying.value = null
  }
}

async function downloadResult(row: ImportBatch) {
  const resp = await client.get<Blob>(`/imports/${row.id}/result-report`, { responseType: 'blob' })
  saveBlob(resp.data, `导入结果_${row.filename.replace(/\.docx$/i, '')}.xlsx`)
}

onMounted(async () => {
  await load(1)
  // 有批次在解析时自动刷新
  timer = window.setInterval(() => {
    if (items.value.some((b) => b.status === 'pending' || b.status === 'parsing')) load()
  }, 2000)
})

onBeforeUnmount(() => window.clearInterval(timer))
</script>

<style scoped>
/* 右侧操作按钮纵向排列：清除 Element Plus 相邻按钮的默认左边距，避免 flex-col 下错位 */
.upload-actions :deep(.el-button) {
  margin-left: 0;
}
</style>
