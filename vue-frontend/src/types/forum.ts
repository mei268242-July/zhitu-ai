/** 论坛模块类型定义（V2 新增） */

/** 论坛版块 */
export interface ForumSection {
  id: number
  course_id: number
  name: string
  description?: string
  order_num: number
  created_at: string
}

/** 帖子 */
export interface ForumPost {
  id: number
  section_id: number
  user_id: number
  username?: string
  title: string
  content: string
  is_pinned: boolean
  is_essence: boolean
  is_favorited?: boolean
  like_count: number
  reply_count: number
  view_count: number
  created_at: string
  updated_at: string
  section_name?: string
  topic_tag?: string
}

/** 知识点节点（发帖挂载 / 搜索用） */
export interface KnowledgeNode {
  id: string | number
  name: string
  type?: string
}

/** 论坛附件 */
export interface ForumAttachment {
  id: number
  post_id: number
  filename: string
  filepath: string
  file_size: number
  created_at: string
}

/** 帖子详情（含回复和附件） */
export interface ForumPostDetail extends ForumPost {
  replies?: ForumReply[]
  attachments?: ForumAttachment[]
}

/** 回复 */
export interface ForumReply {
  id: number
  post_id: number
  user_id: number
  username?: string
  parent_reply_id?: number
  content: string
  like_count: number
  created_at: string
  children?: ForumReply[]  // 楼中楼（前端递归构建）
}

/** 帖子列表分页 */
export interface PostListResult {
  total: number
  page: number
  page_size: number
  items: ForumPost[]
}

/** 搜索分页 */
export interface SearchResult {
  total: number
  page: number
  page_size: number
  items: ForumPost[]
}

/** 点赞响应 */
export interface LikeResult {
  success: boolean
  liked: boolean
}


