<template>
  <div
    ref="el"
    class="base-chart"
    :style="{ width: '100%', height: typeof height === 'number' ? height + 'px' : height }"
  />
</template>

<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import * as echarts from 'echarts'

const props = withDefaults(
  defineProps<{
    /** ECharts 配置对象（series/tooltip/grid 等） */
    option: Record<string, any> | null
    /** 图表高度，支持数字(px)或 CSS 字符串，默认 320 */
    height?: number | string
    /** 是否显示加载动画（异步数据未返回时） */
    loading?: boolean
  }>(),
  { height: 320, loading: false },
)

const emit = defineEmits<{
  (e: 'ready', instance: any): void
  (e: 'click', params: any): void
}>()

const el = ref<HTMLElement | null>(null)
let chart: any = null
let ro: ResizeObserver | null = null
let clickBound = false

function render() {
  if (!el.value) return
  if (!chart) {
    // 容器尚未布局完成（宽高为 0，如首帧/隐藏 tab/弹窗未展开）时跳过 init，
    // 避免 ECharts 告警 "Can't get DOM width or height"；待 ResizeObserver 触发后再初始化
    if (el.value.clientWidth === 0 || el.value.clientHeight === 0) return
    chart = echarts.init(el.value)
    // 点击透传（供需要下钻的图表复用，无监听器时不影响性能）
    if (!clickBound) {
      chart.on('click', (p: any) => emit('click', p))
      clickBound = true
    }
    emit('ready', chart)
  }
  if (!props.option) {
    chart.clear()
    return
  }
  // notMerge=true：周期切换/数据变化后完全替换，避免残留旧 series
  chart.setOption(props.option, true)
  chart.resize()
}

function onResize() {
  if (chart) {
    chart.resize()
  } else {
    // 容器从无尺寸变为有尺寸时，补一次初始化
    render()
  }
}

function toggleLoading() {
  if (!chart) return
  if (props.loading) chart.showLoading('default', { text: '', color: '#2563EB', maskColor: 'rgba(255,255,255,0.4)' })
  else chart.hideLoading()
}

onMounted(() => {
  render()
  toggleLoading()
  ro = new ResizeObserver(() => onResize())
  if (el.value && 'ResizeObserver' in window) ro.observe(el.value)
  window.addEventListener('resize', onResize)
})

watch(
  () => props.option,
  () => {
    // 容器可能在首帧后才具备尺寸（如弹窗内部），用 rAF 兜底
    nextTick(() => render())
  },
  { deep: true },
)

watch(
  () => props.loading,
  () => toggleLoading(),
)

onBeforeUnmount(() => {
  if (ro) ro.disconnect()
  window.removeEventListener('resize', onResize)
  if (chart) {
    chart.dispose()
    chart = null
  }
})
</script>

<style scoped>
.base-chart {
  min-width: 0;
}
</style>


