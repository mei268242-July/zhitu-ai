/** 用户角色 */
export type UserRole = 'teacher' | 'student'

/** 登录用户信息 */
export interface UserInfo {
  userId: number
  username: string
  role: UserRole
  token: string
}

/** 注册表单 */
export interface RegisterForm {
  username: string
  password: string
  role: UserRole
}

/** 登录表单 */
export interface LoginForm {
  username: string
  password: string
}
