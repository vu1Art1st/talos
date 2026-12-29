<template>
  <!-- 独立编辑页（asideActions）：左侧内容滚动 + 右侧固定操作栏；弹窗/抽屉：保持底部操作栏 -->
  <div :class="[asideActions ? 'flex h-full min-h-0 flex-col xl:flex-row gap-4' : '',
                embedded ? 'vuln-form-embedded' : '']">
    <div v-if="!accessKnown" v-loading="true" class="h-64 w-full" element-loading-text="正在校验编辑权限..." />
    <el-card v-else-if="!editAllowed" shadow="never" class="w-full">
      <el-empty description="仅已认领该渗透测试工单的账号可编辑该漏洞">
        <el-button type="primary" @click="router.push(`/vulns/${editId}`)">返回漏洞详情</el-button>
      </el-empty>
    </el-card>
    <template v-else>
    <div :class="asideActions ? 'flex-1 min-h-0 overflow-y-auto space-y-4 pr-1' : ''">
      <slot name="notice" />

      <el-card shadow="never" :class="asideActions ? '' : 'mb-4'">
        <el-form ref="targetFormRef" :model="targetForm" :rules="targetRules" label-width="90px">
          <el-form-item label="测试目标" prop="assetIds">
            <div class="w-full flex items-start gap-2">
              <el-select v-model="targetForm.assetIds" data-test="vuln-assets" multiple filterable remote
                         :remote-method="searchAssets"
                         :loading="assetLoading" placeholder="搜索并选择资产（系统）" class="flex-1"
                         @change="onAssetChange">
                <el-option v-for="a in assetOptions" :key="a.id" :value="a.id"
                           :label="a.sub_system ? `${a.name} / ${a.sub_system}` : a.name">
                  <div class="flex justify-between">
                    <span>{{ a.sub_system ? `${a.name} / ${a.sub_system}` : a.name }}</span>
                    <span class="text-xs text-gray-400">{{ a.department }}</span>
                  </div>
                </el-option>
                <template #empty>
                  <div class="p-3 text-center">
                    <p class="text-sm text-gray-400 mb-2">未找到匹配的资产</p>
                    <el-button size="small" type="primary" @click="openCreateAsset">
                      <el-icon class="mr-1"><Plus /></el-icon>新建资产{{ assetKeyword ? `「${assetKeyword}」` : '' }}
                    </el-button>
                  </div>
                </template>
              </el-select>
              <el-button type="primary" plain @click="openCreateAsset">
                <el-icon class="mr-1"><Plus /></el-icon>新增资产
              </el-button>
            </div>
          </el-form-item>
          <el-form-item v-if="selectedAssets.length" label=" ">
            <div class="text-xs text-gray-500 leading-6">
              <div v-for="a in selectedAssets" :key="a.id">
                {{ a.name }}：部门 {{ a.department || '-' }}；
                负责人 {{ (a.owners ?? []).map((o) => o.name).join('、') || '-' }}；
                URL {{ (a.public_urls ?? [])[0]?.url || (a.internal_urls ?? [])[0] || '-' }}
              </div>
            </div>
          </el-form-item>
          <el-form-item label="关联渗透测试工单">
            <el-select v-model="selectedPlanId" clearable filterable class="w-full"
                       :placeholder="editId ? '可选：调整关联的渗透测试工单' : '可选：关联到渗透测试工单'"
                       :loading="planLoading" @visible-change="(v: boolean) => v && loadPlans()">
              <el-option v-for="p in planOptions" :key="p.id" :value="p.id"
                         :label="`${p.system_name}${p.plan_name ? '（' + p.plan_name + '）' : ''}`">
                <div class="flex justify-between">
                  <span class="truncate">{{ p.system_name }}{{ p.plan_name ? '（' + p.plan_name + '）' : '' }}</span>
                  <span class="text-xs text-gray-400 shrink-0 ml-2">{{ p.status_name || '' }}</span>
                </div>
              </el-option>
            </el-select>
          </el-form-item>
        </el-form>
      </el-card>

      <el-card v-for="(vul, idx) in vulns" :key="`${idx}-${formRevision}`" shadow="never"
               :class="asideActions ? '' : 'mb-4'">
        <template #header>
          <div class="flex items-center">
            <span class="font-medium">{{ editId ? '编辑漏洞' : `漏洞 #${idx + 1}` }}</span>
            <div class="flex-1" />
            <el-button v-if="!editId && vulns.length > 1" type="danger" link @click="vulns.splice(idx, 1)">
              删除此漏洞
            </el-button>
          </div>
        </template>
        <el-form :ref="(el: unknown) => setVulFormRef(idx, el)" :model="vul" :rules="vulRules" label-width="90px">
          <el-form-item label="漏洞名称" prop="title">
            <el-input v-model="vul.title" data-test="vuln-title" placeholder="例如：后台登录接口存在SQL注入" />
          </el-form-item>
          <div class="grid grid-cols-1 md:grid-cols-2">
            <el-form-item label="漏洞等级">
              <el-select v-model="vul.level" class="w-full">
                <el-option v-for="(name, code) in meta?.vul_level" :key="code" :label="name" :value="Number(code)" />
              </el-select>
            </el-form-item>
            <el-form-item label="漏洞类型">
              <div class="w-full flex items-center gap-2">
                <el-select v-model="vul.vul_type" filterable class="flex-1">
                  <el-option v-for="(name, code) in meta?.vul_type" :key="code" :label="name" :value="Number(code)" />
                  <template #footer>
                    <el-button v-if="auth.hasPerm('vuln:manage')" size="small" type="primary" link
                               @click="addVulnType(vul)">
                      <el-icon class="mr-1"><Plus /></el-icon>新增漏洞类型
                    </el-button>
                  </template>
                </el-select>
                <el-tooltip content="从漏洞模板库套用标准描述与修复建议（默认当前类型，可跨模板搜索）" placement="top">
                  <el-button plain @click="applyTemplate(vul)">套用模板</el-button>
                </el-tooltip>
              </div>
            </el-form-item>
            <el-form-item label="所在层">
              <el-select v-model="vul.layer" class="w-full">
                <el-option v-for="(name, code) in meta?.vul_layer" :key="code" :label="name" :value="Number(code)" />
              </el-select>
            </el-form-item>
            <el-form-item v-if="editId" label="漏洞状态">
              <span class="text-sm">{{ currentStatusName }}</span>
            </el-form-item>
            <el-form-item label="漏洞来源">
              <!-- 关联渗透测试工单：来源固定为「渗透测试工单」不可修改；单独提交时可选远程检测来源 -->
              <el-input v-if="selectedPlanId" :model-value="'渗透测试工单'" disabled class="w-full" />
              <el-select v-else v-model="vul.source" class="w-full" clearable placeholder="未选择（可选）">
                <el-option label="未选择" :value="0" />
                <el-option v-for="(name, code) in meta?.vul_source" :key="code" :label="name" :value="Number(code)" />
              </el-select>
            </el-form-item>
            <el-form-item label="影响URL" prop="affected_url" :show-message="false">
              <!-- 错误文案由编辑器行内展示，此处仅借 prop 让提交前统一校验拦截并标红 -->
              <AffectedUrlEditor v-model="vul.affected_url" />
            </el-form-item>
          </div>
          <el-form-item label="CVSS 4.0">
            <div class="w-full">
              <div class="mb-1 flex items-center justify-between">
                <span class="text-xs text-gray-400">按向量计算基础评分并写入漏洞评分</span>
                <el-checkbox v-model="vul.cvss_sync_level" size="small">按评分同步等级</el-checkbox>
              </div>
              <CvssCalculator v-model:vector="vul.cvss_vector" v-model:score="vul.score"
                              @level-suggest="(lv: number) => vul.cvss_sync_level && (vul.level = lv)" />
            </div>
          </el-form-item>
          <el-form-item label="漏洞描述">
            <RichEditor v-model="vul.description_html" class="w-full"
                        @update:json="(j: unknown) => (vul.description_json = j)" />
          </el-form-item>
          <el-form-item label="复现步骤">
            <RichEditor v-model="vul.reproduce_html" class="w-full"
                        @update:json="(j: unknown) => (vul.reproduce_json = j)" />
          </el-form-item>
          <el-form-item label="修复建议">
            <RichEditor v-model="vul.solution_html" class="w-full"
                        @update:json="(j: unknown) => (vul.solution_json = j)" />
          </el-form-item>
        </el-form>
      </el-card>

      <div v-if="editId && vulns[0]?.id && showRetestSection" id="retests" class="scroll-mt-4">
        <div class="mb-3 flex items-center gap-2">
          <span class="font-medium">复测记录</span>
          <span class="text-xs text-gray-400">可直接新增、编辑和删除本条漏洞的复测记录</span>
        </div>
        <VulnRetestPanel :vul-id="vulns[0].id" @status-changed="onRetestStatusChanged" />
      </div>
    </div>

    <!-- 操作栏：独立编辑页渲染为右侧固定卡片（与报告编辑页一致），弹窗/抽屉保持底部横排 -->
    <div v-if="asideActions" class="xl:w-[300px] xl:shrink-0 max-h-[45vh] xl:max-h-none xl:h-full xl:min-h-0 xl:overflow-y-auto">
      <el-card shadow="never">
        <template #header>操作</template>
        <div class="space-y-2">
          <el-button type="primary" data-test="vuln-save" class="w-full !ml-0" :loading="saving" @click="save">
            {{ editId ? '保存' : `提交 ${vulns.length} 个漏洞` }}
          </el-button>
          <el-button v-if="!editId" class="w-full !ml-0" @click="addVuln">
            <el-icon class="mr-1"><Plus /></el-icon>新增漏洞
          </el-button>
          <slot name="actions-left" />
          <el-divider class="!my-3" />
          <slot name="actions-right" />
        </div>
      </el-card>
    </div>
    </template>
  </div>

  <!-- 底部操作栏：弹窗/抽屉（非 asideActions）场景保留横排 -->
  <div v-if="!asideActions && editAllowed" class="flex items-center gap-2 mb-2">
    <el-button v-if="!editId" @click="addVuln">
      <el-icon class="mr-1"><Plus /></el-icon>新增漏洞
    </el-button>
    <slot name="actions-left" />
    <div class="flex-1" />
    <slot name="actions-right" />
    <el-button type="primary" :loading="saving" @click="save">
      {{ editId ? '保存' : `提交 ${vulns.length} 个漏洞` }}
    </el-button>
  </div>

  <AssetFormDialog v-model:visible="assetDialogVisible" :asset="assetPrefill" @saved="onAssetCreated" />

  <!-- 知识库模板选择弹窗（默认当前漏洞类型，可切「全部模板」跨模板全局搜索） -->
  <TemplatePickerDialog v-model="templateVisible" :vul-type="templateVulType" @select="applyEntry" />
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import client from '../api/client'
import RichEditor from './RichEditor.vue'
import AssetFormDialog from './AssetFormDialog.vue'
import AffectedUrlEditor from './AffectedUrlEditor.vue'
import type { Asset, Items, KnowledgeTemplate, TestingPlan, Vuln, VulnForm } from '../types'
import { joinAffectedUrl, parseAffectedUrl, validateAffectedUrls } from '../utils/urls'
import CvssCalculator from './CvssCalculator.vue'
import TemplatePickerDialog from './TemplatePickerDialog.vue'
import VulnRetestPanel from './VulnRetestPanel.vue'
import { useAuthStore } from '../stores/auth'
import { statusLabel, statusName } from '../utils/colors'

// 漏洞录入/编辑表单面板：供独立页（VulnEdit）与测试计划流程抽屉复用。
// 组件内不做路由跳转，保存成功后仅 emit saved，由宿主决定后续行为。
const props = defineProps<{
  planId?: number | null   // 新建时预关联的测试计划
  editId?: number | null   // 编辑态漏洞 ID
  asideActions?: boolean   // 独立编辑页：操作按钮渲染为右侧固定栏（与报告编辑页一致）
  embedded?: boolean       // 抽屉内嵌：外层漏洞区已是卡片，内部表单改为无边框分区
  showRetestSection?: boolean
  reportId?: number | null
  reportRevision?: number
}>()
const emit = defineEmits<{
  (e: 'saved', vulns: VulnForm[]): void
  (e: 'report-updated', report: unknown): void
}>()

const auth = useAuthStore()
const router = useRouter()
/** `/meta` 下发的字典映射（码 → 名称）；本组件只按键取值，故按二级 Record 声明 */
const meta = ref<Record<string, Record<number, string>> | null>(null)
const saving = ref(false)
const editId = props.editId ?? null
const vulTestingPlanId = ref<number | null>(null)
const showRetestSection = computed(() => props.showRetestSection ?? false)
const planId = props.planId ?? null
const accessKnown = ref(!editId)
const editAllowed = ref(!editId)

// ---------- 关联测试计划 ----------
const selectedPlanId = ref<number | null>(planId)
// 关联渗透测试工单后来源固定为「渗透测试工单」（展示层派生），不落库来源值
watch(selectedPlanId, (v) => {
  if (v != null) vulns.value.forEach((x) => (x.source = 0))
})
// 工单下拉项：列表行附带 status_name（loadPlans 内按状态字典就地补充，仅供展示）
const planOptions = ref<(TestingPlan & { status_name?: string })[]>([])
const planLoading = ref(false)
let plansLoaded = false
const statusMap = ref<Record<number, string>>({})

async function loadPlans() {
  if (plansLoaded) return
  plansLoaded = true
  planLoading.value = true
  try {
    // 请求失败时以 null 兜底（.catch(() => null)），故先取响应再判定
    const resp = await client.get<Items<TestingPlan>>('/testing-plans', { params: { size: 100 } }).catch(() => null)
    const data = resp?.data
    if (data) {
      planOptions.value = data.items
      statusMap.value = (await auth.fetchMeta()).testing_plan_status ?? {}
      planOptions.value.forEach((p) => {
        p.status_name = statusMap.value[p.status] ?? ''
      })
    }
  } finally {
    planLoading.value = false
  }
}

// ---------- 资产选择 ----------
// assetIds 放入 reactive 表单模型，供外层 el-form 的 rules 校验（测试目标必选）
const targetForm = reactive({ assetIds: [] as number[] })
const targetFormRef = ref<FormInstance>()
const targetRules: FormRules = {
  assetIds: [{ required: true, type: 'array', message: '请选择测试目标资产', trigger: 'change' }],
}
const assetOptions = ref<Asset[]>([])
const assetCache = ref<Record<number, Asset>>({})
const assetLoading = ref(false)
const assetKeyword = ref('')
const assetDialogVisible = ref(false)
const assetPrefill = ref<{ name: string } | null>(null)

const selectedAssets = computed(() => targetForm.assetIds.map((id) => assetCache.value[id]).filter(Boolean))

async function searchAssets(keyword = '') {
  assetKeyword.value = keyword
  assetLoading.value = true
  try {
    const { data } = await client.get<Items<Asset>>('/assets', { params: { search: keyword, size: 50 } })
    assetOptions.value = data.items
    for (const a of data.items) assetCache.value[a.id] = a
  } finally {
    assetLoading.value = false
  }
}

function openCreateAsset() {
  assetPrefill.value = assetKeyword.value ? { name: assetKeyword.value } : null
  assetDialogVisible.value = true
}

function onAssetCreated(asset: Asset) {
  assetCache.value[asset.id] = asset
  assetOptions.value = [asset, ...assetOptions.value.filter((a) => a.id !== asset.id)]
  targetForm.assetIds = [...targetForm.assetIds, asset.id]
  onAssetChange()
}

function onAssetChange() {
  // 自动填充：影响URL 为空时，取首个选中资产的公网/内网URL
  const first = selectedAssets.value[0]
  if (!first) return
  const url = (first.public_urls ?? [])[0]?.url || (first.internal_urls ?? [])[0] || ''
  if (!url) return
  for (const vul of vulns.value) {
    if (!vul.affected_url?.trim()) vul.affected_url = url
  }
}

// ---------- 漏洞表单（新建支持多块，编辑单块） ----------
const emptyVul = (): VulnForm => ({
  title: '', level: 30, vul_type: 75, layer: 10, affected_url: '',
  description_html: '', description_json: null,
  reproduce_html: '', reproduce_json: null,
  solution_html: '', solution_json: null,
  source: 0, score: 0, risk_score: 0, left_risk_score: 0, asset_level: 0,
  cvss_vector: '', cvss_sync_level: true,
})
const vulns = ref<VulnForm[]>([emptyVul()])
/** 连续录入时递增，强制重建表单卡片（清空富文本编辑器内部状态与校验结果） */
const formRevision = ref(0)

// 每个漏洞卡片一张独立 el-form（动态多块），函数 ref 按下标收集，提交时逐一校验
const vulFormRefs: FormInstance[] = []

function setVulFormRef(idx: number, el: unknown) {
  if (el) vulFormRefs[idx] = el as FormInstance
  else vulFormRefs.splice(idx, 1)
}

const vulRules: FormRules = {
  title: [{ required: true, whitespace: true, message: '请填写漏洞名称', trigger: 'blur' }],
  // 影响URL 与后端同一口径（条数/单条长度/非法字符），与编辑器行内提示同源
  affected_url: [{
    validator: (_rule: unknown, value: string, callback: (error?: Error) => void) => {
      const result = validateAffectedUrls(parseAffectedUrl(value))
      result.ok ? callback() : callback(new Error(result.message))
    },
    trigger: 'change',
  }],
}

function addVuln() {
  const block = emptyVul()
  const first = selectedAssets.value[0]
  const url = (first?.public_urls ?? [])[0]?.url || (first?.internal_urls ?? [])[0] || ''
  if (url) block.affected_url = url
  vulns.value.push(block)
}

function vulStatusOptionLabel(vul: VulnForm, code: string | number, name: string) {
  const status = Number(code)
  return status === vul.status ? statusLabel(status, vul.is_retest, { [status]: name }) : name
}
const currentStatusName = computed(() => {
  const s = vulns.value[0]?.status
  return s ? statusLabel(s, vulns.value[0]?.is_retest, { [s]: statusName(s) }) : '-'
})

// ---------- 知识库模板套用 ----------
// 搜索与筛选统一由 TemplatePickerDialog 承担（默认作用域＝当前漏洞类型，可切全部模板）；
// 本组件只负责打开弹窗、覆盖确认与回填，弹窗在确认被取消时保持打开以便继续挑选。
const templateVisible = ref(false)
const templateVulType = ref<number | null>(null)
let templateTarget: VulnForm | null = null

const vulTypeName = (code: number | null | undefined) =>
  (code != null ? meta.value?.vul_type?.[code] : '') ?? '未分类'

function applyTemplate(vul: VulnForm) {
  templateTarget = vul
  templateVulType.value = vul.vul_type ?? null
  templateVisible.value = true
}

// 在漏洞类型下拉中直接新增类型（同步到全局 meta，无需跳转知识库）
async function addVulnType(vul: VulnForm) {
  const { value } = await ElMessageBox.prompt('请输入新的漏洞类型名称', '新增漏洞类型', {
    confirmButtonText: '保存', cancelButtonText: '取消', inputPattern: /\S+/, inputErrorMessage: '名称不能为空',
  }).catch(() => ({ value: '' }))
  if (!value?.trim()) return
  const { data } = await client.post('/vuln-types', { name: value.trim() })
  if (meta.value?.vul_type) meta.value.vul_type[data.code] = data.name
  if (auth.meta?.vul_type) auth.meta.vul_type[data.code] = data.name
  ElMessage.success('漏洞类型已新增')
  vul.vul_type = data.code
}

async function applyEntry(entry: KnowledgeTemplate) {
  const vul = templateTarget
  if (!vul) return
  if ((vul.description_html || '').trim() || (vul.solution_html || '').trim()) {
    try {
      await ElMessageBox.confirm('当前已填写漏洞描述或修复建议，套用模板将覆盖这些内容，是否继续？', '套用模板', { type: 'warning' })
    } catch {
      return // 取消：弹窗保持打开，用户可继续挑选
    }
  }
  let descHtml = entry.description_html || ''
  if (entry.harm_html) descHtml += `<p><strong>危害说明：</strong></p>${entry.harm_html}`
  vul.description_html = descHtml
  vul.description_json = entry.harm_html ? null : entry.description_json
  vul.solution_html = entry.solution_html || ''
  vul.solution_json = entry.solution_json
  if (entry.cvss_vector) vul.cvss_vector = entry.cvss_vector
  // 跨模板套用：模板描述与漏洞类型必须一致，否则按类型统计 / 导出 / 导入回填全部错位
  const fromType = vul.vul_type
  if (entry.vul_type != null && entry.vul_type !== fromType) {
    vul.vul_type = entry.vul_type
    ElMessage.warning(`漏洞类型已由「${vulTypeName(fromType)}」调整为「${vulTypeName(entry.vul_type)}」`)
  }
  templateVisible.value = false
  ElMessage.success(`已套用模板「${entry.vulnerability_name}」`)
}

async function save() {
  // 先校验测试目标，再并行校验每个漏洞卡片，全部通过才提交（错误内联展示在对应字段）
  const targetValid = await targetFormRef.value?.validate().catch(() => false)
  if (!targetValid) return
  const vulResults = await Promise.all(vulFormRefs.map((f) => f.validate().catch(() => false)))
  if (vulResults.some((ok) => !ok)) return
  saving.value = true
  try {
    // 剔除前端临时字段；影响URL 提交前统一清洗（切分/trim/去空/去重保序），与后端口径一致
    const toPayload = (v: VulnForm) => {
      const payload: Partial<VulnForm> = { ...v }
      delete payload.cvss_sync_level
      delete payload.is_retest
      delete payload.status
      delete payload.testing_plan_id
      return { ...payload, affected_url: joinAffectedUrl(parseAffectedUrl(v.affected_url)) }
    }
    if (editId) {
      const { data } = await client.put<Vuln>(`/vulns/${editId}`, {
        ...toPayload(vulns.value[0]),
        asset_ids: targetForm.assetIds,
        testing_plan_id: selectedPlanId.value,
      })
      ElMessage.success('保存成功')
      emit('saved', [{ ...vulns.value[0], id: data.id }])
    } else if (props.reportId) {
      const items = vulns.value.map((v) => ({
        ...toPayload(v),
        testing_plan_id: selectedPlanId.value ?? planId ?? undefined,
      }))
      const rep = await client.get<{ revision: number }>(`/reports/${props.reportId}`, {
        meta: { skipErrorPage: true },
      })
      const { data } = await client.post(`/reports/${props.reportId}/vulns/batch`, {
        revision: rep.data.revision,
        vulns: items,
      }, { meta: { skipErrorPage: true } })
      emit('report-updated', data)
      ElMessage.success(`已录入 ${items.length} 个漏洞并加入当前报告`)
    } else {
      const { data } = await client.post('/vulns/batch', {
        asset_ids: targetForm.assetIds,
        vulns: vulns.value.map((v) => {
          const payload = toPayload(v)
          const plan = selectedPlanId.value ?? planId
          return plan ? { ...payload, testing_plan_id: plan } : payload
        }),
      })
      ElMessage.success(`成功提交 ${data.length} 个漏洞`)
      emit('saved', data)
    }
  } finally {
    saving.value = false
  }
}

function onRetestStatusChanged(status: number) {
  const current = vulns.value[0]
  if (current) current.status = status
}

/** 连续录入：保存成功后重置为下一条空白漏洞，保留资产/计划/类型/等级/来源 */
function resetForNext() {
  if (editId) return // 编辑态不支持连续录入
  const prev = vulns.value[0]
  const block = emptyVul()
  // 保留上一条的上下文字段（资产/计划已在外层 targetForm/selectedPlanId，此处仅表单内字段）
  block.vul_type = prev?.vul_type ?? block.vul_type
  block.level = prev?.level ?? block.level
  block.layer = prev?.layer ?? block.layer
  block.source = prev?.source ?? block.source
  block.cvss_sync_level = prev?.cvss_sync_level ?? block.cvss_sync_level
  // 影响URL 按资产自动填充（与 addVuln 同口径）
  const first = selectedAssets.value[0]
  const url = (first?.public_urls ?? [])[0]?.url || (first?.internal_urls ?? [])[0] || ''
  if (url) block.affected_url = url
  vulns.value = [block]
  formRevision.value += 1
}

defineExpose({ resetForNext, save })

// 按资产ID加载并回显资产（供计划关联资产预填与编辑回显复用）
async function loadAssetsByIds(ids: number[]) {
  if (!ids.length) return
  const rows = await Promise.all(ids.map((id) => client.get<Asset>(`/assets/${id}`).catch(() => null)))
  for (const r of rows) {
    const a = r?.data
    if (a && !assetCache.value[a.id]) {
      assetCache.value[a.id] = a
      assetOptions.value.push(a)
    }
  }
}

onMounted(async () => {
  meta.value = await auth.fetchMeta()
  await searchAssets()
  await loadPlans()
  if (editId) {
    const { data: vul } = await client.get<Vuln>(`/vulns/${editId}`)
    vulTestingPlanId.value = vul.testing_plan_id ?? null
    editAllowed.value = vul.can_edit === true
    accessKnown.value = true
    if (!editAllowed.value) return
    // 边界归一：`VulnForm` 要求这些字段是具体值（富文本为 string、vul_type/layer 为 number），
    // 而服务端空内容返回 null、可选字段可能缺省 —— 此前依赖 `any` 让它们直入表单，
    // 现按 `emptyVul()` 的默认值兜底（缺省时与新建态一致，语义不变）
    const base = emptyVul()
    vulns.value = [{
      ...base,
      ...vul,
      vul_type: vul.vul_type ?? base.vul_type,
      layer: vul.layer ?? base.layer,
      source: vul.source ?? base.source,
      score: vul.score ?? base.score,
      cvss_vector: vul.cvss_vector ?? '',
      description_html: vul.description_html ?? '',
      reproduce_html: vul.reproduce_html ?? '',
      solution_html: vul.solution_html ?? '',
      affected_url: vul.affected_url ?? '',
    }]
    targetForm.assetIds = vul.asset_ids ?? []
    selectedPlanId.value = vul.testing_plan_id ?? null
    await loadAssetsByIds(targetForm.assetIds)
  } else if (planId) {
    // 计划编制时已前置录入的关联资产，录入漏洞时自动带入（仍可调整）
    const { data: plan } = await client.get(`/testing-plans/${planId}`)
    const ids = plan.asset_ids ?? []
    if (ids.length) {
      targetForm.assetIds = ids
      await loadAssetsByIds(ids)
      onAssetChange()
    }
  }
})
</script>

<style scoped>
/* 抽屉内嵌：外层漏洞区已是卡片，内部表单改用分隔线分区，避免卡片套卡片 */
.vuln-form-embedded :deep(.el-card) {
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
}
.vuln-form-embedded :deep(.el-card__header) {
  padding: 0 0 10px;
  border-bottom:  0.5px solid var(--tl-border);
}
.vuln-form-embedded :deep(.el-card__body) {
  padding: 12px 0 0;
}
.vuln-form-embedded :deep(.el-card:last-child) {
  margin-bottom: 0;
}
</style>
