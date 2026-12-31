/**
 * 认证 API —— 注册 / 登录 / 课程码加入
 */
import request from './index'

export const authApi = {
  /** 用户注册 */
  register(username: string, password: string, role: string) {
    const form = new FormData()
    form.append('username', username)
    form.append('password', password)
    form.append('role', role)
    return request.post('/api/register', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  /** 用户登录 */
  login(username: string, password: string) {
    const form = new FormData()
    form.append('username', username)
    form.append('password', password)
    return request.post('/api/login', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  /** 修改当前账号密码 */
  changePassword(currentPassword: string, newPassword: string) {
    const form = new FormData()
    form.append('current_password', currentPassword)
    form.append('new_password', newPassword)
    return request.put('/api/account/password', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  /** 通过课程码加入课程 */
  joinCourse(userId: number, courseCode: string) {
    const form = new FormData()
    form.append('user_id', String(userId))
    form.append('course_code', courseCode)
    return request.post('/api/course/join', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
}
