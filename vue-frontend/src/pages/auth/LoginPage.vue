<template>
  <AuthLayout>
    <h2 class="text-lg font-semibold text-center mb-6">登录</h2>
    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-position="top"
      size="large"
      @submit.prevent="handleLogin"
    >
      <el-form-item label="用户名" prop="username">
        <el-input v-model="form.username" placeholder="请输入用户名" />
      </el-form-item>
      <el-form-item label="密码" prop="password">
        <el-input v-model="form.password" type="password" placeholder="请输入密码" show-password />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" class="w-full" :loading="loading" @click="handleLogin">
          登 录
        </el-button>
      </el-form-item>
    </el-form>
    <div class="text-center text-sm text-gray-500">
      还没有账号？
      <router-link to="/register" class="text-blue-500">立即注册</router-link>
    </div>
  </AuthLayout>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import AuthLayout from '@/layouts/AuthLayout.vue'
import { authApi } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { loginUsernameRules, passwordRules } from '@/utils/validators'
import type { FormInstance } from 'element-plus'

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()

const formRef = ref<FormInstance>()
const loading = ref(false)

const form = reactive({
  username: '',
  password: '',
})

const rules = {
  username: loginUsernameRules,
  password: passwordRules,
}

async function handleLogin() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  loading.value = true
  try {
    const res = await authApi.login(form.username, form.password)
    const { token, user_id, username, role } = res.data
    authStore.setAuth({ token, userId: user_id, username, role })
    router.push(role === 'teacher' ? '/teacher/courses' : '/student/courses')
  } catch {
    // 错误已由拦截器处理
  } finally {
    loading.value = false
  }
}
</script>
