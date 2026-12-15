<template>
  <div class="max-h-[56vh] space-y-4 overflow-y-auto pr-1">
    <el-empty v-if="!groups.length" description="未找到需要确认的工单认领者" :image-size="64" />
    <section
      v-for="group in groups"
      :key="groupKey(group)"
      class="border-b border-gray-100 pb-4 last:border-b-0 last:pb-0"
    >
      <div class="flex flex-wrap items-center gap-2">
        <span class="text-sm font-medium">{{ groupTitle(group) }}</span>
        <span v-if="group.will_create_plan" class="tl-tag">将新建</span>
      </div>

      <div class="mt-2">
        <div class="mb-1 text-xs text-gray-400">当前认领者</div>
        <div v-if="group.existing_testers.length" class="flex flex-wrap gap-1.5">
          <span v-for="user in group.existing_testers" :key="user.id" class="tl-tag">
            {{ userName(user) }}
          </span>
        </div>
        <div v-else class="text-xs text-gray-400">
          {{ group.will_create_plan ? '确认时将新建工单，当前无认领者' : '当前工单无认领者' }}
        </div>
      </div>

      <div class="mt-3">
        <div class="mb-1 text-xs text-gray-400">可追加认领者</div>
        <div v-if="group.candidates.length" class="flex flex-wrap gap-x-4 gap-y-2">
          <el-checkbox
            v-for="candidate in group.candidates"
            :key="candidate.id"
            :model-value="isSelected(group, candidate.id)"
            @change="onToggle(group, candidate.id, $event)"
          >
            {{ userName(candidate) }}
            <span v-if="candidate.realname && candidate.username" class="text-xs text-gray-400">
              （{{ candidate.username }}）
            </span>
          </el-checkbox>
        </div>
        <div v-else class="text-xs text-gray-400">文档未解析到可追加的测试人员</div>
      </div>

      <el-alert
        v-if="group.unmatched_names.length"
        class="mt-3"
        type="warning"
        :closable="false"
        show-icon
        :title="`以下姓名未匹配到系统账号，不会新增为认领者：${group.unmatched_names.join('、')}`"
      />
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type {
  ImportTesterPreviewGroup,
  ImportTesterSelection,
  UserBrief,
} from '../types'

const props = defineProps<{
  groups: ImportTesterPreviewGroup[]
}>()

const selectedByGroup = ref<Record<string, number[]>>({})

function groupKey(group: ImportTesterPreviewGroup) {
  return group.plan_id != null ? `plan:${group.plan_id}` : `new:${group.system_name}`
}

function userName(user: UserBrief) {
  return user.realname || user.username || `用户 #${user.id}`
}

function groupTitle(group: ImportTesterPreviewGroup) {
  if (group.will_create_plan) return `将新建工单：${group.system_name || '-'}`
  const label = [group.ticket_id, group.system_name].filter(Boolean).join(' - ')
  return label ? `工单 ${label}` : `工单 #${group.plan_id}`
}

function resetSelections() {
  const next: Record<string, number[]> = {}
  for (const group of props.groups) {
    next[groupKey(group)] = group.candidates.map((candidate) => candidate.id)
  }
  selectedByGroup.value = next
}

watch(() => props.groups, resetSelections, { immediate: true })

function isSelected(group: ImportTesterPreviewGroup, userId: number) {
  return selectedByGroup.value[groupKey(group)]?.includes(userId) ?? false
}

function onToggle(group: ImportTesterPreviewGroup, userId: number, checked: unknown) {
  const key = groupKey(group)
  const current = selectedByGroup.value[key] ?? []
  const next = checked
    ? (current.includes(userId) ? current : [...current, userId])
    : current.filter((id) => id !== userId)
  selectedByGroup.value = { ...selectedByGroup.value, [key]: next }
}

function buildSelections(): ImportTesterSelection[] {
  const byBatch = new Map<number, number[]>()
  for (const group of props.groups) {
    const selected = new Set(selectedByGroup.value[groupKey(group)] ?? [])
    for (const candidate of group.candidates) {
      if (!selected.has(candidate.id)) continue
      for (const batchId of candidate.batch_ids) {
        const userIds = byBatch.get(batchId) ?? []
        if (!userIds.includes(candidate.id)) userIds.push(candidate.id)
        byBatch.set(batchId, userIds)
      }
    }
  }
  return [...byBatch.entries()].map(([batch_id, user_ids]) => ({ batch_id, user_ids }))
}

const selectedCount = computed(() => {
  const ids = new Set<number>()
  for (const group of props.groups) {
    for (const id of selectedByGroup.value[groupKey(group)] ?? []) ids.add(id)
  }
  return ids.size
})

defineExpose({ buildSelections, selectedCount })
</script>
