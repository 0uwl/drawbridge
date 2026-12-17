<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const router = useRouter()

const mode = ref<'login' | 'claim' | 'reset'>('login')
const username = ref('')
const password = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const claimToken = ref('')

function switchMode(next: 'login' | 'claim'): void {
  mode.value = next
  auth.error = null
}

async function submit(): Promise<void> {
  if (mode.value === 'reset') {
    if (newPassword.value !== confirmPassword.value) {
      auth.error = 'Passwords do not match'
      return
    }
    const ok = await auth.resetPassword(username.value, password.value, newPassword.value)
    if (ok) router.push('/devices')
    return
  }

  if (mode.value === 'claim' && password.value !== confirmPassword.value) {
    auth.error = 'Passwords do not match'
    return
  }

  const ok =
    mode.value === 'login'
      ? await auth.login(username.value, password.value)
      : await auth.claim(username.value, password.value, claimToken.value)

  if (!ok) return

  if (mode.value === 'login') {
    if (auth.pendingReset) {
      mode.value = 'reset'
      return
    }
    router.push('/devices')
  } else {
    mode.value = 'login'
    password.value = ''
    confirmPassword.value = ''
    claimToken.value = ''
  }
}
</script>

<template>
  <div class="min-h-screen flex items-center justify-center bg-base-200">
    <div class="card w-full max-w-sm bg-base-100 shadow-xl">
      <div class="card-body">
        <h1 class="card-title">Drawbridge</h1>

        <div v-if="mode !== 'reset'" role="group" aria-label="Form" class="tabs tabs-box mb-2">
          <button type="button" class="tab" :class="{ 'tab-active': mode === 'login' }" :aria-pressed="mode === 'login'" @click="switchMode('login')">
            Log in
          </button>
          <button type="button" class="tab" :class="{ 'tab-active': mode === 'claim' }" :aria-pressed="mode === 'claim'" @click="switchMode('claim')">
            Claim account
          </button>
        </div>
        <div v-else role="alert" class="alert alert-warning text-sm mb-2">Password reset required before continuing.</div>

        <form @submit.prevent="submit" class="flex flex-col gap-3">
          <label v-if="mode !== 'reset'" class="form-control">
            <span class="label-text">Username</span>
            <input v-model.trim="username" type="text" class="input input-bordered" autocomplete="username" autocapitalize="none" spellcheck="false" required />
          </label>
          <label v-if="mode === 'claim'" class="form-control">
            <span class="label-text">Claim token</span>
            <input v-model.trim="claimToken" type="text" class="input input-bordered" autocomplete="off" spellcheck="false" required />
          </label>
          <label v-if="mode !== 'reset'" class="form-control">
            <span class="label-text">{{ mode === 'login' ? 'Password' : 'New password' }}</span>
            <input
              v-model="password"
              type="password"
              class="input input-bordered"
              required
              :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
              :minlength="mode === 'claim' ? 8 : undefined"
            />
          </label>
          <label v-if="mode === 'reset'" class="form-control">
            <span class="label-text">New password</span>
            <input v-model="newPassword" type="password" class="input input-bordered" autocomplete="new-password" required minlength="8" />
          </label>
          <label v-if="mode !== 'login'" class="form-control">
            <span class="label-text">Confirm password</span>
            <input v-model="confirmPassword" type="password" class="input input-bordered" autocomplete="new-password" required minlength="8" />
          </label>

          <div v-if="auth.error" role="alert" class="alert alert-error text-sm">{{ auth.error }}</div>

          <button type="submit" class="btn btn-primary mt-2" :disabled="auth.loading">
            {{ mode === 'login' ? 'Log in' : mode === 'claim' ? 'Set password' : 'Set new password' }}
          </button>
        </form>
      </div>
    </div>
  </div>
</template>
