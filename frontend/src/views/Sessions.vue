<script setup lang="ts">
import { ref } from 'vue'
import { useSessionsStore } from '../stores/sessions'
import AppDialog from '../components/AppDialog.vue'
import DeviceTabs from '../components/DeviceTabs.vue'
import { formatTimestamp } from '../utils/format'
import { stateBadgeClass, formatStateLabel } from '../utils/provisioningStates'
import { usePolling } from '../composables/usePolling'

const sessions = useSessionsStore()
usePolling(() => sessions.list(), 4000)

const pendingCancel = ref<string | null>(null)
// Kept here, not read from sessions.error: the next poll would clear it.
const cancelError = ref<string | null>(null)
const canceling = ref(false)

function openCancel(serial: string): void {
  cancelError.value = null
  pendingCancel.value = serial
}

async function confirmCancel(): Promise<void> {
  const serial = pendingCancel.value
  if (serial === null) return
  canceling.value = true
  cancelError.value = null
  if (await sessions.cancel(serial)) pendingCancel.value = null
  else cancelError.value = sessions.error
  canceling.value = false
}
</script>

<template>
  <div class="p-6">
    <div class="flex items-center justify-between mb-4">
      <h1 class="text-2xl font-bold">Devices</h1>
      <button class="btn btn-ghost btn-sm" :disabled="sessions.loading" @click="sessions.list()">Refresh</button>
    </div>

    <DeviceTabs />

    <div v-if="sessions.error" role="alert" class="alert alert-error mb-4">{{ sessions.error }}</div>

    <div class="overflow-x-auto">
      <table class="table">
        <thead>
          <tr>
            <th>Serial</th>
            <th>MAC</th>
            <th>IP</th>
            <th>Image</th>
            <th>Config</th>
            <th>State</th>
            <th>Approved</th>
            <th>Last seen</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="s in sessions.items"
            :key="s.serial"
            class="cursor-pointer row-hover"
            @click="$router.push({ path: '/device-logs', query: { serial: s.serial } })"
          >
            <td class="font-mono">{{ s.serial }}</td>
            <td>{{ s.mac ?? '—' }}</td>
            <td>{{ s.ip ?? '—' }}</td>
            <td>{{ s.image ?? '—' }}</td>
            <td>{{ s.config_file ?? '—' }}</td>
            <td><span class="badge" :class="stateBadgeClass(s.state)">{{ formatStateLabel(s.state) }}</span></td>
            <td :title="s.approved_at">{{ formatTimestamp(s.approved_at) }}</td>
            <td :title="s.last_seen_at">{{ formatTimestamp(s.last_seen_at) }}</td>
            <td>
              <button class="btn btn-ghost btn-xs" @click.stop="openCancel(s.serial)">Cancel</button>
            </td>
          </tr>
          <tr v-if="sessions.items.length === 0">
            <td colspan="9" class="text-center text-base-content/60">
              <template v-if="sessions.loaded">No active provisioning sessions</template>
              <template v-else>{{ sessions.error ? 'Sessions could not be loaded' : 'Loading sessions…' }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Cancel confirmation modal -->
    <AppDialog :open="pendingCancel !== null" title="Cancel session?" @close="pendingCancel = null">
      <p class="pb-4">
        This cancels the provisioning session for
        <span class="font-mono">{{ pendingCancel }}</span> and records it as canceled in the provisioning log.
        Use this when the device will never report back. This cannot be undone.
      </p>
      <div v-if="cancelError" role="alert" class="alert alert-error">{{ cancelError }}</div>
      <div class="modal-action">
        <button class="btn" @click="pendingCancel = null">Keep waiting</button>
        <button class="btn btn-error" :disabled="canceling" @click="confirmCancel">Cancel session</button>
      </div>
    </AppDialog>
  </div>
</template>
