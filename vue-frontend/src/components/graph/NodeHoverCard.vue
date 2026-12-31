<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { studentApi } from '@/api/student'
import { quizApi } from '@/api/quiz'
import { useAuthStore } from '@/stores/auth'

const props = defineProps<{
  courseId: number
  nodeId: string
  visible: boolean
  x: number
  y: number
  expanded?: boolean
}>()

const emit = defineEmits<{
  close: []
  toggleExpand: [nodeId: string]
  goChat: [topic: string]
  goLab: [topic: string]
  goQuiz: [topic: string]
  goWrong: [nodeId: string]
  mark: [nodeId: string]
}>()

const detail = ref<any>(null)
const loading = ref(false)
const loadFailed = ref(false)
const wrongCount = ref(0)
const authStore = useAuthStore()
let requestSequence = 0

const hasSeparateDefinition = computed(() => {
  const definition = String(detail.value?.definition || '').trim()
  const description = String(detail.value?.description || '').trim()
  return definition && definition !== description
})

const relationPreview = computed(() => (detail.value?.relations || []).slice(0, 6))

async function fetchDetail() {
  if (!props.nodeId) return
  const sequence = ++requestSequence
  const requestedNodeId = props.nodeId
  loading.value = true
  loadFailed.value = false
  try {
    const [detailRes, wrongRes] = await Promise.all([
      studentApi.getNodeDetail(props.courseId, requestedNodeId),
      quizApi.getWrongBook(authStore.userId!, props.courseId, requestedNodeId),
    ])
    if (sequence !== requestSequence || !props.visible || props.nodeId !== requestedNodeId) return
    detail.value = detailRes.data
    const wrongData: any = wrongRes.data
    const items = Array.isArray(wrongData) ? wrongData : (wrongData?.wrong_book || wrongData?.items || [])
    wrongCount.value = items.length
  } catch {
    if (sequence !== requestSequence || !props.visible || props.nodeId !== requestedNodeId) return
    detail.value = null
    wrongCount.value = 0
    loadFailed.value = true
  } finally {
    if (sequence === requestSequence) loading.value = false
  }
}

watch(() => [props.nodeId, props.visible], ([, visible]) => {
  if (visible) {
    fetchDetail()
  } else {
    // 使仍在途中的旧节点请求立即失效，避免快速切换节点后旧详情覆盖新详情。
    requestSequence += 1
    detail.value = null
    loading.value = false
    loadFailed.value = false
  }
}, { immediate: true })
</script>

<template>
  <Teleport to="body">
    <Transition name="detail-card">
      <aside v-if="visible" class="node-detail-card" aria-label="知识点详情">
        <header class="card-header">
          <div class="title-group">
            <span class="eyebrow">知识点详情</span>
            <h3>{{ detail?.name || '正在读取知识点' }}</h3>
            <span v-if="detail?.type" class="type-pill">{{ detail.type }}</span>
          </div>
          <button class="close-button" type="button" aria-label="关闭" @click="emit('close')">×</button>
        </header>

        <div v-if="loading" class="card-state">
          <span class="loading-ring" />
          <p>正在加载知识详情…</p>
        </div>

        <div v-else-if="loadFailed" class="card-state error-state">
          <strong>详情加载失败</strong>
          <p>请检查网络后重试。</p>
          <button type="button" @click="fetchDetail">重新加载</button>
        </div>

        <div v-else-if="detail" class="card-body">
          <section class="summary-block">
            <span class="section-label">知识简介</span>
            <p>{{ detail.description || detail.definition || '该知识点暂未补充说明。' }}</p>
          </section>

          <section v-if="hasSeparateDefinition" class="content-block">
            <span class="section-label">规范定义</span>
            <p>{{ detail.definition }}</p>
          </section>

          <section v-if="detail.examples?.length" class="content-block">
            <span class="section-label">示例</span>
            <ul><li v-for="item in detail.examples" :key="item">{{ item }}</li></ul>
          </section>

          <section v-if="relationPreview.length" class="content-block">
            <span class="section-label">关联知识点</span>
            <div class="relation-list">
              <span v-for="item in relationPreview" :key="`${item.relation}-${item.related_id}`">
                {{ item.related_name }}<small>{{ item.relation }}</small>
              </span>
            </div>
          </section>

          <button class="expand-button" type="button" @click="emit('toggleExpand', nodeId)">
            <span>{{ expanded ? '收起下级知识点' : '展开下级知识点' }}</span>
            <small>仅此操作会改变图谱显示范围</small>
          </button>

          <div class="action-grid">
            <button class="action primary" type="button" @click="emit('goChat', detail.name)">
              <strong>智能问答</strong><span>针对知识点提问</span>
            </button>
            <button class="action success" type="button" @click="emit('goLab', detail.name)">
              <strong>实验指导</strong><span>进入实践学习</span>
            </button>
            <button class="action warning" type="button" @click="emit('goQuiz', detail.name)">
              <strong>专项练习</strong><span>生成相关题目</span>
            </button>
            <button class="action danger" type="button" @click="emit('goWrong', nodeId)">
              <strong>错题本</strong><span>{{ wrongCount }} 道相关错题</span>
            </button>
          </div>

          <button class="mark-button" type="button" @click="emit('mark', nodeId)">更新我的掌握状态</button>
        </div>
      </aside>
    </Transition>
  </Teleport>
</template>

<style scoped>
.node-detail-card{position:fixed;z-index:60;top:88px;right:22px;width:min(390px,calc(100vw - 28px));max-height:calc(100vh - 110px);overflow:hidden;border:1px solid rgba(37,99,235,.16);border-radius:20px;background:rgba(255,255,255,.98);box-shadow:0 22px 60px rgba(30,41,59,.2);backdrop-filter:blur(16px);pointer-events:auto}.card-header{display:flex;justify-content:space-between;gap:16px;padding:22px 22px 18px;color:#fff;background:linear-gradient(135deg,#2563EB 0%,#3B82F6 55%,#60A5FA 100%)}.title-group{min-width:0}.eyebrow{display:block;margin-bottom:6px;font-size:11px;font-weight:700;letter-spacing:.12em;opacity:.76}.title-group h3{margin:0;overflow:hidden;font-size:20px;line-height:1.3;text-overflow:ellipsis;white-space:nowrap}.type-pill{display:inline-flex;margin-top:10px;padding:3px 9px;border:1px solid rgba(255,255,255,.28);border-radius:999px;background:rgba(255,255,255,.14);font-size:11px}.close-button{flex:none;width:32px;height:32px;border:1px solid rgba(255,255,255,.22);border-radius:10px;color:#fff;background:rgba(255,255,255,.12);font-size:24px;line-height:27px;cursor:pointer}.close-button:hover{background:rgba(255,255,255,.24)}.card-body{max-height:calc(100vh - 212px);padding:18px 20px 20px;overflow-y:auto}.summary-block,.content-block{padding:14px 15px;border:1px solid #e9eaf4;border-radius:13px;background:#fafafe}.content-block{margin-top:10px;background:#fff}.section-label{display:block;margin-bottom:7px;color:#2563EB;font-size:11px;font-weight:800;letter-spacing:.05em}.summary-block p,.content-block p{margin:0;color:#475569;font-size:13px;line-height:1.75}.content-block ul{margin:0;padding-left:18px;color:#475569;font-size:13px;line-height:1.7}.relation-list{display:flex;flex-wrap:wrap;gap:7px}.relation-list>span{display:inline-flex;align-items:center;gap:5px;padding:5px 8px;border-radius:8px;color:#334155;background:#f1f5f9;font-size:12px}.relation-list small{color:#94a3b8;font-size:9px}.expand-button{display:flex;width:100%;margin:12px 0;align-items:center;justify-content:space-between;padding:11px 13px;border:1px dashed #93C5FD;border-radius:11px;color:#1D4ED8;background:#EFF6FF;cursor:pointer}.expand-button span{font-size:13px;font-weight:700}.expand-button small{color:#60A5FA;font-size:9px}.expand-button:hover{background:#DBEAFE}.action-grid{display:grid;grid-template-columns:1fr 1fr;gap:9px}.action{padding:11px 12px;border:1px solid transparent;border-radius:12px;text-align:left;cursor:pointer}.action strong,.action span{display:block}.action strong{font-size:13px}.action span{margin-top:3px;color:#64748b;font-size:10px}.action.primary{border-color:#BFDBFE;color:#1D4ED8;background:#EFF6FF}.action.success{border-color:#bbf7d0;color:#15803d;background:#f0fdf4}.action.warning{border-color:#fde68a;color:#a16207;background:#fffbeb}.action.danger{border-color:#fecdd3;color:#be123c;background:#fff1f2}.action:hover{filter:brightness(.975);transform:translateY(-1px)}.mark-button{width:100%;margin-top:10px;padding:10px;border:1px solid #e2e8f0;border-radius:11px;color:#475569;background:#fff;font-size:12px;font-weight:700;cursor:pointer}.mark-button:hover{border-color:#93C5FD;color:#2563EB}.card-state{display:flex;min-height:210px;flex-direction:column;align-items:center;justify-content:center;gap:10px;color:#64748b;font-size:13px}.card-state p{margin:0}.loading-ring{width:30px;height:30px;border:3px solid #DBEAFE;border-top-color:#2563EB;border-radius:50%;animation:spin .8s linear infinite}.error-state button{padding:7px 14px;border:0;border-radius:8px;color:#fff;background:#2563EB;cursor:pointer}.detail-card-enter-active,.detail-card-leave-active{transition:opacity .18s ease,transform .22s ease}.detail-card-enter-from,.detail-card-leave-to{opacity:0;transform:translateX(18px)}@keyframes spin{to{transform:rotate(360deg)}}@media(max-width:640px){.node-detail-card{top:auto;right:10px;bottom:10px;left:10px;width:auto;max-height:72vh}.card-body{max-height:calc(72vh - 108px)}}
</style>
