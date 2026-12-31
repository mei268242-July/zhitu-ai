/**
 * 实验模式 Store
 * 管理平台切换、拓扑数据、实验指导结果
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { LabPlatform, TopologyData, LabGuidance } from '@/types/lab'

export const useLabStore = defineStore('lab', () => {
  // ======== State ========
  const platform = ref<LabPlatform>('pt')
  const topology = ref<TopologyData | null>(null)
  const guidance = ref<LabGuidance | null>(null)
  const isLoading = ref(false)

  // ======== Actions ========
  function setPlatform(p: LabPlatform) {
    platform.value = p
  }

  function setTopology(data: TopologyData) {
    topology.value = data
  }

  function setGuidance(data: LabGuidance) {
    guidance.value = data
  }

  function setLoading(v: boolean) {
    isLoading.value = v
  }

  function clear() {
    topology.value = null
    guidance.value = null
  }

  return {
    platform, topology, guidance, isLoading,
    setPlatform, setTopology, setGuidance, setLoading, clear,
  }
})
