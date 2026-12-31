"""
Pydantic 数据模型
定义所有接口的请求体和响应体 Schema
"""
from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


# ================================================================
# 用户
# ================================================================

class UserRegister(BaseModel):
    username: str = Field(..., min_length=3, max_length=20)
    password: str = Field(..., min_length=6)
    role: str = Field(default="student", pattern="^(teacher|student)$")


class UserLogin(BaseModel):
    username: str
    password: str


class UserResponse(BaseModel):
    user_id: int
    username: str
    role: str


# ================================================================
# 课程
# ================================================================

class CourseCreate(BaseModel):
    name: str = Field(..., max_length=200)
    teacher_id: int
    description: str = ""
    dify_kb_id: str = ""


class CourseResponse(BaseModel):
    id: int
    name: str
    course_code: str
    node_count: int
    student_count: int
    created_at: datetime


# ================================================================
# 图谱
# ================================================================

class GraphNode(BaseModel):
    id: str
    label: str
    type: str
    color: Optional[str] = None
    mastery: Optional[str] = None
    exam: Optional[bool] = None


class GraphEdge(BaseModel):
    source: str
    target: str
    relation: str


class GraphData(BaseModel):
    nodes: List[GraphNode]
    edges: List[GraphEdge]


class NodeManualAdd(BaseModel):
    course_id: int
    name: str
    node_type: str = "概念"
    description: str = ""


class RelationManualAdd(BaseModel):
    course_id: int
    source_id: str
    target_id: str
    rel_type: str


# ================================================================
# 学生标记
# ================================================================

class MarkKnowledge(BaseModel):
    user_id: int
    course_id: int
    node_id: str
    status: str = Field(..., pattern="^(mastered|learning|unfamiliar)$")
    exam_scope: bool = False


class BatchMarkRequest(BaseModel):
    user_id: int
    course_id: int
    markings: List[dict]     # [{"node_id":..., "status":..., "exam_scope":...}, ...]


# ================================================================
# 问答
# ================================================================

class ChatRequest(BaseModel):
    user_id: int
    course_id: int
    question: str
    skip_guidance: bool = False


class ChatResponse(BaseModel):
    question: str
    answer: str
    references: List[dict] = []
    guidance_type: str = "direct_answer"


# ================================================================
# 学习路径
# ================================================================

class LearningPathRequest(BaseModel):
    user_id: int
    course_id: int
    mode: str = Field(default="normal", pattern="^(normal|exam|weakness|explore)$")


class LearningPathResponse(BaseModel):
    mode: str
    learning_path: List[str]
    reasons: dict = {}
    estimated_minutes: dict = {}
    highlight_nodes: List[str] = []


# ================================================================
# 实验
# ================================================================

class LabFileUpload(BaseModel):
    user_id: int
    course_id: int
    platform: str = Field(default="pt", pattern="^(pt|ensp)$")
    question: str = "请分析这个拓扑结构"


class VoiceInput(BaseModel):
    user_id: int
    course_id: int
    platform: str = Field(default="pt")


# ================================================================
# 教师上传
# ================================================================

class UploadResponse(BaseModel):
    success: bool
    course_id: int
    filename: str
    node_count: int
    relation_count: int
    total_time_seconds: float
    timeline: dict
    graph_data: GraphData


# ================================================================
# V2.0 题库
# ================================================================

class QuestionCreate(BaseModel):
    """创建题目（手动录入）"""
    course_id: int
    type: str = Field(..., pattern="^(choice|fill_blank|true_false|short_answer)$")
    stem: str
    options: Optional[List[str]] = None       # 选择题选项 ["A.xxx","B.xxx",...]
    answer: str
    analysis: Optional[str] = None
    difficulty: str = Field(default="medium", pattern="^(easy|medium|hard)$")
    source: str = Field(default="manual", pattern="^(ai|manual|import)$")
    tags: Optional[List[str]] = None           # 知识点 node_id 列表


class QuestionResponse(BaseModel):
    """题目详情返回"""
    id: int
    course_id: int
    type: str
    stem: str
    options: Optional[List[str]] = None
    answer: str
    analysis: Optional[str] = None
    difficulty: str
    source: str
    tags: List[str] = []                       # 关联知识点 node_id 列表
    created_at: datetime


# ================================================================
# V2.0 试卷
# ================================================================

class ExamQuestionItem(BaseModel):
    """试卷中的单题"""
    question_id: int
    score: int
    order_num: int = 0


class ExamCreate(BaseModel):
    """创建试卷"""
    course_id: int
    title: str = Field(..., max_length=200)
    total_score: int = 100
    questions: List[ExamQuestionItem] = []


class ExamResponse(BaseModel):
    """试卷详情返回"""
    id: int
    course_id: int
    title: str
    total_score: int
    status: str
    questions: List[ExamQuestionItem] = []
    created_at: datetime


# ================================================================
# V2.0 章节
# ================================================================

class ChapterCreate(BaseModel):
    """创建章节"""
    course_id: int
    parent_id: Optional[int] = None     # NULL=章, 非NULL=节
    title: str = Field(..., max_length=200)
    order_num: int = 0


class ChapterTree(BaseModel):
    """章节树节点（递归结构，支持章→节→知识点三级）"""
    id: int
    course_id: int
    parent_id: Optional[int] = None
    title: str
    order_num: int
    children: List["ChapterTree"] = []


# ================================================================
# V2.0 论坛
# ================================================================

class ForumPostCreate(BaseModel):
    """发帖"""
    section_id: int
    user_id: int
    title: str = Field(..., max_length=200)
    content: str


class ForumPostResponse(BaseModel):
    """帖子详情返回"""
    id: int
    section_id: int
    user_id: int
    title: str
    content: str
    is_pinned: bool = False
    is_essence: bool = False
    like_count: int = 0
    reply_count: int = 0
    view_count: int = 0
    created_at: datetime
    updated_at: datetime


class ForumReplyCreate(BaseModel):
    """回复"""
    post_id: int
    user_id: int
    parent_reply_id: Optional[int] = None   # 楼中楼回复
    content: str


class ForumReplyResponse(BaseModel):
    """回复详情返回"""
    id: int
    post_id: int
    user_id: int
    parent_reply_id: Optional[int] = None
    content: str
    like_count: int = 0
    created_at: datetime


# ================================================================
# V2.0 作答
# ================================================================

class SubmissionCreate(BaseModel):
    """提交作答"""
    user_id: int
    exam_id: Optional[int] = None        # NULL=单题练习
    question_id: int
    student_answer: str


class SubmissionResponse(BaseModel):
    """作答结果返回"""
    id: int
    user_id: int
    exam_id: Optional[int] = None
    question_id: int
    student_answer: str
    is_correct: Optional[bool] = None
    score: Optional[float] = None
    ai_feedback: Optional[str] = None
    ai_corrections: Optional[str] = None
    submitted_at: datetime


# ================================================================
# V2.0 错题本
# ================================================================

class WrongBookItem(BaseModel):
    """错题本条目"""
    user_id: int
    course_id: int
    question_id: int
    wrong_count: int = 1
    last_wrong_at: datetime
    is_redo_correct: bool = False


# ================================================================
# V2.0 教学日志
# ================================================================

class TeachingLogCreate(BaseModel):
    """创建教学日志"""
    teacher_id: int
    course_id: int
    chapter_id: Optional[int] = None
    section_id: Optional[int] = None
    node_id: Optional[str] = None
    notes: Optional[str] = None


# ================================================================
# V2.0 章节更新 / 教学日志响应（B 补充，尾部新增）
# ================================================================

class ChapterUpdate(BaseModel):
    """更新章节（部分更新，字段均 Optional）"""
    title: Optional[str] = Field(default=None, max_length=200)
    parent_id: Optional[int] = None
    order_num: Optional[int] = None


class TeachingLogResponse(BaseModel):
    """教学日志响应"""
    id: int
    teacher_id: int
    course_id: int
    chapter_id: Optional[int] = None
    section_id: Optional[int] = None
    node_id: Optional[str] = None
    notes: Optional[str] = None
    taught_at: datetime

