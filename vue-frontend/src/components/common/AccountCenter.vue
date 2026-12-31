<template>
  <div class="account-center" :class="{ compact }">
    <el-popover placement="top-start" :width="220" trigger="click">
      <template #reference>
        <button class="account-trigger" title="账户设置">
          <el-avatar :size="compact ? 30 : 36" class="account-avatar">{{ initial }}</el-avatar>
          <span v-if="!compact" class="account-copy"><strong>{{ authStore.username || '用户' }}</strong><small>{{ roleLabel }}</small></span>
          <el-icon v-if="!compact" class="ml-auto"><Setting /></el-icon>
        </button>
      </template>
      <div class="account-menu">
        <div class="menu-profile"><el-avatar :size="38" class="account-avatar">{{ initial }}</el-avatar><div><strong>{{ authStore.username }}</strong><small>{{ roleLabel }}</small></div></div>
        <button @click="passwordVisible = true"><el-icon><Lock /></el-icon>修改密码</button>
        <button @click="switchAccount"><el-icon><SwitchButton /></el-icon>切换账号</button>
        <button class="danger" @click="logout"><el-icon><CircleClose /></el-icon>退出登录</button>
      </div>
    </el-popover>
    <el-dialog v-model="passwordVisible" title="修改密码" width="420px" append-to-body>
      <el-form label-position="top" @submit.prevent="submitPassword">
        <el-form-item label="当前密码"><el-input v-model="passwordForm.current" type="password" show-password /></el-form-item>
        <el-form-item label="新密码"><el-input v-model="passwordForm.next" type="password" show-password /></el-form-item>
        <el-form-item label="确认新密码"><el-input v-model="passwordForm.confirm" type="password" show-password /></el-form-item>
      </el-form>
      <template #footer><el-button @click="passwordVisible = false">取消</el-button><el-button type="primary" :loading="saving" @click="submitPassword">保存新密码</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { CircleClose, Lock, Setting, SwitchButton } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { authApi } from '@/api/auth'
defineProps<{ compact?: boolean }>()
const router = useRouter(); const authStore = useAuthStore()
const passwordVisible = ref(false); const saving = ref(false)
const passwordForm = reactive({ current: '', next: '', confirm: '' })
const initial = computed(() => (authStore.username || 'U').slice(0, 1).toUpperCase())
const roleLabel = computed(() => authStore.role === 'teacher' ? '教师账号' : '学生账号')
async function submitPassword() {
  if (!passwordForm.current || !passwordForm.next || !passwordForm.confirm) return ElMessage.warning('请完整填写密码信息')
  if (passwordForm.next.length < 6) return ElMessage.warning('新密码至少需要 6 位')
  if (passwordForm.next !== passwordForm.confirm) return ElMessage.warning('两次输入的新密码不一致')
  saving.value = true
  try { await authApi.changePassword(passwordForm.current, passwordForm.next); passwordVisible.value = false; passwordForm.current = passwordForm.next = passwordForm.confirm = ''; ElMessage.success('密码修改成功') }
  catch (e: any) { ElMessage.error(e?.response?.data?.detail || '密码修改失败') }
  finally { saving.value = false }
}
async function leave(message: string, query: Record<string, string> = {}) {
  try { await ElMessageBox.confirm(message, '账户操作', { confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning' }); authStore.logout(); await router.replace({ path: '/login', query }) } catch { /* cancel */ }
}
function switchAccount() { return leave('切换账号将退出当前账号，是否继续？', { switch: '1' }) }
function logout() { return leave('确定退出当前账号吗？') }
</script>

<style scoped>
.account-center{padding:10px;border-top:1px solid #eef0f4;background:#fff}.account-center.compact{padding:8px 2px}.account-trigger{display:flex;align-items:center;gap:10px;width:100%;padding:7px;border:0;border-radius:10px;background:transparent;color:#667085;cursor:pointer;text-align:left}.account-trigger:hover{background:#f5f7fb;color:#2563eb}.account-avatar{background:linear-gradient(135deg,#2563eb,#60a5fa);color:#fff;font-weight:700}.account-copy{display:flex;min-width:0;flex:1;flex-direction:column}.account-copy strong{overflow:hidden;color:#202634;font-size:13px;text-overflow:ellipsis;white-space:nowrap}.account-copy small,.menu-profile small{color:#98a2b3;font-size:11px}.account-menu{display:flex;flex-direction:column;gap:3px}.menu-profile{display:flex;align-items:center;gap:10px;margin-bottom:7px;padding:5px 6px 10px;border-bottom:1px solid #eee}.menu-profile div{display:flex;flex-direction:column}.account-menu button{display:flex;align-items:center;gap:9px;width:100%;padding:9px 10px;border:0;border-radius:8px;background:transparent;color:#475467;cursor:pointer;text-align:left}.account-menu button:hover{background:#f5f7fb}.account-menu button.danger{color:#e5484d}.account-menu button.danger:hover{background:#fff1f2}
</style>
