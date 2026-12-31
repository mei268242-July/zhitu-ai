/**
 * 论坛模块状态管理（V2 新增）
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { ForumSection, ForumPost } from '@/types/forum'

export const useForumStore = defineStore('forum', () => {
  // ======== State ========
  const sections = ref<ForumSection[]>([])
  const currentSectionId = ref<number | null>(null)
  const currentPostId = ref<number | null>(null)
  const posts = ref<ForumPost[]>([])
  const notificationCount = ref(0)

  // ======== Actions ========
  function setSections(list: ForumSection[]) {
    sections.value = list
  }

  function setCurrentSection(sectionId: number) {
    currentSectionId.value = sectionId
  }

  function setCurrentPost(postId: number | null) {
    currentPostId.value = postId
  }

  function setPosts(list: ForumPost[]) {
    posts.value = list
  }

  function incrementNotification() {
    notificationCount.value++
  }

  function clearNotifications() {
    notificationCount.value = 0
  }

  function clear() {
    sections.value = []
    currentSectionId.value = null
    currentPostId.value = null
    posts.value = []
    notificationCount.value = 0
  }

  return {
    sections, currentSectionId, currentPostId, posts, notificationCount,
    setSections, setCurrentSection, setCurrentPost, setPosts,
    incrementNotification, clearNotifications, clear,
  }
})
