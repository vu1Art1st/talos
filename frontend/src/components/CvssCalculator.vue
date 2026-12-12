<template>
  <div class="cvss-calculator">
    <div v-if="legacyVector" class="flex flex-wrap items-center gap-2">
      <span class="tl-tag" :style="softStyle(STAT_CARD_COLORS.gray)">存量 CVSS 3.1</span>
      <template v-if="result">
        <span class="text-2xl font-semibold tabular-nums" :style="{ color: severityColor }">
          {{ result.score.toFixed(1) }}
        </span>
        <span class="tl-tag" :style="softStyle(severityColor)">{{ result.severityLabel }}</span>
      </template>
      <el-button link type="primary" @click="startCvss40">按 CVSS 4.0 重新评分</el-button>
    </div>
    <div v-if="legacyVector" class="mt-1 truncate font-mono text-xs text-gray-500" :title="legacyVector">
      {{ legacyVector }}
    </div>

    <template v-else>
      <div class="mb-2">
        <div class="flex items-center gap-2">
          <el-input
            v-model="vectorInput"
            class="cvss-vector-input min-w-0 flex-1"
            size="small"
            clearable
            placeholder="粘贴或输入 CVSS 4.0 向量，自动识别并填充"
            @input="recognizeOnInput"
            @keyup.enter="recognizeInput"
            @blur="recognizeOnBlur"
          />
          <el-button size="small" @click="recognizeInput">识别填充</el-button>
        </div>
        <div
          v-if="recognitionState !== 'idle'"
          class="mt-1 text-xs"
          :style="{ color: recognitionState === 'error' ? 'var(--red-11)' : 'var(--jade-11)' }"
          aria-live="polite"
        >
          {{ recognitionMessage }}
        </div>
      </div>
      <div class="mt-2 flex flex-wrap items-center gap-3">
        <span class="text-xs text-gray-500">CVSS 4.0</span>
        <span v-if="result" class="flex items-center gap-2">
          <span class="text-2xl font-semibold tabular-nums" :style="{ color: severityColor }">
            {{ result.score.toFixed(1) }}
          </span>
          <span class="tl-tag" :style="softStyle(severityColor)">{{ result.severityLabel }}</span>
        </span>
        <span v-else class="text-xs text-gray-400">请完整选择 11 项指标后计算评分</span>
        <el-button
          link
          type="primary"
          size="small"
          class="!ml-0"
          :aria-expanded="metricsExpanded"
          aria-controls="cvss-metrics-panel"
          @click="metricsExpanded = !metricsExpanded"
        >
          {{ metricsExpanded ? '收起指标' : '展开指标' }}
          <span class="ml-1 text-xs text-gray-500 tabular-nums">{{ selectedMetricCount }}/11</span>
          <el-icon class="ml-1">
            <ArrowUp v-if="metricsExpanded" />
            <ArrowDown v-else />
          </el-icon>
        </el-button>
        <span v-if="vectorText" class="min-w-0 flex-1 truncate font-mono text-xs text-gray-500" :title="vectorText">
          {{ vectorText }}
        </span>
      </div>
      <div
        v-show="metricsExpanded"
        id="cvss-metrics-panel"
        class="cvss-metrics-panel mt-2 grid grid-cols-1 gap-x-4 gap-y-2 md:grid-cols-2 xl:grid-cols-3"
      >
        <label v-for="def in CVSS_METRIC_DEFS" :key="def.key" class="flex min-w-0 items-center gap-2">
          <span class="w-[104px] shrink-0 text-xs text-gray-500">{{ def.label }}</span>
          <el-select v-model="metrics[def.key]" size="small" placeholder="未选" class="min-w-0 flex-1">
            <el-option v-for="opt in def.options" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
        </label>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ArrowDown, ArrowUp } from '@element-plus/icons-vue'
import { softStyle, levelColor, STAT_CARD_COLORS } from '../utils/colors'
import {
  CVSS_METRIC_DEFS,
  buildVector,
  computeBaseScore,
  emptyCvssMetrics,
  extractCvss40Vector,
  parseAnyVector,
  parseVector,
  scoreFromVector,
  scoreToLevel,
  type CvssMetrics,
  type CvssResult,
} from '../utils/cvss'

const props = defineProps<{ vector: string; score: number }>()
const emit = defineEmits<{
  (e: 'update:vector', v: string): void
  (e: 'update:score', v: number): void
  (e: 'level-suggest', level: number): void
}>()

const metrics = reactive<CvssMetrics>(emptyCvssMetrics())
const legacy = ref<{ vector: string; result: CvssResult | null } | null>(null)
const vectorInput = ref('')
const recognitionState = ref<'idle' | 'success' | 'error'>('idle')
const metricsExpanded = ref(false)

const vectorText = computed(() => buildVector(metrics))
const legacyVector = computed(() => legacy.value?.vector ?? '')
const result = computed(() => legacy.value?.result ?? (vectorText.value ? computeBaseScore(metrics) : null))
const selectedMetricCount = computed(() => CVSS_METRIC_DEFS.filter((def) => metrics[def.key]).length)
const recognitionMessage = computed(() =>
  recognitionState.value === 'error'
    ? '未识别到完整的 CVSS 4.0 基础向量，请检查 11 项指标是否齐全'
    : '已识别并填充 11 项指标',
)

// 外部向量变化（编辑回显 / 套用知识库模板）时按版本回填。
watch(
  () => props.vector,
  (value) => {
    if (!legacy.value && value === vectorText.value) return
    const parsed = parseAnyVector(value)
    if (parsed?.version === '4.0') {
      legacy.value = null
      Object.assign(metrics, parsed.metrics)
      vectorInput.value = buildVector(parsed.metrics)
      return
    }
    if (parsed?.version === '3.1') {
      Object.assign(metrics, emptyCvssMetrics())
      legacy.value = { vector: value.trim(), result: scoreFromVector(value) }
      vectorInput.value = ''
      return
    }
    Object.assign(metrics, emptyCvssMetrics())
    legacy.value = null
    vectorInput.value = ''
  },
  { immediate: true },
)

// 严重度色：复用平台等级色板（严重/高危/中危/低危），无风险用灰
const severityColor = computed(() => {
  if (!result.value) return 'var(--sage-11)'
  const level = scoreToLevel(result.value.score)
  return level !== null ? levelColor(level) : 'var(--sage-11)'
})

watch([result, vectorText], ([current, vector]) => {
  if (legacy.value) return
  const nextScore = current?.score ?? 0
  if (nextScore !== props.score) emit('update:score', nextScore)
  if (vector !== props.vector) emit('update:vector', vector)
  const level = scoreToLevel(nextScore)
  if (level !== null && current) emit('level-suggest', level)
})

function recognizeVector(showError: boolean): boolean {
  const candidate = extractCvss40Vector(vectorInput.value)
  const parsed = candidate ? parseVector(candidate) : null
  if (!candidate || !parsed) {
    recognitionState.value = showError && vectorInput.value.trim() ? 'error' : 'idle'
    return false
  }
  legacy.value = null
  Object.assign(metrics, parsed)
  vectorInput.value = candidate
  recognitionState.value = 'success'
  return true
}

function recognizeOnInput() {
  recognitionState.value = 'idle'
  recognizeVector(false)
}

function recognizeInput() {
  recognizeVector(true)
}

function recognizeOnBlur() {
  if (vectorInput.value.trim() && recognitionState.value === 'idle') recognizeVector(true)
}

function startCvss40() {
  legacy.value = null
  Object.assign(metrics, emptyCvssMetrics())
  vectorInput.value = ''
  recognitionState.value = 'idle'
  metricsExpanded.value = false
  emit('update:score', 0)
  emit('update:vector', '')
}
</script>
