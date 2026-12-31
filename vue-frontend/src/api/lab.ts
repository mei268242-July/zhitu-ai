import request from './index'
import type { LabFileResponse } from '@/types/lab'

function appendConversation(form: FormData, conversationId?: number, forceNew = false) {
  if (conversationId) form.append('conversation_id', String(conversationId))
  if (forceNew) form.append('force_new', 'true')
}

// V25: 统一把对话模式写入 FormData，后端据此分叉引导/普通
function appendChatMode(form: FormData, chatMode: 'guided' | 'direct' = 'guided') {
  form.append('chat_mode', chatMode)
}

export const labApi = {
  uploadFile(file: File, userId: number, courseId: number, platform: string,
             question = '请分析这个拓扑结构并给出实验指导', conversationId?: number, forceNew = false,
             chatMode: 'guided' | 'direct' = 'guided') {   // V25
    const form = new FormData()
    form.append('file', file); form.append('user_id', String(userId)); form.append('course_id', String(courseId))
    form.append('platform', platform); form.append('question', question)
    appendConversation(form, conversationId, forceNew)
    appendChatMode(form, chatMode)   // V25
    return request.post<LabFileResponse & { conversation_id?: number }>('/api/lab/upload-file', form, {
      headers: { 'Content-Type': 'multipart/form-data' }, timeout: 180000,
    })
  },

  uploadScreenshot(image: File, userId: number, courseId: number, platform: string,
                   question = '请分析这个实验截图中的问题', conversationId?: number, forceNew = false,
                   chatMode: 'guided' | 'direct' = 'guided') {   // V25
    const form = new FormData()
    form.append('image', image); form.append('user_id', String(userId)); form.append('course_id', String(courseId))
    form.append('platform', platform); form.append('question', question)
    appendConversation(form, conversationId, forceNew)
    appendChatMode(form, chatMode)   // V25
    return request.post('/api/lab/upload-screenshot', form, {
      headers: { 'Content-Type': 'multipart/form-data' }, timeout: 60000,
    })
  },

  sendVoice(audio: Blob, userId: number, courseId: number, platform: string,
            conversationId?: number, forceNew = false,
            chatMode: 'guided' | 'direct' = 'guided') {   // V25
    const form = new FormData()
    form.append('audio', audio, 'recording.wav'); form.append('user_id', String(userId))
    form.append('course_id', String(courseId)); form.append('platform', platform)
    appendConversation(form, conversationId, forceNew)
    appendChatMode(form, chatMode)   // V25
    return request.post('/api/lab/voice', form, {
      headers: { 'Content-Type': 'multipart/form-data' }, timeout: 150000,
    })
  },

  chat(userId: number, courseId: number, question: string, platform: string,
       conversationId?: number, forceNew = false,
       chatMode: 'guided' | 'direct' = 'guided') {   // V25
    const form = new FormData()
    form.append('user_id', String(userId)); form.append('course_id', String(courseId))
    form.append('question', question); form.append('platform', platform)
    appendConversation(form, conversationId, forceNew)
    appendChatMode(form, chatMode)   // V25
    return request.post('/api/lab/chat', form, {
      headers: { 'Content-Type': 'multipart/form-data' }, timeout: 110000,
    })
  },
}
