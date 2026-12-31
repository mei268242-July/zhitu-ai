/**
 * Axios 实例 + 拦截器
 * - 自动注入 JWT Token
 * - 401 自动跳转登录
 * - 统一错误提示
 */
import axios from 'axios'
import type { AxiosInstance, InternalAxiosRequestConfig, AxiosResponse } from 'axios'
import { ElMessage } from 'element-plus'

const instance: AxiosInstance = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '',
  timeout: 60000,
  headers: { 'Content-Type': 'application/json' },
})

let redirectingToLogin = false

function clearAuthStorage() {
  localStorage.removeItem('token')
  localStorage.removeItem('userId')
  localStorage.removeItem('username')
  localStorage.removeItem('role')
  // 清理早期版本遗留键，避免旧身份污染下一次登录。
  localStorage.removeItem('user')
}

// ======== 请求拦截器：注入 Token ========
instance.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => {
    const token = localStorage.getItem('token')
    if (token && config.headers) {
      config.headers.Authorization = `Bearer ${token}`
    }
    return config
  },
  (error) => Promise.reject(error)
)

// ======== 响应拦截器：401 + 全局错误 ========
instance.interceptors.response.use(
  (response: AxiosResponse) => response,
  (error) => {
    if (error.response) {
      const status = error.response.status
      const msg = error.response.data?.detail || error.response.data?.message || '请求失败'

      switch (status) {
        case 401:
          if (!redirectingToLogin) {
            redirectingToLogin = true
            ElMessage.error(msg === '缺少认证令牌' ? '请先登录' : '登录已过期，请重新登录')
            clearAuthStorage()
            window.location.replace('/login?reason=expired')
          }
          break
        case 403:
          ElMessage.error('没有权限访问')
          break
        case 404:
          ElMessage.error('请求的资源不存在')
          break
        case 500:
          ElMessage.error(`服务器错误：${msg}`)
          break
        default:
          ElMessage.error(msg)
      }
    } else {
      ElMessage.error('网络连接失败，请检查网络设置')
    }
    return Promise.reject(error)
  }
)

export default instance
