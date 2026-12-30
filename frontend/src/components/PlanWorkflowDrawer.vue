<template>
  <el-drawer :model-value="visible" size="75%" direction="rtl" :destroy-on-close="true"
             :before-close="onBeforeClose" @update:model-value="onVisibleChange" @closed="onClosed">
    <template #header>
      <div class="flex items-center gap-3">
        <span class="text-base font-semibold">渗透测试工单：{{ plan?.system_name || '' }}</span>
        <span v-if="plan" class="tl-tag" :style="planStatusSoftStyle(plan.status)">
          {{ statusMap[plan.status] ?? plan.status }}
        </span>
      </div>
    </template>

    <div v-if="plan" v-loading="loading">
      <el-tabs v-model="activeTab" :before-leave="onTabBeforeLeave">
        <el-tab-pane label="工单信息" name="info" lazy>
          <PlanInfoPanel ref="infoPanelRef" :mode="infoMode" :plan="plan" :status-map="statusMap"
                         @request-edit="infoMode = 'edit'"
                         @saved="onInfoSaved" @cancel="infoMode = 'view'" />
        </el-tab-pane>

        <el-tab-pane label="测试流程" name="flow">
          <div class="flex flex-col gap-4">
      <!-- 步骤条：按计划状态与数据推导当前阶段 -->
      <el-card shadow="never">
        <el-steps :active="stepActive" align-center finish-status="success" process-status="process">
          <el-step title="认领" />
          <el-step title="录入漏洞" />
          <el-step title="生成报告" />
          <el-step title="发起复测" />
          <el-step title="复测处理" />
          <el-step title="复测完成" />
        </el-steps>
        <!-- 下一步推荐动作：按当前阶段推导，可直接点击跳转 -->
        <div v-if="nextAction" class="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <el-icon class="text-brand-500 shrink-0" :size="14"><Right /></el-icon>
          <span class="text-gray-500">下一步：</span>
          <el-button size="small" type="primary" plain @click="nextAction.action">
            {{ nextAction.label }}
          </el-button>
          <span v-if="nextAction.hint" class="text-xs text-gray-400">{{ nextAction.hint }}</span>
        </div>
      </el-card>

      <!-- 无漏洞闭环：已确认「测试通过」时展示结论横幅 -->
      <el-alert v-if="plan.status === 70" type="success" :closable="false" show-icon
                title="本计划已确认无漏洞（测试通过），测试流程已闭环">
        <template #default>
          <div>{{ plan.no_vul_conclusion || '测试完成且未发现安全漏洞，无漏洞报告见下方报告区，可导出 Word 归档。' }}</div>
          <div class="text-xs mt-1">若后续补录/关联新漏洞，计划将自动重开为「初测中」。</div>
        </template>
      </el-alert>
      <el-alert v-if="plan.status === 65" type="error" :closable="false" show-icon
                title="本轮复测未通过">
        <template #default>
          仍有复测未修复的漏洞；如需再次复测，请先在报告区点击「发起复测」开启新一轮。
        </template>
      </el-alert>

      <!-- 信息区 + 认领区 -->
      <el-card shadow="never" class="transition-shadow duration-300"
               :class="{ 'ring-2 ring-brand-300': reportAreaHighlighted }"
               ref="reportCardRef">
        <div class="flex items-center flex-wrap gap-x-6 gap-y-2 text-sm">
          <span><span class="text-gray-400 mr-1">测试类型</span>{{ plan.test_type || '-' }}</span>
          <span><span class="text-gray-400 mr-1">所属部门</span>{{ plan.department || '-' }}</span>
          <span>
            <span class="text-gray-400 mr-1">测试人员</span>
            <span v-if="plan.testers?.length">
              {{ plan.testers.map((u) => u.realname || u.username).join('、') }}
            </span>
            <span v-else class="text-gray-400">未认领</span>
          </span>
          <span><span class="text-gray-400 mr-1">复测轮数</span>{{ plan.retest_round_count ?? 0 }} 轮</span>
          <div class="flex-1" />
          <el-button v-if="!isTester" size="small" type="success" @click="claim">认领</el-button>
          <el-popconfirm v-else title="确认退出该计划的认领？" @confirm="quit">
            <template #reference>
              <el-button size="small" type="info" plain>退出认领</el-button>
            </template>
          </el-popconfirm>
        </div>
        <div v-if="!isTester" class="text-xs text-gray-400 mt-2">
          仅已认领该计划的账号可录入/编辑/流转漏洞；认领后可执行生成报告、发起复测等流程操作
        </div>
      </el-card>

      <!-- 漏洞区 -->
      <el-card shadow="never">
        <template #header>
          <div class="flex items-center flex-wrap gap-2">
            <span class="font-medium">漏洞（{{ displayVulns.length }}<template v-if="onlyPending">/{{ vulns.length }}</template>）</span>
            <el-checkbox v-if="onlyPending || pendingCount > 0" v-model="onlyPending" size="small">仅看待处理（{{ pendingCount }}）</el-checkbox>
            <div class="flex-1" />
            <el-button v-if="canOperate && canCompleteNoVuln && !vulns.length" size="small"
                       type="success" plain class="!mr-2" @click="openNoVulnDialog">
              <el-icon class="mr-1"><CircleCheck /></el-icon>完成测试（无漏洞）
            </el-button>
            <el-button v-if="canManageVulns" size="small" type="primary" plain class="!mr-2"
                       @click="openVulnPicker">
              <el-icon class="mr-1"><FolderOpened /></el-icon>从漏洞库选择
            </el-button>
            <el-button v-if="canManageVulns" size="small" type="warning" plain
                       @click="vulnFormVisible = !vulnFormVisible">
              <el-icon class="mr-1">
                <component :is="vulnFormVisible ? ArrowUp : Plus" />
              </el-icon>{{ vulnFormVisible ? '收起录入' : '录入漏洞' }}
            </el-button>
          </div>
        </template>

        <div v-if="vulnFormVisible" class="mb-4 border-b border-gray-200 pb-4">
          <VulnFormPanel ref="vulnFormPanelRef" :plan-id="planId" :embedded="true" @saved="onVulnSaved">
            <template #actions-right>
              <el-button @click="vulnFormVisible = false">收起</el-button>
            </template>
          </VulnFormPanel>
        </div>

        <el-empty v-if="!displayVulns.length" description="暂无待显示漏洞" :image-size="80" />
        <!-- 外层容器用于「编辑后回跳」定位：展开目标漏洞行并滚动到可见位置 -->
        <div v-else ref="vulnTableRef">
          <el-table :data="displayVulns" size="small" row-key="id" :expand-row-keys="expandedVulnKeys">
            <el-table-column type="expand">
              <template #default="{ row }">
                <div class="px-6 py-3 bg-gray-50/60 space-y-2" :data-vuln-id="row.id">
                  <VulnRetestPanel :vul-id="row.id" @changed="onRetestChanged" />
                  <div v-if="hasNextPending(row.id)" class="flex justify-end">
                    <el-button size="small" link type="primary" @click="goNextPending(row.id)">下一个待处理漏洞</el-button>
                  </div>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="等级" width="70">
              <template #default="{ row }">
                <span class="tl-tag" :style="levelSoftStyle(row.level)">{{ levelName(row.level) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="漏洞标题" min-width="220" show-overflow-tooltip>
              <template #default="{ row }">
                <el-button type="primary" link class="!p-0" @click="openVulnDetail(row.id)">
                  {{ row.title }}
                </el-button>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <span class="tl-tag" :style="statusSoftStyleWithRetest(row.status, row.is_retest)">
                  {{ statusLabel(row.status, row.is_retest, vulStatusMap) }}
                </span>
              </template>
            </el-table-column>
            <!-- P1-1：工单抽屉同样展示修复时限与 SLA 状态（与列表/详情/看板同一判定函数） -->
            <el-table-column label="修复时限" width="180">
              <template #default="{ row }">
                <div v-if="row.due_at" class="flex flex-col gap-0.5">
                  <span class="num text-xs">{{ fmtDateTime(row.due_at) }}</span>
                  <span class="tl-tag" :style="slaStateSoftStyle(row.sla_state)">
                    {{ slaStateMeta(row.sla_state).label }}，{{ fmtSlaRemaining(row.sla_remaining_hours) }}
                  </span>
                </div>
                <span v-else class="text-xs text-gray-400">-</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="200">
              <template #default="{ row }">
                <div class="flex items-center gap-2">
                  <el-dropdown v-if="canManageVulns" trigger="click"
                               @visible-change="(v: boolean) => v && loadTransitions(row)"
                               @command="(s: number) => transition(row, s)">
                    <el-button size="small" type="primary" link>
                      流转<el-icon class="ml-0.5"><ArrowDown /></el-icon>
                    </el-button>
                    <template #dropdown>
                      <el-dropdown-menu>
                        <template v-if="rowTransitions(row).length">
                          <el-dropdown-item v-for="t in rowTransitions(row)" :key="t.status" :command="t.status">
                            {{ t.name }}
                          </el-dropdown-item>
                        </template>
                        <el-dropdown-item v-else disabled>
                          {{ plan.status === 65 ? '请先发起复测' : '无可流转状态' }}
                        </el-dropdown-item>
                      </el-dropdown-menu>
                    </template>
                  </el-dropdown>
                  <el-button v-if="row.can_edit" size="small" type="warning" link @click="openEditVuln(row)">编辑</el-button>
                  <el-button v-if="row.status === 55 && row.can_retest" size="small" type="primary" link
                             @click="expandForRetest(row.id)">
                    {{ row.retest_action === 'revoke' ? '撤销结论' : '处理复测' }}
                  </el-button>
                  <el-popconfirm v-if="canManageVulns" title="确认删除该漏洞？删除后不可恢复" width="220"
                                 @confirm="removeVuln(row)">
                    <template #reference>
                      <el-button size="small" type="danger" link>删除</el-button>
                    </template>
                  </el-popconfirm>
                </div>
              </template>
            </el-table-column>
          </el-table>
        </div>
        <div v-if="vulns.length" class="text-xs text-gray-400 mt-2">
          点击行首箭头展开复测记录；「流转」按状态机推进漏洞状态，闭环后报告与计划状态自动联动
        </div>
      </el-card>

      <!-- 漏洞详情弹窗：点击漏洞标题就地弹出（公共组件，与远程检测共用） -->
      <VulnDetailDialog v-model:visible="vulnDetailVisible" :vuln-id="detailVulnId" />
      <VulnFormDialog v-model:visible="editDialogVisible" :edit-id="editingVulnId" @saved="onEditDialogSaved" />
      <StartRetestDialog
        v-model:visible="retestDialogVisible" :plan-id="planId" :src-report-id="retestSrcReportId"
        @started="onRetestBatchStarted" @focus-current="onFocusActiveRound"
      />

      <!-- 从漏洞库选择漏洞 -->
      <el-dialog
             :close-on-click-modal="false" v-model="vulnPickerVisible" title="从漏洞库选择" width="800px" append-to-body
                 @closed="pickerSelection = []">
        <div class="mb-3 flex items-center gap-3">
          <el-input v-model="pickerSearch" placeholder="搜索漏洞标题 / 等级 / 状态" clearable class="flex-1"
                    @input="loadPickerVulns" />
          <el-select v-model="pickerLevel" placeholder="按等级筛选" clearable class="w-32"
                     @change="loadPickerVulns">
            <el-option v-for="lv in [10, 20, 30, 40]" :key="lv" :value="lv"
                       :label="levelName(lv)" />
          </el-select>
        </div>
        <el-table v-loading="pickerLoading" :data="pickerVulns" size="small" row-key="id"
                  max-height="380" @selection-change="(rows: Vuln[]) => pickerSelection = rows">
                    <el-table-column type="selection" :selectable="(r: Vuln) => !pickerLinkedIds.includes(r.id)" width="40" />
          <el-table-column label="等级" width="70">
            <template #default="{ row }">
              <span class="tl-tag" :style="levelSoftStyle(row.level)">{{ levelName(row.level) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="漏洞标题" min-width="260" show-overflow-tooltip>
            <template #default="{ row }">
              <span>{{ row.title }}</span>
              <span v-if="pickerLinkedIds.includes(row.id)" class="tl-tag ml-2" :style="softStyle(STAT_CARD_COLORS.blue)">已在本计划</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <span class="tl-tag" :style="statusSoftStyleWithRetest(row.status, row.is_retest)">
                {{ statusLabel(row.status, row.is_retest, vulStatusMap) }}
              </span>
            </template>
          </el-table-column>
          <template #empty>
            <el-empty description="没有可关联的漏洞，可调整筛选条件后重试" :image-size="80" />
          </template>
        </el-table>
        <div class="text-xs text-gray-400 mt-2">
          勾选漏洞后点击「添加」，将关联到当前渗透测试工单；已在本计划中的漏洞不可重复勾选
        </div>
        <template #footer>
          <el-button @click="vulnPickerVisible = false">取消</el-button>
          <el-button type="primary" :loading="pickerAttaching" :disabled="!pickerSelection.length"
                     @click="attachPickerVulns">添加（{{ pickerSelection.length }}）</el-button>
        </template>
      </el-dialog>

      <!-- 报告区 -->
      <el-card shadow="never">
        <template #header>
          <div class="flex items-center">
            <span class="font-medium">报告（{{ plan.reports?.length ?? 0 }}）</span>
            <div class="flex-1" />
            <el-button v-if="canOperate" size="small" type="success" plain :disabled="!vulns.length"
                       @click="toggleGenForm">
              <el-icon class="mr-1"><Document /></el-icon>{{ genFormVisible ? '收起' : '生成报告' }}
            </el-button>
          </div>
        </template>

        <div v-if="genFormVisible" class="mb-4 rounded-lg border border-dashed border-gray-300 p-3 bg-gray-50/50">
          <el-form label-width="90px">
            <el-form-item label="报告标题" required>
              <el-input v-model="genTitle" placeholder="报告标题" />
            </el-form-item>
            <el-form-item label="包含漏洞" required>
              <el-select v-model="genVulIds" multiple class="w-full" placeholder="选择纳入报告的漏洞">
                <el-option v-for="v in vulns" :key="v.id" :value="v.id" :label="v.title" />
              </el-select>
            </el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="generating" :disabled="!genTitle.trim() || !genVulIds.length"
                         @click="generateReport">生成报告</el-button>
              <el-button @click="genFormVisible = false">取消</el-button>
            </el-form-item>
          </el-form>
        </div>

        <el-empty v-if="!plan.reports?.length" description="暂无报告，录入漏洞后可生成报告" :image-size="80" />
        <div v-for="r in plan.reports" :key="r.id" class="py-3 border-b border-gray-100 last:border-0">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-sm font-medium">{{ r.title }}</span>
            <span v-if="reportRoundTag(r)" class="tl-tag" :style="softStyle(reportRoundColor(r))">
              {{ reportRoundTag(r) }}
            </span>
            <span v-if="r.snapshot_frozen && reportRoundNo(r)" class="tl-tag" :style="softStyle('sage')">快照已冻结</span>
            <span v-else-if="!r.is_retest && isRetestTitle(r.title)" class="tl-tag" :style="softStyle('sky')">初测快照</span>
            <!-- 复测状态（未发起复测 / 复测中 / 复测完成）：区分已复测与未复测的报告 -->
            <el-tooltip :content="retestStateTip(r)">
              <span class="tl-tag" :style="retestStateSoftStyle(r.retest_state)">
                {{ retestStateName(r.retest_state) }}
              </span>
            </el-tooltip>
            <span class="text-xs text-gray-400">生成于 {{ fmtDateTime(r.create_time) }}</span>
            <div class="flex-1" />
            <el-button v-if="canOperate && reportRetestButton(r)" size="small" type="danger" plain
                       @click="openStartRetest(r.id)">{{ reportRetestButton(r) }}</el-button>
            <el-button size="small" type="primary" plain @click="editReport(r.id)">
              编辑内容
            </el-button>
            <el-button size="small" plain :loading="exporting[r.id] === 'docx'" @click="doExport(r, 'docx')">
              导出 Word
            </el-button>
            <el-popconfirm v-if="canOperate" :title="removeReportConfirmTitle(r)" width="240"
                           @confirm="removeReport(r)">
              <template #reference>
                <el-button size="small" type="danger" plain>删除</el-button>
              </template>
            </el-popconfirm>
          </div>
          <!-- 导出历史：点击箭头展开已导出的历史版本列表 -->
          <div class="mt-1">
            <el-button size="small" link type="primary" @click="toggleExportList(r)">
              <el-icon class="mr-0.5">
                <ArrowDown v-if="expandedExportId === r.id" /><ArrowRight v-else />
              </el-icon>
              {{ expandedExportId === r.id ? '收起导出历史' : `导出历史（${exportJobs[r.id]?.length ?? 0}）` }}
            </el-button>
            <div v-if="expandedExportId === r.id" class="mt-2 flex flex-col gap-1">
              <div v-if="!exportJobs[r.id]?.length" class="text-xs text-gray-400">
                暂无导出记录，点击「导出 Word」生成
              </div>
              <div v-for="job in exportJobs[r.id]" :key="job.id" class="flex items-center gap-2 text-xs">
                <span class="uppercase font-mono text-gray-400">{{ job.fmt }}</span>
                <span class="tl-tag" :style="exportJobSoftStyle(job.status)">{{ exportJobName(job.status) }}</span>
                <el-tooltip v-if="job.status === 'failed'" :content="job.error || '生成失败'">
                  <el-icon :color="exportJobColor('failed')"><WarningFilled /></el-icon>
                </el-tooltip>
                <span class="text-gray-400 truncate">{{ job.title || r.title }}</span>
                <span class="text-gray-300">{{ fmtDateTime(job.create_time) }}</span>
                <div class="flex-1" />
                <el-button v-if="job.status === 'done'" size="small" type="primary" link
                           @click="previewRef?.open(`/reports/exports/${job.id}/preview`, `${job.title || r.title}.docx`)">
                  预览
                </el-button>
                <el-button v-if="job.status === 'done'" size="small" type="primary" link class="!ml-0"
                           @click="download(job)">下载</el-button>
                <el-popconfirm v-if="job.status !== 'pending' && job.status !== 'running'"
                               title="确认删除该导出记录？文件将一并移除" width="240"
                               @confirm="removeExportJob(r, job)">
                  <template #reference>
                    <el-button size="small" type="danger" link class="!ml-0">删除</el-button>
                  </template>
                </el-popconfirm>
              </div>
            </div>
          </div>
        </div>
          </el-card>
        </div>
      </el-tab-pane>
    </el-tabs>

      <!-- 无漏洞闭环完结：测试完成且未发现漏洞时确认「测试通过」，可选同步生成无漏洞报告 -->
      <el-dialog
             :close-on-click-modal="false" v-model="noVulnVisible" title="确认测试完成（无漏洞）" width="480px" append-to-body>
        <el-form label-width="90px">
          <el-form-item label="测试结论">
            <el-input v-model="noVulnConclusion" type="textarea" :rows="3"
                      placeholder="可填写测试范围与结论说明（选填），将记录到计划并写入无漏洞报告" />
          </el-form-item>
          <el-form-item label="生成报告">
            <el-switch v-model="noVulnGenReport" />
            <span class="ml-2 text-xs text-gray-400">同步生成「未发现安全漏洞」报告，可导出归档</span>
          </el-form-item>
          <el-form-item v-if="noVulnGenReport" label="报告标题">
            <el-input v-model="noVulnTitle" placeholder="留空则自动生成" />
          </el-form-item>
        </el-form>
        <div class="text-xs text-gray-400">
          确认后计划状态流转为「测试通过」并记录初测完成时间，站内信通知测试人员；若后续补录漏洞，计划自动重开。
        </div>
        <template #footer>
          <el-button @click="noVulnVisible = false">取消</el-button>
          <el-button type="primary" :loading="noVulnSubmitting" @click="completeNoVuln">确认完结</el-button>
        </template>
      </el-dialog>

    </div>

    <FilePreviewDialog ref="previewRef" />
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Plus, ArrowDown, ArrowRight, ArrowUp, Document, FolderOpened, WarningFilled, CircleCheck,
  Right,
} from '@element-plus/icons-vue'
import client from '../api/client'
import { useAuthStore } from '../stores/auth'
import {
  exportJobColor,
  exportJobName,
  exportJobSoftStyle,
  levelName,
  levelSoftStyle,
  planStatusSoftStyle,
  retestStateName,
  retestStateSoftStyle,
  slaStateMeta,
  slaStateSoftStyle,
  softStyle,
  STAT_CARD_COLORS,
  statusSoftStyleWithRetest,
  statusLabel,
} from '../utils/colors'
import { fmtDateTime, fmtSlaRemaining } from '../utils/format'
import type { PlanDrawerTab, Report, Vuln } from '../types'
import { usePlanDetail } from '../composables/usePlanDetail'
import { usePlanReports } from '../composables/usePlanReports'
import { usePlanVulnFlow, visibleVulnTransitions } from '../composables/usePlanVulnFlow'
import { usePlanVulnPicker } from '../composables/usePlanVulnPicker'
import { useReportExports } from '../composables/useReportExports'
import { withRedirect } from '../composables/useNavBack'
import VulnFormPanel from './VulnFormPanel.vue'
import VulnFormDialog from './VulnFormDialog.vue'
import StartRetestDialog from './StartRetestDialog.vue'
import VulnRetestPanel from './VulnRetestPanel.vue'
import FilePreviewDialog from './FilePreviewDialog.vue'
import VulnDetailDialog from './VulnDetailDialog.vue'
import PlanInfoPanel from './PlanInfoPanel.vue'

// 测试计划统一流程抽屉：认领 → 录入漏洞 → 生成报告 → 发起复测 → 复测处理 → 复测完成，
// 全部流程动作在抽屉内完成（仅报告章节深度编辑跳转报告编辑页）。
const props = defineProps<{
  planId: number | null
  visible: boolean
  /** 当前标签（由列表页 URL ?tab= 驱动）：info 工单信息 / flow 测试流程 */
  tab?: PlanDrawerTab
  /** 从漏洞编辑页原路返回时要展开并定位的漏洞行（来源页写在 ?vuln= 查询参数里） */
  focusVulnId?: number | null
}>()
const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'update:tab', v: PlanDrawerTab): void
  (e: 'changed'): void
}>()

// 路由离开（含跳漏洞/报告编辑页）统一走信息面板的离开判定
onBeforeRouteLeave(() => infoPanelRef.value?.confirmLeave?.() ?? true)

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const infoPanelRef = ref<InstanceType<typeof PlanInfoPanel>>()
const infoMode = ref<'view' | 'edit'>('view')
// URL（列表页 query）是标签唯一真源；组件内只做受控转发
const activeTab = computed<PlanDrawerTab>({
  get: () => props.tab ?? 'flow',
  set: (v) => emit('update:tab', v),
})

// ---------- 数据与动作（审计 E-1：按职责下沉为 5 个 composable，此处仅组合） ----------
const {
  plan, vulns, loading, dirty, statusMap, vulStatusMap,
  refresh, ensureStatusDict, reloadAfterChange, claim, quit,
} = usePlanDetail(() => props.planId, prefetchReportExports)

const {
  exportJobs,
  exporting,
  expandedExportId,
  loadJobs,
  toggleExportList,
  stopPolling,
  doExport,
  download,
  removeExportJob,
  dropReport,
  resetExportState,
} = useReportExports(() => plan.value?.system_name ?? 'report')

// 函数声明提升：`loadJobs` 来自上方解构，仅在 refresh() 实际执行时被访问
function prefetchReportExports(reportId: number) {
  return loadJobs(reportId)
}

const {
  vulnPickerVisible, pickerLoading, pickerSearch, pickerLevel, pickerVulns,
  pickerSelection, pickerAttaching, pickerLinkedIds,
  openVulnPicker, loadPickerVulns, attachPickerVulns,
} = usePlanVulnPicker(
  () => props.planId,
  () => vulns.value.map((v) => v.id),
  reloadAfterChange,
)

const { transitionsMap, loadTransitions, transition } = usePlanVulnFlow(
  (status: number) => vulStatusMap.value[status] ?? String(status),
  reloadAfterChange,
)

function rowTransitions(row: Vuln) {
  return visibleVulnTransitions(transitionsMap.value[row.id] ?? [], plan.value?.status)
}

const {
  genFormVisible, genTitle, genVulIds, generating,
  noVulnVisible, noVulnConclusion, noVulnGenReport, noVulnTitle, noVulnSubmitting,
  toggleGenForm, generateReport, removeReport, openNoVulnDialog, completeNoVuln,
} = usePlanReports({
  getPlanId: () => props.planId,
  getSystemName: () => plan.value?.system_name ?? '',
  getNoVulConclusion: () => plan.value?.no_vul_conclusion || '',
  getVulnIds: () => vulns.value.map((v) => v.id),
  onChanged: reloadAfterChange,
  onReportRemoved: dropReport,
})

// ---------- 仅剩的组件内展示态 ----------
const vulnFormVisible = ref(false)
// 连续录入：保存成功后重置表单为下一条（不清空资产/计划/类型/等级）
const vulnFormPanelRef = ref<InstanceType<typeof VulnFormPanel>>()

// ---------- 漏洞详情弹窗（公共组件 VulnDetailDialog） ----------
const vulnDetailVisible = ref(false)
const detailVulnId = ref<number | null>(null)

const previewRef = ref<InstanceType<typeof FilePreviewDialog>>()

const isAdmin = computed(() => auth.user?.permissions?.includes('*') ?? false)
const isTester = computed(() => plan.value?.testers?.some((u) => u.id === auth.user?.id) ?? false)
// 需求：录入漏洞阶段仅认领该计划的账号可录入/编辑/流转漏洞；管理员未认领也不放行
const canManageVulns = computed(() => isTester.value)
// 计划级操作（生成报告、发起复测等）：认领者或管理员
const canOperate = computed(() => isAdmin.value || isTester.value)
// 无漏洞完结仅允许在测试开始前/初测中两个状态发起（后端同步校验无关联漏洞）
const canCompleteNoVuln = computed(() => {
  const s = plan.value?.status
  return s === 10 || s === 20
})

/** 报告复测状态提示：已发起复测时附上该报告章节漏洞的闭环进度 */
function retestStateTip(r: Report): string {
  const progress = `${r.vul_closed ?? 0}/${r.vul_total ?? 0}`
  if (r.retest_state === 'none') return '该报告尚未发起复测'
  if (r.retest_state === 'done') return `该报告章节漏洞已全部闭环（${progress}），复测完成`
  return `该报告已发起复测，仍有未闭环漏洞（${progress}）`
}

// 步骤条 active 推导：10 未认领→0，已认领→1；20 无漏洞→1、有漏洞→2；30/40→3；50/65→4；60/70→全部完成
const stepActive = computed(() => {
  const s = plan.value?.status
  if (s === 60 || s === 70) return 6
  if (s === 50 || s === 65) return 4
  if (s === 30 || s === 40) return 3
  if (s === 20) return vulns.value.length ? 2 : 1
  return plan.value?.testers?.length ? 1 : 0
})

/** 下一步推荐动作：按当前阶段推导，可直接点击执行对应操作 */
const nextAction = computed<{ label: string; action: () => void; hint?: string } | null>(() => {
  const s = plan.value?.status
  if (!plan.value || s == null) return null
  // 未认领 / 已认领但尚无漏洞时当前账号未认领：先认领（仅认领者可录入漏洞）
  if (!isTester.value && (s === 10 || (s === 20 && !vulns.value.length))) {
    return { label: '认领工单', action: claim }
  }
  // 已认领但未录入漏洞：录入漏洞
  if (s === 20 && !vulns.value.length && canManageVulns.value) {
    return { label: '录入漏洞', action: () => { vulnFormVisible.value = true } }
  }
  // 有漏洞但无报告：生成报告
  if ((s === 20 || s === 30 || s === 40) && vulns.value.length && !plan.value.reports?.length && canOperate.value) {
    return { label: '生成报告', action: toggleGenForm }
  }
  // 有报告但未发起复测 / 复测未通过：引导到报告区对具体报告发起，避免顶部按钮误以初测报告为源产生分叉
  if ((s === 30 || s === 40 || s === 65) && plan.value.reports?.length && canOperate.value) {
    const firstReport = plan.value.reports[0]
    if (s === 65 || (firstReport && firstReport.retest_state === 'none')) {
      return {
        label: '前往报告区发起复测',
        hint: '复测需指定源报告，请在下方报告区对最新一轮报告点击「发起下一轮复测」，避免误从历史报告分叉',
        action: focusReportArea,
      }
    }
  }
  // 复测中 / 复测未通过：处理复测漏洞
  if ((s === 50 || s === 65) && vulns.value.length) {
    return { label: '处理复测漏洞', action: () => void focusVulnRow(vulns.value[0].id) }
  }
  return null
})

/** 下一步「发起复测」复用与行内按钮相同的确认文案，避免绕过确认直接发请求 */
function confirmStartRetest(r: Report) {
  openStartRetest(r.id)
}

function isRetestTitle(title: string) {
  return title.includes('复测')
}

function roundForReport(r: Report) {
  const rounds = plan.value?.retest_rounds ?? []
  return rounds.find((rd) => rd.report_id === r.id || (r.round_id && rd.id === r.round_id))
}

function reportRoundNo(r: Report): number {
  return roundForReport(r)?.round_no ?? 0
}

function reportRoundTag(r: Report): string {
  const rd = roundForReport(r)
  if (!rd) return ''
  if (rd.is_branch) {
    const src = roundsTitleRoundNo(r, rd.src_report_id)
    return src ? `第 ${rd.round_no} 轮（分支：源自第 ${src} 轮）` : `第 ${rd.round_no} 轮（分支）`
  }
  return `第 ${rd.round_no} 轮`
}

function roundsTitleRoundNo(_r: Report, srcReportId?: number | null): number {
  if (!srcReportId || !plan.value) return 0
  const src = plan.value.reports?.find((x) => x.id === srcReportId)
  return src ? reportRoundNo(src) : 0
}

function reportRoundColor(r: Report) {
  return roundForReport(r)?.is_branch ? 'amber' : 'sky'
}

function reportRetestButton(r: Report): string {
  if (!plan.value) return ''
  const active = (plan.value.retest_rounds ?? []).some((rd) => !rd.done_time)
  const latestRound = [...(plan.value.retest_rounds ?? [])].sort((a, b) => b.round_no - a.round_no)[0]
  const isLatestReport = latestRound && latestRound.report_id === r.id
  if (!isRetestTitle(r.title)) {
    if (!active && (!latestRound || r.id === plan.value.reports?.[0]?.id) && (!r.all_closed || plan.value.status === 65)) {
      return '发起复测'
    }
    return ''
  }
  if (active) return ''
  if (isLatestReport && (!r.all_closed || plan.value.status === 65)) return '发起下一轮复测'
  return '从本轮分叉复测'
}

function removeReportConfirmTitle(r: Report): string {
  return r.round_id
    ? '删除复测报告将回退本轮复测结论与相关漏洞状态（若有下游分支需先删子报告），确认删除？'
    : '确认删除该报告？将一并移除其导出记录'
}

// 数据加载（refresh）与漏洞选择器（openVulnPicker / loadPickerVulns / attachPickerVulns）
// 已下沉至 composables/usePlanDetail.ts 与 composables/usePlanVulnPicker.ts（审计 E-1）

const onlyPending = ref(false)

watch(
  () => [props.visible, props.planId] as const,
  async ([visible]) => {
    if (!visible || !props.planId) return
    // 打开时重置临时态并加载数据
    dirty.value = false
    infoMode.value = 'view'
    vulnFormVisible.value = false
    genFormVisible.value = false
    noVulnVisible.value = false
    transitionsMap.value = {}
    onlyPending.value = false
    resetExportState()
    await ensureStatusDict()
    await refresh()
  },
  { immediate: true },
)

function onVisibleChange(v: boolean) {
  emit('update:visible', v)
}

/** 关闭抽屉前统一走信息面板的离开判定（无修改直接放行） */
async function onBeforeClose(done: () => void) {
  const ok = await (infoPanelRef.value?.confirmLeave?.() ?? true)
  if (!ok) return
  infoMode.value = 'view'
  done()
}

/** 标签切换前统一走离开判定，编辑态有改动时先补存/确认放弃 */
async function onTabBeforeLeave() {
  if (activeTab.value !== 'info') return true
  const ok = await (infoPanelRef.value?.confirmLeave?.() ?? true)
  if (!ok) return false
  infoMode.value = 'view'
  return true
}

async function onInfoSaved() {
  infoMode.value = 'view'
  await reloadAfterChange()
}

function onClosed() {
  stopPolling()
  if (dirty.value) emit('changed')
}

// ---------- 漏洞 ----------
// 录入漏洞保存 / 复测记录增删改后重载：选择复测结论（已修复/复测未修复）会同步流转漏洞状态，
// 刷新计划与漏洞列表保证状态列、复测轮数实时联动（与「流转」行为一致）
async function onVulnSaved() {
  // 连续录入：重置表单为下一条空白漏洞（保留资产/计划/类型/等级），用户可继续录入
  vulnFormPanelRef.value?.resetForNext()
  ElMessage.success('漏洞已录入，可继续录入下一条')
  await reloadAfterChange()
}

async function onRetestChanged() {
  await reloadAfterChange()
}

// ---------- 漏洞删除（行内） ----------
// 权限与编辑口径一致（工单认领者）：删除后联动重算工单复测闭环状态与统计
async function removeVuln(row: Vuln) {
  await client.delete(`/vulns/${row.id}`)
  ElMessage.success('漏洞已删除')
  await reloadAfterChange()
}

// ---------- 漏洞详情弹窗 ----------
function openVulnDetail(id: number) {
  detailVulnId.value = id
  vulnDetailVisible.value = true
}

// ---------- 来源透传与回退定位（回退 UX） ----------
// 跳到漏洞/报告编辑页时把「当前页地址（含 plan/vuln 状态位）」写进 redirect 参数，
// 编辑页取消/保存据此原路返回；返回后由 focusVulnId 展开并滚动到刚编辑的漏洞行。
const vulnTableRef = ref<HTMLElement>()
const expandedVulnKeys = ref<Array<string | number>>([])

/** 展开行的复测面板外层容器（带 data-vuln-id），滚动到可视区域中部 */
function scrollToVulnRow(id: number) {
  const el = vulnTableRef.value?.querySelector<HTMLElement>(`[data-vuln-id="${id}"]`)
  if (el && typeof el.scrollIntoView === 'function') el.scrollIntoView({ block: 'center' })
}

/** 展开目标漏洞行并滚动到可见位置（展开内容在 nextTick 后才有 DOM） */
async function focusVulnRow(id: number) {
  expandedVulnKeys.value = [id]
  await nextTick()
  scrollToVulnRow(id)
}

// 漏洞数据异步加载完成后才可能定位：同时观察 focusVulnId 与列表本身
watch(
  [() => props.focusVulnId, () => vulns.value, () => activeTab.value],
  ([id]) => {
    if (!props.visible || !id || activeTab.value !== 'flow') return
    if (!vulns.value.some((v) => v.id === id)) return
    void focusVulnRow(id)
  },
)

/**
 * 当前抽屉所在页的地址（作为编辑页的返回来源）：
 * 保留现有查询参数（关键词、聚合筛选、统计周期等），补上抽屉状态位 plan 与待定位的 vuln。
 */
function hostFullPath(vulnId?: number): string {
  const [path, search = ''] = route.fullPath.split('?')
  const params = new URLSearchParams(search)
  params.delete('redirect') // 避免来源参数层层嵌套
  if (props.planId) params.set('plan', String(props.planId))
  params.set('tab', 'flow') // 从漏洞/报告编辑页返回后落回流程标签并定位
  if (vulnId) params.set('vuln', String(vulnId))
  else params.delete('vuln')
  const qs = params.toString()
  return qs ? `${path}?${qs}` : path
}

const editDialogVisible = ref(false)
const editingVulnId = ref<number | null>(null)
const retestDialogVisible = ref(false)
const retestSrcReportId = ref<number | null>(null)
const reportCardRef = ref<{ $el?: HTMLElement } | HTMLElement | null>(null)
const reportAreaHighlighted = ref(false)
let reportHighlightTimer: ReturnType<typeof setTimeout> | null = null

/** 顶部步骤条不代选源报告，滚动并高亮报告区，引导用户在具体报告上发起复测 */
async function focusReportArea() {
  await nextTick()
  const raw = reportCardRef.value
  const el = raw instanceof HTMLElement ? raw : raw?.$el
  if (el && typeof el.scrollIntoView === 'function') {
    el.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
  reportAreaHighlighted.value = true
  if (reportHighlightTimer) clearTimeout(reportHighlightTimer)
  reportHighlightTimer = setTimeout(() => { reportAreaHighlighted.value = false }, 1800)
}

onBeforeUnmount(() => {
  if (reportHighlightTimer) clearTimeout(reportHighlightTimer)
})

const pendingVulns = computed(() => vulns.value.filter((v) => v.status === 55))
const pendingCount = computed(() => pendingVulns.value.length)
const displayVulns = computed(() => (onlyPending.value ? pendingVulns.value : vulns.value))

// 全部待处理复测处理完后自动退出筛选并展示完整列表，避免列表空白且勾选框消失无法恢复
watch(pendingCount, (count) => {
  if (count === 0 && onlyPending.value) onlyPending.value = false
})

function openEditVuln(row: Vuln) {
  editingVulnId.value = row.id
  editDialogVisible.value = true
}

async function onEditDialogSaved() {
  await reloadAfterChange()
}

async function expandForRetest(id: number) {
  expandedVulnKeys.value = Array.from(new Set([...expandedVulnKeys.value, id]))
  await nextTick()
  scrollToVulnRow(id)
}

function hasNextPending(currentId: number): boolean {
  return pendingVulns.value.some((v) => v.id !== currentId)
}

async function goNextPending(currentId: number) {
  const list = pendingVulns.value
  if (list.length < 2) return
  const idx = list.findIndex((v) => v.id === currentId)
  const next = list[(idx + 1) % list.length]
  expandedVulnKeys.value = [next.id]
  await nextTick()
  scrollToVulnRow(next.id)
}

function openStartRetest(reportId: number) {
  retestSrcReportId.value = reportId
  retestDialogVisible.value = true
}

async function onRetestBatchStarted() {
  onlyPending.value = false
  await reloadAfterChange()
  const firstPending = pendingVulns.value[0]
  if (firstPending) await expandForRetest(firstPending.id)
}

async function onFocusActiveRound(_roundId: number) {
  retestDialogVisible.value = false
  const firstPending = pendingVulns.value[0]
  if (firstPending) await expandForRetest(firstPending.id)
}

function editReport(reportId: number) {
  void router.push(withRedirect(`/reports/${reportId}`, hostFullPath()))
}

// ---------- 认领 / 漏洞流转 / 报告 / 无漏洞闭环 / 导出 ----------
// 认领与退出认领、漏洞状态流转、报告动作（生成含相似性检查、删除、发起复测、无漏洞闭环完结）、
// 导出历史列表与轮询均已下沉至 composables/（审计 E-1）：
//   usePlanDetail.ts / usePlanVulnFlow.ts / usePlanReports.ts / useReportExports.ts
</script>
