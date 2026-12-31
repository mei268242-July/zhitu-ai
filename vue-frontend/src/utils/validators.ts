/**
 * 表单验证规则
 */

export const usernameRules = [
  { required: true, message: '请输入用户名', trigger: 'blur' },
  { pattern: /^[a-zA-Z0-9_]{3,20}$/, message: '用户名需为3-20位字母、数字或下划线', trigger: 'blur' },
]

/**
 * 登录页专用：只校验「必填」，不限制字符集。
 * 账号是既有数据（库中存在中用户名，如「林宇」），登录时原样输入即可；
 * 字符集的格式约束属于注册场景，不应在登录时拦住合法账号。
 */
export const loginUsernameRules = [
  { required: true, message: '请输入用户名', trigger: 'blur' },
]

export const passwordRules = [
  { required: true, message: '请输入密码', trigger: 'blur' },
  { min: 6, message: '密码至少6位', trigger: 'blur' },
]

export const courseNameRules = [
  { required: true, message: '请输入课程名称', trigger: 'blur' },
  { max: 200, message: '课程名称不能超过200个字符', trigger: 'blur' },
]

export const courseCodeRules = [
  { required: true, message: '请输入课程码', trigger: 'blur' },
  { pattern: /^\d{6}$/, message: '课程码为6位数字', trigger: 'blur' },
]
