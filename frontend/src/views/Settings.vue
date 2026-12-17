<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useAuthStore } from '../stores/auth'
import { useFilesStore } from '../stores/files'
import { useSettingsStore } from '../stores/settings'
import { useUsersStore } from '../stores/users'
import AppDialog from '../components/AppDialog.vue'
import type { AdminUser, DefaultAssignment, UserCreatePayload } from '../types'

const auth = useAuthStore()
const settings = useSettingsStore()
const users = useUsersStore()
const files = useFilesStore()

const isAdmin = computed(() => auth.currentUser?.role === 'admin')

onMounted(async () => {
  settings.fetchLogRetention()
  if (await settings.fetchSessionTimeout()) timeoutInput.value = settings.sessionTimeoutMinutes ?? 60
  files.list()
  if (await settings.fetchDefaults()) Object.assign(defaultsInput, settings.defaults)
  if (isAdmin.value) users.list()
})

const retentionInput = ref('')
async function saveRetention(): Promise<void> {
  await settings.updateLogRetention(retentionInput.value)
}

const timeoutInput = ref<number>(60)
async function saveTimeout(): Promise<void> {
  await settings.updateSessionTimeout(Number(timeoutInput.value))
}

const defaultsInput = reactive<DefaultAssignment>({ version: null, config_file: null })
const defaultFields = computed<{ key: keyof DefaultAssignment; label: string; options: string[] }[]>(() => [
  {
    key: 'version',
    label: 'Version',
    options: files.items.flatMap((f) => (f.file_type === 'image' && f.version ? [f.version] : [])),
  },
  {
    key: 'config_file',
    label: 'Config',
    options: files.items.filter((f) => f.file_type === 'config').map((f) => f.filename),
  },
])
async function saveDefaults(): Promise<void> {
  await settings.updateDefaults({ ...defaultsInput })
}

const newUser = reactive<UserCreatePayload>({ username: '', role: 'operator' })
async function createUser(): Promise<void> {
  const ok = await users.create(newUser.username, newUser.role)
  if (ok) {
    newUser.username = ''
    newUser.role = 'operator'
  }
}

const pendingDelete = ref<AdminUser | null>(null)
async function confirmDelete(): Promise<void> {
  if (pendingDelete.value && (await users.remove(pendingDelete.value.id))) pendingDelete.value = null
}

const currentPassword = ref('')
const newPassword = ref('')
const confirmNewPassword = ref('')
const changePasswordError = ref<string | null>(null)
const changePasswordSuccess = ref(false)
async function submitChangePassword(): Promise<void> {
  changePasswordError.value = null
  changePasswordSuccess.value = false
  if (newPassword.value !== confirmNewPassword.value) {
    changePasswordError.value = 'Passwords do not match'
    return
  }
  const ok = await auth.changePassword(currentPassword.value, newPassword.value)
  if (ok) {
    currentPassword.value = ''
    newPassword.value = ''
    confirmNewPassword.value = ''
    changePasswordSuccess.value = true
  } else {
    changePasswordError.value = auth.error
  }
}
</script>

<template>
  <div class="p-6 flex flex-col gap-8">
    <section>
      <h1 class="text-2xl font-bold mb-4">Log Retention</h1>
      <div v-if="settings.error" role="alert" class="alert alert-error mb-4">{{ settings.error }}</div>
      <form @submit.prevent="saveRetention" class="flex items-end gap-3">
        <label class="form-control">
          <span class="label-text">Retention (days, or "indefinite")</span>
          <input
            v-model.trim="retentionInput"
            type="text"
            class="input input-bordered"
            :placeholder="settings.logRetentionDays ?? ''"
            :disabled="!isAdmin"
            required
            pattern="\d+|indefinite"
            title="A whole number of days, or indefinite"
          />
        </label>
        <button type="submit" class="btn btn-primary" :disabled="!isAdmin || settings.loading">Save</button>
      </form>
      <p class="text-sm text-base-content/60 mt-2">Current value: {{ settings.logRetentionDays ?? 'unset' }}</p>
    </section>

    <section>
      <h2 class="text-2xl font-bold mb-4">Session Timeout</h2>
      <p class="text-sm text-base-content/60 mb-4">
        A provisioning session ends as timed out when its device hasn't contacted Drawbridge for this long.
        The device stays registered. Leave room for reboots during image upgrades. 0 turns this off.
      </p>
      <form @submit.prevent="saveTimeout" class="flex items-end gap-3">
        <label class="form-control">
          <span class="label-text">Minutes</span>
          <input v-model.number="timeoutInput" type="number" min="0" step="1" class="input input-bordered w-32" :disabled="!isAdmin" required />
        </label>
        <button type="submit" class="btn btn-primary" :disabled="!isAdmin || settings.loading">Save</button>
      </form>
      <p class="text-sm text-base-content/60 mt-2">
        Current value:
        {{ settings.sessionTimeoutMinutes === null ? 'unknown' : settings.sessionTimeoutMinutes === 0 ? 'off' : `${settings.sessionTimeoutMinutes} minute${settings.sessionTimeoutMinutes === 1 ? '' : 's'}` }}
      </p>
    </section>

    <section>
      <h2 class="text-2xl font-bold mb-4">Defaults for Unregistered Devices</h2>
      <p class="text-sm text-base-content/60 mb-4">
        A device whose serial isn't registered gets these. With none set, it gets nothing.
      </p>
      <form @submit.prevent="saveDefaults" class="flex flex-wrap items-end gap-3">
        <label v-for="field in defaultFields" :key="field.key" class="form-control">
          <span class="label-text">{{ field.label }}</span>
          <select v-model="defaultsInput[field.key]" class="select select-bordered" :disabled="!isAdmin">
            <option :value="null">None</option>
            <option v-for="name in field.options" :key="name" :value="name">{{ name }}</option>
          </select>
        </label>
        <button type="submit" class="btn btn-primary" :disabled="!isAdmin || settings.loading">Save</button>
      </form>
    </section>

    <section v-if="isAdmin">
      <h2 class="text-2xl font-bold mb-4">Users</h2>
      <div v-if="users.error && !pendingDelete" role="alert" class="alert alert-error mb-4">{{ users.error }}</div>
      <div v-if="users.lastClaimToken" role="status" class="alert alert-info mb-4 flex justify-between items-center">
        <span class="wrap-anywhere">Claim token (shown once): <code class="select-all">{{ users.lastClaimToken }}</code></span>
        <button class="btn btn-xs" @click="users.lastClaimToken = null">Dismiss</button>
      </div>

      <div class="overflow-x-auto mb-4">
        <table class="table">
          <thead>
            <tr>
              <th>Username</th>
              <th>Role</th>
              <th>Claimed</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="u in users.items" :key="u.id">
              <td class="wrap-anywhere">{{ u.username }}</td>
              <td>
                <span class="badge" :class="u.role === 'admin' ? 'badge-primary' : 'badge-ghost'">{{ u.role }}</span>
              </td>
              <td>{{ u.is_claimed ? 'yes' : 'no' }}</td>
              <td class="flex gap-2">
                <button
                  class="btn btn-xs"
                  :disabled="users.loading"
                  @click="users.updateRole(u.id, u.role === 'admin' ? 'operator' : 'admin')"
                >
                  Make {{ u.role === 'admin' ? 'operator' : 'admin' }}
                </button>
                <button
                  class="btn btn-xs"
                  :disabled="users.loading"
                  @click="users.resetPassword(u.id)"
                >
                  Reset password
                </button>
                <button class="btn btn-error btn-xs" :aria-label="`Delete ${u.username}`" @click="users.error = null; pendingDelete = u">Delete</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <form @submit.prevent="createUser" class="flex items-end gap-3">
        <label class="form-control">
          <span class="label-text">New username</span>
          <input v-model.trim="newUser.username" type="text" class="input input-bordered" autocomplete="off" autocapitalize="none" spellcheck="false" required />
        </label>
        <label class="form-control">
          <span class="label-text">Role</span>
          <select v-model="newUser.role" class="select select-bordered">
            <option value="operator">operator</option>
            <option value="admin">admin</option>
          </select>
        </label>
        <button type="submit" class="btn btn-primary" :disabled="users.loading">Create</button>
      </form>

      <AppDialog :open="pendingDelete !== null" title="Delete user?" @close="pendingDelete = null">
        <p class="pb-4 wrap-anywhere">
          This deletes the account <strong>{{ pendingDelete?.username }}</strong>. They can no longer log in. This cannot
          be undone.
        </p>
        <div v-if="users.error" role="alert" class="alert alert-error">{{ users.error }}</div>
        <div class="modal-action">
          <button class="btn" @click="pendingDelete = null">Cancel</button>
          <button class="btn btn-error" :disabled="users.loading" @click="confirmDelete">Delete user</button>
        </div>
      </AppDialog>
    </section>

    <section>
      <h2 class="text-2xl font-bold mb-4">Change Password</h2>
      <div v-if="changePasswordError" role="alert" class="alert alert-error mb-4">{{ changePasswordError }}</div>
      <div v-if="changePasswordSuccess" role="status" class="alert alert-success mb-4">Password changed.</div>
      <form @submit.prevent="submitChangePassword" class="flex items-end gap-3">
        <label class="form-control">
          <span class="label-text">Current password</span>
          <input v-model="currentPassword" type="password" class="input input-bordered" autocomplete="current-password" required />
        </label>
        <label class="form-control">
          <span class="label-text">New password</span>
          <input v-model="newPassword" type="password" class="input input-bordered" autocomplete="new-password" required minlength="8" />
        </label>
        <label class="form-control">
          <span class="label-text">Confirm new password</span>
          <input v-model="confirmNewPassword" type="password" class="input input-bordered" autocomplete="new-password" required minlength="8" />
        </label>
        <button type="submit" class="btn btn-primary" :disabled="auth.loading">Change password</button>
      </form>
    </section>
  </div>
</template>
