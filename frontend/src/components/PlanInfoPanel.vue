<template>
  <div>
    <!-- 只读模式：工单信息展示（默认入口，避免每次打开都进入编辑态） -->
    <div v-if="mode === 'view'">
      <div class="flex items-center mb-3">
        <span class="text-sm font-medium">工单信息</span>
        <div class="flex-1" />
        <el-button v-if="canOperate && plan" size="small" type="primary" plain
                   data-test="plan-info-edit" @click="emit('request-edit')">
          <el-icon class="mr-1"><Edit /></el-icon>编辑
        </el-button>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
        <!-- 基础信息 -->
        <el-card shadow="never">
          <template #header>基础信息</template>
          <div class="info-grid">
            <div class="col-span-2">
              <div class="info-label">计划名称</div>
              <div class="info-value">{{ plan?.plan_name || '-' }}</div>
            </div>
            <div>
              <div class="info-label">工单ID</div>
              <div class="info-value font-mono">{{ plan?.ticket_id || '-' }}</div>
            </div>
            <div>
              <div class="info-label">测试系统</div>
              <div class="info-value">{{ plan?.system_name || '-' }}</div>
            </div>
            <div>
              <div class="info-label">测试类型</div>
              <div class="info-value">{{ plan?.test_type || '-' }}</div>
            </div>
            <div>
              <div class="info-label">所属部门</div>
              <div class="info-value">{{ plan?.department || '-' }}</div>
            </div>
            <div>
              <div class="info-label">测试状态</div>
              <span v-if="plan" class="tl-tag" :style="planStatusSoftStyle(plan.status)">
                {{ statusMap?.[plan.status] ?? plan.status }}
              </span>
              <span v-else>-</span>
            </div>
            <div>
              <div class="info-label">测试人员</div>
              <div class="info-value">
                <template v-if="plan?.testers?.length">
                  {{ plan.testers.map((u) => u.realname || u.username).join('、') }}
                </template>
                <span v-else class="text-gray-400">未认领</span>
              </div>
            </div>
          </div>
        </el-card>

        <!-- 时间节点 -->
        <el-card shadow="never">
          <template #header>
            <div class="flex items-center">
              <span>时间节点</span>
              <div class="flex-1" />
              <span class="text-xs font-normal text-gray-400">复测轮数：{{ plan?.retest_round_count ?? 0 }} 轮</span>
            </div>
          </template>
          <div class="info-grid info-grid-2">
            <div>
              <div class="info-label">工单提起</div>
              <div class="info-value">{{ fmtDate(plan?.ticket_time) }}</div>
            </div>
            <div>
              <div class="info-label">需求接收</div>
              <div class="info-value">{{ fmtDate(plan?.receive_time) }}</div>
            </div>
            <div>
              <div class="info-label">初测完成</div>
              <div class="info-value">{{ fmtDate(plan?.first_test_done_time) }}</div>
            </div>
            <div>
              <div class="info-label">复测通知</div>
              <div class="info-value">{{ fmtDate(plan?.retest_notice_time) }}</div>
            </div>
            <div>
              <div class="info-label">复测完成</div>
              <div class="info-value" :class="{ 'text-gray-400': !plan?.retest_done_time }">
                {{ fmtDate(plan?.retest_done_time) }}
              </div>
            </div>
            <div>
              <div class="info-label">漏洞 / 报告</div>
              <div class="info-value">{{ plan?.vuls?.length ?? 0 }} / {{ plan?.reports?.length ?? 0 }}</div>
            </div>
          </div>
        </el-card>
      </div>

      <!-- 关联资产与目标 -->
      <el-card shadow="never" class="mt-3.5">
        <template #header>关联资产与目标</template>
        <div class="info-label">关联资产</div>
        <div v-if="plan?.asset_ids?.length" class="flex flex-wrap gap-2 mb-3.5">
          <span v-for="(label, i) in assetDisplayLabels" :key="`${i}-${label}`"
                class="tl-tag" :style="softStyle(STAT_CARD_COLORS.gray)">
            {{ label }}
          </span>
        </div>
        <div v-else class="text-sm text-gray-400 mb-3.5">未关联资产</div>

        <div class="info-label">被测系统 URL</div>
        <div v-if="plan?.target_urls?.length" class="flex flex-col gap-1 mb-3.5">
          <span v-for="url in plan.target_urls" :key="url" class="text-sm break-all" style="color: var(--tl-accent)">
            {{ url }}
          </span>
        </div>
        <div v-else class="text-sm text-gray-400 mb-3.5">-</div>

        <div class="info-label">详细描述</div>
        <div class="text-sm whitespace-pre-wrap" :class="{ 'text-gray-400': !plan?.detail }">
          {{ plan?.detail || '-' }}
        </div>
      </el-card>

      <!-- 漏洞与投入 -->
      <el-card shadow="never" class="mt-3.5" body-style="padding: 0">
        <template #header>漏洞与投入</template>
        <div class="p-3.5 grid grid-cols-2 md:grid-cols-4 gap-3">
          <StatCard label="超危" :value="plan?.stat_critical ?? 0" :color="solidColor(levelColor(10))" />
          <StatCard label="高危" :value="plan?.stat_high ?? 0" :color="solidColor(levelColor(20))" />
          <StatCard label="中危" :value="plan?.stat_medium ?? 0" :color="solidColor(levelColor(30))" />
          <StatCard label="低危" :value="plan?.stat_low ?? 0" :color="solidColor(levelColor(40))" />
        </div>
        <div class="info-footer">
          <span>预估人天：<strong>{{ plan?.est_mandays ?? 0 }}</strong></span>
          <span>实际人天：<strong>{{ plan?.actual_mandays ?? 0 }}</strong></span>
          <span v-if="(plan?.est_mandays ?? 0) > 0">
            预估偏差：<strong>{{ Number(((plan?.actual_mandays ?? 0) - (plan?.est_mandays ?? 0)).toFixed(2)) }}</strong>
          </span>
          <span v-if="mandaysAuto" class="ml-auto">实际人天由初测报告周期自动计算</span>
        </div>
      </el-card>
    </div>

    <!-- 表单模式：新增（create）/ 抽屉内编辑（edit） -->
    <div v-else>
      <el-card shadow="never" class="form-single-card" body-style="padding: 14px 18px 6px">
      <el-form ref="formRef" :model="form" :rules="planRules" label-width="90px">
        <div class="form-sec-h">基础与归属</div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-x-4">
          <el-form-item label="计划名称" prop="plan_name">
            <el-input v-model="form.plan_name" placeholder="与测试系统区分的渗透测试工单名称" />
          </el-form-item>
          <el-form-item label="关联资产" prop="asset_ids">
            <div class="w-full flex gap-2">
              <el-select v-model="form.asset_ids" multiple filterable remote clearable
                         :remote-method="searchAssets" :loading="assetLoading"
                         placeholder="输入资产名称搜索并选择，漏洞录入时将自动带入" class="flex-1"
                         @change="onAssetsChange">
                <el-option v-for="a in assetOptions" :key="a.id" :label="a.label" :value="a.id" />
              </el-select>
              <el-button v-if="!form.id" @click="openCreateAsset">
                <el-icon class="mr-1"><Plus /></el-icon>新增资产
              </el-button>
            </div>
          </el-form-item>
          <el-form-item label="测试系统" prop="system_name">
            <el-input v-model="form.system_name" placeholder="影响报告首页名称" />
          </el-form-item>
          <el-form-item label="工单ID">
            <div class="w-full">
              <el-input v-model="form.ticket_id_manual" placeholder="留空则按需求接收日期自动生成（如 20260727-1）"
                        clearable />
              <div v-if="form.id && !form.ticket_id_manual && form.ticket_id"
                   class="text-xs text-gray-400 mt-1">当前自动生成：{{ form.ticket_id }}，留空保存即保持该值</div>
            </div>
          </el-form-item>
          <el-form-item label="测试类型" prop="test_type">
            <el-select v-model="form.test_type" filterable clearable placeholder="请选择测试类型" class="w-full">
              <el-option v-for="t in testTypeOptions" :key="t" :label="t" :value="t" />
              <template #footer>
                <el-button size="small" type="primary" link @click="addTestType">
                  <el-icon class="mr-1"><Plus /></el-icon>新增测试类型
                </el-button>
              </template>
            </el-select>
          </el-form-item>
          <el-form-item label="所属部门" prop="department">
            <el-select v-model="form.department" filterable clearable placeholder="请选择部门" class="w-full">
              <el-option v-for="d in departmentOptions" :key="d" :label="d" :value="d" />
              <template #footer>
                <el-button size="small" type="primary" link @click="addDepartment">
                  <el-icon class="mr-1"><Plus /></el-icon>新增部门
                </el-button>
              </template>
            </el-select>
          </el-form-item>
          <el-form-item label="测试状态">
            <div class="w-full flex gap-2">
              <el-select v-model="form.status" class="flex-1" :disabled="!statusFieldEditable"
                         data-test="plan-status-select">
                <el-option v-for="(name, code) in statusMap" :key="code" :label="name" :value="Number(code)" />
              </el-select>
              <el-button v-if="form.id && canOperate && !forceStatusUnlocked"
                         data-test="plan-force-status" @click="openForceStatus">
                <el-icon class="mr-1"><Unlock /></el-icon>强制修改
              </el-button>
            </div>
          </el-form-item>
          <el-form-item v-if="form.id" label="状态说明" class="md:col-span-2">
            <div class="text-xs text-gray-400 leading-7">
              <template v-if="forceStatusUnlocked">状态已解锁，保存后将记录人工强制修改审计</template>
              <template v-else>测试状态由业务流程自动流转；如需纠错请点击「强制修改」</template>
            </div>
          </el-form-item>
        </div>

        <div class="form-sec-h">时间与工作量</div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-x-4">
          <el-form-item label="工单提起" prop="ticket_time">
            <el-date-picker v-model="form.ticket_time" type="date" value-format="YYYY-MM-DD" class="!w-full" />
          </el-form-item>
          <el-form-item label="需求接收" prop="receive_time">
            <el-date-picker v-model="form.receive_time" type="date" value-format="YYYY-MM-DD" class="!w-full" />
          </el-form-item>
          <el-form-item label="初测完成">
            <el-date-picker v-model="form.first_test_done_time" type="date" value-format="YYYY-MM-DD" class="!w-full" />
          </el-form-item>
          <el-form-item label="复测通知">
            <el-date-picker v-model="form.retest_notice_time" type="date" value-format="YYYY-MM-DD" class="!w-full" />
          </el-form-item>
          <el-form-item label="复测完成">
            <el-date-picker v-model="form.retest_done_time" type="date" value-format="YYYY-MM-DD" class="!w-full" />
          </el-form-item>
          <el-form-item label="预估人天" prop="est_mandays">
            <el-input-number v-model="form.est_mandays" :min="0" :precision="1" :step="0.5" class="!w-full" />
          </el-form-item>
          <el-form-item label="实际人天">
            <div class="w-full flex gap-2">
              <el-input-number v-model="form.actual_mandays" :min="0" :precision="1" :step="0.5" class="flex-1"
                               :disabled="mandaysAuto && !form.actual_mandays_override" />
              <el-button v-if="mandaysAuto && !form.actual_mandays_override" @click="onCorrectMandays">修正</el-button>
              <el-button v-if="mandaysAuto && form.actual_mandays_override" type="warning" plain
                         @click="onCancelMandays">取消修正</el-button>
            </div>
          </el-form-item>
          <div v-if="mandaysAuto && !form.actual_mandays_override" class="form-sec-note md:col-span-2">
            有关联初测报告，实际人天由系统按初测报告测试周期自动计算（复测报告不计入）
          </div>
          <div v-else-if="mandaysAuto && form.actual_mandays_override" class="form-sec-note md:col-span-2">
            已手动修正实际人天，不再随初测报告自动更新；点击「取消修正」恢复系统自动计算
          </div>
        </div>

        <div class="form-sec-h">
          <span>漏洞等级统计</span>
          <span v-if="statsAuto" class="text-xs font-normal" style="color: var(--tl-text-3)">已有关联漏洞，由系统自动重算</span>
        </div>
        <div class="grid grid-cols-2 md:grid-cols-4 gap-x-4">
          <el-form-item label="超危数" label-width="68px">
            <el-input-number v-model="form.stat_critical" :min="0" class="!w-full" :disabled="statsAuto" />
          </el-form-item>
          <el-form-item label="高危数" label-width="68px">
            <el-input-number v-model="form.stat_high" :min="0" class="!w-full" :disabled="statsAuto" />
          </el-form-item>
          <el-form-item label="中危数" label-width="68px">
            <el-input-number v-model="form.stat_medium" :min="0" class="!w-full" :disabled="statsAuto" />
          </el-form-item>
          <el-form-item label="低危数" label-width="68px">
            <el-input-number v-model="form.stat_low" :min="0" class="!w-full" :disabled="statsAuto" />
          </el-form-item>
        </div>

        <div class="form-sec-h">漏扫基线与目标说明</div>
        <!-- 漏扫基线：必选其一，「创建」与「无漏扫基线」互斥，避免默认漏填 -->
        <el-form-item v-if="mode === 'create'" label="漏扫基线" prop="create_nonpen" class="!mb-4">
          <div class="w-full">
            <el-radio-group v-model="nonpenChoice" data-test="nonpen-choice" @change="onNonpenChoiceChange">
              <el-radio-button value="create" data-test="nonpen-choice-create">创建漏扫基线工单</el-radio-button>
              <el-radio-button value="none" data-test="nonpen-choice-none">无漏扫基线</el-radio-button>
            </el-radio-group>
            <div class="text-xs mt-1" style="color: var(--tl-text-3)">
              <template v-if="nonpenChoice === 'create'">保存时自动同步一张漏扫基线工单（共享工单ID）</template>
              <template v-else-if="nonpenChoice === 'none'">已确认本工单无需漏扫基线，保存时不会联动创建</template>
              <template v-else>请选择是否需要同步创建漏扫基线工单</template>
            </div>
          </div>
        </el-form-item>
        <el-form-item v-if="mode === 'create' && nonpenChoice === 'create'" label="测试项" prop="nonpen_test_items">
          <div class="w-full grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div v-for="t in nonpenItems()" :key="t.key" class="test-item-check"
                 :class="{ checked: form.nonpen_test_items.includes(t.key) }" @click="toggleNonpenItem(t.key)">
              <div class="tick"><el-icon v-if="form.nonpen_test_items.includes(t.key)" :size="13"><Check /></el-icon></div>
              <div>
                <div class="ti-name">{{ t.name }}</div>
                <div class="ti-desc">{{ t.desc }}</div>
              </div>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="被测系统URL">
          <div class="w-full">
            <el-select v-model="form.target_urls" multiple filterable allow-create default-first-option
                       :reserve-keyword="false" placeholder="选择关联资产后自动带出，也可输入URL回车添加"
                       class="w-full" />
            <div class="text-xs text-gray-400 mt-1">用于报告「测试目标」的被测系统URL/域名；自动带出后可删除，保存后以本列表为准</div>
          </div>
        </el-form-item>
        <el-form-item label="详细描述">
          <el-input v-model="form.detail" type="textarea" :rows="4" placeholder="数据来源等详细信息" />
        </el-form-item>
      </el-form>
      </el-card>

      <div class="flex items-center gap-2 mt-2">
        <span v-if="saveState !== 'saved'" class="text-xs"
              :style="{ color: saveState === 'failed' ? 'var(--el-color-danger)' : 'var(--tl-text-3)' }">
          {{ AUTOSAVE_STATE_LABEL[saveState] }}
        </span>
        <div class="flex-1" />
        <el-button data-test="plan-info-cancel" @click="onCancel">取消</el-button>
        <el-button type="primary" :loading="saving" data-test="plan-info-save" @click="onSave">
          {{ mode === 'create' ? '创建' : '保存' }}
        </el-button>
      </div>

      <AssetFormDialog v-model:visible="assetDialogVisible" :asset="assetPrefill" @saved="onAssetCreated" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormItemRule, FormRules } from 'element-plus'
import { Check, Edit, Plus, Unlock } from '@element-plus/icons-vue'
import client from '../api/client'
import { useAuthStore } from '../stores/auth'
import { AUTOSAVE_STATE_LABEL, useAutosave } from '../composables/useAutosave'
import { useAssetSelect } from '../composables/useAssetSelect'
import { useDictOptions } from '../composables/useDictOptions'
import {
  levelColor, nonpenItems, planStatusSoftStyle, softStyle, solidColor, STAT_CARD_COLORS,
} from '../utils/colors'
import { fmtDate } from '../utils/format'
import { assetUrls, cleanUrls, mergeUrls } from '../utils/urls'
import { registerUnsavedGuard } from '../utils/unsavedGuard'
import type { Asset, TestingPlan } from '../types'
import AssetFormDialog from './AssetFormDialog.vue'
import StatCard from './StatCard.vue'

const props = withDefaults(defineProps<{
  plan?: TestingPlan | null
  mode: 'view' | 'create' | 'edit'
  statusMap?: Record<number, string>
}>(), { plan: null, statusMap: () => ({}) })

const emit = defineEmits<{
  (e: 'request-edit'): void
  (e: 'saved', plan: TestingPlan): void
  (e: 'cancel'): void
}>()

const auth = useAuthStore()
const { testTypes, departments, loadTestTypes, loadDepartments } = useDictOptions()
const {
  assetOptions, assetLoading, assetCache,
  searchAssets, loadAssetLabels: loadAssetLabelsUncached, cacheAsset, diffIds, resetBaseline, lastKeyword,
} = useAssetSelect()
const assetDialogVisible = ref(false)
const assetPrefill = ref<Partial<Asset> | null>(null)

const emptyForm = (): TestingPlan => ({
  id: null as number | null,
  plan_name: '',
  system_name: '',
  test_type: '',
  department: '',
  receive_time: '',
  ticket_time: '',
  ticket_id_manual: '',
  first_test_done_time: '',
  retest_notice_time: '',
  retest_done_time: '',
  status: 10,
  asset_ids: [] as number[],
  stat_critical: 0,
  stat_high: 0,
  stat_medium: 0,
  stat_low: 0,
  est_mandays: 0,
  actual_mandays: 0,
  actual_mandays_override: false,
  create_nonpen: false,
  nonpen_test_items: [] as string[],
  target_urls: [] as string[],
  detail: '',
})

const form = ref<TestingPlan>(emptyForm())
const formRef = ref<FormInstance>()
let hydrating = false
let savedPlan: TestingPlan | null = null
const originalStatus = ref(10)
const forceStatusUnlocked = ref(false)
const forceStatusConfirmation = ref('')
const FORCE_STATUS_CONFIRM = '我确认修改'

const isAdmin = computed(() => auth.user?.permissions?.includes('*') ?? false)
const isTester = computed(() => props.plan?.testers?.some((u) => u.id === auth.user?.id) ?? false)
const canOperate = computed(() => isAdmin.value || isTester.value)
const statusFieldEditable = computed(() =>
  form.value.id ? canOperate.value && forceStatusUnlocked.value : isAdmin.value,
)

const statsAuto = computed(() => (props.plan?.vuls?.length ?? 0) > 0)
const mandaysAuto = computed(() =>
  (props.plan?.reports ?? []).some((r) => !(r.title || '').includes('复测')))
const autoMandays = computed(() =>
  (props.plan?.reports ?? [])
    .filter((r) => !(r.title || '').includes('复测'))
    .reduce((s, r) => s + (r.actual_mandays ?? 0), 0))

function onCorrectMandays() {
  form.value.actual_mandays_override = true
}

function onCancelMandays() {
  form.value.actual_mandays_override = false
  form.value.actual_mandays = autoMandays.value
}

// 「创建 / 无漏扫基线」三态：未选择 / 创建 / 确认无基线。后两者互斥，且只能由用户显式选择，
// 不预选，避免默认漏填
const nonpenChoice = ref<'' | 'create' | 'none'>('')

const requireNonpenItems: FormItemRule['validator'] = (_rule, value, callback) => {
  if (props.mode === 'create' && nonpenChoice.value === 'create' && !(value ?? []).length) {
    callback(new Error('请至少选择一个非渗透测试项'))
  } else {
    callback()
  }
}
const requireNonpenChoice: FormItemRule['validator'] = (_rule, _value, callback) => {
  if (!nonpenChoice.value) {
    callback(new Error('请选择是否需要同步创建漏扫基线工单'))
  } else {
    callback()
  }
}
// 预估人天默认 0 与「未填写」不可区分，故按「必须给出大于 0 的预估」判定
const requireEstMandays: FormItemRule['validator'] = (_rule, value, callback) => {
  if (!(Number(value) > 0)) {
    callback(new Error('请填写大于 0 的预估人天'))
  } else {
    callback()
  }
}
// 必填约束只作用于新增：编辑态可能保存存量缺字段的工单，强行拦截会让人无法保存
const planRules = computed<FormRules>(() => {
  const rules: FormRules = {
    system_name: [{ required: true, whitespace: true, message: '请填写测试系统', trigger: 'blur' }],
  }
  if (props.mode !== 'create') return rules
  return {
    ...rules,
    plan_name: [{ required: true, whitespace: true, message: '请填写计划名称', trigger: 'blur' }],
    asset_ids: [{ type: 'array', required: true, message: '请选择关联资产', trigger: 'change' }],
    test_type: [{ required: true, message: '请选择测试类型', trigger: 'change' }],
    department: [{ required: true, message: '请选择所属部门', trigger: 'change' }],
    ticket_time: [{ required: true, message: '请选择工单提起日期', trigger: 'change' }],
    receive_time: [{ required: true, message: '请选择需求接收日期', trigger: 'change' }],
    est_mandays: [{ required: true, validator: requireEstMandays, trigger: 'change' }],
    create_nonpen: [{ required: true, validator: requireNonpenChoice }],
    nonpen_test_items: [{ required: true, validator: requireNonpenItems }],
  }
})

// 旧数据的值可能不在字典/组织列表中，临时追加以正常回显
const testTypeOptions = computed(() =>
  form.value.test_type && !testTypes.value.includes(form.value.test_type)
    ? [...testTypes.value, form.value.test_type]
    : testTypes.value)
const departmentOptions = computed(() =>
  form.value.department && !departments.value.includes(form.value.department)
    ? [...departments.value, form.value.department]
    : departments.value)
const assetDisplayLabels = computed(() => {
  if (!props.plan?.asset_ids?.length) return []
  return assetOptions.value.length ? assetOptions.value.map((o) => o.label) : props.plan.asset_ids.map(String)
})

watch(nonpenChoice, (choice) => {
  const create = choice === 'create'
  if (form.value.create_nonpen !== create) form.value.create_nonpen = create
  if (!create && form.value.nonpen_test_items.length) form.value.nonpen_test_items = []
})

// 切换后立即重校验，让互斥选项带来的错误提示即时消失（测试项区块仅在「创建」时挂载）
async function onNonpenChoiceChange() {
  const fields = nonpenChoice.value === 'create'
    ? ['create_nonpen', 'nonpen_test_items']
    : ['create_nonpen']
  // 测试项区块随 v-if 挂载，等渲染完成再校验，否则找不到该字段
  await nextTick()
  void formRef.value?.validateField(fields).catch(() => undefined)
}

function toggleNonpenItem(key: string) {
  const i = form.value.nonpen_test_items.indexOf(key)
  if (i >= 0) form.value.nonpen_test_items.splice(i, 1)
  else form.value.nonpen_test_items.push(key)
}

function loadAssetLabels(ids: number[]) {
  return loadAssetLabelsUncached([...ids])
}

function openCreateAsset() {
  assetPrefill.value = lastKeyword() ? { name: lastKeyword() } : null
  assetDialogVisible.value = true
}

function onAssetCreated(asset: Asset) {
  if (!asset?.id) return
  cacheAsset(asset)
  if (!form.value.asset_ids.includes(asset.id)) form.value.asset_ids.push(asset.id)
  form.value.system_name = asset.name
  form.value.department = asset.department || ''
  form.value.target_urls = mergeUrls(form.value.target_urls, assetUrls(asset))
  resetBaseline([...form.value.asset_ids])
}

// 点选资产自动带出被测系统URL；新建模式另带出测试系统/部门
function onAssetsChange(ids: number[]) {
  const added = diffIds(ids)
  if (added.length) {
    form.value.target_urls = mergeUrls(
      form.value.target_urls,
      added.flatMap((id) => assetUrls(assetCache.value[id])),
    )
  }
  if (form.value.id || !added.length) return
  const asset = assetCache.value[added[added.length - 1]]
  if (!asset) return
  form.value.system_name = asset.name
  form.value.department = asset.department || ''
}

async function addTestType() {
  const { value } = await ElMessageBox.prompt('请输入新的测试类型名称', '新增测试类型', {
    confirmButtonText: '保存', cancelButtonText: '取消', inputPattern: /\S+/, inputErrorMessage: '名称不能为空',
  }).catch(() => ({ value: '' }))
  if (!value?.trim()) return
  await client.post('/dict/test_type', { name: value.trim() })
  ElMessage.success('新增测试类型成功')
  await loadTestTypes()
  form.value.test_type = value.trim()
}

async function addDepartment() {
  const { value } = await ElMessageBox.prompt('请输入新的部门（组织）名称', '新增部门', {
    confirmButtonText: '保存', cancelButtonText: '取消', inputPattern: /\S+/, inputErrorMessage: '名称不能为空',
  }).catch(() => ({ value: '' }))
  if (!value?.trim()) return
  await client.post('/groups', { name: value.trim(), remark: '' })
  ElMessage.success('新增部门成功')
  await loadDepartments()
  form.value.department = value.trim()
}

async function openForceStatus() {
  try {
    const { value } = await ElMessageBox.prompt(
      `强制修改将绕过工单状态机，仅用于数据纠错。请输入「${FORCE_STATUS_CONFIRM}」继续。`,
      '强制修改工单状态',
      {
        confirmButtonText: '确认强制修改',
        cancelButtonText: '取消',
        inputPlaceholder: FORCE_STATUS_CONFIRM,
        inputValidator: (input: string) =>
          input.trim() === FORCE_STATUS_CONFIRM || `请输入「${FORCE_STATUS_CONFIRM}」`,
        type: 'warning',
      },
    )
    forceStatusConfirmation.value = String(value).trim()
    forceStatusUnlocked.value = true
  } catch {
    // 用户取消或关闭确认框时保持状态只读
  }
}

async function doSave() {
  const body: Record<string, unknown> = { ...form.value }
  delete body.testers
  delete body.vuls
  delete body.reports
  delete body.retest_round_count
  delete body.ticket_id
  delete body.ticket_seq
  body.target_urls = cleanUrls(form.value.target_urls)
  if (form.value.id) {
    const forceStatus = forceStatusUnlocked.value && form.value.status !== originalStatus.value
    body.force_status = forceStatus
    body.force_status_confirmation = forceStatus ? forceStatusConfirmation.value : ''
    delete body.create_nonpen
    delete body.nonpen_test_items
    const { data } = await client.put<TestingPlan>(`/testing-plans/${form.value.id}`, body)
    savedPlan = data
  } else {
    const { data } = await client.post<TestingPlan>('/testing-plans', body)
    savedPlan = data
  }
}

const {
  state: saveState, saving, hasUnsaved, markDirty, saveNow, markSaved, confirmLeave, dispose: disposeAutosave,
} = useAutosave({ save: doSave, autoSave: false })

const unregisterGuard = registerUnsavedGuard(confirmLeave)

async function onSave() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  const ok = await saveNow()
  if (!ok || !savedPlan) return
  ElMessage.success('保存成功')
  emit('saved', savedPlan)
  savedPlan = null
}

async function onCancel() {
  if (await confirmLeave()) emit('cancel')
}

function hydrate(plan?: TestingPlan | null) {
  hydrating = true
  form.value = plan ? { ...emptyForm(), ...plan } : emptyForm()
  // 联动选项不预选：编辑态本就不显示该区块，新增态必须由用户显式二选一
  nonpenChoice.value = ''
  form.value.create_nonpen = false
  form.value.nonpen_test_items = []
  originalStatus.value = form.value.status
  forceStatusUnlocked.value = false
  forceStatusConfirmation.value = ''
  form.value.asset_ids = Array.isArray(form.value.asset_ids) ? [...form.value.asset_ids] : []
  form.value.target_urls = Array.isArray(form.value.target_urls) ? [...form.value.target_urls] : []
  assetOptions.value = []
  resetBaseline([...form.value.asset_ids])
  if (form.value.asset_ids.length) {
    void loadAssetLabels(form.value.asset_ids).then(() => {
      if (!form.value.target_urls.length) {
        form.value.target_urls = mergeUrls(
          form.value.target_urls,
          form.value.asset_ids.flatMap((id) => assetUrls(assetCache.value[id])),
        )
      }
    })
  }
  markSaved()
  void nextTick(() => { hydrating = false })
}

watch(form, () => {
  if (!hydrating && props.mode !== 'view') markDirty()
}, { deep: true })

watch(
  () => [props.mode, props.plan?.id ?? null] as const,
  ([mode]) => {
    if (mode === 'view') {
      markSaved()
      if (props.plan?.asset_ids?.length) void loadAssetLabels(props.plan.asset_ids)
      return
    }
    hydrate(props.plan)
  },
  { immediate: true },
)

onMounted(async () => {
  await Promise.all([loadTestTypes(), loadDepartments()])
})

onBeforeUnmount(() => {
  unregisterGuard()
  disposeAutosave()
})

defineExpose({ confirmLeave, hasUnsaved, openForceStatus, forceStatusUnlocked })
</script>

<style scoped>
.info-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px 20px;
}
.form-sec-h {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  font-weight: 600;
  color: var(--tl-text-strong);
  border-bottom: 0.5px solid var(--tl-border);
  padding-bottom: 8px;
  margin-bottom: 10px;
  margin-top: 6px;
}
.form-sec-h:first-child {
  margin-top: 0;
}
.form-sec-note {
  font-size: 12px;
  color: var(--tl-text-3);
  margin: -4px 0 10px 90px;
}
.info-grid-2 {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.info-label {
  font-size: 12px;
  line-height: 18px;
  color: var(--tl-text-3);
  margin-bottom: 4px;
}
.info-value {
  font-size: 14px;
  font-weight: 500;
  color: var(--tl-text-strong);
  word-break: break-word;
}
.info-footer {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  padding: 10px 16px;
  border-top: 0.5px solid var(--tl-border);
  background: var(--tl-surface-2);
  font-size: 12px;
  color: var(--tl-text-3);
}
.info-footer strong {
  color: var(--tl-text-strong);
}

@media (max-width: 767px) {
  .info-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
