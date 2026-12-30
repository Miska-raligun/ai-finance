<template>
  <div class="login-page">
    <section class="login-card">
      <div class="intro">
        <picture>
          <source media="(max-width: 740px)" :srcset="anon.small">
          <img :src="anon.full" alt="千早爱音">
        </picture>
        <strong>Anon Finance</strong>
        <p>今天的账，交给爱音吧♪</p>
      </div>
      <div class="form-pane">
        <h1>{{ isRegister ? '创建账号' : '欢迎回来' }}</h1>
        <p v-if="checking" role="status">正在检查登录状态…</p>
        <div v-if="!checking" class="login-form">
          <div class="field">
            <label class="field-label" for="username">用户名</label>
            <el-input
              id="username" v-model="username"
              placeholder="请输入用户名"
              size="large"
              @keyup.enter="isRegister ? onRegister() : onLogin()"
            />
          </div>
          <div class="field">
            <label class="field-label" for="password">密码</label>
            <el-input
              id="password" v-model="password"
              placeholder="请输入密码"
              type="password"
              size="large"
              show-password
              @keyup.enter="isRegister ? onRegister() : onLogin()"
            />
          </div>

          <!-- 注册模式：验证码 -->
          <div v-if="isRegister" class="field">
            <label class="field-label" for="captchaInput">验证码</label>
            <div class="captcha-row">
              <img
                :src="captchaUrl"
                class="captcha-img"
                @click="refreshCaptcha"
                title="点击刷新验证码"
                alt="验证码"
              />
              <el-input
                id="captchaInput" v-model="captchaInput"
                placeholder="输入图中字符"
                size="large"
                maxlength="4"
                style="flex: 1"
                @keyup.enter="onRegister"
              />
            </div>
            <span class="captcha-hint">不区分大小写，点击图片刷新</span>
          </div>

          <div v-if="!isRegister" class="remember-row">
            <el-checkbox v-model="rememberMe">记住我（30天）</el-checkbox>
          </div>

          <div class="btn-row">
            <el-button
              v-if="!isRegister"
              type="primary"
              size="large"
              class="action-btn"
              @click="onLogin"
            >登录</el-button>
            <el-button
              v-else
              type="primary"
              size="large"
              class="action-btn"
              @click="onRegister"
            >注册</el-button>
          </div>

          <div class="switch-row">
            <template v-if="!isRegister">
              没有账号？<el-link type="primary" @click="switchToRegister">立即注册</el-link>
            </template>
            <template v-else>
              已有账号？<el-link type="primary" @click="switchToLogin">返回登录</el-link>
            </template>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { anon } from '@/theme'
import { ref, onActivated } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useUserStore } from '@/stores/user'

const router = useRouter()
const userStore = useUserStore()
const username = ref('')
const password = ref('')
const isRegister = ref(false)
const rememberMe = ref(false)
const checking = ref(true)
const captchaToken = ref('')
const captchaInput = ref('')
const captchaUrl = ref('')

function reset() {
  username.value = ''
  password.value = ''
  isRegister.value = false
  captchaInput.value = ''
  captchaToken.value = ''
  captchaUrl.value = ''
}
async function checkSession() {
  try {
    const res = await fetch('/api/me', { credentials: 'include' })
    if (res.ok) {
      router.push('/home')
      return
    }
  } catch { /* 网络错误，降级显示表单 */ }
  reset()
  checking.value = false
}
onActivated(checkSession)

async function refreshCaptcha() {
  const res = await fetch('/api/captcha')
  const data = await res.json()
  captchaToken.value = data.token || ''
  captchaUrl.value = data.image || ''
  captchaInput.value = ''
}

function switchToRegister() {
  isRegister.value = true
  refreshCaptcha()
}

function switchToLogin() {
  isRegister.value = false
  captchaInput.value = ''
  captchaToken.value = ''
  captchaUrl.value = ''
}

async function onLogin() {
  try {
    const res = await fetch('/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ username: username.value, password: password.value, remember: rememberMe.value })
    })
    const data = await res.json()
    if (data.success) {
      userStore.setIdentity({ username: username.value, isAdmin: data.is_admin })
      router.push('/home')
    } else {
      ElMessage.error(data.error || '登录失败')
    }
  } catch {
    ElMessage.error('无法连接到服务器，请检查后端是否启动')
  }
}

async function onRegister() {
  const res = await fetch('/api/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify({
      username: username.value,
      password: password.value,
      captcha_token: captchaToken.value,
      captcha_input: captchaInput.value
    })
  })
  const data = await res.json()
  if (data.success) {
    ElMessage.success('注册成功，正在登录…')
    await onLogin()
  } else {
    ElMessage.error(data.error || '注册失败')
    refreshCaptcha()
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100dvh;
  display: grid;
  place-items: center;
  padding: 20px;
}
.login-card {
  display: grid;
  width: min(880px, 100%);
  grid-template-columns: 1fr 1fr;
  background: var(--color-surface);
  box-shadow: var(--shadow-card-hover);
  overflow: hidden;
  border-radius: 24px;
}
.intro {
  padding: 44px 30px;
  position: relative;
  overflow: hidden;
  background: var(--stage-art) center / cover, var(--stage-sky);
  color: #171931;
  text-align: center;
}
.intro img {
  position: absolute;
  bottom: 0;
  left: 50%;
  transform: translateX(-52%);
  height: 67%;
}
.intro strong { font-size: 34px; font-weight: 900; font-style: italic; }
.intro p { font-size: 19px; font-weight: 700; margin-top: 8px; }
.form-pane { padding: 52px; min-width: 0; min-height: 510px; }
h1 { color: var(--color-text-strong); font-size: 26px; margin: 0 0 28px; }
@media (max-width: 740px) {
  .login-card { grid-template-columns: 1fr; max-width: 420px; }
  .intro {
    padding: 42px 14px;
    text-align: left;
  }
  .intro img { height: 100%; left: auto; right: -38px; transform: none; }
  .intro strong { font-size: clamp(16px, 5vw, 24px); }
  .intro p { display: none; }
  .form-pane { padding: 26px; min-height: 405px; }
  h1 { font-size: 22px; margin-bottom: 18px; }
}
.login-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
  text-align: left;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--color-text);
}

.captcha-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.captcha-img {
  height: 44px;
  width: 120px;
  border-radius: 8px;
  border: 1px solid var(--color-border-light);
  cursor: pointer;
  flex-shrink: 0;
  object-fit: cover;
  transition: opacity 0.15s;
}
.captcha-img:hover { opacity: 0.85; }

.captcha-hint {
  font-size: 12px;
  color: var(--color-text-muted);
}

.remember-row {
  display: flex;
  align-items: center;
  margin-top: -4px;
}

.btn-row {
  display: flex;
  gap: 10px;
  margin-top: 4px;
}

.action-btn {
  flex: 1;
  font-size: 15px;
  font-weight: 600;
  border-radius: 10px !important;
  height: 44px !important;
}

.switch-row {
  text-align: center;
  font-size: 13px;
  color: var(--color-text-muted);
}
</style>
