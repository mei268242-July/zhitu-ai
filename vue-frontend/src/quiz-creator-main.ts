import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import zhCn from 'element-plus/dist/locale/zh-cn.mjs'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import 'virtual:uno.css'

import { createRouter, createWebHashHistory } from 'vue-router'
import QuizCreator from '@/pages/teacher/QuizCreator.vue'

// 独立出题工作台入口：仅挂载 QuizCreator，不经过主布局/菜单
// 课程 ID 通过 query（?courseId=xxx）传入，兼容直接打开与 history 模式
const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', component: QuizCreator },
  ],
})

const app = createApp(QuizCreator)
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}
app.use(createPinia())
app.use(router)
app.use(ElementPlus, { locale: zhCn })
app.mount('#quiz-creator-app')


