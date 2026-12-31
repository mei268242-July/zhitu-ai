import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import UnoCSS from 'unocss/vite'
import { resolve } from 'path'
import { fileURLToPath } from 'url'

const projectRoot = fileURLToPath(new URL('.', import.meta.url))
// 本地后端默认使用 8000，与启动脚本和系统使用说明一致
// 需要改端口时设置环境变量 VITE_BACKEND_PORT 即可，无需改代码
const backendPort = process.env.VITE_BACKEND_PORT || '8000'
const backendTarget = `http://localhost:${backendPort}`
const backendProxy = {
  '/api': {
    target: backendTarget,
    changeOrigin: true,
  },
  '/uploads': {
    target: backendTarget,
    changeOrigin: true,
  },
}

export default defineConfig({
  plugins: [
    vue(),
    UnoCSS(),
  ],
  resolve: {
    alias: {
      '@': resolve(projectRoot, 'src'),
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: backendProxy,
  },
  preview: {
    port: 5173,
    strictPort: true,
    proxy: backendProxy,
  },
  build: {
    rollupOptions: {
      input: {
        main: resolve(projectRoot, 'index.html'),
        quizCreator: resolve(projectRoot, 'quiz-creator.html'),
      },
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined
          if (id.includes('@antv/')) return 'vendor-graph'
          if (id.includes('echarts')) return 'vendor-echarts'
          if (id.includes('element-plus') || id.includes('@element-plus/')) return 'vendor-ui'
          if (id.includes('vue') || id.includes('pinia')) return 'vendor-vue'
          return 'vendor'
        },
      },
    },
  },
})
