<template>
  <div class="analytics-page">
    <!-- 加载中 -->
    <div v-if="loading" class="loading-container">
      <el-skeleton :rows="10" animated />
    </div>

    <!-- 加载失败 -->
    <div v-else-if="loadError" class="error-container">
      <el-result icon="error" title="数据加载失败" :sub-title="loadError">
        <template #extra>
          <el-button type="primary" @click="loadAllData">重新加载</el-button>
        </template>
      </el-result>
    </div>

    <!-- 主内容 -->
    <template v-else>
      <div class="page-intro">
        <div>
          <span class="page-kicker">TEACHING ANALYTICS</span>
          <h2>{{ overview?.course_name || '课程' }} 学情概览</h2>
          <p>从班级风险识别到教学行动，所有结论均展示数据覆盖率与计算口径。</p>
        </div>
      </div>

      <!-- V15 P0-3: 冷启动 / 数据不足提示 -->
      <div v-if="overview?.data_sufficient === false" class="bg-amber-50 border border-amber-200 rounded-lg p-4 mb-6 flex items-start gap-3">
        <el-icon :size="20" color="#d97706"><WarningFilled /></el-icon>
        <div class="text-sm text-amber-800">
          <strong>数据积累中</strong> — 当前有效样本 {{ overview?.evidence_students || 0 }}/{{ overview?.total_students }} 人（覆盖率 {{ overview?.data_coverage_rate || 0 }}%）。
          薄弱分析、AI 教学建议等功能将在数据充足后自动开启。
        </div>
      </div>

      <el-tabs v-model="activeTab" class="analytics-tabs" @tab-change="onTabChange">
        <el-tab-pane label="学情概览" name="overview">
      <!-- 概览指标卡片（多卡片网格呈现，替代原单一长条；薄弱知识点 TOP 已移至「知识点掌握」） -->
      <div class="overview-stats">
        <div class="ov-stat-card">
          <span class="ov-stat-label">班级人数</span>
          <span class="ov-stat-value">{{ overview?.total_students || 0 }}<i class="ov-stat-unit">人</i></span>
          <span class="ov-stat-sub">本班选课学生</span>
        </div>
        <div class="ov-stat-card">
          <span class="ov-stat-label">活跃学生</span>
          <span class="ov-stat-value">{{ activeStudentCount }}<i class="ov-stat-unit">人</i></span>
          <span class="ov-stat-sub">近期有作答 / 学习行为</span>
        </div>
        <div class="ov-stat-card">
          <span class="ov-stat-label">平均确认掌握率</span>
          <span class="ov-stat-value accent-green">{{ overview?.avg_mastery_rate || 0 }}<i class="ov-stat-unit">%</i></span>
          <span class="ov-stat-sub">证据覆盖 {{ overview?.data_coverage_rate || 0 }}%</span>
        </div>
        <div class="ov-stat-card">
          <span class="ov-stat-label">累计作答次数</span>
          <span class="ov-stat-value accent-indigo">{{ overview?.total_submissions || 0 }}<i class="ov-stat-unit">次</i></span>
          <span class="ov-stat-sub">全班各题作答累计</span>
        </div>
      </div>

      <!-- 图表区：班级知识点掌握分布 + 班级各知识模块掌握横向柱状图（薄弱 TOP 已移至「知识点掌握」） -->
      <div class="overview-charts">
        <div class="ov-chart-card">
          <h4 class="ov-chart-title">班级知识点掌握分布</h4>
          <p class="ov-chart-note">按「已掌握人次 / 未掌握人次」（学生 × 知识点）统计 · 薄弱知识点详见「知识点掌握」</p>
          <BaseChart v-if="overviewPieOption" :option="overviewPieOption" :height="280" />
          <div v-else class="empty-tip">暂无掌握数据</div>
        </div>
        <div class="ov-chart-card">
          <h4 class="ov-chart-title">班级各知识模块掌握情况</h4>
          <p class="ov-chart-note">按图谱顶层知识模块聚合全班掌握率，横向对比快速发现教学盲区</p>
          <BaseChart v-if="classRadarOption" :option="classRadarOption" :height="280" />
          <div v-else class="empty-tip">暂无章节数据</div>
        </div>
      </div>

      <!-- 班级学业趋势与学情报告（原「趋势与报告」子目录，移至学情概览下方） -->
      <div class="section-card overview-trend">
        <div class="section-header-row trend-header">
          <span class="trend-header-spacer"></span>
          <div class="trend-header-title"><h3 class="section-title">班级学业趋势与学情报告</h3><p class="section-note">全班平均正确率随时间变化；报告按所选周期生成。</p></div>
          <el-select v-model="trendPeriod" size="small" style="width:170px" @change="onTrendPeriodChange">
            <el-option label="按周趋势" value="week" />
            <el-option label="按月趋势" value="month" />
            <el-option label="本学期累计" value="semester" />
          </el-select>
        </div>

        <div class="trend-report-grid">
          <div class="trend-col">
            <h4 class="trend-sub">班级平均正确率趋势</h4>
            <BaseChart v-if="classTrendChartOption" :option="classTrendChartOption" :height="280" />
            <div v-else class="empty-tip">暂无作答趋势数据</div>
          </div>
          <div class="report-col">
            <h4 class="trend-sub">学情报告（{{ reportData?.period_label || '本学期' }}）</h4>
            <div v-if="reportLoading" class="empty-tip">报告生成中…</div>
            <div v-else-if="reportData" class="report-body">
              <div class="report-class-mastery">
                <span class="di-label">班级整体正确率</span>
                <span class="di-value" :style="{ color: masteryColor((reportData.class_mastery || 0) * 100) }">{{ ((reportData.class_mastery || 0) * 100).toFixed(1) }}%</span>
              </div>
              <div v-if="reportData.weak_topics && reportData.weak_topics.length" class="report-weak">
                <span class="report-weak-title">共性薄弱：</span>
                <el-tag v-for="t in reportData.weak_topics" :key="t" type="danger" size="small" style="margin: 2px">{{ t }}</el-tag>
              </div>
              <p class="report-suggestion">{{ reportData.teaching_suggestion }}</p>
            </div>
            <div v-else class="empty-tip">报告暂不可用</div>
          </div>
        </div>
      </div>
      </el-tab-pane>
      <el-tab-pane label="知识点掌握" name="knowledge">
      <div class="section-card">
        <div v-if="knowledgeData.knowledge_points.length === 0" class="empty-tip">
          暂无知识点数据，请先上传课程材料
        </div>
        <div v-else>
          <div class="kp-list-layout">
            <!-- 左50%：知识点掌握总览（筛选器在此列头部内） -->
            <div class="kp-main-col">
              <div class="kp-col-head">
                <div>
                  <h4 class="kp-col-title">知识点掌握总览</h4>
                  <p class="kp-col-note">按全班学生确认掌握率排序展示；未标记学生不计为已掌握。</p>
                </div>
                <el-select v-model="knowledgeOrder" size="small" style="width:150px">
                  <el-option label="按掌握率由高到低" value="rate_desc" />
                  <el-option label="按掌握率由低到高" value="rate_asc" />
                  <el-option label="按知识点名称 A-Z" value="name_asc" />
                </el-select>
              </div>
              <p class="list-sort-hint">排序依据：<b>{{ knowledgeOrderLabel }}</b> · 共 {{ knowledgeData.knowledge_points.length }} 个，可上下滑动查看全部，点击查看知识卡片</p>
              <div class="kp-list-main">
                <div
                  v-for="(kp, idx) in sortedKnowledgePoints"
                  :key="kp.node_id"
                  class="kp-list-row"
                  @click="openNodeDrawer(kp.node_id)"
                  @mouseenter="prefetchNodeSuggestion(kp.node_id)"
                >
                  <span class="kp-rank">{{ idx + 1 }}</span>
                  <span class="kp-name">{{ kp.label }}</span>
                  <div class="kp-bar-wrap">
                    <div class="kp-bar-outer">
                      <div
                        class="kp-bar-inner"
                        :style="{ width: kp.mastery_rate + '%', background: masteryColor(kp.mastery_rate) }"
                      />
                    </div>
                    <span class="kp-rate-text" :style="{ color: masteryColor(kp.mastery_rate) }">
                      {{ kp.mastery_rate }}%
                    </span>
                  </div>
                  <span class="kp-people">{{ kp.mastered_count }}/{{ kp.total_students }}人</span>
                </div>
              </div>
            </div>

            <!-- 右50%：薄弱 TOP 10 榜单 -->
            <div v-if="weakData && weakData.weak_points.length > 0" class="kp-list-side">
              <div class="weak-side-header">
                <span class="weak-side-title" :style="{ color: weakData.class_weak_color_hex }">薄弱 TOP 10 榜</span>
                <span class="weak-level-badge-compact" :style="{ background: weakData.class_weak_color_hex }">
                  {{ weakData.class_weak_color }} {{ weakData.class_weak_level }}
                </span>
              </div>
              <p class="weak-side-note">“班级掌握率”(左列 0–100，越高越好) 与“薄弱分”(本列 0–10，越高越弱) 从做题正确率与未订正错题两个证据刻画同一知识点，二者方向相反、互为印证。</p>
              <div class="weak-side-list">
                <div
                  v-for="(item, idx) in topWeakPoints"
                  :key="item.node_id"
                  class="weak-side-item"
                  @click="openNodeDrawer(item.node_id)"
                >
                  <span class="weak-rank-badge" :class="`rank-${idx + 1}`">{{ idx + 1 }}</span>
                  <span class="weak-side-emoji">{{ item.emoji }}</span>
                  <div class="weak-side-info">
                    <span class="weak-side-label">{{ item.label }}</span>
                    <span class="weak-side-detail">掌握率 {{ item.mastery_rate }}% · 薄弱分 {{ item.avg_weak_score }} · 样本 {{ item.sample_size || 0 }}/{{ item.total_students }}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

      </div>

      </el-tab-pane>
      <el-tab-pane label="学生学情" name="students">
      <div class="section-card">
        <div class="section-header-row">
          <h3 class="section-title">学生掌握情况</h3>
          <div class="student-header-controls">
            <el-input
              v-model="searchKeyword"
              placeholder="搜索学生姓名..."
              clearable
              :prefix-icon="Search"
              size="small"
              class="student-search-compact"
            />
            <el-select v-model="studentOrder" size="small" style="width:160px">
              <el-option label="按掌握度由高到低" value="mastery_desc" />
              <el-option label="按掌握度由低到高" value="mastery_asc" />
              <el-option label="按做题数由多到少" value="submissions_desc" />
              <el-option label="按做题数由少到多" value="submissions_asc" />
              <el-option label="按正确率由高到低" value="correct_desc" />
              <el-option label="按正确率由低到高" value="correct_asc" />
            </el-select>
          </div>
        </div>

        <div v-if="sortedStudents.length === 0" class="empty-tip">
          {{ studentList.students.length === 0 ? '暂无学生加入该课程' : '未找到匹配的学生' }}
        </div>
        <div v-else>
          <!-- 能力分层概览：按掌握率分三档，便于分层教学 -->
          <div class="tier-overview">
            <div class="tier-card tier-high">
              <span class="tier-dot"></span>
              <span class="tier-name">优秀</span>
              <span class="tier-count">{{ tierStats.high.count }} 人</span>
              <span class="tier-avg">平均掌握 {{ tierStats.high.avg }}%</span>
            </div>
            <div class="tier-card tier-mid">
              <span class="tier-dot"></span>
              <span class="tier-name">良好</span>
              <span class="tier-count">{{ tierStats.mid.count }} 人</span>
              <span class="tier-avg">平均掌握 {{ tierStats.mid.avg }}%</span>
            </div>
            <div class="tier-card tier-low">
              <span class="tier-dot"></span>
              <span class="tier-name">待提升</span>
              <span class="tier-count">{{ tierStats.low.count }} 人</span>
              <span class="tier-avg">平均掌握 {{ tierStats.low.avg }}%</span>
            </div>
          </div>
          <p class="list-sort-hint">排序依据：<b>{{ studentOrderLabel }}</b> · 当前展示 {{ stuShownStudents.length }} / {{ studentList.students.length }} 名学生</p>
          <div class="student-grid" :class="{ 'student-grid-all': stuAllVisible }">
            <div
              v-for="stu in stuShownStudents"
              :key="stu.user_id"
              class="student-card"
              @click="openStudentDetail(stu.user_id)"
              @mouseenter="prefetchStudent(stu.user_id)"
            >
              <div class="sc-head">
                <el-avatar :size="36" icon="UserFilled" />
                <span class="sc-name">{{ stu.username }}</span>
                <span class="sc-tier" :class="tierClass(stu.mastery_rate)">{{ tierLabel(stu.mastery_rate) }}</span>
              </div>
              <el-progress
                :percentage="stu.mastery_rate"
                :color="masteryColor(stu.mastery_rate)"
                :stroke-width="8"
                :show-text="false"
                class="sc-bar"
              />
              <div class="sc-meta">
                <span>掌握 <b :style="{ color: masteryColor(stu.mastery_rate) }">{{ stu.mastery_rate }}%</b></span>
                <span class="sc-dot">·</span>
                <span>{{ stu.total_submissions }} 题</span>
                <span class="sc-dot">·</span>
                <span>正确 {{ stu.correct_rate }}%</span>
              </div>
            </div>
          </div>
          <div v-if="studentList.students.length > stuTopN" class="student-list-more">
            <el-button type="primary" link @click="stuAllVisible = !stuAllVisible">
              {{ stuAllVisible ? '收起学生列表 ▴' : `查看所有学生（共 ${studentList.students.length} 人）▾` }}
            </el-button>
          </div>
        </div>
      </div>

      </el-tab-pane>
      <el-tab-pane label="教学决策" name="decisions">
      <div v-if="teachingInsights" class="decision-layout decision-layout-flow">
        <aside class="decision-section-nav" aria-label="教学决策章节导航">
          <div class="decision-nav-title">教学决策</div>
          <button
            v-for="item in decisionNavList"
            :key="item.id"
            type="button"
            class="decision-nav-item"
            :class="{ active: activeDecisionSection === item.id }"
            @click="scrollToDecisionSection(item.id)"
          >
            <span class="decision-nav-index">{{ item.index }}</span>
            <span class="decision-nav-copy"><b>{{ item.label }}</b><small>{{ item.note }}</small></span>
            <span v-if="item.count !== undefined" class="decision-nav-count">{{ item.count }}</span>
          </button>
        </aside>
        <div class="decision-content decision-content-flow">
          <!-- 一、班级共性问题 -->
          <section id="d-common" class="dcard decision-section-first">
            <div class="dcard-head">
              <div class="dcard-head-text">
                <h4>一、班级共性问题</h4>
                <span class="dcard-sub">全班共同出现的薄弱点 · 共 {{ commonProblems.length }} 项 · 点击卡片查看证据与建议</span>
              </div>
            </div>
            <div class="problem-group-title common"><span class="ag-dot"></span>班级共性问题<span class="ag-count">{{ commonProblems.length }} 项</span></div>
            <div v-if="!commonProblems.length" class="empty-tip" style="padding:8px 0 16px">暂无班级共性问题</div>
            <div v-else class="problem-grid problem-grid-common">
              <div v-for="(p, i) in visibleCommonProblems" :key="'cp' + i" class="problem-card problem-card-large" @click="openProblemDetail(p)">
                <div class="pc-body">
                  <div class="pc-title"><span class="pc-idx">{{ i + 1 }}、</span><b>{{ p.knowledge_point || '综合问题' }}</b></div>
                  <div class="pc-desc">{{ p.content }}</div>
                  <div class="pc-evidence">
                    <span v-for="metric in problemEvidenceItems(p)" :key="metric">{{ metric }}</span>
                  </div>
                </div>
                <span class="pc-arrow">↗</span>
              </div>
            </div>
            <div v-if="commonProblems.length > commonPreviewCount" class="problem-expand-row">
              <el-button type="primary" plain @click="toggleCommonProblems">
                {{ commonExpanded ? '收起多余问题 ▲' : `展开其余 ${commonProblems.length - commonPreviewCount} 项 ▼` }}
              </el-button>
              <span v-if="!commonExpanded">首屏只展示优先级最高的 {{ commonPreviewCount }} 项</span>
            </div>
          </section>

          <!-- 二、学生个性问题 -->
          <section id="d-individual" class="dcard">
            <div class="dcard-head">
              <div class="dcard-head-text">
                <h4>二、学生个性问题</h4>
                <span class="dcard-sub">按学生定位个体薄弱点 · 共 {{ individualProblems.length }} 项 · 向下滚动即可连续查看</span>
              </div>
            </div>
            <div class="problem-group-title individual"><span class="ag-dot"></span>学生个性问题<span class="ag-count">{{ individualProblems.length }} 项</span></div>
            <div v-if="!individualProblems.length" class="empty-tip" style="padding:8px 0 16px">暂无学生个性问题</div>
            <div v-else class="problem-grid">
              <div v-for="(p, i) in individualProblems" :key="'ip' + i" class="problem-card" @click="openProblemDetail(p)">
                <div class="pc-body">
                  <div class="pc-title">
                    <span class="pc-idx">{{ i + 1 }}、</span><b>{{ p.student_name || '学生' }}</b>
                    <span class="pc-sep">·</span><b>{{ p.knowledge_point || '综合问题' }}</b>
                  </div>
                  <div class="pc-desc">{{ p.content }}</div>
                  <div class="pc-evidence">
                    <span v-for="metric in problemEvidenceItems(p)" :key="metric">{{ metric }}</span>
                  </div>
                </div>
                <span class="pc-arrow">↗</span>
              </div>
            </div>
          </section>

          <!-- 三、优先教学行动清单 -->
          <section id="d-action" class="dcard">
            <div class="dcard-head">
              <div class="dcard-head-text">
                <h4>三、优先教学行动清单</h4>
                <span class="dcard-sub">按风险优先级排序 · 共性与个性行动分组呈现 · 点击卡片查看完整方案</span>
              </div>
            </div>
            <div v-if="!normalizedActions.length" class="empty-tip" style="padding:12px 0">暂无优先行动</div>
            <div v-else class="action-flow">
              <div class="action-group">
                <div class="action-group-title common"><span class="ag-dot"></span>1、班级共性教学行动<span class="ag-count">{{ commonActions.length }} 项</span></div>
                <div v-if="!commonActions.length" class="empty-tip" style="padding:8px 0 16px">暂无共性问题</div>
                <div v-else class="action-plan-grid">
                  <article v-for="(item, idx) in commonActions" :key="'c' + item.priority" class="decision-card" :class="{ resolved: resolvedActions[item.priority] }" @click="openActionDetail(item)">
                    <div class="decision-head">
                      <span class="dc-idx">{{ idx + 1 }}、</span><strong>{{ item.knowledge_point }}</strong>
                      <el-tag size="small" :type="resolvedActions[item.priority] ? 'success' : 'danger'" style="margin-left:auto">{{ resolvedActions[item.priority] ? '已完成' : '共性' }}</el-tag>
                      <span class="dc-chevron">↗</span>
                    </div>
                    <p class="decision-action decision-action-brief">{{ item.action }}</p>
                    <ul v-if="item.key_points?.length" class="action-card-points">
                      <li v-for="point in item.key_points.slice(0, 2)" :key="point">{{ point }}</li>
                    </ul>
                    <div class="action-card-foot">
                      <span class="acf-meta">{{ item.intensity }} · {{ item.teach_duration }}min · 检测 {{ item.check_question_count }} 题</span>
                      <el-button size="small" plain :type="resolvedActions[item.priority] ? 'success' : 'primary'" @click.stop="toggleResolved(item.priority)">
                        {{ resolvedActions[item.priority] ? '✓ 已完成' : '标记完成' }}
                      </el-button>
                    </div>
                  </article>
                </div>
              </div>
              <div class="action-group">
                <div class="action-group-title individual"><span class="ag-dot"></span>2、学生个性教学行动<span class="ag-count">{{ individualActions.length }} 项</span></div>
                <div v-if="!individualActions.length" class="empty-tip" style="padding:8px 0 16px">暂无个性问题</div>
                <div v-else class="action-plan-grid">
                  <article v-for="(item, idx) in individualActions" :key="'i' + item.priority" class="decision-card" :class="{ resolved: resolvedActions[item.priority] }" @click="openActionDetail(item)">
                    <div class="decision-head">
                      <span class="dc-idx">{{ idx + 1 }}、</span><strong>{{ item.knowledge_point }}</strong>
                      <el-tag size="small" :type="resolvedActions[item.priority] ? 'success' : 'info'" style="margin-left:auto">{{ resolvedActions[item.priority] ? '已完成' : '个性' }}</el-tag>
                      <span class="dc-chevron">↗</span>
                    </div>
                    <p class="decision-action decision-action-brief">{{ item.action }}</p>
                    <div v-if="item.student_list?.length" class="action-card-students">重点学生：{{ item.student_list.slice(0, 4).join('、') }}</div>
                    <ul v-if="item.key_points?.length" class="action-card-points">
                      <li v-for="point in item.key_points.slice(0, 2)" :key="point">{{ point }}</li>
                    </ul>
                    <div class="action-card-foot">
                      <span class="acf-meta">{{ item.intensity }} · {{ item.teach_duration }}min · 检测 {{ item.check_question_count }} 题</span>
                      <el-button size="small" plain :type="resolvedActions[item.priority] ? 'success' : 'primary'" @click.stop="toggleResolved(item.priority)">
                        {{ resolvedActions[item.priority] ? '✓ 已完成' : '标记完成' }}
                      </el-button>
                    </div>
                  </article>
                </div>
              </div>
            </div>
          </section>

          <!-- 四、AI 备课建议：Word 式完整教案预览 -->
          <section id="d-ai" class="dcard lesson-card">
            <div class="dcard-head">
              <div class="dcard-head-text">
                <h4>四、AI 备课建议</h4>
                <span class="dcard-sub">根据当前学情自动整理为可直接授课、可导出的详细教案</span>
              </div>
              <el-tag v-if="teachingInsights._fallback" type="warning" size="small" style="margin-left:auto">离线模式</el-tag>
            </div>

            <article class="lesson-document">
              <header class="lesson-doc-cover">
                <div class="lesson-doc-kicker">TEACHING PLAN</div>
                <h3>{{ detailedLessonPlan.title }}</h3>
                <p>{{ detailedLessonPlan.topic }}</p>
              </header>

              <table class="lesson-meta-table">
                <tbody>
                  <tr><th>课型</th><td>薄弱知识点专题复习课</td><th>建议课时</th><td>{{ detailedLessonPlan.duration }} 分钟</td></tr>
                  <tr><th>授课对象</th><td>当前班级（{{ teachingInsights.data_quality?.total_students || 0 }} 人）</td><th>数据依据</th><td>{{ teachingInsights.data_quality?.evidence_students || 0 }} 人有效学习证据</td></tr>
                  <tr><th>重点知识</th><td colspan="3">{{ detailedLessonPlan.topic }}</td></tr>
                </tbody>
              </table>

              <section class="lesson-doc-section">
                <h5>一、学情诊断与备课依据</h5>
                <div class="lesson-metrics">
                  <div><b>{{ teachingInsights.class_avg_weak_score }}</b><span>班级平均薄弱分</span></div>
                  <div><b>{{ teachingInsights.data_quality?.coverage_rate || 0 }}%</b><span>证据覆盖率</span></div>
                  <div><b>{{ teachingInsights.most_wrong || '—' }}</b><span>错题最集中</span></div>
                  <div><b>{{ teachingInsights.most_unmastered || '—' }}</b><span>未掌握最多</span></div>
                </div>
                <p class="lesson-doc-note">本教案由当前班级的掌握状态、错题记录、薄弱分和覆盖率生成。课堂实施时应结合学生现场作答结果调整讲解时长。</p>
              </section>

              <section class="lesson-doc-section">
                <h5>二、班级共性与学生个性诊断</h5>
                <div class="lesson-problem-diagnosis">
                  <div class="lesson-problem-column common">
                    <div class="lesson-problem-column-head"><b>班级共性问题</b><span>{{ commonProblems.length }} 项</span></div>
                    <ol><li v-for="p in commonProblems.slice(0, 4)" :key="p.knowledge_point"><strong>{{ p.knowledge_point }}</strong><span>{{ p.phenomenon || p.content }}</span></li></ol>
                  </div>
                  <div class="lesson-problem-column individual">
                    <div class="lesson-problem-column-head"><b>学生个性问题</b><span>{{ individualProblems.length }} 项</span></div>
                    <ol><li v-for="p in individualProblems.slice(0, 4)" :key="`${p.student_name}-${p.knowledge_point}`"><strong>{{ p.student_name }} · {{ p.knowledge_point }}</strong><span>{{ p.phenomenon || p.content }}</span></li></ol>
                  </div>
                </div>
              </section>

              <section class="lesson-doc-section">
                <h5>三、教学目标</h5>
                <div class="lesson-objectives">
                  <div v-for="obj in detailedLessonPlan.objectives" :key="obj.label" class="lesson-objective-item">
                    <b>{{ obj.label }}</b><span>{{ obj.content }}</span>
                  </div>
                </div>
              </section>

              <div class="lesson-expand-row">
                <el-button type="primary" plain @click="lessonExpanded = !lessonExpanded">
                  {{ lessonExpanded ? '收起完整教案 ▲' : '展开完整教案 ▼' }}
                </el-button>
                <span>{{ lessonExpanded ? '已展示全部教学流程、分层任务和 AI 建议' : '当前先展示学情依据与教学目标' }}</span>
              </div>

              <div v-show="lessonExpanded" class="lesson-expanded-content">

              <section class="lesson-doc-section lesson-two-col">
                <div><h5>四、教学重点</h5><ol><li v-for="item in detailedLessonPlan.key_points" :key="item">{{ item }}</li></ol></div>
                <div><h5>五、教学难点</h5><ol><li v-for="item in detailedLessonPlan.difficult_points" :key="item">{{ item }}</li></ol></div>
              </section>

              <section class="lesson-doc-section">
                <h5>六、教学过程与时间安排</h5>
                <div class="lesson-table-wrap">
                  <table class="lesson-flow-table">
                    <thead><tr><th>环节</th><th>时间</th><th>教师活动</th><th>学生活动</th><th>检测与评价</th></tr></thead>
                    <tbody>
                      <tr v-for="row in detailedLessonPlan.flow" :key="row.phase">
                        <td><b>{{ row.phase }}</b></td><td>{{ row.minutes }} 分钟</td><td>{{ row.teacher_activity }}</td><td>{{ row.student_activity }}</td><td>{{ row.assessment }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </section>

              <section class="lesson-doc-section">
                <h5>七、重点知识点讲解设计</h5>
                <div v-for="(action, i) in normalizedActions" :key="action.priority" class="lesson-topic-block">
                  <div class="lesson-topic-title"><span>{{ i + 1 }}</span><b>{{ action.knowledge_point }}</b><em>{{ action.scope_tag }} · {{ action.intensity }}</em></div>
                  <p><strong>教学依据：</strong>{{ action.evidence }}</p>
                  <p><strong>讲解焦点：</strong>{{ action.focus || action.action }}</p>
                  <div class="lesson-topic-columns">
                    <div><strong>讲解要点</strong><ol><li v-for="x in action.key_points || []" :key="x">{{ x }}</li></ol></div>
                    <div><strong>典型错误</strong><ol><li v-for="x in action.common_errors || []" :key="x">{{ x }}</li></ol></div>
                  </div>
                  <p><strong>实施步骤：</strong>{{ (action.steps || []).join('；') || action.action }}</p>
                  <p v-if="action.student_list?.length"><strong>重点关注：</strong>{{ action.student_list.join('、') }}</p>
                  <p><strong>即时检测：</strong>{{ action.check_plan || action.success_metric }}</p>
                </div>
              </section>

              <section class="lesson-doc-section">
                <h5>八、分层任务、课堂检测与课后跟踪</h5>
                <div class="lesson-three-col">
                  <div v-for="group in detailedLessonPlan.differentiated_tasks" :key="group.level" class="lesson-task-box">
                    <b>{{ group.level }}</b><p>{{ group.goal }}</p><ul><li v-for="task in group.tasks" :key="task">{{ task }}</li></ul>
                  </div>
                </div>
                <div class="lesson-follow-grid">
                  <div><strong>课堂检测</strong><ul><li v-for="x in detailedLessonPlan.assessment" :key="x">{{ x }}</li></ul></div>
                  <div><strong>课后跟踪</strong><ul><li v-for="x in detailedLessonPlan.follow_up" :key="x">{{ x }}</li></ul></div>
                </div>
              </section>

              <section class="lesson-doc-section">
                <h5>九、AI 补充备课建议</h5>
                <div v-for="(sec, i) in adviceSections" :key="i" class="advice-sec lesson-advice-sec">
                  <div v-if="sec.title" class="advice-sec-title">{{ sec.title }}</div>
                  <p class="advice-sec-body">{{ sec.body }}</p>
                </div>
              </section>
              </div>

              <footer class="lesson-doc-footer">
                <span>生成时间：{{ lessonGeneratedAt }}</span>
                <span>请结合课堂观察与教师专业判断复核</span>
              </footer>
            </article>

            <div class="decision-export-bar lesson-export-bar">
              <el-button type="primary" :loading="exporting" @click="onExportReport('docx')">导出详细 Word 教案</el-button>
              <el-button :loading="exporting" @click="onExportReport('pptx')">导出教学 PPT</el-button>
              <el-button :loading="exporting" @click="onCopyMarkdown">复制 Markdown</el-button>
            </div>
          </section>
        </div>
      </div>
      </el-tab-pane>
      <!-- 班级问题详情弹窗 -->
      <el-dialog
        v-model="problemDialogVisible"
        class="problem-detail-dialog"
        :title="selectedProblem?.type === 'common_problem' ? '班级共性问题详情' : '学生个性问题详情'"
        width="880px"
        align-center
        destroy-on-close
      >
        <div v-if="selectedProblem" class="problem-dialog-body">
          <div class="pdg-head">
            <el-tag size="small" :type="selectedProblem.type === 'common_problem' ? 'danger' : 'info'">
              {{ selectedProblem.type === 'common_problem' ? '班级共性问题' : '学生个性问题' }}
            </el-tag>
            <el-tag
              size="small"
              effect="plain"
              :type="selectedProblem.severity === 'high' ? 'danger' : selectedProblem.severity === 'medium' ? 'warning' : 'info'"
            >
              {{ selectedProblem.severity === 'high' ? '高风险' : selectedProblem.severity === 'medium' ? '中风险' : '低风险' }}
            </el-tag>
            <span v-if="selectedProblem.error_type" class="pdg-errtype">推断错因：{{ selectedProblem.error_type }}</span>
          </div>

          <!-- 关键指标 -->
          <div class="pdg-meta">
            <div class="pdg-meta-item">
              <span class="pdg-meta-label">知识点</span>
              <span class="pdg-meta-value pdg-em">{{ selectedProblem.knowledge_point || '—' }}</span>
            </div>
            <div v-if="selectedProblem.student_name" class="pdg-meta-item">
              <span class="pdg-meta-label">涉及学生</span>
              <span class="pdg-meta-value">{{ selectedProblem.student_name }}</span>
            </div>
            <div v-if="selectedProblem.wrong_stu_count != null" class="pdg-meta-item">
              <span class="pdg-meta-label">错题人数</span>
              <span class="pdg-meta-value pdg-danger">{{ selectedProblem.wrong_stu_count }} 人（{{ selectedProblem.wrong_ratio }}%）</span>
            </div>
            <div v-if="selectedProblem.total_wrong != null" class="pdg-meta-item">
              <span class="pdg-meta-label">累计错题</span>
              <span class="pdg-meta-value">{{ selectedProblem.total_wrong }} 次</span>
            </div>
            <div v-if="selectedProblem.unfamiliar_count" class="pdg-meta-item">
              <span class="pdg-meta-label">未掌握标记</span>
              <span class="pdg-meta-value">{{ selectedProblem.unfamiliar_count }} 人</span>
            </div>
            <div v-if="selectedProblem.weak_score != null" class="pdg-meta-item">
              <span class="pdg-meta-label">个人薄弱分</span>
              <span class="pdg-meta-value pdg-danger">{{ selectedProblem.weak_score }}/10</span>
            </div>
            <div v-if="selectedProblem.class_avg_weak_score != null" class="pdg-meta-item">
              <span class="pdg-meta-label">班级平均薄弱分</span>
              <span class="pdg-meta-value">{{ selectedProblem.class_avg_weak_score }}/10</span>
            </div>
            <div v-if="selectedProblem.avg_weak_score != null" class="pdg-meta-item">
              <span class="pdg-meta-label">知识点平均薄弱分</span>
              <span class="pdg-meta-value">{{ selectedProblem.avg_weak_score }}/10</span>
            </div>
          </div>

          <div class="pdg-block">
            <div class="pdg-label">一、现象</div>
            <p class="pdg-text">{{ selectedProblem.phenomenon || selectedProblem.content }}</p>
          </div>
          <div class="pdg-block">
            <div class="pdg-label">二、原因分析</div>
            <p class="pdg-text">{{ selectedProblem.reason || '暂无原因分析数据。' }}</p>
          </div>
          <div class="pdg-block">
            <div class="pdg-label">三、建议措施</div>
            <p class="pdg-text pdg-tip">
              {{ selectedProblem.suggestion || (selectedProblem.type === 'common_problem'
                ? '该问题涉及多数学生，建议课堂集中讲解并配套专项练习，讲解后安排检测验证效果。'
                : '该问题集中在个别学生，建议课后单独辅导并布置针对性练习，关注其后续掌握情况。') }}
            </p>
          </div>
          <div class="pdg-block pdg-checklist">
            <div class="pdg-label">四、对应教学清单</div>
            <template v-if="selectedProblemAction">
              <p class="pdg-text pdg-action-title">{{ selectedProblemAction.action }}</p>
              <div class="pdg-plan-grid">
                <div>
                  <b>讲解要点</b>
                  <ol><li v-for="item in selectedProblemAction.key_points || []" :key="item">{{ item }}</li></ol>
                </div>
                <div>
                  <b>实施步骤</b>
                  <ol><li v-for="item in selectedProblemAction.steps || []" :key="item">{{ item }}</li></ol>
                </div>
              </div>
              <p class="pdg-text"><strong>即时检测：</strong>{{ selectedProblemAction.check_plan || selectedProblemAction.success_metric }}</p>
              <p class="pdg-text"><strong>验收标准：</strong>{{ selectedProblemAction.success_metric }}</p>
            </template>
            <p v-else class="pdg-text pdg-tip">{{ selectedProblem?.suggestion || '先集中讲解核心概念，再用典型题检测，并根据结果安排二次辅导。' }}</p>
          </div>
        </div>
      </el-dialog>
      <!-- 教学行动详情弹窗 -->
      <el-dialog
        v-model="actionDialogVisible"
        class="action-detail-dialog"
        :title="`教学行动详情 — ${selectedAction?.knowledge_point || ''}`"
        width="920px"
        align-center
        destroy-on-close
      >
        <div v-if="selectedAction" class="action-dialog-body">
          <div class="adg-scope-row">
            <el-tag size="small" :type="selectedAction.scope_tag === '共性' ? 'danger' : 'info'">{{ selectedAction.scope_tag }}</el-tag>
            <span class="adg-priority">优先级 P{{ selectedAction.priority }}</span>
            <el-tag v-if="selectedAction.focus" size="small" effect="plain">讲解焦点：{{ selectedAction.focus }}</el-tag>
            <el-tag v-if="resolvedActions[selectedAction.priority]" size="small" type="success">已解决</el-tag>
          </div>
          <div class="adg-tags">
            <el-tag size="small" effect="plain">强度：{{ selectedAction.intensity }}</el-tag>
            <el-tag size="small" effect="plain">时长 {{ selectedAction.teach_duration }}min</el-tag>
            <el-tag size="small" effect="plain">案例 {{ selectedAction.case_difficulty }}</el-tag>
            <el-tag size="small" effect="plain">检测 {{ selectedAction.check_question_count }}题</el-tag>
            <el-tag size="small" type="warning" effect="plain">错因 {{ selectedAction.error_type }}</el-tag>
          </div>

          <div class="adg-block">
            <div class="adg-label">一、教学依据</div>
            <p class="adg-text">{{ selectedAction.evidence }}</p>
          </div>
          <div class="adg-block">
            <div class="adg-label">二、行动方案</div>
            <p class="adg-text adg-action">{{ selectedAction.action }}</p>
          </div>
          <div v-if="selectedAction.background" class="adg-block">
            <div class="adg-label">三、问题背景</div>
            <p class="adg-text">{{ selectedAction.background }}</p>
          </div>
          <div v-if="selectedAction.key_points?.length" class="adg-block">
            <div class="adg-label">四、讲解要点</div>
            <ol class="adg-list adg-list-order">
              <li v-for="(p, i) in selectedAction.key_points" :key="i">{{ p }}</li>
            </ol>
          </div>
          <div v-if="selectedAction.common_errors?.length" class="adg-block">
            <div class="adg-label">五、典型错误表现</div>
            <ol class="adg-list adg-list-order adg-list-warn">
              <li v-for="(p, i) in selectedAction.common_errors" :key="i">{{ p }}</li>
            </ol>
          </div>
          <div v-if="selectedAction.steps?.length" class="adg-block">
            <div class="adg-label">六、实施步骤</div>
            <ol class="adg-list adg-list-order">
              <li v-for="(p, i) in selectedAction.steps" :key="i">{{ p }}</li>
            </ol>
          </div>
          <div v-if="selectedAction.layered_tasks?.length" class="adg-block">
            <div class="adg-label">七、分层任务</div>
            <ol class="adg-list adg-list-order">
              <li v-for="(p, i) in selectedAction.layered_tasks" :key="i">{{ p }}</li>
            </ol>
          </div>
          <div v-if="selectedAction.check_plan" class="adg-block">
            <div class="adg-label">八、检测方案</div>
            <p class="adg-text">{{ selectedAction.check_plan }}</p>
          </div>
          <div class="adg-block">
            <div class="adg-label">九、验收标准</div>
            <p class="adg-text adg-action">{{ selectedAction.success_metric }}</p>
          </div>
          <div v-if="selectedAction.follow_up" class="adg-block">
            <div class="adg-label">十、效果跟踪</div>
            <p class="adg-text">{{ selectedAction.follow_up }}</p>
          </div>
          <div v-if="selectedAction.student_list?.length" class="adg-block">
            <div class="adg-label">涉及学生（{{ selectedAction.student_list.length }} 人）</div>
            <div class="stu-tags">
              <el-tag v-for="s in selectedAction.student_list" :key="s" size="small" type="info" effect="plain">{{ s }}</el-tag>
            </div>
          </div>
          <div class="adg-block">
            <div class="adg-label">置信度</div>
            <p class="adg-text">{{ selectedAction.confidence }}</p>
          </div>
          <div class="adg-footer">
            <el-button
              size="small"
              plain
              :type="resolvedActions[selectedAction.priority] ? 'success' : 'primary'"
              @click="toggleResolved(selectedAction.priority)"
            >
              {{ resolvedActions[selectedAction.priority] ? '✓ 已完成' : '标记完成' }}
            </el-button>
          </div>
        </div>
      </el-dialog>
      <el-tab-pane label="AI 学情问答" name="ai">
        <div class="ai-qa-panel">
          <!-- 左侧：问答记录 -->
          <aside class="ai-qa-side">
            <div class="ai-qa-side-head">
              <div class="ai-qa-side-title">
                <span class="ai-qa-side-ico">✦</span>
                <span>问答记录</span>
                <span v-if="aiHistory.length" class="ai-history-count">{{ aiHistory.length }}</span>
              </div>
              <el-button size="small" type="primary" plain round class="ai-new-btn" @click="startNewChat">
                <span class="ai-new-plus">＋</span> 新对话
              </el-button>
            </div>
            <div class="ai-qa-history-list">
              <div v-if="aiHistory.length === 0" class="ai-history-empty">
                <span class="ai-empty-ico">✦</span>
                <p>暂无问答记录</p>
                <small>开始第一次提问吧</small>
              </div>
              <div
                v-for="conv in aiHistory"
                :key="conv.id"
                class="ai-history-item"
                :class="{ active: conv.id === activeConvId }"
                @click="restoreConversation(conv.id)"
              >
                <span class="ai-history-q">{{ conv.question }}</span>
                <span class="ai-history-time">{{ conv.time }}</span>
              </div>
            </div>
          </aside>

          <!-- 右侧：对话区 -->
          <div class="ai-qa-main">
            <!-- 顶部栏：助手信息 + 重新回答 / 清空对话 -->
            <div class="ai-qa-topbar">
              <div class="ai-qa-bot">
                <span class="bot-avatar">AI</span>
                <div class="bot-info">
                  <span class="bot-name">AI 学情问答助手</span>
                  <span class="bot-status"><i class="status-dot"></i>在线 · 基于本班实时数据</span>
                </div>
              </div>
              <div class="ai-topbar-actions">
                <el-button size="small" plain :disabled="aiSending || !hasAiAnswer" @click="retryLastQuestion">
                  重新回答
                </el-button>
                <el-button size="small" plain :disabled="!aiMessages.length" @click="clearConversation">
                  清空对话
                </el-button>
              </div>
            </div>

            <div class="ai-qa-messages" ref="aiMsgRef">
              <!-- 空状态：欢迎 + 热门提问模板 -->
              <div v-if="aiMessages.length === 0" class="ai-qa-welcome">
                <span class="welcome-badge">AI</span>
                <h4>你好，我是 <em>AI 学情问答助手</em></h4>
                <p>回答严格基于本课程实时统计数据 · 点击下方问题即可填入输入框</p>
                <div class="ai-suggest">
                  <button
                    v-for="(q, i) in suggestedQuestions"
                    :key="q"
                    class="ai-suggest-item"
                    @click="fillQuestion(q)"
                  >
                    <span class="ai-suggest-idx">{{ i + 1 }}</span>
                    <span class="ai-suggest-text">{{ q }}</span>
                    <span class="suggest-arrow">→</span>
                  </button>
                </div>
              </div>

              <!-- 对话气泡 -->
              <div v-for="(m, idx) in aiMessages" :key="idx" class="ai-msg" :class="m.role">
                <div class="ai-msg-avatar">{{ m.role === 'user' ? '我' : 'AI' }}</div>
                <div class="ai-msg-col">
                  <div class="ai-msg-name">
                    {{ m.role === 'user' ? '我' : 'AI 学情问答助手' }}
                    <span v-if="m.time" class="ai-msg-time">{{ m.time }}</span>
                  </div>

                  <!-- 用户消息 -->
                  <div v-if="m.role === 'user'" class="ai-msg-body">{{ m.content }}</div>

                  <!-- AI 消息：分段展示 + 关键词高亮 -->
                  <div v-else class="ai-msg-body">
                    <div
                      v-for="(seg, si) in aiSegments(m, idx)"
                      :key="si"
                      class="ai-seg"
                      :class="{ 'ai-seg-first': si === 0 }"
                    >
                      <div v-if="seg.title" class="ai-seg-title">{{ seg.title }}</div>
                      <p v-if="seg.text" class="ai-seg-text" v-html="highlightTerms(seg.text)"></p>
                    </div>
                    <span v-if="isTypingMsg(idx)" class="ai-caret"></span>
                  </div>

                  <!-- 数据依据 -->
                  <div v-if="m.role === 'ai' && m.evidence && m.evidence.length" class="ai-msg-evidence">
                    <span class="ev-title">数据依据</span>
                    <div class="ev-tags">
                      <span v-for="ev in m.evidence" :key="ev" class="ai-ev">{{ ev }}</span>
                    </div>
                  </div>

                  <!-- AI 消息操作（hover 显示） -->
                  <div v-if="m.role === 'ai'" class="ai-msg-actions">
                    <button class="ai-msg-act" @click="copyAnswer(m.content)">复制</button>
                    <button class="ai-msg-act" @click="retryAnswer(idx)">重新回答</button>
                  </div>

                  <!-- 继续追问 -->
                  <div
                    v-if="m.role === 'ai' && m.suggestions && m.suggestions.length && isLastAi(idx)"
                    class="ai-followup"
                  >
                    <span
                      v-for="sq in m.suggestions"
                      :key="sq"
                      class="ai-followup-chip"
                      @click="askQuestion(sq)"
                    >{{ sq }}</span>
                  </div>
                </div>
              </div>

              <!-- 加载状态：动画 + 文字提示 -->
              <div v-if="aiSending" class="ai-msg ai">
                <div class="ai-msg-avatar">AI</div>
                <div class="ai-msg-col">
                  <div class="ai-msg-name">AI 学情问答助手</div>
                  <div class="ai-msg-body typing"><i></i><i></i><i></i></div>
                  <div class="ai-typing-hint">AI 正在结合学情为你解答…</div>
                </div>
              </div>
            </div>

            <!-- 底部输入区 -->
            <div class="ai-qa-input">
              <div class="ai-input-box">
                <el-input
                  ref="aiInputRef"
                  v-model="aiInput"
                  type="textarea"
                  :rows="2"
                  resize="none"
                  placeholder="输入关于本班学情的问题，例如：哪些知识点需要优先重讲？"
                  @keydown.enter.exact.prevent="sendQuestion()"
                />
                <div class="ai-input-foot">
                  <span class="ai-input-hint">Enter 发送 · Shift + Enter 换行 · 回答基于本班实时数据</span>
                  <el-button
                    type="primary"
                    circle
                    class="ai-send-btn"
                    :loading="aiSending"
                    :disabled="!aiInput.trim() || aiSending"
                    @click="sendQuestion()"
                  >
                    <span v-if="!aiSending" class="send-arrow">↑</span>
                  </el-button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </el-tab-pane>
      </el-tabs>

      <!-- ========== 学生详情弹窗 ========== -->
      <el-dialog
        v-model="showStudentDetail"
        class="student-detail-dialog"
        :title="`学生详情 — ${studentDetail?.student_info?.username || ''}`"
        width="min(1440px, 95vw)"
        align-center
        destroy-on-close
      >
        <div v-if="studentDetailLoading" class="dialog-loading">
          <el-skeleton :rows="6" animated />
        </div>
        <div v-else-if="studentDetail" class="student-detail-content">
          <div class="detail-nav-vertical">
            <button
              v-for="nav in detailNavList"
              :key="nav.id"
              class="detail-nav-item"
              :class="{ active: activeDetailSection === nav.id }"
              @click="scrollToDetailSection(nav.id)"
            ><span class="detail-nav-icon">{{ nav.icon }}</span>{{ nav.label }}</button>
          </div>
          <div class="detail-body" ref="detailBodyRef" @scroll="onDetailScroll">
          <div v-if="studentDetail && studentDetail.data_sufficient === false" class="detail-insufficient">
            ⚠ 该学生当前学习记录较少，以下各项均为真实统计（样本有限），仅供参考。
          </div>
          <div class="detail-info-row" id="sec-overview">
            <div class="detail-info-item">
              <span class="di-label">掌握率</span>
              <span class="di-value text-green-600">{{ studentDetail.student_info.mastery_rate }}%</span>
            </div>
            <div class="detail-info-item">
              <span class="di-label">做题数</span>
              <span class="di-value text-blue-600">{{ studentDetail.student_info.total_submissions }}</span>
            </div>
            <div class="detail-info-item">
              <span class="di-label">正确率</span>
              <span class="di-value text-orange-600">{{ studentDetail.student_info.correct_rate }}%</span>
            </div>
            <div class="detail-info-item">
              <span class="di-label">错题数</span>
              <span class="di-value text-red-500">{{ studentDetail.student_info.wrong_total || 0 }}</span>
            </div>
          </div>

          <div class="detail-section" id="sec-chapter">
            <h4>各知识模块掌握度</h4>
            <BaseChart v-if="chapterChartOption" :option="chapterChartOption" :height="300" />
            <div v-else class="empty-tip">暂无知识模块掌握度数据</div>
          </div>

          <div class="detail-section" id="sec-compare">
            <h4>个体 vs 班级对比</h4>
            <div class="compare-summary">
              <div class="compare-item">
                <span class="di-label">整体掌握率</span>
                <span class="di-value" :style="{ color: masteryColor(studentDetail.student_info.mastery_rate) }">{{ studentDetail.student_info.mastery_rate }}%</span>
                <span class="compare-vs">班级 {{ studentDetail.class_avg?.mastery_rate ?? 0 }}%</span>
              </div>
              <div class="compare-item">
                <span class="di-label">做题正确率</span>
                <span class="di-value" :style="{ color: masteryColor(studentDetail.student_info.correct_rate) }">{{ studentDetail.student_info.correct_rate }}%</span>
                <span class="compare-vs">班级 {{ studentDetail.class_avg?.correct_rate ?? 0 }}%</span>
              </div>
            </div>
            <BaseChart v-if="compareChapterOption" :option="compareChapterOption" :height="320" class="detail-chart" />
            <div v-else class="empty-tip">暂无班级对照数据</div>
          </div>

          <div class="detail-section" id="sec-trend">
            <h4>正确率趋势（按周）</h4>
            <BaseChart v-if="trendChartOption" :option="trendChartOption" :height="260" />
            <div v-else class="empty-tip">暂无做题记录</div>
          </div>

          <div class="detail-section" id="sec-weak">
            <h4>薄弱知识点</h4>
            <div v-if="studentDetail.weak_points.length > 0" class="detail-weak-list">
              <el-tag
                v-for="wp in studentDetail.weak_points"
                :key="wp.node_id"
                type="danger"
                size="default"
                style="margin: 4px"
              >
                {{ wp.label }}（{{ wp.mastery_rate }}%）
              </el-tag>
            </div>
            <div v-else class="empty-tip">该学生无明显薄弱知识点</div>
          </div>

          <div class="detail-section" id="sec-wrong">
            <h4>高频错题（{{ (studentDetail.wrong_questions || []).length }}）</h4>
            <div v-if="(studentDetail.wrong_questions || []).length > 0" class="detail-wrong-list">
              <div
                v-for="(wq, idx) in (studentDetail.wrong_questions || [])"
                :key="wq.question_id"
                class="detail-wrong-item"
              >
                <div class="wq-head">
                  <span class="wq-idx">{{ idx + 1 }}、</span>
                  <b class="wq-node">{{ wq.node_label || '未关联知识点' }}</b>
                  <el-tag size="small" :type="wq.is_redo_correct ? 'success' : 'danger'">
                    {{ wq.is_redo_correct ? '已重做正确' : '仍薄弱' }}
                  </el-tag>
                  <span class="wq-count">错 {{ wq.wrong_count }} 次</span>
                  <el-button
                    link
                    size="small"
                    type="primary"
                    style="margin-left:auto"
                    @click.stop="goQuestionAnalysis(wq.question_id)"
                  >
                    查看单题做题情况 →
                  </el-button>
                </div>
                <p class="wq-stem">{{ wq.stem }}</p>
              </div>
            </div>
            <div v-else class="empty-tip">该学生暂无错题记录</div>
          </div>
          </div>
        </div>
        <div v-else class="dialog-empty">
          <el-empty description="未获取到该学生数据，请稍后重试" />
        </div>
      </el-dialog>
      <el-dialog v-model="nodeDrawerVisible" :title="`知识点详情 — ${selectedNodeData?.label || ''}`" width="640px" destroy-on-close>
        <div v-if="selectedNodeData" class="node-detail">
          <div class="node-stats">
            <div class="node-stat">
              <span class="ns-label">知识点</span>
              <span class="ns-value">{{ selectedNodeData.label }}</span>
            </div>
            <div class="node-stat">
              <span class="ns-label">全班掌握率</span>
              <span class="ns-value" :class="masteryClass(selectedNodeData.mastery_rate)">
                {{ selectedNodeData.mastery_rate }}%
              </span>
            </div>
            <div class="node-stat">
              <span class="ns-label">关联题目正确率</span>
              <span class="ns-value">{{ selectedNodeData.question_correct_rate }}%</span>
            </div>
            <div class="node-stat">
              <span class="ns-label">掌握人数</span>
              <span class="ns-value">{{ selectedNodeData.mastered_count }} / {{ selectedNodeData.total_students }}</span>
            </div>
          </div>

          <div class="node-suggestion-panel">
            <div class="node-suggestion-head">
              <div><h4>针对性教学方案</h4><p>基于该知识点的掌握与作答证据生成。</p></div>
              <el-button type="primary" @click="goCreateQuiz">按此知识点出题</el-button>
            </div>
            <el-skeleton v-if="suggestionLoading" :rows="3" animated />
            <div v-else-if="selectedSuggestion" class="suggestion-columns">
              <section><span>关键问题</span><ul><li v-for="item in selectedSuggestion.key_issues" :key="item">{{ item }}</li></ul></section>
              <section><span>教学方法</span><ul><li v-for="item in selectedSuggestion.suggested_methods" :key="item">{{ item }}</li></ul></section>
              <section><span>配套材料</span><ul><li v-for="item in selectedSuggestion.suggested_materials" :key="item">{{ item }}</li><li v-if="!selectedSuggestion.suggested_materials.length">建议使用典型错题与分层练习</li></ul></section>
            </div>
            <div v-else class="empty-tip">建议暂不可用，统计数据仍可正常参考</div>
          </div>
        </div>
        <div v-else class="empty-tip">暂无知识点数据</div>
      </el-dialog>

    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Search, WarningFilled } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import BaseChart from '@/components/charts/BaseChart.vue'
import { studentApi } from '@/api/student'
import type {
  ClassOverview,
  KnowledgeMasteryData,
  WeakTop10Data,
  ClassTeachingInsights,
  TeachingTipItem,
  StudentListData,
  StudentDetailData,
  NodeTeachingSuggestion,
  TeacherAnalytics,
  TeacherTrendData,
} from '@/types/api'

const route = useRoute()
const router = useRouter()
const courseId = Number(route.params.id)

// ── 状态 ──
const loading = ref(true)
const loadError = ref('')

// 数据
const overview = ref<ClassOverview | null>(null)
const knowledgeData = ref<KnowledgeMasteryData>({ knowledge_points: [], total_students: 0 })
const weakData = ref<WeakTop10Data | null>(null)
const studentList = ref<StudentListData>({ students: [] })
const teachingInsights = ref<ClassTeachingInsights | null>(null)
const insightsLoading = ref(true)
const insightsError = ref('')

// 导出
const resolvedActions = ref<Record<number, boolean>>({})
const actionDialogVisible = ref(false)
const selectedAction = ref<Record<string, any> | null>(null)
const exporting = ref(false)

// ── 教学决策：连续纵向内容 + 问题详情弹窗 ──
// 问题详情弹窗
const problemDialogVisible = ref(false)
const selectedProblem = ref<TeachingTipItem | null>(null)
const activeDecisionSection = ref('d-common')
const commonExpanded = ref(false)
const lessonExpanded = ref(false)
const commonPreviewCount = 4
let decisionObserver: IntersectionObserver | null = null
function openProblemDetail(p: TeachingTipItem) {
  selectedProblem.value = p
  problemDialogVisible.value = true
}

// 图表 ref 已统一交由共享组件 BaseChart 管理（按需 option 响应式渲染 + 自动 resize/dispose）

// 学生交互
const searchKeyword = ref('')
const studentOrder = ref('mastery_desc')
const showStudentDetail = ref(false)
const studentDetail = ref<StudentDetailData | null>(null)
const studentDetailLoading = ref(false)

// 排序与薄弱展开
const knowledgeOrder = ref('rate_desc')

// 知识点选择
const selectedNodeId = ref('')
const selectedSuggestion = ref<NodeTeachingSuggestion | null>(null)
const suggestionLoading = ref(false)
let suggestionRequestId = 0
// 知识点教学建议缓存：首屏预拉取可见TOP-N，点击弹窗即可秒开（避免每次点击重算全班掌握率+AI调用）
const suggestionCache = new Map<string, NodeTeachingSuggestion>()

// ── 子目录(tabs) 与弹窗状态 ──
const activeTab = ref<'overview' | 'knowledge' | 'students' | 'decisions' | 'ai'>('overview')
const kpTopN = 10
const stuTopN = 10
const stuAllVisible = ref(false)
const nodeDrawerVisible = ref(false)

// ── AI 学情问答 ──
const aiInput = ref('')
const aiSending = ref(false)
const aiMessages = ref<Array<{
  role: 'user' | 'ai'
  content: string
  evidence?: string[]
  suggestions?: string[]
  time?: string
}>>([])
const aiTypewriter = ref<{ idx: number; shown: number } | null>(null)
const aiInputRef = ref<any>(null)
const aiHistory = ref<Array<{ id: number; question: string; time: string; messages: any[] }>>([])
const activeConvId = ref<number | null>(null)
const aiMsgRef = ref<HTMLElement | null>(null)
const suggestedQuestions = ref<string[]>([
  '目前班级整体掌握情况如何？',
  '哪些知识点需要优先重讲？',
  '如何提升班级平均正确率？',
])

// ── 学生详情分段导航 + 缓存（加速弹窗）──
const detailNavList = [
  { id: 'sec-overview', label: '概览', icon: '📊' },
  { id: 'sec-chapter', label: '模块掌握', icon: '📚' },
  { id: 'sec-compare', label: '班级对比', icon: '👥' },
  { id: 'sec-trend', label: '正确率趋势', icon: '📈' },
  { id: 'sec-weak', label: '薄弱点', icon: '⚠️' },
  { id: 'sec-wrong', label: '高频错题', icon: '❌' },
]
const activeDetailSection = ref('sec-overview')
const detailCache = new Map<number, StudentDetailData>()

// ── 计算属性 ──
const activeStudentCount = computed(() =>
  studentList.value.students.filter(s => s.is_active).length
)

// 班级问题分析：教学提示按「班级共性问题 / 学生个性问题」分组
const commonProblems = computed(() =>
  (teachingInsights.value?.teaching_tips || []).filter(t => t.type === 'common_problem')
)
const individualProblems = computed(() =>
  (teachingInsights.value?.teaching_tips || []).filter(t => t.type !== 'common_problem')
)

function normalizeKnowledgePoint(value?: string) {
  return (value || '').trim().toLocaleLowerCase()
}

// 兼容旧后端没有 scope_tag 的行动数据：根据对应问题类型恢复共性/个性归属。
const normalizedActions = computed(() =>
  (teachingInsights.value?.recommended_actions || []).map(action => {
    if (action.scope_tag === '共性' || action.scope_tag === '个性') return action
    const key = normalizeKnowledgePoint(action.knowledge_point)
    const belongsToCommon = commonProblems.value.some(problem =>
      normalizeKnowledgePoint(problem.knowledge_point) === key
    )
    return { ...action, scope_tag: belongsToCommon ? '共性' as const : '个性' as const }
  })
)

// 教学行动清单：按共性/个性拆分
const commonActions = computed(() => normalizedActions.value.filter(a => a.scope_tag === '共性'))
const individualActions = computed(() => normalizedActions.value.filter(a => a.scope_tag === '个性'))

const selectedProblemAction = computed(() => {
  if (!selectedProblem.value) return null
  const key = normalizeKnowledgePoint(selectedProblem.value.knowledge_point)
  const expectedScope = selectedProblem.value.type === 'common_problem' ? '共性' : '个性'
  return normalizedActions.value.find(action =>
    action.scope_tag === expectedScope && normalizeKnowledgePoint(action.knowledge_point) === key
  ) || normalizedActions.value.find(action => normalizeKnowledgePoint(action.knowledge_point) === key) || null
})

function problemEvidenceItems(problem: TeachingTipItem) {
  const items: string[] = []
  if (problem.wrong_stu_count != null) items.push(`错题学生 ${problem.wrong_stu_count} 人${problem.wrong_ratio != null ? `（${problem.wrong_ratio}%）` : ''}`)
  if (problem.total_wrong != null) items.push(`累计错题 ${problem.total_wrong} 次`)
  if (problem.unfamiliar_count != null) items.push(`未掌握 ${problem.unfamiliar_count} 人`)
  if (problem.weak_score != null) items.push(`个人薄弱分 ${problem.weak_score}/10`)
  if (problem.class_avg_weak_score != null) items.push(`班级均值 ${problem.class_avg_weak_score}/10`)
  if (problem.wrong_count != null) items.push(`个人错题 ${problem.wrong_count} 次`)
  return items.slice(0, 3)
}
const visibleCommonProblems = computed(() =>
  commonExpanded.value ? commonProblems.value : commonProblems.value.slice(0, commonPreviewCount)
)
const decisionNavList = computed(() => [
  { id: 'd-common', index: '一', label: '班级共性问题', note: '全班集中讲解', count: commonProblems.value.length },
  { id: 'd-individual', index: '二', label: '学生个性问题', note: '按学生精准干预', count: individualProblems.value.length },
  { id: 'd-action', index: '三', label: '优先教学行动', note: '融合共性与个性', count: normalizedActions.value.length },
  { id: 'd-ai', index: '四', label: 'AI 备课建议', note: '详细教案与导出' },
])

function scrollToDecisionSection(id: string) {
  activeDecisionSection.value = id
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}
function toggleCommonProblems() {
  commonExpanded.value = !commonExpanded.value
  if (!commonExpanded.value) nextTick(() => scrollToDecisionSection('d-common'))
}
function setupDecisionObserver() {
  decisionObserver?.disconnect()
  if (activeTab.value !== 'decisions' || !teachingInsights.value || typeof IntersectionObserver === 'undefined') return
  const sections = ['d-common', 'd-individual', 'd-action', 'd-ai']
    .map(id => document.getElementById(id)).filter(Boolean) as HTMLElement[]
  decisionObserver = new IntersectionObserver(entries => {
    const visible = entries.filter(entry => entry.isIntersecting)
      .sort((a, b) => Math.abs(a.boundingClientRect.top) - Math.abs(b.boundingClientRect.top))
    if (visible[0]?.target?.id) activeDecisionSection.value = visible[0].target.id
  }, { rootMargin: '-18% 0px -62% 0px', threshold: [0, .08, .25] })
  sections.forEach(section => decisionObserver?.observe(section))
}

watch([activeTab, teachingInsights], () => nextTick(setupDecisionObserver))

// AI 备课建议：按【标题】分段，便于结构化展示
const adviceSections = computed(() => {
  const raw = teachingInsights.value?.teaching_advice || ''
  return raw
    .split('\n\n')
    .map(s => s.trim())
    .filter(Boolean)
    .map(sec => {
      const m = sec.match(/^【([^】]+)】([\s\S]*)$/)
      if (m) return { title: m[1], body: m[2].trim() }
      return { title: '', body: sec }
    })
})

// 详细教案：优先使用后端生成的完整结构，兼容旧接口时在前端按现有学情生成。
const detailedLessonPlan = computed(() => {
  const data = teachingInsights.value
  const actions = data?.recommended_actions || []
  if (data?.lesson_plan) return data.lesson_plan
  const topics = actions.map(a => a.knowledge_point).filter(Boolean)
  const minutes = 3 + 5 + actions.reduce((sum, a) => sum + Math.max(6, Math.min(a.teach_duration || 8, 12)), 0) + 8 + 5 + 4
  const taskFor = (prefix: string) => actions.flatMap(a => (a.layered_tasks || []).filter(t => t.startsWith(prefix)).map(t => t.replace(/^.+?[：:]/, '')))
  return {
    title: '薄弱知识点专题复习课教案',
    topic: topics.join('、') || '班级薄弱知识点专题复习',
    duration: minutes,
    objectives: [
      { label: '知识目标', content: `理解并掌握${topics.join('、') || '本课重点知识'}的核心概念、方法与适用条件。` },
      { label: '能力目标', content: '能够识别典型错误，按规范步骤完成同类题与变式题，并说明解题依据。' },
      { label: '达成目标', content: actions.map(a => a.success_metric).filter(Boolean).join('；') || '课堂检测正确率达到 70% 以上。' },
    ],
    key_points: actions.map(a => `${a.knowledge_point}：${a.focus || a.action}`),
    difficult_points: actions.flatMap(a => (a.common_errors || []).slice(0, 2)).slice(0, 6),
    flow: [
      { phase: '情境导入', minutes: 3, teacher_activity: `展示近期在“${topics[0] || '重点知识'}”中的典型错误，说明本课目标。`, student_activity: '观察错误样例，判断问题所在并提出初步解释。', assessment: '口头提问，记录学生的第一反应。' },
      { phase: '学情诊断', minutes: 5, teacher_activity: '呈现共性与个性问题数据，使用一道诊断题确认真实卡点。', student_activity: '独立作答并标记不确定步骤。', assessment: '按正确、部分正确、需支持三类快速分组。' },
      ...actions.map(a => ({ phase: `重点突破：${a.knowledge_point}`, minutes: Math.max(6, Math.min(a.teach_duration || 8, 12)), teacher_activity: a.action, student_activity: (a.steps || []).join('；') || '听讲、复述方法并完成即时练习。', assessment: a.check_plan || a.success_metric })),
      { phase: '分层练习', minutes: 8, teacher_activity: '提供基础、提升、挑战三层任务并巡视个别指导。', student_activity: '按诊断结果完成对应层级任务，完成后尝试上一层。', assessment: '统计各层正确率与主要错因。' },
      { phase: '课堂检测', minutes: 5, teacher_activity: '组织独立限时检测，按验收标准即时反馈。', student_activity: '独立完成检测并订正错误。', assessment: actions.map(a => a.success_metric).filter(Boolean).join('；') || '正确率达到 70% 以上。' },
      { phase: '总结与作业', minutes: 4, teacher_activity: '回扣方法、易错点和下一次复测安排。', student_activity: '用自己的话总结方法，记录个性化作业。', assessment: '提交一句话方法总结与待解决问题。' },
    ],
    differentiated_tasks: [
      { level: '基础组', goal: '补齐概念和基本步骤', tasks: taskFor('基础').length ? taskFor('基础') : ['完成核心概念辨析与基础例题，逐步写出解题依据。'] },
      { level: '提升组', goal: '稳定方法并迁移应用', tasks: taskFor('提升').length ? taskFor('提升') : ['完成同类变式题，比较不同条件下方法的变化。'] },
      { level: '挑战组', goal: '综合运用与解释反思', tasks: taskFor('挑战').length ? taskFor('挑战') : ['完成综合题，并说明易错点、检查方法和可迁移结论。'] },
    ],
    assessment: actions.map(a => a.check_plan || a.success_metric).filter(Boolean),
    follow_up: actions.map(a => a.follow_up || `${a.knowledge_point}在下次课前安排复测。`).filter(Boolean),
  }
})

const lessonGeneratedAt = computed(() => {
  const raw = teachingInsights.value?.generated_at
  if (!raw) return '当前数据实时生成'
  const d = new Date(raw)
  return Number.isNaN(d.getTime()) ? raw : d.toLocaleString('zh-CN', { hour12: false })
})

const sortedKnowledgePoints = computed(() => {
  const kps = [...knowledgeData.value.knowledge_points]
  switch (knowledgeOrder.value) {
    case 'rate_asc': return kps.sort((a, b) => a.mastery_rate - b.mastery_rate)
    case 'name_asc': return kps.sort((a, b) => a.label.localeCompare(b.label, 'zh'))
    default: return kps.sort((a, b) => b.mastery_rate - a.mastery_rate)
  }
})

const topWeakPoints = computed(() => {
  if (!weakData.value?.weak_points) return []
  return weakData.value.weak_points.slice(0, 10)
})

const sortedStudents = computed(() => {
  let list = [...studentList.value.students]
  const kw = searchKeyword.value.trim().toLowerCase()
  if (kw) list = list.filter(s => s.username.toLowerCase().includes(kw))
  switch (studentOrder.value) {
    case 'mastery_asc': return list.sort((a, b) => a.mastery_rate - b.mastery_rate)
    case 'submissions_desc': return list.sort((a, b) => b.total_submissions - a.total_submissions)
    case 'submissions_asc': return list.sort((a, b) => a.total_submissions - b.total_submissions)
    case 'correct_desc': return list.sort((a, b) => b.correct_rate - a.correct_rate)
    case 'correct_asc': return list.sort((a, b) => a.correct_rate - b.correct_rate)
    default: return list.sort((a, b) => b.mastery_rate - a.mastery_rate)
  }
})

// ── 能力分层（按掌握率分三档，供分层教学）──
const tierStats = computed(() => {
  const students = studentList.value.students
  const high = students.filter(s => s.mastery_rate >= 80)
  const mid = students.filter(s => s.mastery_rate >= 55 && s.mastery_rate < 80)
  const low = students.filter(s => s.mastery_rate < 55)
  const avg = (arr: any[]) => (arr.length ? Math.round(arr.reduce((a, b) => a + b.mastery_rate, 0) / arr.length) : 0)
  return {
    high: { count: high.length, avg: avg(high) },
    mid: { count: mid.length, avg: avg(mid) },
    low: { count: low.length, avg: avg(low) },
  }
})
function tierLabel(rate: number): string {
  if (rate >= 80) return '优秀'
  if (rate >= 55) return '良好'
  return '待提升'
}
function tierClass(rate: number): string {
  if (rate >= 80) return 'tier-high'
  if (rate >= 55) return 'tier-mid'
  return 'tier-low'
}

const selectedNodeData = computed(() => {
  if (!selectedNodeId.value) return null
  return knowledgeData.value.knowledge_points.find(
    kp => kp.node_id === selectedNodeId.value
  ) || null
})

const visibleStudents = computed(() => sortedStudents.value.slice(0, stuTopN))
const hasAiAnswer = computed(() => aiMessages.value.some(m => m.role === 'ai'))
// 「查看所有学生」改为当前页下拉展开：展开后直接使用完整列表
const stuShownStudents = computed(() => (stuAllVisible.value ? sortedStudents.value : visibleStudents.value))

// 概览饼图：按「已掌握人次 / 未掌握人次」（学生×知识点）统计
const overviewPieOption = computed<Record<string, any> | null>(() => {
  const kps = knowledgeData.value.knowledge_points
  if (!kps.length) return null
  let mastered = 0
  let totalPairs = 0
  for (const kp of kps) {
    mastered += kp.mastered_count || 0
    totalPairs += kp.total_students || 0
  }
  if (totalPairs === 0) return null
  return {
    tooltip: { trigger: 'item', formatter: (p: any) => `${p.name}：${p.value} 人次（${p.percent}%）` },
    legend: { bottom: 0, textStyle: { color: '#64748b', fontSize: 12 } },
    series: [{
      type: 'pie',
      radius: ['46%', '70%'],
      center: ['50%', '44%'],
      avoidLabelOverlap: true,
      itemStyle: { borderColor: '#fff', borderWidth: 2, borderRadius: 6 },
      label: { show: true, formatter: '{b}\n{d}%', color: '#374151', fontSize: 12 },
      data: [
        { name: '已掌握', value: mastered, itemStyle: { color: '#22C55E' } },
        { name: '未掌握', value: Math.max(totalPairs - mastered, 0), itemStyle: { color: '#EF4444' } },
      ],
    }],
  }
})

// ── 班级各知识模块掌握纵向柱状图（按图谱顶层模块聚合全班掌握率，横向对比找教学盲区）──
const classRadarOption = computed<Record<string, any> | null>(() => {
  const kps = knowledgeData.value.knowledge_points
  if (!kps.length) return null
  // 按 chapter_title 聚合，保持首次出现顺序（与章节树一致）
  const chapterMap = new Map<string, number[]>()
  const order: string[] = []
  for (const kp of kps) {
    // 去掉「·基础」等节后缀，按「章」聚合（与学生端雷达图口径一致）
    const title = (kp.chapter_title || '未分类').split('·')[0]
    if (!chapterMap.has(title)) {
      chapterMap.set(title, [])
      order.push(title)
    }
    chapterMap.get(title)!.push(kp.mastery_rate)
  }
  const rows = order.map(t => {
    const arr = chapterMap.get(t)!
    return {
      title: t,
      rate: Math.round(arr.reduce((a, b) => a + b, 0) / arr.length * 10) / 10,
    }
  })
  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (p: any) => `${p[0].name}：掌握率 <b>${p[0].value}%</b>`,
    },
    grid: { left: 16, right: 24, top: 48, bottom: 16, containLabel: true },
    xAxis: {
      type: 'category',
      data: rows.map(r => r.title),
      axisLabel: { color: '#374151', fontSize: 12, interval: 0 },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      max: 100,
      axisLabel: { formatter: '{value}%', color: '#6b7280', fontSize: 11 },
      splitLine: { lineStyle: { color: '#f3f4f6' } },
    },
    series: [{
      type: 'bar',
      barWidth: 28,
      data: rows.map(r => ({
        value: r.rate,
        itemStyle: { color: masteryColor(r.rate), borderRadius: [4, 4, 0, 0] },
      })),
      label: { show: true, position: 'top', formatter: '{c}%', color: '#374151', fontSize: 12 },
    }],
  }
})

const knowledgeOrderLabel = computed(() =>
  ({ rate_desc: '掌握率由高到低', rate_asc: '掌握率由低到高', name_asc: '知识点名称 A-Z' } as Record<string, string>)[knowledgeOrder.value] || '掌握率由高到低'
)
const studentOrderLabel = computed(() =>
  ({ mastery_desc: '掌握度由高到低', mastery_asc: '掌握度由低到高', submissions_desc: '做题数由多到少', submissions_asc: '做题数由少到多', correct_desc: '正确率由高到低', correct_asc: '正确率由低到高' } as Record<string, string>)[studentOrder.value] || '掌握度由高到低'
)

// ── 工具函数 ──
function masteryColor(rate: number): string {
  if (rate >= 80) return '#22C55E'
  if (rate >= 60) return '#EAB308'
  return '#EF4444'
}

function masteryClass(rate: number): string {
  if (rate >= 80) return 'text-green-600'
  if (rate >= 60) return 'text-yellow-600'
  return 'text-red-500'
}

function formatGeneratedAt(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  })
}

// ── 数据加载 ──
async function loadAllData() {
  loading.value = true
  loadError.value = ''
  insightsLoading.value = true
  insightsError.value = ''

  try {
    // 阶段1：核心数据并行加载（概览+知识点+学生列表）—— 页面主体
    const [ov, km, sl] = await Promise.all([
      studentApi.getTeacherOverview(courseId).catch(e => { console.error('概览失败:', e); return null }),
      studentApi.getKnowledgeMastery(courseId).catch(e => { console.error('知识点失败:', e); return null }),
      studentApi.getStudentList(courseId).catch(e => { console.error('学生列表失败:', e); return null }),
    ])

    overview.value = ov?.data ?? null
    knowledgeData.value = km?.data ?? { knowledge_points: [], total_students: 0 }
    studentList.value = sl?.data ?? { students: [] }

    // 注意：知识点教学建议改为「悬停预拉取」（见 kp-list-row 的 @mouseenter），
    // 不在首屏批量请求，避免一次性并发 TOP-N 个建议接口把后端线程池打满、拖慢其余数据加载。

    // 后台错峰预热学生详情缓存（不阻塞页面；命中缓存后点击弹窗秒开）。
    // 仅预热前 12 名学生，避免一次性并发打满后端线程池。
    const warmStudents = (studentList.value?.students || []).slice(0, 12)
    warmStudents.forEach((stu, i) => {
      setTimeout(() => prefetchStudent(stu.user_id), i * 150)
    })

    // 核心数据加载完成，结束 loading 状态
    loading.value = false

    if (knowledgeData.value.knowledge_points.length > 0 && !selectedNodeId.value) {
      selectedNodeId.value = knowledgeData.value.knowledge_points[0].node_id
      loadNodeSuggestion(selectedNodeId.value)
    }
  } catch (e: any) {
    console.error('[AnalyticsPage] 核心数据加载失败:', e)
    loadError.value = e?.message || '数据加载失败，请检查网络连接'
    loading.value = false
    return
  }

  // 阶段2：异步加载非阻断数据（薄弱TOP10 + 教学洞察 + 班级趋势 + 学情报告）—— 不影响页面主体
  try {
    const [wp, ti, tr, rp] = await Promise.all([
      studentApi.getWeakPointsTop10(courseId).catch(e => { console.error('薄弱点失败:', e); return null }),
      studentApi.getTeachingInsights(courseId).catch(e => { console.error('教学洞察失败:', e); return null }),
      studentApi.getTeacherTrend(courseId, trendPeriod.value).catch(e => { console.error('班级趋势失败:', e); return null }),
      studentApi.getTeacherAnalytics(courseId, trendPeriod.value).catch(e => { console.error('学情报告失败:', e); return null }),
    ])
    weakData.value = wp?.data ?? null
    teachingInsights.value = ti?.data ?? null
    trendData.value = tr?.data ?? null
    reportData.value = rp?.data ?? null
    if (!ti) insightsError.value = '教学洞察服务暂不可用'
  } catch (e) {
    console.error('[AnalyticsPage] 辅助数据加载失败:', e)
    insightsError.value = '教学洞察服务暂不可用'
  } finally {
    insightsLoading.value = false
  }
}

function openActionDetail(item: Record<string, any>) {
  selectedAction.value = item
  actionDialogVisible.value = true
}

function toggleResolved(priority: number) {
  resolvedActions.value[priority] = !resolvedActions.value[priority]
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

async function onExportReport(format: 'docx' | 'pptx' | 'markdown') {
  exporting.value = true
  try {
    const res: any = await studentApi.exportDecisionReport(courseId, format)
    const blob = res.data instanceof Blob ? res.data : new Blob([res.data])
    const ext = format === 'pptx' ? 'pptx' : format === 'docx' ? 'docx' : 'md'
    const baseName = format === 'pptx' ? '教学课件' : 'AI详细备课教案'
    downloadBlob(blob, `${baseName}_${courseId}.${ext}`)
    ElMessage.success('导出成功')
  } catch (e) {
    ElMessage.error('导出失败')
  } finally {
    exporting.value = false
  }
}

async function onCopyMarkdown() {
  exporting.value = true
  try {
    const res: any = await studentApi.exportDecisionReport(courseId, 'markdown')
    const text = typeof res.data === 'string' ? res.data : await (res.data as Blob).text()
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制 Markdown')
  } catch (e) {
    ElMessage.error('复制失败')
  } finally {
    exporting.value = false
  }
}

// ── 知识点选择 ──
function selectNode(nodeId: string) {
  selectedNodeId.value = nodeId
  loadNodeSuggestion(nodeId)
}

function openNodeDrawer(nodeId: string) {
  selectedNodeId.value = nodeId
  nodeDrawerVisible.value = true
  loadNodeSuggestion(nodeId)
}

function onNodeChange(nodeId: string) {
  selectedNodeId.value = nodeId
  loadNodeSuggestion(nodeId)
}

async function loadNodeSuggestion(nodeId: string) {
  if (!nodeId) return
  // 命中缓存直接秒开
  const cached = suggestionCache.get(nodeId)
  if (cached) {
    selectedSuggestion.value = cached
    suggestionLoading.value = false
    return
  }
  const requestId = ++suggestionRequestId
  suggestionLoading.value = true
  selectedSuggestion.value = null
  try {
    const res = await studentApi.getNodeTeachingSuggestion(courseId, nodeId)
    if (requestId === suggestionRequestId) {
      selectedSuggestion.value = res.data
      suggestionCache.set(nodeId, res.data)
    }
  } catch (e) {
    console.error('[AnalyticsPage] 知识点教学建议加载失败:', e)
  } finally {
    if (requestId === suggestionRequestId) suggestionLoading.value = false
  }
}

// 后台预拉取（不阻塞UI），结果写入缓存
function prefetchNodeSuggestion(nodeId: string) {
  if (!nodeId || suggestionCache.has(nodeId)) return
  studentApi.getNodeTeachingSuggestion(courseId, nodeId)
    .then(res => { if (res?.data) suggestionCache.set(nodeId, res.data) })
    .catch(() => { /* 离线/超时不影响主流程 */ })
}

function goCreateQuiz() {
  if (!selectedNodeData.value) return
  router.push({
    name: 'QuizManager',
    params: { id: courseId },
    query: {
      open_creator: '1',
      node_ids: selectedNodeData.value.node_id,
      node_names: selectedNodeData.value.label,
    },
  })
}

// ── 学生详情弹窗 ──
/**
 * 高频错题 → 跳转「习题集分析」页并定位到该题的做题情况。
 * 注意：习题集分析页对「未编入任何习题集」的题目同样能展示作答明细
 * （后端按 submissions.question_id 聚合，不依赖 exam_questions 关联）。
 */
function goQuestionAnalysis(questionId?: number) {
  if (!questionId) {
    ElMessage.warning('该错题缺少题目编号，无法查看做题情况')
    return
  }
  showStudentDetail.value = false
  router.push({
    name: 'ExamAnalytics',
    params: { id: courseId },
    query: { questionId: String(questionId) },
  })
}

async function openStudentDetail(studentId: number) {
  showStudentDetail.value = true
  studentDetailLoading.value = true
  activeDetailSection.value = 'sec-overview'
  const cached = detailCache.get(studentId)
  if (cached) {
    studentDetail.value = cached
    studentDetailLoading.value = false
    return
  }
  studentDetail.value = null
  try {
    const res = await studentApi.getStudentDetail(courseId, studentId)
    studentDetail.value = res.data
    detailCache.set(studentId, res.data)
  } catch (e) {
    console.error('[AnalyticsPage] 学生详情加载失败:', e)
  } finally {
    studentDetailLoading.value = false
  }
}

// 鼠标悬停时预拉取详情，点击弹窗即可秒开
function prefetchStudent(studentId: number) {
  if (detailCache.has(studentId)) return
  detailCache.set(studentId, null as any)
  studentApi.getStudentDetail(courseId, studentId)
    .then(res => detailCache.set(studentId, res.data))
    .catch(() => detailCache.delete(studentId))
}

const detailBodyRef = ref<HTMLElement | null>(null)

/**
 * 左侧竖向导航 → 跳转到对应分栏。
 * 1) 优先用「相对滚动容器的矩形距离」计算（不用 el.offsetTop：它依赖 offsetParent，弹窗层级一变就算错）；
 * 2) 若滚动容器当前不可滚动（高度解析异常等），退回 scrollIntoView，让浏览器自己找可滚动的祖先，
 *    这样无论实际是哪个元素在滚，定位都仍然有效。
 */
function scrollToDetailSection(id: string) {
  activeDetailSection.value = id
  nextTick(() => {
    const container = detailBodyRef.value
    const el = document.getElementById(id)
    if (!el) return
    const canScroll = !!container && container.scrollHeight > container.clientHeight + 4
    if (container && canScroll) {
      const target =
        el.getBoundingClientRect().top - container.getBoundingClientRect().top + container.scrollTop - 12
      container.scrollTo({ top: Math.max(target, 0), behavior: 'smooth' })
    } else {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  })
}

// 滚动时自动高亮当前所在分栏（与点击定位使用同一套坐标口径）
function onDetailScroll() {
  const container = detailBodyRef.value
  if (!container) return
  if (container.scrollHeight <= container.clientHeight + 4) return
  // 已滚到底：末栏内容较短可能顶不到阈值线，直接高亮末项
  if (container.scrollTop + container.clientHeight >= container.scrollHeight - 4) {
    activeDetailSection.value = detailNavList[detailNavList.length - 1]?.id || activeDetailSection.value
    return
  }
  const containerTop = container.getBoundingClientRect().top
  let current = detailNavList[0]?.id || ''
  for (const nav of detailNavList) {
    const el = document.getElementById(nav.id)
    if (el && el.getBoundingClientRect().top - containerTop <= 24) current = nav.id
  }
  activeDetailSection.value = current
}

// ── 学生详情弹窗图表（改用共享 BaseChart 组件，按 option 响应式渲染）──
const chapterChartOption = computed<Record<string, any> | null>(() => {
  if (!studentDetail.value) return null
  const chapters = studentDetail.value.chapter_mastery
  if (!chapters.length) return null
  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (p: any) => `${p[0].name}：掌握率 <b>${p[0].value}%</b>`,
    },
    grid: { left: 16, right: 24, top: 48, bottom: 16, containLabel: true },
    xAxis: {
      type: 'category',
      data: chapters.map(c => c.title),
      axisLabel: { color: '#374151', fontSize: 12, interval: 0 },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      max: 100,
      axisLabel: { formatter: '{value}%', color: '#6b7280', fontSize: 11 },
      splitLine: { lineStyle: { color: '#f3f4f6' } },
    },
    series: [{
      type: 'bar',
      // 模块掌握：按类目自适应，上限 48px（约为此前 72px 的三分之二，避免柱条过粗）
      barMaxWidth: 48,
      barCategoryGap: '35%',
      data: chapters.map(c => ({
        value: c.mastery_rate,
        itemStyle: { color: masteryColor(c.mastery_rate), borderRadius: [4, 4, 0, 0] },
      })),
      label: { show: true, position: 'top', formatter: '{c}%', color: '#374151', fontSize: 12 },
    }],
  }
})

const trendChartOption = computed<Record<string, any> | null>(() => {
  if (!studentDetail.value) return null
  const trend = studentDetail.value.weekly_trend
  if (!trend.length) return null
  return {
    tooltip: {
      trigger: 'axis',
      formatter: (params: any) => {
        const item = trend[params[0]?.dataIndex]
        return `${item?.week}<br/>正确率：${item?.correct_rate}%（${item?.total}题）`
      },
    },
    grid: { left: 50, right: 20, top: 16, bottom: 58 },
    xAxis: {
      type: 'category',
      data: trend.map(t => t.week),
      boundaryGap: false,
      axisLabel: {
        rotate: 35,
        fontSize: 11,
        interval: 0,
        hideOverlap: false,
        color: '#6b7280',
        formatter: (v: string) => (v && v.indexOf('-') >= 0 ? v.split('-').pop() : v),
      },
    },
    yAxis: { type: 'value', max: 100, axisLabel: { formatter: '{value}%' } },
    series: [{
      type: 'line',
      data: trend.map(t => t.correct_rate),
      smooth: true,
      lineStyle: { color: '#6366F1', width: 2 },
      itemStyle: { color: '#6366F1' },
      areaStyle: { color: 'rgba(99, 102, 241, 0.12)' },
      markLine: {
        silent: true,
        data: [{ yAxis: 60, lineStyle: { color: '#EF4444', type: 'dashed' }, label: { formatter: '60% 警戒线' } }],
      },
    }],
  }
})

// ── A档#44：个体 vs 班级 知识模块掌握度对比 ──
const compareChapterOption = computed<Record<string, any> | null>(() => {
  if (!studentDetail.value) return null
  const mine = studentDetail.value.chapter_mastery || []
  const cls = studentDetail.value.class_chapter_mastery || []
  if (!mine.length || !cls.length) return null
  const clsMap: Record<string, number> = Object.fromEntries(cls.map(c => [c.title, c.mastery_rate]))
  const titles = mine.map(c => c.title)
  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (p: any) => {
        if (!Array.isArray(p) || !p.length) return ''
        const title = p[0].name
        const rows = p.map((it: any) => {
          let v = it.value
          if (Array.isArray(v)) v = v[v.length - 1]
          if (v && typeof v === 'object') v = v.value ?? 0
          return `${it.marker}${it.seriesName}：${v}%`
        }).join('<br/>')
        return `${title}<br/>${rows}`
      },
    },
    legend: { data: ['该生', '班级均值'], top: 0, textStyle: { color: '#6b7280', fontSize: 12 } },
    grid: { left: 16, right: 24, top: 48, bottom: 16, containLabel: true },
    xAxis: {
      type: 'category',
      data: titles,
      axisLabel: { color: '#374151', fontSize: 12, interval: 0 },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      max: 100,
      axisLabel: { formatter: '{value}%', color: '#6b7280', fontSize: 11 },
      splitLine: { lineStyle: { color: '#f3f4f6' } },
    },
    series: [
      {
        name: '该生',
        type: 'bar',
        // 双系列分组柱：按类目自适应、单条上限 30px（原固定 14px 过细）
        barMaxWidth: 30,
        barGap: '20%',
        itemStyle: { color: '#6366F1', borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: 'top', formatter: '{c}%', fontSize: 10, color: '#6366F1' },
        data: mine.map(c => c.mastery_rate),
      },
      {
        name: '班级均值',
        type: 'bar',
        barMaxWidth: 30,
        barGap: '20%',
        itemStyle: { color: '#94a3b8', borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: 'top', formatter: '{c}%', fontSize: 10, color: '#94a3b8' },
        data: titles.map(t => clsMap[t] ?? 0),
      },
    ],
  }
})

// ── A档#43/#46：班级学业趋势 + 学情报告 ──
const trendPeriod = ref<'week' | 'month' | 'semester'>('week')
const trendData = ref<TeacherTrendData | null>(null)
const reportData = ref<TeacherAnalytics | null>(null)
const trendLoading = ref(false)
const reportLoading = ref(false)

const classTrendChartOption = computed<Record<string, any> | null>(() => {
  if (!trendData.value || !trendData.value.trend.length) return null
  const trend = trendData.value.trend
  const isMonth = trendData.value.period === 'month'
  return {
    tooltip: {
      trigger: 'axis',
      formatter: (params: any) => {
        const item = trend[params[0]?.dataIndex]
        return `${item?.period}<br/>正确率：${item?.correct_rate}%（${item?.total}题）`
      },
    },
    grid: { left: 48, right: 20, top: 24, bottom: isMonth ? 30 : 58 },
    xAxis: {
      type: 'category',
      data: trend.map(t => t.period),
      boundaryGap: false,
      axisLabel: {
        rotate: isMonth ? 0 : 35,
        fontSize: 11,
        interval: 0,
        color: '#6b7280',
        formatter: (v: string) => (!isMonth && v && v.indexOf('-') >= 0 ? v.split('-').pop() : v),
      },
    },
    yAxis: { type: 'value', max: 100, axisLabel: { formatter: '{value}%' } },
    series: [{
      type: 'line',
      data: trend.map(t => t.correct_rate),
      smooth: true,
      lineStyle: { color: '#22C55E', width: 2 },
      itemStyle: { color: '#22C55E' },
      areaStyle: { color: 'rgba(34, 197, 94, 0.12)' },
      markLine: {
        silent: true,
        data: [{ yAxis: 60, lineStyle: { color: '#EF4444', type: 'dashed' }, label: { formatter: '60% 达标线' } }],
      },
    }],
  }
})

async function onTrendPeriodChange() {
  trendLoading.value = true
  reportLoading.value = true
  try {
    const [tr, rp] = await Promise.all([
      studentApi.getTeacherTrend(courseId, trendPeriod.value).catch(() => null),
      studentApi.getTeacherAnalytics(courseId, trendPeriod.value).catch(() => null),
    ])
    trendData.value = tr?.data ?? null
    reportData.value = rp?.data ?? null
  } catch (e) {
    console.error('[AnalyticsPage] 趋势/报告加载失败:', e)
  } finally {
    trendLoading.value = false
    reportLoading.value = false
  }
}

// ── AI 学情问答 ──
function scrollAiToBottom() {
  nextTick(() => { if (aiMsgRef.value) aiMsgRef.value.scrollTop = aiMsgRef.value.scrollHeight })
}

/** 点击热门提问模板 → 一键填入输入框（不直接发送，便于先编辑） */
function fillQuestion(q: string) {
  aiInput.value = q
  nextTick(() => {
    const inst: any = aiInputRef.value
    if (inst && typeof inst.focus === 'function') inst.focus()
  })
}

/** 把回答按「【小标题】正文」或空行拆成多段，便于分段阅读 */
function splitAnswer(text: string): Array<{ title?: string; text: string }> {
  const src = (text || '').trim()
  if (!src) return []
  const segs: Array<{ title?: string; text: string }> = []
  const parts = src.split(/(?=【[^】]{1,40}】)/g).map(s => s.trim()).filter(Boolean)
  for (const part of parts) {
    const m = part.match(/^【([^】]{1,40})】([\s\S]*)$/)
    if (m) segs.push({ title: m[1].trim(), text: m[2].trim() })
    else segs.push({ text: part })
  }
  return segs
}

function escapeHtml(s: string): string {
  return (s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

/** 可用于高亮的知识点名称（来自本页已加载的学情数据；长词优先，避免被短词截断） */
const aiHighlightTerms = computed<string[]>(() => {
  const set = new Set<string>()
  const push = (v?: string | null) => {
    const t = (v || '').trim()
    if (t.length >= 2 && t.length <= 24) set.add(t)
  }
  for (const kp of knowledgeData.value?.knowledge_points || []) push(kp.label)
  for (const wp of weakData.value?.weak_points || []) push(wp.label)
  for (const tip of teachingInsights.value?.teaching_tips || []) push(tip.knowledge_point)
  for (const act of teachingInsights.value?.recommended_actions || []) push(act.knowledge_point)
  return Array.from(set).sort((a, b) => b.length - a.length)
})

/**
 * 关键词 / 考点高亮：命中「本页已知知识点名称」「…」引用 与百分比指标的片段做主色加粗。
 * 先整体转义再插入标签（避免 XSS），单次正则替换（避免样式互相嵌套）。
 */
function highlightTerms(text: string): string {
  const safe = escapeHtml(text)
  const alts: string[] = []
  for (const t of aiHighlightTerms.value) {
    alts.push(escapeHtml(t).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  }
  alts.push('「[^」]{1,30}」')
  alts.push('\\d+(?:\\.\\d+)?%')
  let re: RegExp
  try {
    re = new RegExp('(' + alts.join('|') + ')', 'g')
  } catch (e) {
    return safe
  }
  return safe.replace(re, (m) => `<span class="ai-hl">${m}</span>`)
}

// ── 逐字打印动画 ──
let aiTypingTimer: number | null = null

function stopTypewriter() {
  if (aiTypingTimer !== null) {
    window.clearInterval(aiTypingTimer)
    aiTypingTimer = null
  }
  aiTypewriter.value = null
}

function startTypewriter(idx: number) {
  stopTypewriter()
  const msg = aiMessages.value[idx]
  if (!msg) return
  const full = msg.content || ''
  if (!full) return
  aiTypewriter.value = { idx, shown: 0 }
  aiTypingTimer = window.setInterval(() => {
    const t = aiTypewriter.value
    if (!t || t.idx !== idx) { stopTypewriter(); return }
    if (t.shown >= full.length) { stopTypewriter(); return }
    aiTypewriter.value = { idx, shown: Math.min(full.length, t.shown + 4) }
    scrollAiToBottom()
  }, 18)
}

function isTypingMsg(idx: number): boolean {
  return !!aiTypewriter.value && aiTypewriter.value.idx === idx
}

/** 取当前展示文本（打印中则只显示已打印部分） */
function typedContent(m: { content: string }, idx: number): string {
  const t = aiTypewriter.value
  if (t && t.idx === idx) return (m.content || '').slice(0, t.shown)
  return m.content || ''
}

function aiSegments(m: { content: string }, idx: number) {
  return splitAnswer(typedContent(m, idx))
}

function isLastAi(idx: number): boolean {
  for (let i = aiMessages.value.length - 1; i >= 0; i--) {
    if (aiMessages.value[i].role === 'ai') return i === idx
  }
  return false
}

function findPrevUserQuestion(idx: number): string {
  for (let i = idx - 1; i >= 0; i--) {
    if (aiMessages.value[i].role === 'user') return aiMessages.value[i].content
  }
  return ''
}

/** 仅发起提问并追加 AI 回答（不新增用户气泡），供重试/追问复用 */
async function askQuestion(question: string) {
  const q = (question || '').trim()
  if (!q || aiSending.value) return
  stopTypewriter()
  aiSending.value = true
  scrollAiToBottom()
  try {
    const res = await studentApi.askTeacherAnalytics(courseId, q)
    const d = res.data
    aiMessages.value.push({
      role: 'ai',
      content: d.answer || '（暂无回答）',
      evidence: d.evidence || [],
      suggestions: (d.suggested_questions || []).slice(0, 3),
      time: nowLabel(),
    })
    startTypewriter(aiMessages.value.length - 1)
    saveCurrentConversation(q)
  } catch (e: any) {
    aiMessages.value.push({
      role: 'ai',
      content: '抱歉，当前学情问答服务暂不可用，请稍后重试。',
      evidence: [],
      suggestions: [],
      time: nowLabel(),
    })
  } finally {
    aiSending.value = false
    scrollAiToBottom()
  }
}

/** 把当前对话写入问答记录（同一问题重试时覆盖，避免记录重复） */
function saveCurrentConversation(question: string) {
  const existing = aiHistory.value.find(c => c.id === activeConvId.value)
  if (existing) {
    existing.question = question
    existing.time = nowLabel()
    existing.messages = [...aiMessages.value]
  } else {
    const conv = { id: Date.now(), question, time: nowLabel(), messages: [...aiMessages.value] }
    aiHistory.value.unshift(conv)
    activeConvId.value = conv.id
  }
  saveAiHistory()
}

function nowLabel(): string {
  return new Date().toLocaleString('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  })
}

async function sendQuestion(q?: string) {
  const question = (q ?? aiInput.value).trim()
  if (!question || aiSending.value) return
  aiInput.value = ''
  aiMessages.value.push({ role: 'user', content: question, time: nowLabel() })
  scrollAiToBottom()
  await askQuestion(question)
}

/** 对某条回答重新生成：移除该回答后按同一问题重问 */
function retryAnswer(idx: number) {
  const msg = aiMessages.value[idx]
  if (!msg || msg.role !== 'ai' || aiSending.value) return
  const q = findPrevUserQuestion(idx)
  if (!q) return
  aiMessages.value.splice(idx, 1)
  askQuestion(q)
}

function retryLastQuestion() {
  for (let i = aiMessages.value.length - 1; i >= 0; i--) {
    if (aiMessages.value[i].role === 'ai') { retryAnswer(i); return }
  }
}

async function copyAnswer(text: string) {
  const t = text || ''
  if (!t) return
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(t)
    } else {
      const ta = document.createElement('textarea')
      ta.value = t
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
    }
    ElMessage.success('已复制回答')
  } catch (e) {
    ElMessage.warning('复制失败，请手动选择文本')
  }
}

/** 清空当前对话（二次确认，防误操作） */
async function clearConversation() {
  try {
    await ElMessageBox.confirm('清空后当前对话内容将不再显示，确定清空？', '清空对话', {
      type: 'warning',
      confirmButtonText: '确定清空',
      cancelButtonText: '取消',
    })
  } catch (e) {
    return
  }
  stopTypewriter()
  aiMessages.value = []
  activeConvId.value = null
}

function startNewChat() {
  stopTypewriter()
  aiMessages.value = []
  activeConvId.value = null
}

function restoreConversation(id: number) {
  const conv = aiHistory.value.find(c => c.id === id)
  if (!conv) return
  stopTypewriter()
  aiMessages.value = [...conv.messages]
  activeConvId.value = id
  scrollAiToBottom()
}

function saveAiHistory() {
  try {
    localStorage.setItem(`ai_qa_history_${courseId}`, JSON.stringify(aiHistory.value.slice(0, 30)))
  } catch (e) { /* ignore */ }
}

function loadAiHistory() {
  try {
    const raw = localStorage.getItem(`ai_qa_history_${courseId}`)
    if (raw) aiHistory.value = JSON.parse(raw)
  } catch (e) { /* ignore */ }
}

// 切换子目录时触发图表重算尺寸（隐藏 tab 内的图表需重新布局）
function onTabChange() {
  nextTick(() => window.dispatchEvent(new Event('resize')))
}

// ── 生命周期 ──
onMounted(() => {
  loadAiHistory()
  loadAllData()
  nextTick(setupDecisionObserver)
})
onBeforeUnmount(() => decisionObserver?.disconnect())
</script>

<style scoped>
.analytics-page {
  padding: 14px 18px 14px 10px;
  max-width: none;
  margin: 0;
}

.loading-container,
.error-container {
  padding: 40px;
}

/* ── 区域1：概览指标卡片（多卡片网格，替代原单一长条） ── */
.overview-stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 14px;
  margin-bottom: 18px;
}

.ov-stat-card {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 16px 18px;
  background: #fff;
  border: 1px solid #eef2f7;
  border-radius: 14px;
  box-shadow: 0 6px 22px rgba(51, 65, 85, 0.05);
  transition: box-shadow .2s ease, transform .2s ease;
}

.ov-stat-card:hover {
  box-shadow: 0 10px 28px rgba(51, 65, 85, 0.1);
  transform: translateY(-1px);
}

.ov-stat-label {
  font-size: 12px;
  color: #8490a3;
  font-weight: 500;
}

.ov-stat-value {
  font-size: 28px;
  font-weight: 800;
  color: #1f2937;
  line-height: 1.1;
}

.ov-stat-value .ov-stat-unit,
.ov-stat-unit {
  font-size: 13px;
  font-weight: 600;
  font-style: normal;
  color: #94a3b8;
  margin-left: 3px;
}

.ov-stat-value.accent-green { color: #16a34a; }
.ov-stat-value.accent-indigo { color: #6366f1; }

.ov-stat-sub {
  font-size: 11px;
  color: #b6bfce;
}

/* ── 学生详情：高频错题 ── */
.detail-wrong-list { display: flex; flex-direction: column; gap: 10px; }
.detail-wrong-item { padding: 10px 12px; border: 1px solid #f0f0f0; border-radius: 8px; background: #fffafa; }
.wq-head { display: flex; align-items: center; gap: 8px; font-size: 12px; color: #888; }
.wq-node { font-weight: 700; color: #1f2937; }
.wq-count { }
.wq-stem { margin: 6px 0 0; color: #444; font-size: 13px; line-height: 1.6; }

/* ── 全宽面板卡片 ── */
.section-card {
  position: relative;
  background: #fff;
  border: 1px solid #eef2f7;
  border-radius: 16px;
  padding: 22px 24px;
  box-shadow: 0 6px 22px rgba(51, 65, 85, 0.06);
  margin-bottom: 22px;
  overflow: hidden;
  transition: box-shadow .25s ease, transform .25s ease;
}
.section-title {
  font-size: 16px;
  font-weight: 600;
  color: #1f2937;
  margin: 0 0 16px;
  display: flex;
  align-items: center;
  gap: 8px;
}

.section-header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.section-header-row .section-title {
  margin-bottom: 0;
}

/* ── 知识点列表布局（总览左半 + 薄弱TOP右半，各 50%） ── */
.kp-list-layout {
  display: flex;
  gap: 24px;
}

.kp-main-col {
  flex: 1 1 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.kp-col-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.kp-col-title {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: #1f2937;
}

.kp-col-note {
  margin: 3px 0 0;
  font-size: 11px;
  line-height: 1.5;
  color: #9ca3af;
}

.kp-list-main {
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 640px;
  overflow-y: auto;
}

.kp-list-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.15s;
}

.kp-list-row:hover {
  background: #f0f0ff;
}

.kp-rank {
  width: 24px;
  text-align: center;
  font-size: 12px;
  color: #9ca3af;
  flex-shrink: 0;
}

.kp-name {
  width: 180px;
  flex-shrink: 0;
  font-size: 13px;
  font-weight: 500;
  color: #374151;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kp-bar-wrap {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 8px;
}

.kp-bar-outer {
  flex: 1;
  max-width: 170px;
  height: 8px;
  background: #f3f4f6;
  border-radius: 4px;
  overflow: hidden;
}

.kp-bar-inner {
  height: 100%;
  border-radius: 4px;
  transition: width 0.3s ease;
}

.kp-rate-text {
  font-size: 13px;
  font-weight: 700;
  min-width: 40px;
  text-align: right;
}

.kp-people {
  font-size: 12px;
  color: #9ca3af;
  min-width: 55px;
  text-align: right;
  white-space: nowrap;
}

/* ── 薄弱TOP 侧栏（独立卡片，避免被总览列表遮挡） ── */
.kp-list-side {
  flex: 1 1 0;
  min-width: 280px;
  align-self: stretch;
  background: #fff;
  border: 1px solid #eef2f7;
  border-radius: 12px;
  padding: 16px;
  box-shadow: 0 4px 16px rgba(51, 65, 85, 0.04);
  display: flex;
  flex-direction: column;
}

.weak-side-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.weak-side-note {
  margin: 0 0 12px;
  font-size: 11px;
  line-height: 1.6;
  color: #9ca3af;
}

.weak-side-title {
  font-size: 14px;
  font-weight: 600;
}

.weak-level-badge-compact {
  font-size: 11px;
  color: #fff;
  padding: 1px 8px;
  border-radius: 10px;
  white-space: nowrap;
}

.weak-side-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.weak-side-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.2s;
}

.weak-side-item:hover {
  background: #fef2f2;
}

.weak-side-emoji {
  font-size: 16px;
  flex-shrink: 0;
  margin-top: 2px;
}

.weak-rank-badge {
  width: 22px;
  height: 22px;
  flex-shrink: 0;
  margin-top: 1px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 700;
  color: #fff;
  background: #cbd5e1;
}
.weak-rank-badge.rank-1 { background: #ef4444; }
.weak-rank-badge.rank-2 { background: #f97316; }
.weak-rank-badge.rank-3 { background: #f59e0b; }

.weak-side-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.weak-side-label {
  font-size: 13px;
  font-weight: 600;
  color: #374151;
}

.weak-side-detail {
  font-size: 12px;
  color: #ef4444;
  font-weight: 500;
}

.weak-side-expand {
  margin-top: 8px;
  text-align: center;
}

/* ── 学生表头控件 ── */
.student-header-controls {
  display: flex;
  gap: 10px;
}

.student-search-compact {
  width: 180px;
}

/* ── 学生列表 ── */
.student-list-container {
  max-height: 420px;
  overflow-y: auto;
}

.student-row {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 8px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.15s;
}

.student-row:hover {
  background: #f3f4f6;
}

.student-name {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 120px;
  font-size: 14px;
  font-weight: 500;
  color: #374151;
}

.student-mastery {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 200px;
  max-width: 340px;
}

.sm-label {
  font-size: 12px;
  color: #6b7280;
  white-space: nowrap;
}

.sm-bar {
  flex: 1;
}

.sm-value {
  font-size: 12px;
  font-weight: 600;
  min-width: 40px;
  text-align: right;
}

.student-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: #6b7280;
  white-space: nowrap;
}

.meta-divider {
  color: #d1d5db;
}

/* ── AI教学建议统一板块 ── */
.ai-unified-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
}

.ai-unified-col {
  min-height: 120px;
}

.ai-unified-subtitle {
  font-size: 14px;
  font-weight: 600;
  color: #374151;
  margin: 0 0 12px;
  display: flex;
  align-items: center;
  gap: 8px;
}

/* ── 教学提示 ── */
.tips-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 380px;
  overflow-y: auto;
  padding-right: 4px;
}

.tip-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 14px;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.5;
}

.tip-high { background: #fef2f2; border: 1px solid #fecaca; }
.tip-medium { background: #fefce8; border: 1px solid #fde68a; }
.tip-low { background: #fff7ed; border: 1px solid #fed7aa; }

.tip-icon { font-size: 14px; flex-shrink: 0; }
.tip-content { color: #374151; flex: 1; }

/* ── 备课建议 ── */
.ai-teaching-content {
  padding: 16px 18px;
  background: #fff;
  border: 1px solid #eef2f7;
  border-radius: 10px;
  min-height: 60px;
  max-height: 460px;
  overflow-y: auto;
}

.ai-teaching-content p {
  font-size: 13px;
  color: #334155;
  line-height: 1.85;
  margin: 0;
}

/* AI 备课建议分段 */
.advice-sec + .advice-sec { margin-top: 14px; padding-top: 14px; border-top: 1px solid #f1f5f9; }
.advice-sec-title { font-size: 13px; font-weight: 700; color: #1f2937; margin-bottom: 6px; }
.advice-sec-body { white-space: pre-line; }
.advice-more-hint {
  margin-top: 12px;
  padding: 8px 0;
  text-align: center;
  font-size: 12.5px;
  color: #6366F1;
  cursor: pointer;
  border-top: 1px dashed #e0e7ff;
}
.advice-more-hint:hover { color: #4338CA; text-decoration: underline; }

.ai-teaching-meta {
  display: flex;
  gap: 8px;
  margin-top: 12px;
}

/* ── 薄弱知识点列表 ── */
.weak-list { display: flex; flex-direction: column; gap: 6px; }

.weak-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.2s;
}

.weak-item:hover { background: #fef2f2; }

.weak-rank {
  width: 22px; height: 22px;
  border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  font-size: 11px; font-weight: 700; color: #fff;
  flex-shrink: 0;
}

.rank-1 { background: #DC2626; }
.rank-2 { background: #EF4444; }
.rank-3 { background: #F87171; }
.rank-4, .rank-5 { background: #FCA5A5; color: #991B1B; }
.rank-6, .rank-7, .rank-8, .rank-9, .rank-10 { background: #FEE2E2; color: #DC2626; }

.weak-level-dot {
  font-size: 14px;
  width: 20px; height: 20px; border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  color: #fff; font-size: 10px; flex-shrink: 0;
}

.weak-label {
  flex: 1; font-size: 14px; color: #374151;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}

.weak-score { font-size: 13px; font-weight: 600; min-width: 40px; text-align: right; }
.weak-students { font-size: 12px; color: #9CA3AF; min-width: 52px; text-align: right; }
.weak-tags { flex-shrink: 0; }

.weak-level-text {
  font-size: 12px; font-weight: 600;
  min-width: 52px; text-align: right;
}

.weak-full-list {
  margin-top: 8px;
  display: flex; flex-direction: column; gap: 6px;
}

/* ── 底部面板 ── */
.bottom-panel { margin-bottom: 20px; }

.node-selector { margin-bottom: 16px; }

.node-stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
}

.node-stat {
  display: flex; flex-direction: column; gap: 4px;
  padding: 12px 16px;
  background: #f9fafb; border-radius: 8px;
  border: 1px solid #f3f4f6;
}

.ns-label { font-size: 12px; color: #6b7280; }
.ns-value { font-size: 18px; font-weight: 700; color: #1f2937; }

.text-green-600 { color: #16a34a; }
.text-yellow-600 { color: #ca8a04; }
.text-red-500 { color: #ef4444; }

/* ── 学生详情弹窗 ── */
.dialog-loading { padding: 16px 0; }
.dialog-empty { padding: 48px 0; display: flex; justify-content: center; }

.detail-insufficient {
  margin: 0 0 12px;
  padding: 10px 14px;
  font-size: 13px;
  line-height: 1.6;
  color: #b45309;
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 8px;
}

.student-detail-content {
  display: flex; flex-direction: column; gap: 20px;
}

.detail-info-row {
  display: flex; gap: 24px;
  padding: 12px 16px;
  background: #f9fafb; border-radius: 8px;
}

.detail-info-item {
  display: flex; flex-direction: column; gap: 4px;
}

.di-label { font-size: 12px; color: #6b7280; }
.di-value { font-size: 22px; font-weight: 700; }

.detail-section h4 {
  font-size: 14px; font-weight: 600;
  color: #374151; margin: 0 0 10px;
}

.detail-chart { width: 100%; }
.detail-weak-list { display: flex; flex-wrap: wrap; }

.empty-tip {
  text-align: center; color: #9ca3af;
  font-size: 13px; padding: 24px 0;
}

.text-indigo-700 { color: #a5b4fc; }
.text-blue-700 { color: #93c5fd; }
.text-green-700 { color: #86efac; }
.text-orange-700 { color: #fdba74; }
.text-red-700 { color: #fca5a5; }

/* ── 决策型学情概览增强 ── */
.page-intro{display:flex;align-items:flex-end;justify-content:space-between;gap:24px;margin:4px 0 16px}.page-kicker{color:#6366f1;font-size:10px;font-weight:800;letter-spacing:.16em}.page-intro h2{margin:4px 0 3px;color:#172033;font-size:24px}.page-intro p,.section-note{margin:0;color:#8490a3;font-size:12px}.overview-item small{margin-top:2px;color:rgba(255,255,255,.72);font-size:10px}.quality-strip{display:grid;grid-template-columns:repeat(3,minmax(110px,1fr));gap:10px;margin:14px 0;padding:13px;border:1px solid #dbe4f0;border-radius:13px;background:#f8fafc}.quality-strip>div{display:flex;flex-direction:column;gap:3px}.quality-strip span{color:#64748b;font-size:10px}.quality-strip strong{color:#1e293b;font-size:18px}.quality-strip p{grid-column:1/-1;margin:0;padding-top:7px;border-top:1px solid #e2e8f0;color:#b45309;font-size:11px}.quality-高{border-color:#bbf7d0;background:#f0fdf4}.quality-中{border-color:#fde68a;background:#fffbeb}.quality-低{border-color:#fecaca;background:#fff7f7}.action-plan{margin:16px 0}.action-plan>h4{margin:0 0 10px;color:#334155;font-size:13px}.action-plan-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}.decision-card{display:flex;min-width:0;flex-direction:column;padding:14px;border:1px solid #e2e8f0;border-radius:13px;background:#fff;box-shadow:0 5px 16px rgba(51,65,85,.05)}.decision-head{display:flex;align-items:center;gap:7px}.decision-head>span{padding:3px 6px;border-radius:6px;color:#fff;background:#6366f1;font-size:10px;font-weight:800}.decision-head strong{min-width:0;flex:1;overflow:hidden;color:#1e293b;font-size:13px;text-overflow:ellipsis;white-space:nowrap}.decision-head em{color:#64748b;font-size:9px;font-style:normal}.decision-evidence{margin:10px 0 7px;color:#64748b;font-size:10px;line-height:1.6}.decision-action{margin:0;color:#334155;font-size:12px;font-weight:650;line-height:1.65}.decision-card footer{margin-top:auto;padding-top:10px;color:#4f46e5;font-size:10px}.ai-boundary{margin:10px 0 0;padding:8px 10px;border-radius:8px;color:#64748b;background:#f1f5f9;font-size:10px;line-height:1.6}.node-suggestion-panel{margin-top:14px;padding:16px;border:1px solid #e0e7ff;border-radius:13px;background:#fafaff}.node-suggestion-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px}.node-suggestion-head h4{margin:0;color:#312e81;font-size:14px}.node-suggestion-head p{margin:3px 0 0;color:#818cf8;font-size:10px}.suggestion-columns{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}.suggestion-columns section{padding:12px;border-radius:10px;background:#fff}.suggestion-columns span{color:#6366f1;font-size:11px;font-weight:800}.suggestion-columns ul{margin:7px 0 0;padding-left:17px;color:#475569;font-size:11px;line-height:1.7}.methodology-panel{display:flex;flex-direction:column;gap:10px}.method-name{padding:14px;border-radius:12px;color:#fff;background:linear-gradient(135deg,#4f46e5,#7c3aed);font-size:16px;font-weight:800}.methodology-panel section{padding:12px 14px;border:1px solid #e2e8f0;border-radius:10px}.methodology-panel section span{color:#6366f1;font-size:11px;font-weight:800}.methodology-panel section p{margin:5px 0 0;color:#475569;font-size:12px;line-height:1.7}.boundary-box{padding:13px;border:1px solid #fde68a;border-radius:10px;color:#92400e;background:#fffbeb;font-size:12px;line-height:1.7}

/* ── 个体 vs 班级 对比 ── */
.compare-summary {
  display: flex;
  gap: 28px;
  flex-wrap: wrap;
  padding: 10px 14px;
  background: #f9fafb;
  border-radius: 8px;
  margin-bottom: 12px;
}
.compare-item {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.compare-item .di-label { font-size: 12px; color: #6b7280; }
.compare-item .di-value { font-size: 20px; font-weight: 700; }
.compare-vs {
  font-size: 12px;
  color: #94a3b8;
  background: #eef2f7;
  padding: 1px 8px;
  border-radius: 10px;
}

/* ── 班级学业趋势与学情报告 ── */
.trend-header { align-items: center; }
.trend-header-spacer { width: 170px; flex-shrink: 0; }
.trend-header-title { flex: 1; text-align: center; }
.trend-header-title .section-title { justify-content: center; }
.trend-report-grid {
  display: grid;
  grid-template-columns: 1.1fr 1fr;
  gap: 24px;
}
.trend-sub {
  font-size: 14px;
  font-weight: 600;
  color: #374151;
  margin: 0 0 12px;
}
.report-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.report-class-mastery {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 12px 16px;
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  border-radius: 10px;
}
.report-class-mastery .di-label { font-size: 12px; color: #64748b; }
.report-class-mastery .di-value { font-size: 22px; font-weight: 700; }
.report-weak {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 4px;
}
.report-weak-title { font-size: 12px; color: #6b7280; padding-top: 2px; }
.report-suggestion {
  margin: 0;
  font-size: 13px;
  line-height: 1.8;
  color: #334155;
  background: #f8fafc;
  border: 1px solid #eef2f7;
  border-radius: 10px;
  padding: 12px 14px;
}

/* ── 响应式 ── */

/* 教学决策：左侧章节导航 + 右侧连续纵向阅读。 */
.analytics-tabs :deep(.el-tabs__content),
.analytics-tabs :deep(.el-tab-pane) {
  overflow: visible;
}
.decision-layout.decision-layout-flow {
  display: grid;
  grid-template-columns: 190px minmax(0, 1fr);
  align-items: start;
  gap: 18px;
  height: auto;
  min-height: 0;
}
.decision-section-nav {
  position: sticky;
  top: 76px;
  z-index: 12;
  align-self: start;
  max-height: calc(100vh - 96px);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  background: rgba(255, 255, 255, .96);
  box-shadow: 0 8px 24px rgba(51, 65, 85, .08);
}
.decision-nav-title { padding: 2px 6px 9px; color: #94a3b8; font-size: 11px; font-weight: 800; letter-spacing: .14em; }
.decision-nav-item { display: grid; grid-template-columns: 26px 1fr auto; align-items: center; gap: 8px; width: 100%; padding: 10px 8px; border: 1px solid transparent; border-radius: 10px; background: transparent; color: #475569; text-align: left; cursor: pointer; transition: .16s ease; }
.decision-nav-item:hover { background: #f8fafc; border-color: #e2e8f0; }
.decision-nav-item.active { background: #eef2ff; border-color: #c7d2fe; color: #3730a3; box-shadow: 0 4px 12px rgba(79, 70, 229, .09); }
.decision-nav-index { display: grid; place-items: center; width: 24px; height: 24px; border-radius: 7px; background: #f1f5f9; color: #64748b; font-size: 12px; font-weight: 800; }
.decision-nav-item.active .decision-nav-index { background: #4f46e5; color: #fff; }
.decision-nav-copy { display: flex; min-width: 0; flex-direction: column; gap: 2px; }
.decision-nav-copy b { font-size: 12.5px; white-space: nowrap; }
.decision-nav-copy small { color: #94a3b8; font-size: 10px; white-space: nowrap; }
.decision-nav-count { min-width: 22px; padding: 1px 6px; border-radius: 999px; background: #fff; color: #6366f1; font-size: 10px; font-weight: 800; text-align: center; }
.decision-content.decision-content-flow {
  display: flex;
  width: 100%;
  max-height: none;
  overflow: visible;
  padding: 0;
  gap: 20px;
}
.action-flow { overflow: visible; }
.decision-content-flow > .dcard { scroll-margin-top: 88px; }
.decision-section-first { min-height: min(720px, calc(100vh - 205px)); display: flex; flex-direction: column; }
.decision-section-first .problem-grid { flex: 1; align-content: start; }
.problem-card-large { min-height: 148px; padding: 22px 24px; align-items: flex-start; }
.problem-card-large .pc-title { margin-bottom: 9px; font-size: 15px; }
.problem-card-large .pc-desc { font-size: 13.5px; line-height: 1.75; -webkit-line-clamp: 3; }
.problem-expand-row { display: flex; align-items: center; justify-content: center; gap: 12px; margin-top: 16px; padding-top: 14px; border-top: 1px dashed #dbe3ef; color: #94a3b8; font-size: 11px; }
.lesson-card { padding: 20px; background: #f6f7fb; }
.lesson-document {
  max-width: 1080px;
  margin: 0 auto;
  padding: 54px 62px 42px;
  border: 1px solid #dce2ec;
  border-radius: 3px;
  background: #fff;
  color: #263244;
  box-shadow: 0 12px 34px rgba(30, 41, 59, .10);
  font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
  line-height: 1.75;
}
.lesson-doc-cover { text-align: center; padding: 10px 0 34px; border-bottom: 2px solid #1e3a8a; }
.lesson-doc-kicker { color: #64748b; font-size: 10px; font-weight: 800; letter-spacing: .22em; }
.lesson-doc-cover h3 { margin: 8px 0 6px; color: #172554; font-size: 28px; letter-spacing: .06em; }
.lesson-doc-cover p { margin: 0; color: #475569; font-size: 14px; }
.lesson-meta-table, .lesson-flow-table { width: 100%; border-collapse: collapse; table-layout: fixed; margin-top: 24px; }
.lesson-meta-table th, .lesson-meta-table td, .lesson-flow-table th, .lesson-flow-table td { border: 1px solid #cfd8e6; padding: 9px 11px; text-align: left; vertical-align: top; font-size: 12px; }
.lesson-meta-table th { width: 12%; background: #eff3f9; color: #334155; font-weight: 700; }
.lesson-meta-table td { width: 38%; }
.lesson-doc-section { margin-top: 30px; }
.lesson-doc-section h5 { margin: 0 0 14px; padding: 0 0 7px; border-bottom: 1px solid #cbd5e1; color: #1e3a8a; font-size: 16px; }
.lesson-doc-section p { margin: 7px 0; font-size: 13px; }
.lesson-doc-section ol, .lesson-doc-section ul { margin: 8px 0 0; padding-left: 22px; font-size: 12.5px; }
.lesson-doc-section li { margin: 5px 0; }
.lesson-metrics { display: grid; grid-template-columns: repeat(4, 1fr); border: 1px solid #dbe3ef; }
.lesson-metrics > div { min-width: 0; padding: 14px; border-right: 1px solid #dbe3ef; background: #f8fafc; }
.lesson-metrics > div:last-child { border-right: none; }
.lesson-metrics b { display: block; overflow: hidden; color: #1d4ed8; font-size: 18px; text-overflow: ellipsis; white-space: nowrap; }
.lesson-metrics span { display: block; margin-top: 3px; color: #64748b; font-size: 11px; }
.lesson-doc-note { padding: 10px 12px; border-left: 3px solid #60a5fa; background: #eff6ff; color: #475569; }
.lesson-problem-diagnosis { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.lesson-problem-column { border: 1px solid #dbe3ef; background: #fbfdff; }
.lesson-problem-column.common { border-top: 3px solid #ef4444; }
.lesson-problem-column.individual { border-top: 3px solid #6366f1; }
.lesson-problem-column-head { display: flex; justify-content: space-between; padding: 11px 13px; border-bottom: 1px solid #e5eaf2; color: #172554; font-size: 12.5px; }
.lesson-problem-column-head span { color: #94a3b8; font-size: 11px; }
.lesson-problem-column ol { margin: 0; padding: 8px 12px 11px 32px; }
.lesson-problem-column li { padding: 4px 0; }
.lesson-problem-column li strong, .lesson-problem-column li span { display: block; }
.lesson-problem-column li strong { color: #334155; }
.lesson-problem-column li span { margin-top: 2px; color: #64748b; line-height: 1.55; }
.lesson-objectives { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; }
.lesson-objective-item { display: flex; gap: 10px; padding: 12px 14px; border: 1px solid #dbe3ef; background: #fbfdff; font-size: 12.5px; }
.lesson-objective-item b { flex-shrink: 0; color: #1e3a8a; }
.lesson-expand-row { display: flex; align-items: center; justify-content: center; gap: 14px; margin: 28px 0 6px; padding: 18px 0; border-top: 1px dashed #cbd5e1; border-bottom: 1px dashed #cbd5e1; color: #64748b; font-size: 12px; }
.lesson-expanded-content { animation: lesson-expand-in .18s ease; }
@keyframes lesson-expand-in { from { opacity: .35; transform: translateY(-4px); } to { opacity: 1; transform: translateY(0); } }
.lesson-two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 28px; }
.lesson-table-wrap { overflow-x: auto; }
.lesson-flow-table { min-width: 860px; margin-top: 0; }
.lesson-flow-table th { background: #1e3a8a; color: #fff; font-weight: 700; text-align: center; }
.lesson-flow-table th:nth-child(1) { width: 15%; }
.lesson-flow-table th:nth-child(2) { width: 9%; }
.lesson-flow-table th:nth-child(3), .lesson-flow-table th:nth-child(4), .lesson-flow-table th:nth-child(5) { width: 25.33%; }
.lesson-flow-table tbody tr:nth-child(even) { background: #f8fafc; }
.lesson-topic-block { margin-top: 14px; padding: 16px 18px; border: 1px solid #dbe3ef; background: #fbfdff; }
.lesson-topic-title { display: flex; align-items: center; gap: 9px; padding-bottom: 9px; border-bottom: 1px dashed #cbd5e1; }
.lesson-topic-title span { width: 24px; height: 24px; border-radius: 50%; background: #1e3a8a; color: #fff; font-size: 12px; font-weight: 800; line-height: 24px; text-align: center; }
.lesson-topic-title b { color: #172554; font-size: 14px; }
.lesson-topic-title em { margin-left: auto; color: #64748b; font-size: 11px; font-style: normal; }
.lesson-topic-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin: 12px 0; }
.lesson-topic-columns > div { padding: 11px 12px; background: #fff; border: 1px solid #e5eaf2; }
.lesson-three-col { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
.lesson-task-box { padding: 14px; border: 1px solid #dbe3ef; background: #fbfdff; }
.lesson-task-box b { color: #1e3a8a; }
.lesson-task-box p { color: #64748b; font-size: 11.5px; }
.lesson-follow-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 16px; }
.lesson-follow-grid > div { padding: 14px 16px; border: 1px solid #dbe3ef; }
.lesson-advice-sec { padding: 12px 14px; border-left: 3px solid #93c5fd; background: #f8fafc; }
.lesson-advice-sec + .lesson-advice-sec { margin-top: 10px; border-top: none; }
.lesson-doc-footer { display: flex; justify-content: space-between; gap: 16px; margin-top: 34px; padding-top: 12px; border-top: 1px solid #cbd5e1; color: #94a3b8; font-size: 10px; }
.lesson-export-bar { max-width: 1080px; margin: 16px auto 0; padding: 0; }

@media (max-width: 960px) {
  .page-intro{align-items:flex-start;flex-direction:column}.action-plan-grid,.suggestion-columns{grid-template-columns:1fr}
  .overview-stats { grid-template-columns: repeat(2, 1fr); }
  .kp-list-layout {
    flex-direction: column;
  }
  .kp-list-side {
    border-left: none;
    border-top: 1px solid #f3f4f6;
    padding-left: 0;
    padding-top: 16px;
  }
  .ai-unified-grid {
    grid-template-columns: 1fr;
  }
  .trend-report-grid {
    grid-template-columns: 1fr;
  }
  .node-stats {
    grid-template-columns: repeat(2, 1fr);
  }
}

/* ── 子目录 tabs ── */
.analytics-tabs { margin-bottom: 18px; }
.analytics-tabs :deep(.el-tabs__header) { margin-bottom: 18px; }
.analytics-tabs :deep(.el-tabs__item) { font-size: 14px; font-weight: 600; }

/* ── 列表排序提示 / 查看更多 ── */
.list-sort-hint { font-size: 12px; color: #94a3b8; margin: 0 0 12px; }
.list-sort-hint b { color: #475569; }
.kp-list-more, .student-list-more { text-align: center; padding: 10px 0 2px; }

.kp-all-toolbar, .student-all-toolbar { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
.kp-all-list { max-height: 60vh; overflow-y: auto; }
.kp-all-list .kp-list-row { cursor: pointer; }
.student-all-list { max-height: 60vh; overflow-y: auto; }

/* ── AI 学情问答面板 ── */
/* ── AI 学情问答面板（配色沿用系统靛蓝主色系） ── */
.ai-qa-panel {
  display: grid;
  grid-template-columns: 236px 1fr;
  gap: 14px;
  height: calc(100vh - 240px);
  min-height: 560px;
  background: #f8fafc;
  border: 1px solid #eef2f7;
  border-radius: 12px;
  padding: 12px;
  box-shadow: 0 2px 8px rgba(51, 65, 85, .05);
}

/* 左侧：问答记录 */
.ai-qa-side {
  display: flex;
  flex-direction: column;
  background: #fff;
  border: 1px solid #eef2f7;
  border-radius: 10px;
  padding: 12px 10px;
  min-height: 0;
}
.ai-qa-side-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
  padding: 0 2px;
}
.ai-qa-side-title { display: flex; align-items: center; gap: 6px; font-size: 13.5px; font-weight: 700; color: #1f2937; }
.ai-qa-side-ico {
  width: 22px; height: 22px; border-radius: 6px;
  background: linear-gradient(135deg, #6366f1, #8b5cf6);
  color: #fff; font-size: 12px;
  display: inline-flex; align-items: center; justify-content: center;
}
.ai-history-count { font-size: 11px; color: #4f46e5; background: #eef2ff; border-radius: 10px; padding: 1px 6px; }
.ai-new-btn { font-weight: 600; }
.ai-new-plus { font-size: 14px; line-height: 1; margin-right: 1px; }
.ai-qa-history-list { display: flex; flex-direction: column; gap: 6px; overflow-y: auto; flex: 1; min-height: 0; }
.ai-history-empty {
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 6px; padding: 44px 10px; color: #94a3b8; text-align: center;
}
.ai-empty-ico {
  width: 40px; height: 40px; border-radius: 12px;
  background: #eef2ff; color: #6366f1; font-size: 16px;
  display: flex; align-items: center; justify-content: center;
}
.ai-history-empty p { margin: 4px 0 0; font-size: 13px; color: #64748b; }
.ai-history-empty small { font-size: 11px; }
.ai-history-item {
  padding: 9px 11px; border-radius: 8px; background: #fbfcfe;
  border: 1px solid #f1f5f9; cursor: pointer; transition: all .15s; position: relative;
}
.ai-history-item:hover { background: #f0f2ff; border-color: #e0e7ff; }
.ai-history-item.active { background: #eef2ff; border-color: #c7d2fe; box-shadow: 0 2px 8px rgba(99, 102, 241, .1); }
.ai-history-item.active::before {
  content: ''; position: absolute; left: -1px; top: 50%; transform: translateY(-50%);
  width: 3px; height: 58%; border-radius: 2px; background: #6366f1;
}
.ai-history-q {
  display: block; font-size: 12.5px; color: #334155; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; margin-bottom: 3px;
}
.ai-history-item.active .ai-history-q { color: #4338ca; font-weight: 600; }
.ai-history-time { font-size: 11px; color: #94a3b8; }

/* 右侧：对话区 */
.ai-qa-main {
  display: flex; flex-direction: column; background: #fff;
  border: 1px solid #eef2f7; border-radius: 10px; overflow: hidden; min-height: 0;
}

/* 顶部栏（48px） */
.ai-qa-topbar {
  display: flex; align-items: center; gap: 10px; min-height: 48px;
  padding: 8px 14px; border-bottom: 1px solid #eef2f7; background: #fff;
}
.ai-qa-bot { display: flex; align-items: center; gap: 10px; min-width: 0; }
.bot-avatar {
  width: 34px; height: 34px; border-radius: 9px; flex-shrink: 0; position: relative;
  background: linear-gradient(135deg, #6366f1, #8b5cf6);
  color: #fff; font-size: 12px; font-weight: 700;
  display: flex; align-items: center; justify-content: center;
}
.bot-avatar::after {
  content: ''; position: absolute; right: -2px; bottom: -2px;
  width: 10px; height: 10px; border-radius: 50%; background: #22c55e; border: 2px solid #fff;
}
.bot-info { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.bot-name { font-size: 13.5px; font-weight: 700; color: #1f2937; line-height: 1.2; }
.bot-status { display: flex; align-items: center; gap: 5px; font-size: 11px; color: #64748b; }
.status-dot { width: 5px; height: 5px; border-radius: 50%; background: #22c55e; display: inline-block; }
.ai-topbar-actions { margin-left: auto; display: flex; align-items: center; gap: 6px; flex-shrink: 0; }

/* 消息区 */
.ai-qa-messages {
  flex: 1; min-height: 0; overflow-y: auto; background: #f8fafc;
  padding: 16px; display: flex; flex-direction: column; gap: 16px; scroll-behavior: smooth;
}

/* 空状态 */
.ai-qa-welcome {
  display: flex; flex-direction: column; align-items: center; text-align: center;
  padding: 20px 16px; margin: auto 0;
}
.welcome-badge {
  position: relative; width: 60px; height: 60px; border-radius: 18px;
  background: linear-gradient(135deg, #6366f1, #8b5cf6);
  color: #fff; font-size: 20px; font-weight: 700;
  display: flex; align-items: center; justify-content: center;
  box-shadow: 0 8px 24px rgba(99, 102, 241, .3);
}
.welcome-badge::after {
  content: ''; position: absolute; inset: 0; border-radius: 18px;
  background: linear-gradient(135deg, rgba(255,255,255,.18), transparent 60%);
}
.ai-qa-welcome h4 { margin: 16px 0 6px; font-size: 18px; font-weight: 700; color: #1f2937; }
.ai-qa-welcome h4 em { font-style: normal; background: linear-gradient(135deg, #6366f1, #8b5cf6); -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; }
.ai-qa-welcome p { margin: 0 0 20px; font-size: 13px; color: #64748b; }
.ai-suggest { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; width: 100%; max-width: 620px; }
.ai-suggest-item {
  display: flex; align-items: center; gap: 8px; text-align: left;
  padding: 12px 14px; border: 1px solid #eef2f7; border-radius: 8px;
  background: #fff; cursor: pointer; transition: all .15s;
  box-shadow: 0 2px 8px rgba(51, 65, 85, .04);
}
.ai-suggest-item:hover {
  border-color: #c7d2fe; background: #f8faff;
  box-shadow: 0 4px 14px rgba(99, 102, 241, .12); transform: translateY(-1px);
}
.ai-suggest-idx {
  flex-shrink: 0; width: 20px; height: 20px; border-radius: 6px;
  background: #eef2ff; color: #4f46e5; font-size: 11px; font-weight: 700;
  display: flex; align-items: center; justify-content: center;
}
.ai-suggest-text { flex: 1; font-size: 13px; color: #334155; line-height: 1.5; }
.ai-suggest-item:hover .ai-suggest-text { color: #4338ca; }
.suggest-arrow { color: #c7d2fe; font-size: 13px; flex-shrink: 0; }
.ai-suggest-item:hover .suggest-arrow { color: #6366f1; }

/* 对话气泡 */
.ai-msg { display: flex; gap: 10px; }
.ai-msg.user { flex-direction: row-reverse; }
.ai-msg-avatar {
  width: 30px; height: 30px; border-radius: 9px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  font-size: 11.5px; font-weight: 700;
}
.ai-msg.ai .ai-msg-avatar { background: linear-gradient(135deg, #6366f1, #8b5cf6); color: #fff; }
.ai-msg.user .ai-msg-avatar { background: #6366f1; color: #fff; border-radius: 50%; box-shadow: 0 2px 6px rgba(99, 102, 241, .28); }
.ai-msg-col { display: flex; flex-direction: column; gap: 6px; min-width: 0; max-width: min(760px, 82%); }
.ai-msg.user .ai-msg-col { align-items: flex-end; }
.ai-msg-name { font-size: 11px; color: #94a3b8; padding: 0 2px; }
.ai-msg-time { margin-left: 6px; font-size: 10.5px; color: #cbd5e1; }
.ai-msg-body {
  font-size: 14px; line-height: 1.8; border-radius: 10px;
  padding: 12px 14px; word-break: break-word; min-width: 0;
}
.ai-msg.ai .ai-msg-body {
  background: #fff; border: 1px solid #eef2f7; border-top-left-radius: 2px;
  color: #334155; box-shadow: 0 2px 8px rgba(51, 65, 85, .05);
}
.ai-msg.user .ai-msg-body {
  background: linear-gradient(135deg, #6366f1, #7c6df0);
  border: none; border-bottom-right-radius: 2px;
  color: #fff; font-weight: 500;
  box-shadow: 0 4px 14px rgba(99, 102, 241, .22);
}

/* 分段与关键词高亮 */
.ai-seg + .ai-seg { margin-top: 10px; padding-top: 10px; border-top: 1px dashed #eef2f7; }
.ai-seg-title { font-size: 13px; font-weight: 700; color: #4338ca; margin-bottom: 4px; }
.ai-seg-text { margin: 0; white-space: pre-line; }
.ai-hl { color: #4338ca; font-weight: 700; background: rgba(99, 102, 241, .1); border-radius: 3px; padding: 0 3px; }
.ai-caret {
  display: inline-block; width: 6px; height: 14px; margin-left: 2px;
  background: #6366f1; border-radius: 1px; vertical-align: -2px;
  animation: aiCaret .7s steps(1) infinite;
}
@keyframes aiCaret { 0%, 49% { opacity: 1 } 50%, 100% { opacity: 0 } }

/* 消息底部操作（hover 显示） */
.ai-msg-actions { display: flex; gap: 12px; padding: 0 2px; opacity: 0; transition: opacity .15s; }
.ai-msg-actions:focus-within { opacity: 1; }
.ai-msg:hover .ai-msg-actions { opacity: 1; }
.ai-msg-act {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 11.5px; color: #94a3b8; background: none; border: none;
  cursor: pointer; padding: 0; transition: color .15s;
}
.ai-msg-act:hover { color: #4f46e5; }

/* 继续追问 */
.ai-followup { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 2px; }
.ai-followup-chip {
  font-size: 12px; color: #4338ca; background: #f5f3ff;
  border: 1px solid #e0e7ff; border-radius: 14px; padding: 4px 10px;
  cursor: pointer; transition: all .15s;
}
.ai-followup-chip:hover { background: #eef2ff; border-color: #c7d2fe; }

/* 数据依据 */
.ai-msg-evidence { background: #f8fafc; border: 1px solid #eef2f7; border-radius: 8px; padding: 8px 10px; }
.ev-title { display: block; font-size: 11px; font-weight: 700; color: #6366f1; margin-bottom: 6px; }
.ev-tags { display: flex; flex-wrap: wrap; gap: 6px; }
.ai-ev { font-size: 11px; color: #475569; background: #fff; border: 1px solid #eef2f7; border-radius: 12px; padding: 2px 8px; }

/* 加载状态 */
.ai-msg-body.typing { display: flex; gap: 4px; align-items: center; padding: 14px 16px; }
.ai-msg-body.typing i {
  width: 6px; height: 6px; border-radius: 50%; background: #a5b4fc;
  display: inline-block; animation: aiDot 1.2s infinite ease-in-out;
}
.ai-msg-body.typing i:nth-child(2) { animation-delay: .15s; background: #818cf8; }
.ai-msg-body.typing i:nth-child(3) { animation-delay: .3s; background: #6366f1; }
@keyframes aiDot {
  0%, 80%, 100% { transform: translateY(0); opacity: .5 }
  40% { transform: translateY(-4px); opacity: 1 }
}
.ai-typing-hint { font-size: 11.5px; color: #94a3b8; padding: 0 2px; }

/* 底部输入区 */
.ai-qa-input { border-top: 1px solid #eef2f7; background: #fff; padding: 10px 14px 12px; }
.ai-input-box {
  border: 1px solid #e2e8f0; border-radius: 8px; padding: 8px 10px 6px;
  background: #fff; transition: border-color .15s, box-shadow .15s;
}
.ai-input-box:focus-within { border-color: #a5b4fc; box-shadow: 0 0 0 3px rgba(99, 102, 241, .12); }
.ai-input-box :deep(.el-textarea__inner) {
  border: none; box-shadow: none; padding: 2px 0 6px;
  font-size: 14px; line-height: 1.7; resize: none; background: transparent;
}
.ai-input-foot { display: flex; align-items: center; gap: 10px; }
.ai-input-hint { font-size: 11px; color: #b0b9c8; }
.ai-input-foot .el-button { margin-left: auto; flex-shrink: 0; }
.ai-send-btn {
  width: 38px; height: 38px;
  background: linear-gradient(135deg, #6366f1, #8b5cf6) !important;
  border: none !important;
  box-shadow: 0 4px 12px rgba(99, 102, 241, .3);
  transition: transform .15s, box-shadow .15s, opacity .15s;
}
.ai-send-btn:hover:not(.is-disabled) { transform: translateY(-1px); box-shadow: 0 6px 16px rgba(99, 102, 241, .4); }
.ai-send-btn.is-disabled {
  background: #e5e7eb !important;
  box-shadow: none;
}
.send-arrow { font-size: 17px; font-weight: 700; line-height: 1; }

/* ── 学情概览：图表区（单卡片全宽，薄弱 TOP 已移至「知识点掌握」） ── */
.overview-charts { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin-bottom: 8px; }
.ov-chart-card { background: #fff; border: 1px solid #eef2f7; border-radius: 14px; padding: 16px 18px; box-shadow: 0 6px 22px rgba(51,65,85,.05); }
.ov-chart-full { max-width: 760px; margin: 0 auto; width: 100%; }
.ov-chart-title { margin: 0 0 2px; font-size: 15px; font-weight: 600; color: #1f2937; }
.ov-chart-note { margin: 0 0 6px; font-size: 12px; color: #94a3b8; }
.ov-side { display: flex; flex-direction: column; gap: 12px; }
.ov-weak-panel { display: flex; flex-direction: column; }
.ov-weak-list { display: flex; flex-direction: column; gap: 6px; margin-top: 4px; }
.ov-weak-item { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 8px; cursor: pointer; transition: background .15s; }
.ov-weak-item:hover { background: #f0f0ff; }
.ov-weak-rank { width: 22px; height: 22px; flex-shrink: 0; display: flex; align-items: center; justify-content: center; background: #fef2f2; color: #ef4444; border-radius: 6px; font-size: 12px; font-weight: 700; }
.ov-weak-label { flex: 1; font-size: 13px; font-weight: 500; color: #374151; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ov-weak-rate { font-size: 12px; font-weight: 600; white-space: nowrap; }
.overview-item-click { cursor: pointer; }
.overview-item-click:hover .overview-value { text-decoration: underline; }
.jump-arrow { margin-left: 6px; font-size: 12px; color: #c7d2fe; font-weight: 600; }

/* ── 学生网格卡片 ── */
.student-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 14px; max-height: 480px; overflow-y: auto; padding: 2px; }
/* 「查看所有学生」展开态：在当前页向下铺开全部学生，不再限制高度 */
.student-grid-all { max-height: none; overflow-y: visible; }

/* ── 能力分层概览 + 学生层级标签 ── */
.tier-overview { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 4px 0 14px; }
.tier-card { display: flex; align-items: center; gap: 8px; padding: 12px 14px; border-radius: 12px; border: 1px solid #eef2f7; background: #fff; }
.tier-dot { width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }
.tier-name { font-size: 13px; font-weight: 600; color: #334155; }
.tier-count { font-size: 15px; font-weight: 800; }
.tier-avg { font-size: 12px; color: #94a3b8; margin-left: auto; }
.tier-high .tier-dot { background: #22C55E; }
.tier-high .tier-count { color: #16a34a; }
.tier-mid .tier-dot { background: #EAB308; }
.tier-mid .tier-count { color: #ca8a04; }
.tier-low .tier-dot { background: #EF4444; }
.tier-low .tier-count { color: #dc2626; }
.sc-tier { margin-left: auto; font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px; }
.sc-tier.tier-high { background: #dcfce7; color: #16a34a; }
.sc-tier.tier-mid { background: #fef9c3; color: #ca8a04; }
.sc-tier.tier-low { background: #fee2e2; color: #dc2626; }
.student-card { display: flex; flex-direction: column; gap: 10px; padding: 14px; border: 1px solid #eef2f7; border-radius: 12px; background: #fff; cursor: pointer; transition: all .18s; }
.student-card:hover { border-color: #6366f1; box-shadow: 0 6px 18px rgba(99,102,241,.12); transform: translateY(-2px); }
.sc-head { display: flex; align-items: center; gap: 10px; }
.sc-name { font-size: 14px; font-weight: 600; color: #1f2937; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sc-bar { width: 100%; }
.sc-meta { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #6b7280; flex-wrap: wrap; }
.sc-meta b { font-size: 13px; }
.sc-dot { color: #d1d5db; }
.student-all-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 12px; max-height: 60vh; overflow-y: auto; }

/* ── 学生详情弹窗：左侧竖向导航 + 滚动体 ──
   注意：Element Plus 会把 class="student-detail-dialog" 加在 .el-dialog「元素自身」上，
   所以 `.student-detail-dialog :deep(.el-dialog)`（= 后代选择器）永远不命中，
   弹窗级样式必须写在下方「非 scoped 全局样式块」里。 */
.student-detail-content {
  display: flex;
  flex-direction: row;
  align-items: stretch;
  gap: 0;
  flex: 1 1 auto;
  min-height: 0;
  /* 兜底：即使弹窗级样式的 flex 链没生效，这里也有明确高度 → .detail-body 一定能滚动，
     左侧导航不会被一起卷走 */
  height: min(74vh, 820px);
}
/* 锚点定位的落点留白：即使走 scrollIntoView 兜底也不会贴住顶部 */
.detail-body [id^="sec-"] { scroll-margin-top: 12px; }
/* 再加一道保险：万一有外层容器在滚，导航也吸附在顶部而不是滚走 */
.detail-nav-vertical { position: sticky; top: 0; align-self: flex-start; max-height: 100%; width: 150px; flex-shrink: 0; display: flex; flex-direction: column; gap: 4px; padding: 8px 10px; border-right: 1px solid #eef2f7; background: #fafbff; border-radius: 12px 0 0 12px; overflow-y: auto; }
.detail-nav-item { display: flex; align-items: center; gap: 8px; text-align: left; font-size: 13px; padding: 10px 12px; border-radius: 8px; border: none; background: transparent; color: #475569; cursor: pointer; transition: all .15s; }
.detail-nav-icon { font-size: 14px; line-height: 1; }
.detail-nav-item:hover { background: #eef2ff; }
.detail-nav-item.active { background: #e0e7ff; color: #4338ca; font-weight: 600; }
.detail-body { flex: 1; min-height: 0; overflow-y: auto; max-height: none; padding: 4px 22px; position: relative; }
.detail-info-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; padding: 4px; margin-bottom: 8px; }
.detail-info-item { display: flex; flex-direction: column; gap: 6px; padding: 14px 16px; border-radius: 12px; border: 1px solid #eef2f7; box-shadow: 0 2px 8px rgba(51,65,85,.04); }
.detail-info-item:nth-child(1) { background: linear-gradient(135deg, #f0fdf4, #eafff3); border-color: #bbf7d0; }
.detail-info-item:nth-child(2) { background: linear-gradient(135deg, #eff6ff, #eaf2ff); border-color: #bfdbfe; }
.detail-info-item:nth-child(3) { background: linear-gradient(135deg, #fff7ed, #fff3e4); border-color: #fed7aa; }
.detail-info-item:nth-child(4) { background: linear-gradient(135deg, #fef2f2, #feeaea); border-color: #fecaca; }
.detail-info-item .di-label { font-size: 12px; color: #6b7280; font-weight: 600; }
.detail-section { padding: 18px 0; border-bottom: 1px solid #eef2f7; }
.detail-section:last-child { border-bottom: none; }
.detail-section h4 { font-size: 15px; font-weight: 600; color: #1f2937; margin: 0 0 12px; padding-left: 10px; border-left: 3px solid #6366f1; }

/* ── 教学决策：功能模块 ── */
.decision-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 18px; margin: 2px 0 0; font-size: 12px; color: #64748b; }
.decision-meta b { color: #1e293b; font-size: 14px; }
.decision-meta-warn { color: #b45309; }
/* ── 教学决策：左侧导航 + 右侧单列滚动布局 ── */
.decision-layout {
  display: flex;
  gap: 16px;
  align-items: stretch;
  height: calc(100vh - 176px);
  min-height: 480px;
}

/* 左侧：模块导航（固定列，不滚动，点击切换右侧模块） */
.decision-sidebar {
  width: 176px;
  flex-shrink: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px 8px;
  background: #f8fafc;
  border: 1px solid #eef2f7;
  border-radius: 12px;
}
.dsb-title { font-size: 11px; font-weight: 700; color: #94a3b8; letter-spacing: .04em; padding: 4px 8px 8px; }

/* 左侧顶部：班级 / 学生 问题视图切换 */
.dsb-scope {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
  padding: 4px;
  margin-bottom: 10px;
  background: #eef2f7;
  border-radius: 10px;
}
.dsb-scope-btn {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 7px 4px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  cursor: pointer;
  transition: all .15s ease;
}
.dsb-scope-btn:hover { background: #e2e8f0; }
.dsb-scope-btn.active {
  background: #fff;
  border-color: #e0e7ff;
  box-shadow: 0 2px 8px rgba(67,56,202,.1);
}
.dsb-scope-name { font-size: 12.5px; font-weight: 700; color: #475569; line-height: 1.2; }
.dsb-scope-btn.active .dsb-scope-name { color: #4338ca; }
.dsb-scope-sub { font-size: 10px; color: #94a3b8; line-height: 1.2; }
.dsb-scope-btn.active .dsb-scope-sub { color: #6366f1; }
.dsb-item {
  display: flex;
  align-items: center;
  gap: 8px;
  text-align: left;
  font-size: 12.5px;
  padding: 10px 8px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: #475569;
  cursor: pointer;
  transition: all .15s ease;
}
.dsb-item:hover { background: #eef2f7; }
.dsb-item.active { background: #fff; border-color: #e0e7ff; color: #4338ca; font-weight: 600; box-shadow: 0 2px 8px rgba(67,56,202,.08); }
.dsb-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.dsb-label { line-height: 1.3; }

/* 右侧：主内容区（单列向下排列，独立滚动） */
.decision-content {
  flex: 1 1 0;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
  overflow-y: auto;
  padding-right: 6px;
}

/* 导出功能条：右下角 */
.decision-export-bar {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 4px;
}

/* 统一模块卡片 */
.dcard {
  background: #fff;
  border: 1px solid #eef2f7;
  border-radius: 14px;
  padding: 24px 26px;
  box-shadow: 0 6px 22px rgba(51,65,85,.05);
  scroll-margin-top: 16px;
}
.dcard-head { display: flex; align-items: center; gap: 12px; margin-bottom: 14px; }
.dcard-index {
  width: 28px; height: 28px;
  flex-shrink: 0;
  border-radius: 8px;
  color: #fff;
  font-size: 14px;
  font-weight: 800;
  display: flex;
  align-items: center;
  justify-content: center;
}
.dcard-head-text { display: flex; flex-direction: column; gap: 2px; }
.dcard-head-text h4 { margin: 0; font-size: 15.5px; font-weight: 700; color: #1f2937; }
.dcard-sub { font-size: 11.5px; font-weight: 400; color: #94a3b8; }

/* ── 决策导出工具条 ── */
.decision-tools { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 14px; padding-top: 14px; border-top: 1px solid #f1f5f9; }

/* ── 图表区 ── */
.chart-row { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.chart-cell { min-width: 0; border: 1px solid #f1f5f9; border-radius: 10px; padding: 10px 12px; background: #fbfdff; }
.chart-cap { font-size: 12px; font-weight: 700; color: #475569; margin-bottom: 6px; }

/* ── 行动清单：共性/个性分组 ── */
.action-group { margin-top: 6px; }
.action-group + .action-group { margin-top: 22px; }
.action-group-title { display: flex; align-items: center; gap: 8px; font-size: 13.5px; font-weight: 700; color: #1f2937; padding-bottom: 8px; margin-bottom: 12px; border-bottom: 1px solid #f1f5f9; }
.action-group-title .ag-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.action-group-title.common .ag-dot { background: #ef4444; }
.action-group-title.individual .ag-dot { background: #6366f1; }
.action-group-title .ag-count { margin-left: auto; font-size: 12px; font-weight: 500; color: #94a3b8; }

/* ── 问题分析：共性问题 / 个性问题 ── */
.problem-group { margin-top: 6px; }
.problem-group + .problem-group { margin-top: 22px; }
/* 共性问题 / 个性问题 分组标题（与行动清单分组标题同款） */
.problem-group-title { display: flex; align-items: center; gap: 8px; font-size: 13.5px; font-weight: 700; color: #1f2937; padding-bottom: 8px; margin-bottom: 12px; border-bottom: 1px solid #f1f5f9; }
.problem-group-title .ag-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.problem-group-title.common .ag-dot { background: #ef4444; }
.problem-group-title.individual .ag-dot { background: #6366f1; }
.problem-group-title .ag-count { margin-left: auto; font-size: 12px; font-weight: 500; color: #94a3b8; }
.problem-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; }
.problem-card {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  min-height: 138px;
  padding: 20px 22px;
  border: 1px solid #eef2f7;
  border-radius: 10px;
  background: #fff;
  cursor: pointer;
  transition: all .15s ease;
}
.problem-card:hover { border-color: #c7d2fe; box-shadow: 0 4px 14px rgba(99,102,241,.1); transform: translateX(2px); }
.pc-body { flex: 1; min-width: 0; }
.pc-title { font-size: 15px; font-weight: 700; color: #1f2937; margin-bottom: 8px; }
.pc-title b { font-weight: 700; }
.pc-idx { color: #6366f1; font-weight: 700; margin-right: 2px; }
.pc-sep { color: #cbd5e1; margin: 0 3px; }
.pc-desc { font-size: 13px; color: #64748b; line-height: 1.7; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.pc-evidence { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px; }
.pc-evidence span { padding: 4px 8px; border-radius: 999px; background: #f1f5f9; color: #475569; font-size: 11px; line-height: 1.2; }
.pc-arrow { flex-shrink: 0; color: #94a3b8; font-size: 15px; padding-top: 2px; }

/* 序号层级：大项中文数字+顿号（写在标题里），子项阿拉伯数字+顿号 */
.dc-idx { padding: 0 !important; background: transparent !important; color: #6366f1 !important; font-size: 12px !important; font-weight: 800 !important; }
.wq-idx { color: #6366f1; font-weight: 700; }

/* ── 问题详情弹窗 ── */
.problem-dialog-body { display: flex; flex-direction: column; gap: 18px; max-height: 72vh; overflow-y: auto; padding-right: 6px; }
.pdg-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.pdg-errtype { font-size: 12px; color: #94a3b8; }
.pdg-meta { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px 20px; padding: 18px 20px; background: #f8fafc; border: 1px solid #eef2f7; border-radius: 12px; }
.pdg-meta-item { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.pdg-meta-label { font-size: 12px; color: #94a3b8; flex-shrink: 0; }
.pdg-meta-value { font-size: 13px; font-weight: 600; color: #334155; text-align: right; }
.pdg-meta-value.pdg-em { color: #1f2937; font-weight: 700; }
.pdg-meta-value.pdg-danger { color: #dc2626; }
.pdg-label { font-size: 14px; font-weight: 800; color: #475569; margin-bottom: 8px; }
.pdg-text { margin: 0; font-size: 13.5px; color: #334155; line-height: 1.8; }
.pdg-text.pdg-tip { background: #eef2ff; padding: 10px 12px; border-radius: 8px; color: #4338ca; }
.pdg-block { padding: 16px 18px; border: 1px solid #eef2f7; border-radius: 12px; background: #fff; }
.pdg-checklist { border-color: #c7d2fe; background: #fafaff; }
.pdg-action-title { margin-bottom: 14px; padding: 12px 14px; border-radius: 8px; background: #eef2ff; color: #3730a3; font-weight: 700; }
.pdg-plan-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin: 12px 0; }
.pdg-plan-grid > div { padding: 14px; border: 1px solid #e2e8f0; border-radius: 10px; background: #fff; }
.pdg-plan-grid b { color: #1e3a8a; font-size: 13px; }
.pdg-plan-grid ol { margin: 8px 0 0; padding-left: 20px; color: #475569; font-size: 13px; line-height: 1.7; }

/* ── 行动卡片增强 ── */
.decision-tags { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 2px; }
.action-detail { margin-top: 10px; padding: 10px; border: 1px solid #eef2f7; border-radius: 8px; background: #f8fafc; }
.ad-label { font-size: 12px; font-weight: 700; color: #475569; }
.stu-tags { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }

/* ── 行动卡片：点击展开详情 ── */
.decision-card { cursor: pointer; transition: border-color .15s ease, box-shadow .15s ease, transform .15s ease; }
.decision-card:hover { border-color: #c7d2fe; box-shadow: 0 8px 24px rgba(99,102,241,.12); transform: translateY(-1px); }
.decision-card.expanded { border-color: #6366f1; }
.dc-chevron { flex-shrink: 0; color: #94a3b8; font-size: 12px; transition: transform .2s ease; }
.dc-chevron.open { transform: rotate(180deg); color: #6366f1; }
.decision-action-brief { margin-top: 8px; overflow: hidden; color: #475569; font-size: 13px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.decision-full { display: flex; flex-direction: column; }

/* 行动卡片：头部字号加大 */
.decision-card { min-height: 210px; padding: 20px; }
.decision-card .decision-head strong { font-size: 15px; }
.action-card-points { margin: 12px 0 0; padding-left: 20px; color: #64748b; font-size: 12.5px; line-height: 1.7; }
.action-card-students { margin-top: 10px; color: #4f46e5; font-size: 12px; font-weight: 650; }

/* 行动卡片底部：左侧关键参数 + 右侧「标记完成」链接，紧凑一行 */
.action-card-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 10px; padding-top: 8px; border-top: 1px dashed #eef2f7; }
.acf-meta { font-size: 11.5px; color: #94a3b8; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* 行动清单卡片两列（覆盖 minified 的 3 列），一行两个 */
.action-plan-grid { grid-template-columns: repeat(2, 1fr); }

/* 行动清单滚动窗口（共性+个性整体可滚动，减少占用高度） */
.action-scroll { max-height: 380px; overflow-y: auto; padding-right: 4px; }

/* 行动卡片：已完成/已解决状态 */
.action-resolve-row { margin-top: 10px; padding-top: 10px; border-top: 1px dashed #eef2f7; display: flex; justify-content: flex-end; }
.decision-card.resolved { opacity: 0.62; border-color: #86efac; }
.decision-card.resolved .decision-head strong { text-decoration: line-through; color: #6b7280; }

/* 教学行动详情弹窗 */
.action-dialog-body { display: grid; grid-template-columns: 1fr 1fr; gap: 16px 20px; max-height: 72vh; overflow-y: auto; padding-right: 6px; }
.adg-scope-row, .adg-tags, .adg-footer { grid-column: 1 / -1; }
.adg-block { padding: 16px 18px; border: 1px solid #eef2f7; border-radius: 12px; background: #fff; }
.adg-scope-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.adg-priority { font-size: 13px; font-weight: 700; color: #6366f1; }
.adg-tags { display: flex; flex-wrap: wrap; gap: 6px; }
.adg-label { font-size: 12px; font-weight: 700; color: #64748b; margin-bottom: 6px; }
.adg-text { margin: 0; font-size: 13px; color: #334155; line-height: 1.75; }
.adg-text.adg-action { font-weight: 650; color: #1f2937; background: #f8fafc; padding: 10px 12px; border-radius: 8px; }
.adg-list { margin: 0; padding-left: 0; list-style: none; counter-reset: adg; font-size: 13px; color: #334155; line-height: 1.75; }
.adg-list li { position: relative; padding-left: 24px; margin-bottom: 3px; counter-increment: adg; }
/* 子项统一使用「阿拉伯数字 + 顿号」，不使用圈号/项目符号 */
.adg-list li::before { content: counter(adg) "、"; position: absolute; left: 0; color: #6366F1; font-weight: 700; }
.adg-list-warn li::before { color: #EF4444; }
.adg-footer { display: flex; justify-content: flex-end; padding-top: 12px; border-top: 1px solid #f1f5f9; }

@media (max-width: 960px) {
  .ai-qa-panel { grid-template-columns: 1fr; height: auto; min-height: 0; }
  .ai-suggest { grid-template-columns: 1fr; }
  .ai-msg-col { max-width: 90%; }
  .ai-qa-messages { max-height: 60vh; }
  .overview-charts { grid-template-columns: 1fr; }
  .student-detail-content { flex-direction: column; height: auto; min-height: 0; }
  .detail-nav-vertical { width: 100%; flex-direction: row; flex-wrap: wrap; border-right: none; border-bottom: 1px solid #eef2f7; overflow-y: visible; }
  .decision-layout { flex-direction: column; height: auto; min-height: 0; }
  .decision-layout.decision-layout-flow { grid-template-columns: 1fr; }
  .decision-section-nav { position: sticky; top: 0; flex-direction: row; overflow-x: auto; padding: 8px; }
  .decision-nav-title, .decision-nav-copy small, .decision-nav-count { display: none; }
  .decision-nav-item { min-width: max-content; grid-template-columns: 24px auto; }
  .decision-content { max-height: none; overflow: visible; }
  .lesson-document { padding: 30px 22px; }
  .lesson-metrics, .lesson-objectives, .lesson-two-col, .lesson-topic-columns, .lesson-three-col, .lesson-follow-grid, .lesson-problem-diagnosis { grid-template-columns: 1fr; }
  .lesson-metrics > div { border-right: none; border-bottom: 1px solid #dbe3ef; }
  .lesson-doc-footer { flex-direction: column; }
  .lesson-export-bar { justify-content: flex-start; flex-wrap: wrap; }
  .problem-grid { grid-template-columns: 1fr; }
  .pdg-meta { grid-template-columns: 1fr; }
  .pdg-plan-grid, .action-dialog-body { grid-template-columns: 1fr; }
  .lesson-expand-row { align-items: stretch; flex-direction: column; text-align: center; }
  .chart-row { grid-template-columns: 1fr; }
}
</style>

<!-- 学生详情弹窗（非 scoped）：Element Plus 会把 class 加在 .el-dialog 元素「自身」上，
     且弹窗内容被挂到 body，作用域样式（.student-detail-dialog[data-v-x] .el-dialog）不命中也不可靠，
     因此弹窗级布局用全局选择器；下面两种写法同时保留，兼容 class 落在自身或祖先的情况。 -->
<style>
.el-dialog.problem-detail-dialog,
.problem-detail-dialog .el-dialog,
.el-dialog.action-detail-dialog,
.action-detail-dialog .el-dialog {
  width: min(920px, calc(100vw - 40px)) !important;
  max-height: 88vh;
  border-radius: 16px;
  display: flex;
  flex-direction: column;
}
.el-dialog.problem-detail-dialog .el-dialog__body,
.problem-detail-dialog .el-dialog .el-dialog__body,
.el-dialog.action-detail-dialog .el-dialog__body,
.action-detail-dialog .el-dialog .el-dialog__body {
  min-height: 0;
  padding: 16px 24px 24px;
  overflow: hidden;
}
.el-dialog.student-detail-dialog,
.student-detail-dialog .el-dialog {
  border-radius: 14px;
  /* 用「明确高度」而不是 max-height：max-height 下高度仍由内容撑开，
     内部 flex 高度不确定，会导致 .detail-body 不滚动、整个弹窗被外层 overlay 卷着滚
     （表现就是左侧导航跟着内容一起滚走）。定死高度后内部 flex 才能确定性分配。 */
  height: 88vh;
  max-height: 88vh;
  display: flex;
  flex-direction: column;
  /* 水平 + 竖直双居中：固定定位铺满视口 + 四向 margin:auto（宽高都已确定，必然居中）。
     不依赖 EP 的 align-center —— 它只写了 `margin:auto`，而 .el-overlay-dialog 是块级容器，
     垂直方向 auto 外边距会退化为 0，实际只能水平居中。 */
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  left: 0;
  margin: auto;
}
.el-dialog.student-detail-dialog .el-dialog__header,
.student-detail-dialog .el-dialog .el-dialog__header { flex-shrink: 0; }
.el-dialog.student-detail-dialog .el-dialog__body,
.student-detail-dialog .el-dialog .el-dialog__body {
  padding: 4px 0 18px;
  flex: 1 1 auto;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
@media (max-width: 960px) {
  .el-dialog.student-detail-dialog,
  .student-detail-dialog .el-dialog { height: 92vh; max-height: 92vh; }
}
</style>
