<template>
  <div class="h-full flex flex-col gap-4">
    <!-- 学情仪表盘标题：位于导航栏上方，水平居中 -->
    <div class="text-center px-2 shrink-0">
      <h1 class="text-xl font-bold text-gray-800 mb-1">学习仪表盘</h1>
      <p class="text-sm text-gray-500">本页按分类组织，点击左侧目录可快速跳转；数据随你的学习行为实时更新。</p>
    </div>

    <!-- 主体：左侧固定目录导航 + 右侧内容区（内容区独立滚动，导航常驻） -->
    <div class="sa-layout">
      <aside class="sa-side-nav" aria-label="学习仪表盘章节导航">
        <div class="sa-nav-title">本页目录</div>
        <button
          v-for="(nav, i) in studentNavList"
          :key="nav.id"
          type="button"
          class="sa-nav-item"
          :class="{ active: activeStudentSection === nav.id }"
          @click="scrollToStudentSection(nav.id)"
        >
          <span
            class="sa-nav-index"
            :style="{ background: activeStudentSection === nav.id ? nav.color : '' }"
          >{{ i + 1 }}</span>
          <span class="sa-nav-copy">
            <b>{{ nav.label }}</b>
            <small>{{ nav.note }}</small>
          </span>
          <span v-if="nav.count !== undefined && nav.count !== null" class="sa-nav-count">{{ nav.count }}</span>
        </button>
      </aside>

      <!-- 主内容区（独立滚动容器） -->
      <div class="flex-1 min-h-0 overflow-y-auto pr-2 sa-content" ref="saContentRef" @scroll="onStudentScroll">
      <!-- 模块一：学情总览 -->
      <section id="sec-overview" class="sa-section">
        <!-- V15 P0-3: 冷启动提示 -->
        <div v-if="!loadError && data?.data_sufficient === false" class="bg-amber-50 border border-amber-200 rounded-lg p-4 mb-6 flex items-start gap-3">
          <el-icon :size="20" color="#d97706"><WarningFilled /></el-icon>
          <div class="text-sm text-amber-800">
            <strong>数据积累中</strong> — 当前学习数据较少，随着学习推进，分析结果会更准确。
            已接触 {{ (data?.stats.mastered_count || 0) + (data?.stats.learning_count || 0) + (data?.stats.unfamiliar_count || 0) }} / {{ data?.stats.total_knowledge_points || 0 }} 个知识点。
          </div>
        </div>

        <div v-if="!loadError" class="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
      <!-- 掌握知识点（含掌握率进度条） → 可点击跳转 -->
      <StatsCard
        label="掌握知识点"
        :value="`${data?.stats.mastered_count || 0} / ${data?.stats.total_knowledge_points || 0}`"
        :icon="CircleCheck"
        bg-color="#dcfce7"
        icon-color="#16a34a"
        :progress="data?.stats.mastery_rate || 0"
        :progress-color="masteryProgressColor"
        :progress-text="masteryProgressText"
        clickable
        @click="scrollToKnowledgeList"
      />
      <!-- 薄弱知识点 → 可点击跳转并筛选（口径：掌握率<40 或有错题，与下方薄弱列表一致） -->
      <StatsCard
        label="薄弱知识点"
        :value="data?.stats.weak_points_total || 0"
        :icon="Warning"
        bg-color="#fee2e2"
        icon-color="#ef4444"
        clickable
        @click="scrollToWeakPoints"
      />
      <!-- 错题总数 -->
      <StatsCard
        label="错题总数"
        :value="data?.stats.wrong_total || 0"
        :icon="EditPen"
        bg-color="#EFF6FF"
        icon-color="#2563EB"
      />
      <!-- V16 新增：未学习知识点 -->
      <StatsCard
        label="待探索"
        :value="data?.stats.untouched_count || 0"
        :icon="Collection"
        bg-color="#f3f4f6"
        icon-color="#9ca3af"
        clickable
        @click="scrollToKnowledgeList"
      />
        </div>

        <!-- 出错：无数据 -->
        <div v-if="loadError" class="card-base mb-6 p-8 text-center">
          <el-empty :description="loadErrorMessage">
            <el-button type="primary" @click="loadDashboard">重新加载</el-button>
          </el-empty>
        </div>
      </section>

      <!-- 模块二：知识掌握 -->
      <section id="sec-knowledge" class="sa-section">
        <div v-if="!loadError" class="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
      <!-- 左侧：知识领域掌握度图谱（ECharts 雷达图，按知识模块） -->
      <div class="card-base">
        <h3 class="text-base font-semibold mb-4">知识领域掌握度图谱</h3>
        <div ref="radarRef" style="height: 340px" />
        <div v-if="radarEmpty" class="text-center text-sm text-gray-400 py-10 -mt-80">
          暂无章节数据，请先学习课程内容
        </div>
        <!-- 点击章节标签 → 筛选右侧知识点列表（保留原交互） -->
        <div v-else class="flex flex-wrap gap-2 mt-1 justify-center">
          <span
            v-for="ch in (data?.chapters || [])"
            :key="ch.title"
            class="px-2.5 py-1 rounded-full text-xs cursor-pointer transition-colors hover:opacity-80"
            :style="{ background: masteryColor(ch.mastery_rate) + '22', color: masteryColor(ch.mastery_rate), border: '1px solid ' + masteryColor(ch.mastery_rate) + '44' }"
            @click="filterByChapter(ch.title)"
          >
            {{ ch.title }}
          </span>
        </div>
      </div>

      <!-- 右侧：知识点掌握列表 -->
      <div class="card-base flex flex-col" id="knowledge-list-anchor">
        <div class="flex items-center justify-between mb-3">
          <h3 class="text-base font-semibold">知识点掌握列表</h3>
          <el-button type="primary" link @click="kpAllVisible = true" v-if="(data?.knowledge_points || []).length > 0">
            查看所有（{{ (data?.knowledge_points || []).length }} 个）
          </el-button>
        </div>

        <!-- 筛选标签 -->
        <div class="flex flex-wrap gap-2 mb-3">
          <el-tag
            v-for="f in filterOptions"
            :key="f.value"
            :type="activeFilter === f.value ? 'primary' : 'info'"
            :effect="activeFilter === f.value ? 'dark' : 'plain'"
            class="cursor-pointer select-none"
            @click="activeFilter = f.value"
          >
            {{ f.label }}
            <span class="ml-1 text-xs opacity-70">{{ countByFilter(f.value) }}</span>
          </el-tag>
        </div>

        <!-- 搜索 + 排序 -->
        <div class="flex gap-3 mb-3">
          <el-input
            v-model="searchKeyword"
            placeholder="搜索知识点名称"
            :prefix-icon="Search"
            clearable
            size="small"
            class="flex-1"
          />
          <el-select v-model="sortBy" size="small" style="width: 160px">
            <el-option label="按掌握率由高到低" value="rate_desc" />
            <el-option label="按掌握率由低到高" value="rate_asc" />
            <el-option label="按名称排序" value="name" />
          </el-select>
        </div>

        <!-- 知识点列表 -->
        <div class="flex-1 overflow-y-auto" style="max-height: 340px">
          <div v-if="filteredPoints.length === 0" class="text-center text-sm text-gray-400 py-10">
            暂无知识点记录
          </div>
          <div
            v-for="kp in filteredPoints"
            :key="kp.id"
            class="flex items-center justify-between py-2.5 px-3 rounded-lg transition-colors hover:bg-blue-50 border-b border-gray-50 last:border-0"
          >
            <!-- 左侧：状态指示 + 名称 -->
            <div class="flex items-center gap-2 min-w-0 flex-1">
              <span
                class="inline-block w-2.5 h-2.5 rounded-full shrink-0"
                :style="{ background: masteryColor(kp.mastery) }"
              />
              <span
                class="text-sm text-gray-700 truncate cursor-pointer hover:text-blue-600 transition-colors"
                @click="goToChat(kp)"
              >
                {{ kp.label }}
              </span>
            </div>
            <!-- 右侧：错题数 + 状态标签 + 练习按钮 -->
            <div class="flex items-center gap-2 shrink-0">
              <span v-if="kp.wrong_count" class="text-xs text-red-500">
                错题 {{ kp.wrong_count }} 道
              </span>
              <el-tag size="small" :type="masteryTagType(kp.mastery)" effect="plain">
                {{ masteryLabel(kp.mastery) }}
              </el-tag>
              <el-button size="small" type="primary" link @click.stop="goToPractice(kp)">
                练习
              </el-button>
            </div>
          </div>
        </div>
      </div>
        </div>
      </section>

      <!-- 模块三：错题分析 -->
      <section id="sec-wrong" class="sa-section">
        <div v-if="!loadError">
          <h2 class="text-lg font-semibold text-gray-800 mb-4 flex items-center gap-2">
            <span class="text-red-500">📊</span> 错题本分析
          </h2>

          <!-- 错题知识点分布（柱状图） | 错题趋势（折线图） -->
          <div class="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
        <!-- 左：错题知识点分布（ECharts 柱状图） -->
        <div class="card-base">
          <h3 class="text-base font-semibold mb-3">错题知识点分布</h3>
          <div v-if="wrongDistributionEmpty" class="text-center text-sm text-gray-400 py-10">
            暂无错题数据
          </div>
          <div v-else ref="wrongBarRef" style="height: 300px" />
        </div>

        <!-- 右：错题趋势（ECharts 折线图） -->
        <div class="card-base">
          <h3 class="text-base font-semibold mb-3">错题趋势</h3>
          <div v-if="wrongTrendEmpty" class="text-center text-sm text-gray-400 py-10">
            暂无错题趋势数据
          </div>
          <div v-else ref="wrongTrendRef" style="height: 300px" />
        </div>
        </div>
      </div>
      </section>

      <!-- 模块三之二：补救中心（设计方案 6.3） -->
      <section id="sec-remediation" class="sa-section">
        <div v-if="remOverview">
          <h2 class="text-lg font-semibold text-gray-800 mb-4 flex items-center gap-2">
            <span class="text-purple-500">🧩</span> 补救中心
          </h2>

          <!-- 指标卡 ①：本周新增 / 重复错误知识点 / 已订正未巩固 -->
          <div class="grid grid-cols-2 md:grid-cols-3 gap-4 mb-4">
            <StatsCard
              label="本周新增错题"
              :value="remOverview.week_new_wrong"
              :icon="Warning"
              bg-color="#FEF2F2"
              icon-color="#EF4444"
            />
            <StatsCard
              label="重复错误知识点"
              :value="remOverview.repeat_node_count"
              :icon="WarningFilled"
              bg-color="#FFF7ED"
              icon-color="#F97316"
            />
            <StatsCard
              label="已订正未巩固"
              :value="remOverview.corrected_unconsolidated"
              :icon="CircleCheck"
              bg-color="#EFF6FF"
              icon-color="#2563EB"
            />
          </div>

          <!-- 指标卡 ②：补救完成率 / 间隔复测通过率 / 最常见错因 -->
          <div class="grid grid-cols-2 md:grid-cols-3 gap-4 mb-6">
            <StatsCard
              label="补救完成率"
              :value="pct(remOverview.remediation_completion_rate)"
              :icon="Collection"
              bg-color="#F5F3FF"
              icon-color="#8B5CF6"
              :progress="Math.round((remOverview.remediation_completion_rate || 0) * 100)"
              progress-color="#8B5CF6"
              :progress-text="`已达标 ${remOverview.remediation_passed || 0} / 已生成补救包 ${remOverview.remediation_total || 0}`"
              clickable
              @click="goToWrongBook()"
            />
            <StatsCard
              label="间隔复测通过率"
              :value="pct(remOverview.retest_pass_rate)"
              :icon="Search"
              bg-color="#ECFDF5"
              icon-color="#10B981"
              :progress="Math.round((remOverview.retest_pass_rate || 0) * 100)"
              progress-color="#10B981"
              :progress-text="`已通过 ${remOverview.retest_passed || 0} / 已出结果 ${remOverview.retest_finished || 0}`"
            />
            <StatsCard
              label="最常见错因"
              :value="topErrorType ? topErrorType.error_type : '暂无'"
              :icon="EditPen"
              bg-color="#FFFBEB"
              icon-color="#D97706"
              :progress-text="topErrorType ? `已出现 ${topErrorType.cnt} 次` : '生成错因诊断后显示'"
            />
          </div>

          <!-- 今天优先处理的 3 个问题 -->
          <div class="card-base">
            <h3 class="text-base font-semibold mb-3 flex items-center gap-2">
              <span>🎯</span> 今天优先处理的 3 个问题
            </h3>
            <div
              v-if="remOverview.priority_items.length === 0"
              class="text-center text-sm text-gray-400 py-8"
            >
              暂无待处理的错题，继续保持
            </div>
            <div v-else class="flex flex-col gap-3">
              <div
                v-for="(item, idx) in remOverview.priority_items"
                :key="item.wrong_id"
                class="wb-priority-item"
              >
                <span class="wb-priority-index">{{ idx + 1 }}</span>
                <div class="flex-1 min-w-0">
                  <p class="wb-priority-stem">{{ item.stem }}</p>
                  <div class="wb-priority-meta">
                    <span v-if="item.node_name">📌 {{ item.node_name }}</span>
                    <span>错误 {{ item.wrong_count }} 次</span>
                    <span v-if="item.error_type">错因：{{ item.error_type }}</span>
                  </div>
                  <p v-if="item.diagnosis" class="wb-priority-diag">{{ item.diagnosis }}</p>
                  <!-- 操作按钮：设计方案 6.3 要求的五个入口 -->
                  <div class="wb-priority-actions">
                    <el-button
                      size="small"
                      class="wb-priority-btn"
                      @click="goToWrongBook(item.node_id)"
                    >
                      去补救 →
                    </el-button>
                    <el-button
                      size="small"
                      class="wb-priority-ghost"
                      @click="goToExplanation(item.wrong_id)"
                    >
                      查看针对讲解
                    </el-button>
                    <el-button
                      size="small"
                      class="wb-priority-ghost"
                      @click="goToPracticeByTopic(item.node_name)"
                    >
                      开始专项练习
                    </el-button>
                    <el-button
                      size="small"
                      class="wb-priority-ghost"
                      :disabled="!item.node_id"
                      @click="goToReverseTeaching(item.node_id, item.node_name)"
                    >
                      开始反向教学
                    </el-button>
                    <el-button
                      size="small"
                      class="wb-priority-ghost"
                      :disabled="!item.node_id"
                      @click="goToGraph(item.node_id)"
                    >
                      查看图谱关系
                    </el-button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 未生成补救数据时占位 -->
        <div v-else class="card-base p-6 text-sm text-gray-400 text-center">
          暂无补救数据：在错题本生成错因诊断后，这里会显示补救进度与今日优先清单
        </div>
      </section>

      <!-- 模块四：薄弱与建议 -->
      <section id="sec-weak" class="sa-section">
        <div v-if="!loadError">
          <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <!-- 左侧：薄弱知识点TOP5 -->
        <div class="card-base" id="weak-points-anchor">
          <h3 class="text-base font-semibold mb-3 text-red-600">薄弱知识点 TOP5</h3>
          <div v-if="data?.weak_points_top5 && data.weak_points_top5.length > 0">
            <div
              v-for="(wp, idx) in data.weak_points_top5"
              :key="wp.id"
              class="flex items-center justify-between py-3 px-3 rounded-lg mb-2 cursor-pointer hover:shadow-md transition-shadow"
              :class="idx === 0 ? 'bg-red-50' : 'bg-gray-50'"
              @click="goToWeakChat(wp.label)"
            >
              <div class="flex items-center gap-2 min-w-0 flex-1">
                <span class="text-lg shrink-0">{{ wp.status === 'unfamiliar' ? '🔴' : '🟡' }}</span>
                <span class="text-sm font-medium text-gray-800 truncate">{{ wp.label }}</span>
              </div>
              <div class="flex items-center gap-3 shrink-0 ml-2">
                <span class="text-xs text-red-500 font-medium whitespace-nowrap">
                  错题 {{ wp.wrong_count }} 道
                </span>
                <span class="text-xs whitespace-nowrap" :style="{ color: masteryColor(wp.status) }">
                  掌握状态：{{ masteryLabel(wp.status) }}
                </span>
                <span v-if="wp.status === 'unfamiliar' || wp.wrong_count > 0" class="text-xs text-orange-500 whitespace-nowrap">
                  建议优先复习
                </span>
              </div>
            </div>
          </div>
          <div v-else class="text-center text-sm text-gray-400 py-8">
            暂无薄弱知识点，继续保持！🎉
          </div>
        </div>

        <!-- 右侧：学习诊断报告 + AI学习建议（可滚动小窗口） -->
        <div class="card-base" id="diag-report-anchor" v-if="data">
          <div class="diag-ai-window">
            <!-- 诊断报告（上） -->
            <div class="flex items-center gap-2 mb-2">
              <h3 class="text-base font-semibold text-gray-800">学习诊断报告</h3>
              <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold" :style="{ background: diagnosisLevel.color + '22', color: diagnosisLevel.color }">
                {{ diagnosisLevel.label }}
              </span>
            </div>
            <p class="text-sm text-gray-600 mb-3">{{ diagnosisSummary }}</p>
            <div class="flex flex-wrap gap-5 mb-4">
              <div class="diag-item"><span class="diag-num" style="color:#16a34a">{{ data.stats.mastered_count }}</span><span class="diag-label">已掌握</span></div>
              <div class="diag-item"><span class="diag-num" style="color:#ef4444">{{ data.stats.weak_points_total }}</span><span class="diag-label">薄弱点</span></div>
              <div class="diag-item"><span class="diag-num" style="color:#2563EB">{{ data.stats.wrong_total }}</span><span class="diag-label">待巩固错题</span></div>
              <div class="diag-item"><span class="diag-num" style="color:#f59e0b">{{ data.stats.study_days }}</span><span class="diag-label">学习天数</span></div>
            </div>
            <!-- 分隔线 -->
            <div class="diag-divider"></div>
            <!-- AI 学习建议（下） -->
            <h4 class="text-sm font-semibold text-blue-600 mb-2">AI 学习建议</h4>
            <p class="text-sm text-gray-600 leading-relaxed">{{ data.ai_advice }}</p>
          </div>
        </div>
        </div>
      </div>
      </section>

      <!-- 模块五：进步趋势 -->
      <section id="sec-progress" class="sa-section">
        <div v-if="!loadError">
          <!-- A档#45：进步 / 退步分析 -->
          <div class="card-base">
        <h3 class="text-base font-semibold mb-3 flex items-center gap-2">
          <span class="text-blue-500">📈</span> 进步 / 退步分析
        </h3>
        <template v-if="progressAnalysis">
          <div class="flex items-center gap-3 mb-3 flex-wrap">
            <span
              class="px-3 py-1 rounded-full text-sm font-semibold"
              :class="progressAnalysis.verdictClass"
            >{{ progressAnalysis.verdictText }}</span>
            <span class="text-sm text-gray-600">{{ progressAnalysis.summary }}</span>
          </div>
          <BaseChart :option="progressAnalysis.option" :height="280" />
        </template>
        <div v-else class="text-center text-sm text-gray-400 py-10">
          做题记录不足 2 周，暂无法生成进步 / 退步趋势；继续保持练习后即可看到变化曲线。
        </div>
      </div>
    </div>
      </section>
      </div>
    </div>

    <!-- 查看所有知识点弹窗（小弹窗展示完整列表） -->
    <el-dialog v-model="kpAllVisible" title="知识点掌握列表（全部）" width="620px" destroy-on-close>
      <div class="flex items-center justify-between mb-2 text-sm text-gray-500">
        <span>共 {{ (data?.knowledge_points || []).length }} 个知识点</span>
        <span>按掌握率由高到低</span>
      </div>
      <div class="max-h-[60vh] overflow-y-auto pr-1">
        <div
          v-for="kp in dialogPoints"
          :key="kp.id"
          class="flex items-center justify-between py-2.5 px-3 rounded-lg transition-colors hover:bg-blue-50 border-b border-gray-50 last:border-0"
        >
          <div class="flex items-center gap-2 min-w-0 flex-1">
            <span class="inline-block w-2.5 h-2.5 rounded-full shrink-0" :style="{ background: masteryColor(kp.mastery) }" />
            <span class="text-sm text-gray-700 truncate cursor-pointer hover:text-blue-600 transition-colors" @click="goToChat(kp)">{{ kp.label }}</span>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <span v-if="kp.wrong_count" class="text-xs text-red-500">错题 {{ kp.wrong_count }} 道</span>
            <el-tag size="small" :type="masteryTagType(kp.mastery)" effect="plain">{{ masteryLabel(kp.mastery) }}</el-tag>
            <el-button size="small" type="primary" link @click.stop="goToPractice(kp)">练习</el-button>
          </div>
        </div>
        <div v-if="dialogPoints.length === 0" class="text-center text-sm text-gray-400 py-10">暂无知识点记录</div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import StatsCard from '@/components/dashboard/StatsCard.vue'
import BaseChart from '@/components/charts/BaseChart.vue'
import { CircleCheck, EditPen, Warning, Search, Collection, WarningFilled } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { studentApi } from '@/api/student'
import { remediationApi } from '@/api/quiz'
import type { KnowledgePointItem, StudentDashboardData } from '@/types/api'
import type { RemediationOverview } from '@/types/quiz'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const courseId = Number(route.params.id)

// ── 数据状态 ──
const data = ref<StudentDashboardData | null>(null)
const loadError = ref(false)
const loadErrorMessage = ref('')

// ── 补救中心（设计方案 6.3，数据来自 GET /api/student/remediation/overview/{course_id}）──
const remOverview = ref<RemediationOverview | null>(null)
/** 最常见错因（错因分布取第一名） */
const topErrorType = computed(() => remOverview.value?.error_type_distribution?.[0] || null)
/** 0-1 比率转百分比文案 */
function pct(value?: number): string {
  return `${Math.round((value || 0) * 100)}%`
}

// ── ECharts refs ──
const radarRef = ref<HTMLElement | null>(null)
const radarEmpty = ref(false)
const wrongBarRef = ref<HTMLElement | null>(null)
const wrongTrendRef = ref<HTMLElement | null>(null)
const wrongDistributionEmpty = ref(false)
const wrongTrendEmpty = ref(false)

// ── ECharts 实例（复用，避免重复 init 告警；resize 兜底 0 宽高）──
const radarChart = ref<echarts.ECharts | null>(null)
const wrongBarChart = ref<echarts.ECharts | null>(null)
const wrongTrendChart = ref<echarts.ECharts | null>(null)
let radarRetry = 0
let wrongBarRetry = 0
let wrongTrendRetry = 0

// ── 知识点筛选/搜索/排序 ──
const activeFilter = ref<'all' | 'mastered' | 'proficient' | 'learning' | 'weak' | 'unfamiliar' | 'untouched'>('all')
const searchKeyword = ref('')
const sortBy = ref<'name' | 'rate_desc' | 'rate_asc'>('rate_desc')

// 学生端："查看所有知识点"小弹窗
const kpAllVisible = ref(false)

const filterOptions = [
  { label: '全部', value: 'all' as const },
  { label: '精通', value: 'mastered' as const },
  { label: '熟练', value: 'proficient' as const },
  { label: '学习中', value: 'learning' as const },
  { label: '薄弱', value: 'weak' as const },
  { label: '未掌握', value: 'unfamiliar' as const },
  { label: '未学习', value: 'untouched' as const },
]

const filteredPoints = computed(() => {
  const allPoints: KnowledgePointItem[] = data.value?.knowledge_points || []
  let list = allPoints

  // 筛选（V16: 5级阈值）
  if (activeFilter.value === 'mastered') {
    list = list.filter(kp => (kp.mastery ?? 0) >= 85)
  } else if (activeFilter.value === 'proficient') {
    list = list.filter(kp => (kp.mastery ?? 0) >= 70 && (kp.mastery ?? 0) < 85)
  } else if (activeFilter.value === 'learning') {
    list = list.filter(kp => (kp.mastery ?? 0) >= 40 && (kp.mastery ?? 0) < 70)
  } else if (activeFilter.value === 'weak') {
    list = list.filter(kp => (kp.mastery ?? 0) >= 20 && (kp.mastery ?? 0) < 40)
  } else if (activeFilter.value === 'unfamiliar') {
    list = list.filter(kp => (kp.mastery ?? 0) < 20 && kp.mastery !== null)
  } else if (activeFilter.value === 'untouched') {
    list = list.filter(kp => kp.mastery === null)
  }

  // 搜索
  if (searchKeyword.value.trim()) {
    const kw = searchKeyword.value.trim().toLowerCase()
    list = list.filter(kp => kp.label.toLowerCase().includes(kw))
  }

  // 排序
  const sorted = [...list]
  if (sortBy.value === 'name') {
    sorted.sort((a, b) => a.label.localeCompare(b.label, 'zh'))
  } else if (sortBy.value === 'rate_desc') {
    sorted.sort((a, b) => (b.mastery ?? 0) - (a.mastery ?? 0))
  } else if (sortBy.value === 'rate_asc') {
    sorted.sort((a, b) => (a.mastery ?? 0) - (b.mastery ?? 0))
  } else {
    // status: 按掌握率降序
    sorted.sort((a, b) => (b.mastery ?? 0) - (a.mastery ?? 0))
  }
  return sorted
})

// 弹窗中的完整知识点列表（按掌握率由高到低）
const dialogPoints = computed<KnowledgePointItem[]>(() => {
  const all = data.value?.knowledge_points || []
  return [...all].sort((a, b) => (b.mastery ?? 0) - (a.mastery ?? 0))
})

function countByFilter(filter: string): number {
  const allPoints = data.value?.knowledge_points || []
  if (filter === 'all') return allPoints.length
  if (filter === 'mastered') return allPoints.filter(kp => (kp.mastery ?? 0) >= 85).length
  if (filter === 'proficient') return allPoints.filter(kp => (kp.mastery ?? 0) >= 70 && (kp.mastery ?? 0) < 85).length
  if (filter === 'learning') return allPoints.filter(kp => (kp.mastery ?? 0) >= 40 && (kp.mastery ?? 0) < 70).length
  if (filter === 'weak') return allPoints.filter(kp => (kp.mastery ?? 0) >= 20 && (kp.mastery ?? 0) < 40).length
  if (filter === 'unfamiliar') return allPoints.filter(kp => (kp.mastery ?? 0) < 20 && kp.mastery !== null).length
  return allPoints.filter(kp => kp.mastery === null).length
}

// ── 掌握状态辅助：兼容数值掌握率与旧版状态字符串 ──
function normalizedMastery(mastery: number | string | null | undefined): number {
  if (typeof mastery === 'number') return mastery
  return ({ mastered: 100, learning: 60, unfamiliar: 0 } as Record<string, number>)[mastery || ''] ?? 0
}

function masteryColor(mastery: number | string | null | undefined): string {
  const v = normalizedMastery(mastery)
  if (mastery === null || mastery === undefined) return '#9ca3af'
  if (v >= 85) return '#16a34a'
  if (v >= 70) return '#2563eb'
  if (v >= 40) return '#f59e0b'
  if (v >= 20) return '#f97316'
  return '#ef4444'
}

function masteryLabel(mastery: number | string | null | undefined): string {
  const v = normalizedMastery(mastery)
  if (mastery === null || mastery === undefined) return '未学习'
  if (v >= 85) return '精通'
  if (v >= 70) return '熟练'
  if (v >= 40) return '学习中'
  if (v >= 20) return '薄弱'
  return '未掌握'
}

function masteryTagType(mastery: number | null | undefined): 'success' | 'warning' | 'danger' | 'info' | '' {
  const v = mastery ?? 0
  if (mastery === null) return 'info'
  if (v >= 85) return 'success'
  if (v >= 70) return 'info'
  if (v >= 40) return 'warning'
  return 'danger'
}

// ── 掌握率进度条 ──
const masteryProgressColor = computed(() => {
  const rate = data.value?.stats.mastery_rate || 0
  if (rate >= 80) return '#22c55e'
  if (rate >= 60) return '#f59e0b'
  return '#ef4444'
})

const masteryProgressText = computed(() => {
  const rate = data.value?.stats.mastery_rate || 0
  if (rate >= 80) return `掌握率 ${rate}% | 掌握良好，继续保持！`
  if (rate >= 60) return `掌握率 ${rate}% | 还有提升空间`
  return `掌握率 ${rate}% | 需要加强`
})

// ── 学习诊断报告：诊断等级 + 综合结论 ──
const diagnosisLevel = computed(() => {
  const rate = data.value?.stats?.mastery_rate || 0
  if (rate >= 80) return { label: '优秀', color: '#16a34a' }
  if (rate >= 55) return { label: '良好', color: '#f59e0b' }
  return { label: '待提升', color: '#ef4444' }
})

const diagnosisSummary = computed(() => {
  const s = data.value?.stats
  if (!s) return ''
  const rate = s.mastery_rate || 0
  const weak = s.weak_points_total || 0
  const wrong = s.wrong_total || 0
  const parts = [`当前整体掌握率 ${rate}%，共掌握 ${s.mastered_count}/${s.total_knowledge_points} 个知识点。`]
  if (weak > 0) parts.push(`仍有 ${weak} 个薄弱知识点需要重点突破。`)
  if (wrong > 0) parts.push(`错题本中有 ${wrong} 道题待巩固。`)
  else parts.push('错题已全部掌握，保持复习节奏即可。')
  return parts.join('')
})

// ── 导航 ──
function scrollToKnowledgeList() {
  const el = document.getElementById('knowledge-list-anchor')
  if (el) {
    el.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
}

function scrollToWeakPoints() {
  // 先筛选未掌握，再滚动到薄弱知识点区域
  activeFilter.value = 'unfamiliar'
  searchKeyword.value = ''
  nextTick(() => {
    const el = document.getElementById('weak-points-anchor')
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  })
}

function goToChat(kp: KnowledgePointItem) {
  router.push({
    name: 'StudentChat',
    params: { id: courseId },
    query: { topic: kp.label },
  })
}

function goToWeakChat(label: string) {
  router.push({
    name: 'StudentChat',
    params: { id: courseId },
    query: { topic: label },
  })
}

function goToPractice(kp: KnowledgePointItem) {
  router.push({
    name: 'Quiz',
    params: { id: courseId },
    query: { topic: kp.label },
  })
}

function goToWrongBook(nodeId?: string | null) {
  router.push({
    name: 'WrongBook',
    params: { id: courseId },
    query: nodeId ? { node_id: nodeId } : {},
  })
}

/** 查看针对讲解：跳错题本并直接展开该题的「针对讲解」标签（错题本已支持深链参数） */
function goToExplanation(wrongId: number) {
  router.push({
    name: 'WrongBook',
    params: { id: courseId },
    query: { wrong_id: String(wrongId), tab: 'explanation' },
  })
}

/** 开始专项练习：复用做题练习页的知识点筛选参数 */
function goToPracticeByTopic(topic?: string | null) {
  router.push({
    name: 'Quiz',
    params: { id: courseId },
    query: topic ? { topic } : {},
  })
}

/** 开始反向教学：沿用错题本「换我讲给 AI 听」的入口参数约定（node_id + node_name） */
function goToReverseTeaching(nodeId?: string | null, nodeName?: string | null) {
  router.push({
    name: 'ReverseTeaching',
    params: { id: courseId },
    query: nodeId ? { node_id: nodeId, node_name: nodeName || nodeId } : {},
  })
}

/**
 * 跳到知识图谱并定位该节点（复用图谱页既有的 `?node_id=` 定位链路：
 * 展开祖先层级 → 打开右侧知识点详情 → 视口聚焦居中）。
 */
function goToGraph(nodeId?: string | null) {
  router.push({
    name: 'StudentGraph',
    params: { id: courseId },
    query: nodeId ? { node_id: nodeId } : {},
  })
}

/** 补救中心数据（失败静默降级为占位，不影响仪表盘其他模块） */
async function loadRemediationOverview() {
  const userId = authStore.userId
  if (!userId) return
  try {
    const res = await remediationApi.getOverview(courseId, userId)
    remOverview.value = res.data
  } catch (e) {
    console.warn('[仪表盘] 补救中心数据加载失败:', e)
    remOverview.value = null
  }
}
// ── 学情分析左侧目录导航（左侧固定列，点击跳右侧内容；滚动时高亮）──
// note 为条目副标题，count 为右侧角标数字（与教师端「教学决策」导航同一形态）
const studentNavList = computed(() => [
  {
    id: 'sec-overview', label: '学情总览', color: '#2563EB', note: '掌握率与学习概况',
    count: data.value ? `${data.value.stats.mastery_rate}%` : undefined,
  },
  {
    id: 'sec-knowledge', label: '知识掌握', color: '#0ea5e9', note: '各知识模块掌握度',
    count: data.value?.stats.total_knowledge_points,
  },
  {
    id: 'sec-wrong', label: '错题分析', color: '#ef4444', note: '错题分布与趋势',
    count: data.value?.stats.wrong_total,
  },
  {
    id: 'sec-remediation', label: '补救中心', color: '#8b5cf6', note: '今日优先处理清单',
    count: remOverview.value?.priority_items?.length,
  },
  {
    id: 'sec-weak', label: '薄弱与建议', color: '#f59e0b', note: '薄弱知识点与学习建议',
    count: data.value?.stats.weak_points_total,
  },
  {
    id: 'sec-progress', label: '进步趋势', color: '#22c55e', note: '练习正确率变化',
  },
])
const activeStudentSection = ref('sec-overview')
const saContentRef = ref<HTMLElement | null>(null)

// 点击导航后短暂锁定滚动监听：smooth 滚动期间会持续抛出 scroll 事件，
// 若让滚动监听立刻接管，内容较短的「薄弱与建议」会被底部兜底规则抢走高亮
// （表现为"点第 5 项，高亮跳到第 6 项"）。
let navClickLockUntil = 0

function scrollToStudentSection(id: string) {
  activeStudentSection.value = id
  navClickLockUntil = Date.now() + 1000
  nextTick(() => {
    const container = saContentRef.value
    const el = document.getElementById(id)
    if (!container || !el) return
    // 末模块（进步趋势）内容较短，直接滚到内容区最底部，确保完整可见并被高亮
    if (id === studentNavList.value[studentNavList.value.length - 1]?.id) {
      container.scrollTo({ top: container.scrollHeight, behavior: 'smooth' })
      return
    }
    const target =
      el.getBoundingClientRect().top - container.getBoundingClientRect().top + container.scrollTop - 8
    container.scrollTo({ top: Math.max(target, 0), behavior: 'smooth' })
  })
}

function onStudentScroll() {
  const container = saContentRef.value
  if (!container) return
  // 点击导航引发的程序化滚动期间不接管高亮，避免覆盖用户点选的目标项
  if (Date.now() < navClickLockUntil) return
  // 已滚到底部：末模块（进步趋势）内容较短，无法顶到阈值线，直接高亮末项，避免仍停在上一模块
  if (container.scrollTop + container.clientHeight >= container.scrollHeight - 4) {
    activeStudentSection.value = studentNavList.value[studentNavList.value.length - 1]?.id || activeStudentSection.value
    return
  }
  const containerTop = container.getBoundingClientRect().top
  let current = studentNavList.value[0].id
  for (const nav of studentNavList.value) {
    const el = document.getElementById(nav.id)
    if (el && el.getBoundingClientRect().top - containerTop <= 80) current = nav.id
  }
  activeStudentSection.value = current
}

// ── 数据加载 ──
async function loadDashboard() {
  const userId = authStore.userId
  if (!userId) {
    loadError.value = true
    loadErrorMessage.value = '请先登录'
    return
  }

  loadError.value = false
  loadErrorMessage.value = ''

  try {
    const res = await studentApi.getDashboard(userId, courseId)
    data.value = res.data
  } catch (e: any) {
    console.error('[仪表盘] 数据加载失败:', e)
    loadError.value = true
    const status = e?.response?.status
    if (status === 404) {
      loadErrorMessage.value = '暂无学习数据，请先学习课程内容'
    } else {
      loadErrorMessage.value = '数据加载失败，请稍后重试'
    }
    return
  }

  // 延迟渲染图表，不阻塞页面首次渲染（V14优化）
  await nextTick()
  requestAnimationFrame(() => {
    renderRadarChart()
    renderWrongBarChart()
    renderWrongTrendChart()
  })
}

// ── 知识领域掌握度图谱：雷达图（按知识模块展示掌握率）──
function renderRadarChart() {
  const el = radarRef.value
  const chapters = data.value?.chapters || []
  if (!el || chapters.length === 0) {
    radarEmpty.value = !!el && chapters.length === 0
    if (radarChart.value && !radarChart.value.isDisposed()) { radarChart.value.dispose(); radarChart.value = null }
    return
  }
  radarEmpty.value = false
  // 容器尚未布局（宽高为 0）时延迟到下一帧再初始化，规避 ECharts「DOM 宽高为 0」告警并确保正确渲染
  if (el.clientWidth === 0 || el.clientHeight === 0) {
    if (radarRetry < 120) { radarRetry++; requestAnimationFrame(renderRadarChart) }
    return
  }
  radarRetry = 0
  const chart = (radarChart.value && !radarChart.value.isDisposed()) ? radarChart.value : echarts.init(el)
  radarChart.value = chart

  chart.setOption({
    tooltip: {
      trigger: 'item',
      formatter: (p: any) => {
        // 60% 达标线系列不提示
        if (p.data?.name === '60% 达标线') return ''
        const vals: number[] = p.data.value || []
        let html = '<b>各模块掌握率</b><br/>'
        chapters.forEach((c, i) => {
          html += `${c.title}：<b>${vals[i]}%</b>（${masteryLabel(vals[i])}）<br/>`
        })
        return html
      },
    },
    legend: {
      data: ['掌握率'],
      bottom: 0,
      textStyle: { color: '#6b7280', fontSize: 12 },
    },
    radar: {
      indicator: chapters.map(c => ({ name: c.title, max: 100 })),
      radius: '62%',
      center: ['50%', '47%'],
      axisName: { color: '#374151', fontSize: 12 },
      splitNumber: 5,
      splitArea: { areaStyle: { color: ['#fafafe', '#f1f2ff'] } },
      axisLine: { lineStyle: { color: '#e5e7eb' } },
      splitLine: { lineStyle: { color: '#e5e7eb' } },
    },
    series: [
      {
        type: 'radar',
        name: '掌握率',
        data: [{
          value: chapters.map(c => c.mastery_rate),
          name: '掌握率',
          symbol: 'circle',
          symbolSize: 6,
          lineStyle: { color: '#2563EB', width: 2 },
          itemStyle: { color: '#2563EB' },
          areaStyle: { color: 'rgba(37, 99, 235, 0.25)' },
          label: { show: true, position: 'top', formatter: '{c}%', color: '#374151', fontSize: 11 },
        }],
      },
      {
        // 60% 达标参考线（红色虚线多边形）
        type: 'radar',
        name: '60% 达标线',
        silent: true,
        data: [{
          value: chapters.map(() => 60),
          name: '60% 达标线',
          symbol: 'none',
          lineStyle: { color: '#EF4444', type: 'dashed', width: 1 },
          areaStyle: { color: 'transparent' },
          label: { show: false },
        }],
      },
    ],
    animationDuration: 800,
    animationEasing: 'cubicOut',
  }, true)
  chart.resize()
}

// 点击章节标签 → 筛选下方知识点列表（保留原柱状图的交互）
function filterByChapter(title: string) {
  searchKeyword.value = ''
  activeFilter.value = 'all'
  searchKeyword.value = title
  scrollToKnowledgeList()
}

// ── 错题知识点分布柱状图（数据来源：wrong_book）──
function renderWrongBarChart() {
  const distribution = data.value?.wrong_distribution || []
  if (distribution.length === 0) {
    wrongDistributionEmpty.value = true
    return
  }
  wrongDistributionEmpty.value = false

  const el = wrongBarRef.value
  if (!el) return
  // 容器尚未布局（宽高为 0）时延迟到下一帧再初始化，规避 ECharts 告警并确保正确渲染
  if (el.clientWidth === 0 || el.clientHeight === 0) {
    if (wrongBarRetry < 120) { wrongBarRetry++; requestAnimationFrame(renderWrongBarChart) }
    return
  }
  wrongBarRetry = 0
  const chart = (wrongBarChart.value && !wrongBarChart.value.isDisposed()) ? wrongBarChart.value : echarts.init(el)
  wrongBarChart.value = chart

  // 红色渐变：错题越多颜色越深
  const maxCount = Math.max(...distribution.map(d => d.wrong_count), 1)
  const barColors = distribution.map(d => {
    const ratio = d.wrong_count / maxCount
    // 从浅红到深红
    const r = Math.round(220 + (35 * ratio))   // 220 → 255
    const g = Math.round(80 - (40 * ratio))     // 80 → 40
    const b = Math.round(80 - (40 * ratio))     // 80 → 40
    return `rgb(${r}, ${g}, ${b})`
  })

  // 截断过长的标签
  const labels = distribution.map(d => d.label.length > 8 ? d.label.slice(0, 8) + '...' : d.label)

  chart.setOption({
    tooltip: {
      trigger: 'axis',
      formatter: (params: any) => {
        const p = params[0]
        const idx = p.dataIndex
        const item = distribution[idx]
        return `<b>${item.label}</b><br/>错题数：<span style="color:#dc2626">${item.wrong_count}</span> 道`
      },
    },
    grid: {
      left: 46,
      right: '4%',
      bottom: '15%',
      top: '10%',
      containLabel: true,
    },
    xAxis: {
      type: 'category',
      data: labels,
      axisLabel: {
        color: '#6b7280',
        fontSize: 11,
        rotate: distribution.length > 8 ? 30 : 0,
      },
    },
    yAxis: {
      type: 'value',
      name: '错题数',
      nameLocation: 'middle',
      nameRotate: 90,
      nameGap: 20,
      nameTextStyle: { color: '#6b7280', fontSize: 11 },
      minInterval: 1,
      axisLabel: { color: '#6b7280', fontSize: 11 },
      splitLine: { lineStyle: { color: '#f3f4f6' } },
    },
    series: [{
      type: 'bar',
      data: distribution.map((d, i) => ({
        value: d.wrong_count,
        itemStyle: {
          color: barColors[i],
          borderRadius: [4, 4, 0, 0],
        },
      })),
      barMaxWidth: 40,
      emphasis: {
        itemStyle: { shadowBlur: 10, shadowColor: 'rgba(220, 38, 38, 0.3)' },
      },
    }],
  }, true)
  chart.resize()

  // 点击柱状图 → 下方知识点列表搜索该知识点名称
  chart.off('click')
  chart.on('click', (params: any) => {
    const idx = params.dataIndex
    if (idx >= 0 && idx < distribution.length) {
      searchKeyword.value = distribution[idx].label
      activeFilter.value = 'all'
      scrollToKnowledgeList()
    }
  })
}

// ── 错题趋势折线图（数据来源：wrong_book.last_wrong_at）──
function renderWrongTrendChart() {
  const trend = data.value?.wrong_trend || []
  if (trend.length === 0) {
    wrongTrendEmpty.value = true
    return
  }
  wrongTrendEmpty.value = false

  const el = wrongTrendRef.value
  if (!el) return
  // 容器尚未布局（宽高为 0）时延迟到下一帧再初始化，规避 ECharts 告警并确保正确渲染
  if (el.clientWidth === 0 || el.clientHeight === 0) {
    if (wrongTrendRetry < 120) { wrongTrendRetry++; requestAnimationFrame(renderWrongTrendChart) }
    return
  }
  wrongTrendRetry = 0
  const chart = (wrongTrendChart.value && !wrongTrendChart.value.isDisposed()) ? wrongTrendChart.value : echarts.init(el)
  wrongTrendChart.value = chart

  const dates = trend.map(t => t.date.slice(5))  // 只显示 MM-DD
  const counts = trend.map(t => t.count)

  // 计算趋势方向（最后3个点 vs 前3个点）
  let trendHint = ''
  if (counts.length >= 4) {
    const recent3 = counts.slice(-3).reduce((a, b) => a + b, 0) / 3
    const early3 = counts.slice(0, 3).reduce((a, b) => a + b, 0) / 3
    if (recent3 < early3) trendHint = '近期错题呈下降趋势，继续保持！'
    else if (recent3 > early3) trendHint = '近期错题呈上升趋势，需加强复习'
    else trendHint = '错题数量基本持平'
  }

  chart.setOption({
    title: trendHint ? {
      text: trendHint,
      textStyle: { fontSize: 12, color: trendHint.includes('下降') ? '#22c55e' : '#ef4444' },
      right: 10,
      top: 5,
    } : undefined,
    tooltip: {
      trigger: 'axis',
      formatter: (params: any) => {
        const p = params[0]
        const idx = p.dataIndex
        const item = trend[idx]
        return `<b>${item.date}</b><br/>错题数：<span style="color:#dc2626">${item.count}</span> 道`
      },
    },
    grid: {
      left: 46,
      right: '4%',
      bottom: '12%',
      top: trendHint ? '22%' : '8%',
      containLabel: true,
    },
    xAxis: {
      type: 'category',
      data: dates,
      axisLabel: { color: '#6b7280', fontSize: 11 },
      boundaryGap: false,
    },
    yAxis: {
      type: 'value',
      name: '错题数',
      nameLocation: 'middle',
      nameRotate: 90,
      nameGap: 20,
      nameTextStyle: { color: '#6b7280', fontSize: 11 },
      minInterval: 1,
      axisLabel: { color: '#6b7280', fontSize: 11 },
      splitLine: { lineStyle: { color: '#f3f4f6' } },
    },
    series: [{
      type: 'line',
      data: counts,
      smooth: true,
      lineStyle: { color: '#dc2626', width: 2 },
      areaStyle: {
        color: {
          type: 'linear',
          x: 0, y: 0, x2: 0, y2: 1,
          colorStops: [
            { offset: 0, color: 'rgba(220, 38, 38, 0.3)' },
            { offset: 1, color: 'rgba(220, 38, 38, 0.02)' },
          ],
        },
      },
      symbol: 'circle',
      symbolSize: 6,
      itemStyle: { color: '#dc2626' },
    }],
  }, true)
  chart.resize()
}

// ── A档#45：进步/退步分析（基于 weekly_trend 正确率周趋势）──
const progressAnalysis = computed<null | {
  verdictText: string
  verdictClass: string
  summary: string
  option: Record<string, any>
}>(() => {
  const trend = data.value?.weekly_trend || []
  if (trend.length < 2) return null
  const first = trend[0]
  const last = trend[trend.length - 1]
  const delta = Math.round((last.correct_rate - first.correct_rate) * 10) / 10

  const headN = Math.min(3, trend.length)
  const head = trend.slice(0, headN)
  const tail = trend.slice(-headN)
  const headAvg = head.reduce((a, b) => a + b.correct_rate, 0) / head.length
  const tailAvg = tail.reduce((a, b) => a + b.correct_rate, 0) / tail.length
  const dirDelta = Math.round((tailAvg - headAvg) * 10) / 10

  let verdictText = '持平 →'
  let verdictClass = 'bg-gray-100 text-gray-600'
  if (dirDelta >= 3) {
    verdictText = '进步 ↑'
    verdictClass = 'bg-green-100 text-green-700'
  } else if (dirDelta <= -3) {
    verdictText = '退步 ↓'
    verdictClass = 'bg-red-100 text-red-600'
  }

  const summary = `近 ${trend.length} 周做题正确率从 ${first.correct_rate}% 变化到 ${last.correct_rate}%（${delta >= 0 ? '+' : ''}${delta} 个百分点）`

  const option = {
    tooltip: {
      trigger: 'axis',
      formatter: (params: any) => {
        const item = trend[params[0]?.dataIndex]
        return `${item?.week}<br/>正确率：${item?.correct_rate}%（${item?.total}题）`
      },
    },
    grid: { left: 48, right: 20, top: 20, bottom: 40 },
    xAxis: {
      type: 'category',
      data: trend.map(t => t.week),
      boundaryGap: false,
      axisLabel: {
        rotate: trend.length > 6 ? 35 : 0,
        fontSize: 11,
        interval: 0,
        color: '#6b7280',
        formatter: (v: string) => (v && v.indexOf('-') >= 0 ? v.split('-').pop() : v),
      },
    },
    yAxis: { type: 'value', max: 100, axisLabel: { formatter: '{value}%' } },
    series: [{
      type: 'line',
      data: trend.map(t => t.correct_rate),
      smooth: true,
      lineStyle: { color: dirDelta >= 0 ? '#22C55E' : '#EF4444', width: 2 },
      itemStyle: { color: dirDelta >= 0 ? '#22C55E' : '#EF4444' },
      areaStyle: { color: dirDelta >= 0 ? 'rgba(34, 197, 94, 0.12)' : 'rgba(239, 68, 68, 0.1)' },
      markLine: {
        silent: true,
        data: [{ yAxis: 60, lineStyle: { color: '#EF4444', type: 'dashed' }, label: { formatter: '60% 达标线' } }],
      },
    }],
  }
  return { verdictText, verdictClass, summary, option }
})

onMounted(() => {
  loadDashboard()
  // 补救中心与仪表盘主体互不阻塞：独立拉取，失败静默降级为占位
  void loadRemediationOverview()
  window.addEventListener('resize', handleChartResize)
})

onUnmounted(() => {
  window.removeEventListener('resize', handleChartResize)
  radarChart.value?.dispose()
  wrongBarChart.value?.dispose()
  wrongTrendChart.value?.dispose()
})

// 窗口尺寸变化时重绘图表，保证雷达/柱状/折线图不变形
function handleChartResize() {
  radarChart.value?.resize()
  wrongBarChart.value?.resize()
  wrongTrendChart.value?.resize()
}
</script>

<style scoped>
/* 补救中心：今日优先清单 */
.wb-priority-item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid #EEF2F7;
  border-radius: 10px;
  background: #FCFCFE;
  transition: border-color .15s, box-shadow .15s;
}
.wb-priority-item:hover {
  border-color: #DDD6FE;
  box-shadow: 0 2px 10px rgba(139, 92, 246, 0.10);
}
.wb-priority-index {
  flex-shrink: 0;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #EDE9FE;
  color: #6D28D9;
  font-size: 12px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}
.wb-priority-stem {
  font-size: 14px;
  color: #1E293B;
  line-height: 1.6;
  margin: 0 0 4px;
  word-break: break-word;
}
.wb-priority-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  color: #94A3B8;
}
.wb-priority-diag {
  font-size: 12px;
  color: #6D28D9;
  background: #F5F3FF;
  border-radius: 6px;
  padding: 4px 8px;
  margin: 6px 0 0;
  line-height: 1.6;
}
.wb-priority-btn {
  flex-shrink: 0;
  background: #8B5CF6 !important;
  border-color: #8B5CF6 !important;
  color: #fff !important;
  border-radius: 8px !important;
}
/* 操作按钮行：五个入口横向铺在内容下方，窄屏自动换行 */
.wb-priority-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}
.wb-priority-ghost {
  flex-shrink: 0;
  border-color: #DDD6FE !important;
  color: #6D28D9 !important;
  background: #fff !important;
  border-radius: 8px !important;
}
.wb-priority-ghost:hover:not(.is-disabled) {
  background: #F5F3FF !important;
}
/* 学情分析：左侧目录导航（常驻） + 右侧内容区（独立滚动） */
/* 与教师端「教学决策」导航同一套形态：序号徽标 + 标题/副标题 + 右侧计数 */
.sa-layout {
  display: grid;
  grid-template-columns: 196px minmax(0, 1fr);
  /* 显式一行 minmax(0,1fr)：窗口高度不足时行高跟随容器收缩，
     否则隐式 auto 行会被内容撑高、内容区溢出到视口外（小屏上表现为底部被裁） */
  grid-template-rows: minmax(0, 1fr);
  gap: 18px;
  flex: 1 1 auto;
  min-height: 0;
}
.sa-side-nav {
  align-self: start;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 10px 8px;
  background: #fff;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  /* 视口偏矮时导航自身可滚动，不撑破布局 */
  box-sizing: border-box;
  max-height: 100%;
  overflow-y: auto;
}
.sa-nav-title {
  padding: 2px 8px 9px;
  color: #94a3b8;
  font-size: 11px;
  font-weight: 800;
  letter-spacing: .14em;
}
.sa-nav-item {
  display: grid;
  grid-template-columns: 26px minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 9px 8px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  color: #475569;
  text-align: left;
  cursor: pointer;
  transition: .16s ease;
}
.sa-nav-item:hover {
  background: #f8fafc;
  border-color: #e2e8f0;
}
.sa-nav-item.active {
  background: #eef2ff;
  border-color: #c7d2fe;
  color: #3730a3;
  box-shadow: 0 4px 12px rgba(79, 70, 229, .09);
}
.sa-nav-index {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border-radius: 7px;
  background: #f1f5f9;
  color: #64748b;
  font-size: 12px;
  font-weight: 800;
}
.sa-nav-item.active .sa-nav-index {
  /* 背景由内联 nav.color 提供（沿用原彩色圆点的配色语义） */
  color: #fff;
}
.sa-nav-copy {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}
.sa-nav-copy b {
  font-size: 12.5px;
  white-space: nowrap;
}
.sa-nav-copy small {
  color: #94a3b8;
  font-size: 10px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sa-nav-count {
  padding: 1px 6px;
  border-radius: 6px;
  background: #f1f5f9;
  color: #64748b;
  font-size: 11px;
  font-weight: 700;
}
.sa-nav-item.active .sa-nav-count {
  background: #e0e7ff;
  color: #4338ca;
}
.sa-section {
  scroll-margin-top: 8px;
}
/* 窄屏：左侧目录折成顶部横向可滚动条，避免挤压内容 */
@media (max-width: 1080px) {
  .sa-layout {
    grid-template-columns: minmax(0, 1fr);
    /* 单列两行：导航按内容高度(auto)，内容区吃掉剩余高度并滚动 */
    grid-template-rows: auto minmax(0, 1fr);
    gap: 10px;
  }
  .sa-side-nav {
    flex-direction: row;
    overflow-x: auto;
    padding: 8px;
  }
  .sa-nav-title,
  .sa-nav-copy small,
  .sa-nav-count {
    display: none;
  }
  .sa-nav-item {
    width: auto;
    grid-template-columns: 24px auto;
  }
}

/* ── 学习诊断报告 + AI学习建议（可滚动小窗口） ── */
.diag-item { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; }
.diag-num { font-size: 22px; font-weight: 800; line-height: 1; }
.diag-label { font-size: 12px; color: #9ca3af; }
.diag-ai-window { max-height: 440px; overflow-y: auto; padding-right: 4px; }
.diag-divider { border-top: 1px solid #eef2f7; margin: 4px 0 14px; }
</style>



