<template>
  <AuthLayout>
    <h2 class="text-lg font-semibold text-center mb-6">注册</h2>
    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-position="top"
      size="large"
    >
      <el-form-item label="用户名" prop="username">
        <el-input v-model="form.username" placeholder="3-20位字母、数字或下划线" />
      </el-form-item>
      <el-form-item label="密码" prop="password">
        <el-input v-model="form.password" type="password" placeholder="至少6位" show-password />
      </el-form-item>
      <el-form-item label="身份" prop="role">
        <el-radio-group v-model="form.role">
          <el-radio value="student">学生</el-radio>
          <el-radio value="teacher">教师</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" class="w-full" :loading="loading" @click="handleRegister">
          注 册
        </el-button>
      </el-form-item>
    </el-form>
    <div class="text-center text-sm text-gray-500">
      已有账号？
      <router-link to="/login" class="text-blue-500">立即登录</router-link>
    </div>
  </AuthLayout>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import AuthLayout from '@/layouts/AuthLayout.vue'
import { authApi } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { usernameRules, passwordRules } from '@/utils/validators'
import type { FormInstance } from 'element-plus'

const router = useRouter()
const authStore = useAuthStore()
const formRef = ref<FormInstance>()
const loading = ref(false)

const form = reactive({
  username: '',
  password: '',
  role: 'student',
})

const rules = {
  username: usernameRules,
  password: passwordRules,
}

async function handleRegister() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  loading.value = true
  try {
    const res = await authApi.register(form.username, form.password, form.role)
    const { user_id } = res.data

    // 注册成功后自动登录
    const loginRes = await authApi.login(form.username, form.password)
    const { token, username, role } = loginRes.data
    authStore.setAuth({ token, userId: user_id, username, role })
    router.push(role === 'teacher' ? '/teacher/courses' : '/student/courses')
  } catch {
    // 错误已由拦截器处理
  } finally {
    loading.value = false
  }
}
</script>
