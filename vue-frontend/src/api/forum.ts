/**
 * 论坛模块 API（V2 新增）
 */
import request from './index'
import type {
  ForumSection, ForumPost, ForumPostDetail, PostListResult, SearchResult, KnowledgeNode,
} from '@/types/forum'

export const forumApi = {
  // ── 版块 ──
  getSections(courseId: number) {
    return request.get<ForumSection[]>(`/api/forum/sections/${courseId}`)
  },

  createSection(courseId: number, name: string, description: string = '', orderNum: number = 0) {
    const form = new FormData()
    form.append('course_id', String(courseId))
    form.append('name', name)
    form.append('description', description)
    form.append('order_num', String(orderNum))
    return request.post('/api/forum/section', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  deleteSection(sectionId: number) {
    return request.delete(`/api/forum/section/${sectionId}`)
  },

  // ── 帖子 ──
  getPosts(sectionId: number, sortBy: string = 'latest', page: number = 1, pageSize: number = 20) {
    return request.get<PostListResult>(`/api/forum/posts/${sectionId}`, {
      params: { sort_by: sortBy, page, page_size: pageSize },
    })
  },

  createPost(sectionId: number, userId: number, title: string, content: string, file?: File, topicTags?: string[]) {
    const form = new FormData()
    form.append('section_id', String(sectionId))
    form.append('user_id', String(userId))
    form.append('title', title)
    form.append('content', content)
    if (file) form.append('file', file)
    // 关联知识点：每个标签作为独立表单字段，后端收集为列表
    if (topicTags && topicTags.length) {
      topicTags.forEach(t => form.append('topic_tags', t))
    }
    return request.post('/api/forum/post', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  getPost(postId: number, replySort: string = 'likes') {
    return request.get<ForumPostDetail>(`/api/forum/post/${postId}`, {
      params: { reply_sort: replySort },
    })
  },

  updatePost(postId: number, userId: number, userRole: string, data: { title?: string; content?: string }) {
    const form = new FormData()
    form.append('user_id', String(userId))
    form.append('user_role', userRole)
    if (data.title) form.append('title', data.title)
    if (data.content) form.append('content', data.content)
    return request.put(`/api/forum/post/${postId}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  deletePost(postId: number) {
    return request.delete(`/api/forum/post/${postId}`)
  },

  createReply(postId: number, userId: number, content: string, parentReplyId?: number) {
    const form = new FormData()
    form.append('post_id', String(postId))
    form.append('user_id', String(userId))
    form.append('content', content)
    if (parentReplyId) form.append('parent_reply_id', String(parentReplyId))
    return request.post('/api/forum/reply', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  deleteReply(replyId: number) {
    return request.delete(`/api/forum/reply/${replyId}`)
  },

  toggleLike(userId: number, targetType: 'post' | 'reply', targetId: number, isLiked: boolean) {
    const form = new FormData()
    form.append('user_id', String(userId))
    form.append('target_type', targetType)
    form.append('target_id', String(targetId))
    if (isLiked) {
      return request.delete('/api/forum/like', {
        data: form,
        headers: { 'Content-Type': 'multipart/form-data' },
      })
    } else {
      return request.post('/api/forum/like', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
    }
  },

  togglePin(postId: number) {
    return request.put(`/api/forum/post/${postId}/pin`)
  },

  toggleEssence(postId: number) {
    return request.put(`/api/forum/post/${postId}/essence`)
  },

  toggleFavorite(postId: number, action: 'add' | 'remove') {
    const form = new FormData()
    form.append('action', action)
    return request.post(`/api/forum/favorite/${postId}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  getFavorites() {
    return request.get<{ favorites: ForumPost[] }>('/api/forum/favorites')
  },

  search(courseId: number, keyword: string, page: number = 1, pageSize: number = 20) {
    return request.get<SearchResult>(`/api/forum/search/${courseId}`, {
      params: { keyword, page, page_size: pageSize },
    })
  },

  searchKnowledge(courseId: number, q: string) {
    return request.get<{ nodes: KnowledgeNode[] }>('/api/forum/knowledge/search', {
      params: { course_id: courseId, q },
    })
  },

  exportGraph(courseId: number) {
    const form = new FormData()
    form.append('course_id', String(courseId))
    return request.post('/api/forum/export-graph', form, { responseType: 'blob' })
  },

  importGraph(courseId: number, file: File) {
    const form = new FormData()
    form.append('course_id', String(courseId))
    form.append('file', file)
    return request.post('/api/forum/import-graph', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  downloadAttachment(attachmentId: number) {
    return request.get(`/api/forum/attachment/${attachmentId}/download`, {
      responseType: 'blob',
    })
  },
}


