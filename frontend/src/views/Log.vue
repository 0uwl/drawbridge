<script setup lang="ts">
import { onMounted } from 'vue'
import { useLogStore } from '../stores/log'
import { formatTimestamp } from '../utils/format'
import { eventBadgeClass } from '../utils/provisioningStates'

const log = useLogStore()
onMounted(() => log.fetchLog())
</script>

<template>
  <div class="p-6">
    <h1 class="text-2xl font-bold mb-4">Provisioning Log</h1>

    <div v-if="log.error" role="alert" class="alert alert-error mb-4">{{ log.error }}</div>

    <div class="overflow-x-auto">
      <table class="table">
        <thead>
          <tr>
            <th>Timestamp</th>
            <th>Serial</th>
            <th>Event</th>
            <th>Image</th>
            <th>Config</th>
            <th>IP</th>
            <th>Detail</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="e in log.entries" :key="e.id">
            <td :title="e.timestamp">{{ formatTimestamp(e.timestamp) }}</td>
            <td class="font-mono">{{ e.serial }}</td>
            <td>
              <span
                class="badge"
                :class="eventBadgeClass(e.event)"
              >
                {{ e.event }}
              </span>
            </td>
            <td>{{ e.image ?? '—' }}</td>
            <td>{{ e.config_file ?? '—' }}</td>
            <td>{{ e.ip ?? '—' }}</td>
            <td class="min-w-48 wrap-anywhere">{{ e.detail ?? '—' }}</td>
          </tr>
          <tr v-if="log.entries.length === 0">
            <td colspan="7" class="text-center text-base-content/60">
              <template v-if="log.loaded">No log entries</template>
              <template v-else>{{ log.error ? 'The log could not be loaded' : 'Loading log…' }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
