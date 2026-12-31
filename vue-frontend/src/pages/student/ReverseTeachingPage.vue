<template>
  <main class="reverse-page">
    <section v-if="!nodeId" class="node-picker">
      <span class="guide-icon">↺</span><h1>AI反向学习</h1><p>选择一个知识点开始。你来当老师，AI根据当前知识及其图谱关联向你提问。</p>
      <el-select v-model="pickedNodeId" filterable placeholder="搜索并选择知识点" size="large">
        <el-option v-for="item in availableNodes" :key="item.id" :label="item.label" :value="item.id" />
      </el-select>
      <el-button type="primary" size="large" :loading="loadingNodes" :disabled="!pickedNodeId" @click="startPickedNode">开始反向教学</el-button>
      <el-button @click="backToPath">返回学习路径选择大节点</el-button>
    </section>
    <template v-else>
    <header class="reverse-header">
      <button @click="backToPath">← 返回学习路径</button>
      <div><span>AI REVERSE TEACHING</span><h1>{{ nodeName }}</h1><p>你来当老师，AI作为学生提问。讲得越清楚，知识掌握得越牢。</p></div>
      <div class="score" :class="{ empty: latestScore == null }"><b>{{ latestScore == null ? '—' : latestScore }}</b><small>讲解评分</small></div>
    </header>

    <section class="teaching-layout">
      <aside class="guide-card">
        <span class="guide-icon">↺</span><h2>怎么进行？</h2>
        <ol><li>AI学生提出一个问题</li><li>用自己的话讲给它听</li><li>根据反馈补充或纠正</li><li>遇到不会的关联知识，直接去学习</li></ol>
        <div v-if="relatedNodes.length" class="related-list"><label>可能连接的知识</label><button v-for="item in relatedNodes" :key="item.nodeId" @click="learnNode(item.nodeId, item.nodeName)">{{ item.nodeName }}<small>{{ relationLabel(item.relation) }}</small></button></div>
      </aside>

      <section class="dialog-card">
        <div ref="messageList" class="messages">
          <div v-if="loading && !messages.length" class="starting">AI学生正在阅读当前知识点与关联图谱…</div>
          <article v-for="(item,index) in messages" :key="index" :class="item.role">
            <span>{{ item.role === 'ai_student' ? 'AI学生' : '我来讲' }}</span><p>{{ item.content }}</p>
            <div v-if="item.feedback" class="feedback"><b>讲解反馈</b>{{ item.feedback }}</div>
            <button v-if="item.weakNode" class="weak-link" @click="learnNode(item.weakNode.nodeId, item.weakNode.nodeName)">这里不熟？去学习「{{ item.weakNode.nodeName }}」→</button>
          </article>
        </div>
        <footer>
          <textarea v-model="answer" :disabled="loading || completed" rows="4" placeholder="像给一位学生上课一样，用自己的话解释……" @keydown.ctrl.enter="submitAnswer" />
          <div><small>Ctrl + Enter 发送 · AI只依据当前节点和相邻知识追问</small><el-button type="primary" :loading="loading" :disabled="!answer.trim() || completed" @click="submitAnswer">提交讲解</el-button></div>
        </footer>
      </section>

      <aside class="result-card">
        <h2>本轮巩固</h2><div class="metric"><span>已回答</span><b>{{ answerCount }}</b></div><div class="metric"><span>当前阶段</span><b>{{ stageLabel }}</b></div>
        <div v-if="lastFeedback" class="last-feedback"><label>最近反馈</label><p>{{ lastFeedback }}</p></div>
        <el-alert v-if="completed" title="AI学生认为你的讲解已形成完整闭环" type="success" :closable="false" show-icon />
        <el-button v-if="completed" type="success" @click="restart">再教一轮</el-button>
        <el-button @click="learnNode(nodeId, nodeName)">查看当前知识点</el-button>
      </aside>
    </section>
    </template>
  </main>
</template>

<script setup lang="ts">
defineOptions({ name: 'ReverseTeachingPage' })
import { computed, nextTick, onActivated, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { studentApi } from '@/api/student'
import { useAuthStore } from '@/stores/auth'
import type { ReverseTeachingNode } from '@/types/api'

type Message = { role: 'ai_student' | 'teacher'; content: string; feedback?: string; weakNode?: ReverseTeachingNode | null }
const route=useRoute(), router=useRouter()
const authStore=useAuthStore()
const courseId=computed(()=>Number(route.params.id)), nodeId=computed(()=>String(route.query.node_id||'')), nodeName=computed(()=>String(route.query.node_name||'当前知识点'))
const messages=ref<Message[]>([]), answer=ref(''), loading=ref(false), completed=ref(false), latestScore=ref<number|null>(null), lastFeedback=ref(''), stage=ref('explain'), relatedNodes=ref<ReverseTeachingNode[]>([]), messageList=ref<HTMLElement|null>(null)
const availableNodes=ref<Array<{id:string;label:string}>>([]),pickedNodeId=ref(''),loadingNodes=ref(false)
const answerCount=computed(()=>messages.value.filter(x=>x.role==='teacher').length)
const stageLabel=computed(()=>({explain:'概念讲解',follow_up:'递进追问',apply:'联系应用',complete:'讲解完成'}[stage.value]||'概念讲解'))
const history=()=>messages.value.map(({role,content})=>({role,content}))
async function runTurn(currentAnswer=''){
  if(!nodeId.value)return ElMessage.error('缺少知识点信息')
  loading.value=true
  try{const {data}=await studentApi.reverseTeaching({courseId:courseId.value,nodeId:nodeId.value,answer:currentAnswer,history:history()});latestScore.value=data.score;lastFeedback.value=data.feedback||'';stage.value=data.stage;completed.value=data.mastered;relatedNodes.value=data.relatedNodes||[];messages.value.push({role:'ai_student',content:data.message,feedback:data.feedback,weakNode:data.weakNode});await nextTick();messageList.value?.scrollTo({top:messageList.value.scrollHeight,behavior:'smooth'})}catch(e:any){ElMessage.error(e?.response?.data?.detail||'AI学生暂时无法提问，请稍后重试')}finally{loading.value=false}
}
async function submitAnswer(){const value=answer.value.trim();if(!value||loading.value)return;messages.value.push({role:'teacher',content:value});answer.value='';await runTurn(value)}
function learnNode(id:string,name:string){router.push({name:'StudentGraph',params:{id:courseId.value},query:{node_id:id,node_name:name,from_reverse_teaching:'1',reverse_node_id:nodeId.value,reverse_node_name:nodeName.value}})}
function backToPath(){router.push({name:'StudentPath',params:{id:courseId.value}})}
function restart(){messages.value=[];completed.value=false;latestScore.value=null;lastFeedback.value='';runTurn()}
async function loadAvailableNodes(){if(nodeId.value||!authStore.userId)return;loadingNodes.value=true;try{const {data}=await studentApi.getGraphWithProgress(authStore.userId,courseId.value);availableNodes.value=(data.nodes||[]).map(item=>({id:item.id,label:item.label})).sort((a,b)=>a.label.localeCompare(b.label,'zh-CN'))}catch{ElMessage.error('知识点列表加载失败')}finally{loadingNodes.value=false}}
function startPickedNode(){const item=availableNodes.value.find(x=>x.id===pickedNodeId.value);if(!item)return;router.replace({name:'ReverseTeaching',params:{id:courseId.value},query:{node_id:item.id,node_name:item.label}})}
function relationLabel(value:string){return ({PREREQUISITE:'前置知识',CONTAINS:'包含',SUB_CONCEPT:'子概念',HAS_FEATURE:'具有特征',APPLICATION:'应用',RELATED:'相关',CONTRASTS_WITH:'对比'} as Record<string,string>)[value]||'关联'}
function rememberContext(){if(nodeId.value)sessionStorage.setItem(`reverse-teaching-context:${courseId.value}`,JSON.stringify({nodeId:nodeId.value,nodeName:nodeName.value}))}
watch([nodeId,nodeName],rememberContext,{immediate:true})
onMounted(()=>{if(nodeId.value&&!messages.value.length)runTurn();else loadAvailableNodes()})
watch(nodeId,(value,oldValue)=>{if(value&&value!==oldValue){messages.value=[];completed.value=false;runTurn()}else if(!value)loadAvailableNodes()})
onActivated(()=>nextTick(()=>messageList.value?.scrollTo({top:messageList.value.scrollHeight})))
</script>

<style scoped>
.reverse-page{min-height:calc(100vh - 70px);padding:22px;background:#f6f7fb}.reverse-header{display:grid;grid-template-columns:150px 1fr 100px;align-items:center;gap:20px;max-width:1400px;margin:auto;padding:18px 22px;border:1px solid #e5e7ef;border-radius:18px;background:#fff}.reverse-header button{border:0;color:#596075;background:transparent;text-align:left;cursor:pointer}.reverse-header span{color:#2563EB;font-size:11px;font-weight:800;letter-spacing:.12em}.reverse-header h1{margin:3px 0;color:#292d40;font-size:23px}.reverse-header p{margin:0;color:#7d8497;font-size:12px}.score{display:grid;place-items:center;padding:10px;border-radius:13px;color:#fff;background:linear-gradient(135deg,#2563EB,#60A5FA)}.score.empty{color:#6b7280;background:#eef0f6}.score b{font-size:24px}.score small{font-size:9px}.teaching-layout{display:grid;grid-template-columns:230px minmax(420px,1fr) 230px;gap:16px;max-width:1400px;height:calc(100vh - 185px);min-height:590px;margin:16px auto 0}.guide-card,.dialog-card,.result-card{overflow:hidden;border:1px solid #e5e7ef;border-radius:17px;background:#fff}.guide-card,.result-card{padding:20px}.guide-icon{display:grid;place-items:center;width:42px;height:42px;border-radius:13px;color:#fff;background:#f59e0b;font-size:24px}.guide-card h2,.result-card h2{margin:12px 0;color:#34384b;font-size:15px}.guide-card ol{padding-left:19px;color:#70778a;font-size:11px;line-height:2}.related-list{display:grid;gap:6px;margin-top:18px}.related-list label,.last-feedback label{margin-bottom:3px;color:#9a9faf;font-size:10px;font-weight:700}.related-list button{display:flex;justify-content:space-between;padding:8px;border:0;border-radius:8px;color:#2563EB;background:#F0F7FF;font-size:10px;cursor:pointer}.related-list small{color:#969bad}.dialog-card{display:flex;flex-direction:column}.messages{flex:1;overflow-y:auto;padding:24px}.starting{display:grid;height:100%;place-items:center;color:#8b91a2;font-size:12px}.messages article{max-width:78%;margin-bottom:16px}.messages article>span{display:block;margin-bottom:5px;color:#9398a8;font-size:10px;font-weight:700}.messages article p{margin:0;padding:13px 15px;border-radius:14px;color:#41465a;background:#f0f1f6;font-size:13px;line-height:1.7}.messages article.teacher{margin-left:auto}.messages article.teacher>span{text-align:right}.messages article.teacher p{color:#fff;background:#2563EB}.feedback{margin-top:7px;padding:10px;border-left:3px solid #f59e0b;color:#706a5c;background:#fff9e9;font-size:11px;line-height:1.55}.feedback b{display:block;color:#b45309}.weak-link{margin-top:7px;padding:7px 10px;border:1px solid #fecaca;border-radius:8px;color:#dc2626;background:#fff7f7;font-size:10px;cursor:pointer}.dialog-card footer{padding:14px;border-top:1px solid #eceef4}.dialog-card textarea{box-sizing:border-box;width:100%;resize:none;padding:12px;border:1px solid #dfe2eb;border-radius:11px;outline:none;font:12px/1.6 inherit}.dialog-card textarea:focus{border-color:#60A5FA}.dialog-card footer>div{display:flex;align-items:center;justify-content:space-between;margin-top:8px;color:#9ca1b1}.metric{display:flex;align-items:center;justify-content:space-between;padding:11px 0;border-bottom:1px solid #eef0f4;color:#858b9d;font-size:11px}.metric b{color:#2563EB}.last-feedback{margin:16px 0;padding:11px;border-radius:10px;background:#f8f8fc}.last-feedback p{margin:5px 0 0;color:#62697c;font-size:10px;line-height:1.6}.result-card :deep(.el-button){width:100%;margin:10px 0 0}.result-card :deep(.el-button+.el-button){margin-left:0}@media(max-width:1050px){.teaching-layout{grid-template-columns:1fr;height:auto}.guide-card,.result-card{display:none}.dialog-card{min-height:650px}.reverse-header{grid-template-columns:110px 1fr 75px}}
.node-picker{display:flex;max-width:560px;min-height:420px;margin:7vh auto 0;box-sizing:border-box;flex-direction:column;align-items:center;padding:42px;border:1px solid #e5e7ef;border-radius:20px;background:#fff;box-shadow:0 18px 50px rgba(37,99,235,.08);text-align:center}.node-picker h1{margin:15px 0 4px;color:#303449}.node-picker p{max-width:430px;margin:0 0 25px;color:#777e91;font-size:12px;line-height:1.7}.node-picker :deep(.el-select){width:100%;margin-bottom:12px}.node-picker :deep(.el-button){width:100%;margin:8px 0 0}
</style>
