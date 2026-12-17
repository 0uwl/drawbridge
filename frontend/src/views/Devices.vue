<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useDevicesStore } from '../stores/devices'
import { useLogStore } from '../stores/log'
import { useFilesStore } from '../stores/files'
import { useSessionsStore } from '../stores/sessions'
import { useSettingsStore } from '../stores/settings'
import { useDeviceLogsStore } from '../stores/deviceLogs'
import AppDialog from '../components/AppDialog.vue'
import DeviceTabs from '../components/DeviceTabs.vue'
import { formatTimestamp } from '../utils/format'
import { deviceStatus, eventBadgeClass, formatEventLabel, formatStateLabel, stateBadgeClass } from '../utils/provisioningStates'
import { usePolling } from '../composables/usePolling'
import type { AddFailure } from '../stores/devices'
import type { StatusGroup } from '../utils/provisioningStates'
import type { Device, DeviceUpdatePayload, ProvisioningLog } from '../types'

const devices = useDevicesStore()
const log = useLogStore()
const files = useFilesStore()
const sessions = useSessionsStore()
const deviceLogs = useDeviceLogsStore()
const settings = useSettingsStore()
onMounted(() => {
  files.list()
  settings.fetchDefaults()
})
// Same cadence as Sessions.vue's own polling — this page has no other way
// to learn a device finished provisioning: its ProvisioningSession (and
// therefore its row on the Sessions tab) is gone by then. The status column
// combines the active session with the latest log entry, so it needs both.
// sessions also keeps the detail modal's "current version"/model/image fields
// (self-reported, only ever live on the session — see docs/decisions.md,
// "Facts-first provisioning") fresh while a modal is open; the device
// log feed only actually polls while a modal is open.
usePolling(
  () =>
    Promise.all([
      devices.list(),
      log.fetchLog(),
      sessions.list(),
      detailSerial.value !== null && deviceLogs.poll(),
    ]),
  4000,
)

const images = computed(() => files.items.filter((f) => f.file_type === 'image'))
const configs = computed(() => files.items.filter((f) => f.file_type === 'config'))
// Versions come from the image catalog (parsed/set at upload — see
// docs/decisions.md, "Version-based image mapping"), not free text, so an
// allowlist entry can never name a version with no image behind it.
const imageVersions = computed(() => {
  const versions = images.value.map((f) => f.version).filter((v): v is string => v !== null)
  return Array.from(new Set(versions)).sort()
})

const showAddModal = ref(false)
const pendingRemove = ref<string | null>(null)
const editTarget = ref<string | null>(null)
const detailSerial = ref<string | null>(null)

const sessionsBySerial = computed(() => new Map(sessions.items.map((s) => [s.serial, s])))
// The log is newest first (list_provisioning_log), so the first entry seen
// for a serial is its latest run.
const lastRuns = computed(() => {
  const runs = new Map<string, ProvisioningLog>()
  for (const e of log.entries) if (!runs.has(e.serial)) runs.set(e.serial, e)
  return runs
})
const statuses = computed(
  () => new Map(devices.items.map((d) => [d.serial, deviceStatus(sessionsBySerial.value.get(d.serial), lastRuns.value.get(d.serial))])),
)
// Without both sources a missing status means "don't know", not "never run".
const statusLoaded = computed(() => log.loaded && sessions.loaded)
const statusFallback = computed(() => {
  if (statusLoaded.value) return 'No run recorded'
  return log.error || sessions.error ? 'Status unavailable' : 'Loading…'
})

const FILTERS: { value: StatusGroup | 'none' | 'all'; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'attention', label: 'Needs attention' },
  { value: 'active', label: 'In progress' },
  { value: 'done', label: 'Completed' },
  { value: 'none', label: 'No run recorded' },
]
const search = ref('')
const statusFilter = ref<(typeof FILTERS)[number]['value']>('all')

// The wildcard entry has no status of its own, so only 'all' includes it.
function inGroup(d: Device, group: (typeof FILTERS)[number]['value']): boolean {
  if (group === 'all') return true
  return d.serial !== '*' && (statuses.value.get(d.serial)?.group ?? 'none') === group
}
const filterCounts = computed(
  () => new Map(FILTERS.map((f) => [f.value, devices.items.filter((d) => inGroup(d, f.value)).length])),
)
const visibleDevices = computed(() => {
  const term = search.value.trim().toLowerCase()
  return devices.items.filter(
    (d) =>
      inGroup(d, statusFilter.value) &&
      [d.serial, d.description, d.version, d.config_file].some((v) => (v ?? '').toLowerCase().includes(term)),
  )
})

function clearFilters(): void {
  search.value = ''
  statusFilter.value = 'all'
}

function openDetail(serial: string): void {
  detailSerial.value = serial
  deviceLogs.setSerial(serial)
  deviceLogs.poll()
}

function closeDetail(): void {
  detailSerial.value = null
}

const detailDevice = computed(() => devices.items.find((d) => d.serial === detailSerial.value) ?? null)
// Self-reported facts (model, current version, resolved image) only ever
// live on the active ProvisioningSession, never copied onto Device — see
// docs/decisions.md, "Facts-first provisioning". Nothing to show here once
// the session completes; that's by design, not a bug.
const detailSession = computed(() => sessionsBySerial.value.get(detailSerial.value ?? '') ?? null)
const detailLastRun = computed(() => lastRuns.value.get(detailSerial.value ?? '') ?? null)

const wildcardMode = ref(false)

const form = reactive({
  serials: '',
  mac: '',
  description: '',
  // null = use the default from Settings, '' = explicitly none. The API
  // makes the same distinction (add_device in drawbridge/queries.py).
  version: null as string | null,
  config_file: null as string | null,
})

// What leaving an assignment alone will do.
function defaultLabel(value: string | null): string {
  if (settings.error) return 'Use default'
  return value ? `Use default (${value})` : 'None'
}

// Serials are separated by any whitespace, comma or semicolon, so a column
// copied from a spreadsheet works as is. '*' only comes from the checkbox.
const enteredSerials = computed(() => {
  if (wildcardMode.value) return ['*']
  return [...new Set(form.serials.split(/[\s,;]+/))].filter((s) => s !== '' && s !== '*')
})
const isBatch = computed(() => enteredSerials.value.length > 1)
const registered = computed(() => new Map(devices.items.map((d) => [d.serial, d])))
// Hidden while saving: the list refreshes mid-save and would report the
// serials just added as duplicates.
const duplicates = computed(() => (devices.saving ? [] : enteredSerials.value.filter((s) => registered.value.has(s))))
const newSerials = computed(() => enteredSerials.value.filter((s) => !registered.value.has(s)))
const duplicate = computed(() => (isBatch.value ? undefined : registered.value.get(duplicates.value[0] ?? '')))

const addFailures = ref<AddFailure[]>([])
// Same reason for 24 serials should read as one problem, not 24.
const failuresByMessage = computed(() => {
  const groups = new Map<string, string[]>()
  for (const f of addFailures.value) groups.set(f.message, [...(groups.get(f.message) ?? []), f.serial])
  return groups
})
// Outcome of the last add, shown on the page once the dialog is gone.
const addNotice = ref<string | null>(null)

function plural(n: number): string {
  return n === 1 ? '1 device' : `${n} devices`
}

function openAdd(): void {
  addFailures.value = []
  addNotice.value = null
  showAddModal.value = true
}

function editDuplicate(d: Device): void {
  showAddModal.value = false
  resetForm()
  openEdit(d)
}

function resetForm(): void {
  form.serials = ''
  form.mac = ''
  form.description = ''
  form.version = null
  form.config_file = null
  wildcardMode.value = false
}

async function submitAdd(): Promise<void> {
  const serials = newSerials.value
  const skipped = duplicates.value
  if (serials.length === 0) return
  const single = !isBatch.value
  addFailures.value = []
  const failures = await devices.addMany(
    serials.map((serial) => ({
      serial,
      mac: (single && form.mac) || null,
      description: (single && form.description) || null,
      version: form.version,
      config_file: form.config_file,
    })),
  )
  const added = serials.length - failures.length
  addNotice.value = added === 0 ? null : `${serials[0] === '*' ? 'Wildcard entry' : plural(added)} added.`
  if (addNotice.value && skipped.length > 0) {
    addNotice.value += ` Skipped, already registered: ${skipped.join(', ')}.`
  }
  if (failures.length === 0) {
    resetForm()
    showAddModal.value = false
    return
  }
  // Keep only what still needs adding, ready to retry. Reopened in case the
  // dialog was dismissed while the requests were running.
  showAddModal.value = true
  addFailures.value = failures
  if (!wildcardMode.value) form.serials = failures.map((f) => f.serial).join('\n')
}

const editForm = reactive<DeviceUpdatePayload>({
  mac: '',
  description: '',
  version: '',
  config_file: '',
})

function openEdit(d: Device): void {
  devices.saveError = null
  editTarget.value = d.serial
  editForm.mac = d.mac ?? ''
  editForm.description = d.description ?? ''
  editForm.version = d.version ?? ''
  editForm.config_file = d.config_file ?? ''
}

async function submitEdit(): Promise<void> {
  const serial = editTarget.value
  if (serial === null) return
  const ok = await devices.update(serial, {
    mac: editForm.mac || null,
    description: editForm.description || null,
    version: editForm.version || null,
    config_file: editForm.config_file || null,
  })
  if (ok) {
    editTarget.value = null
  }
}

function openRemove(serial: string): void {
  devices.saveError = null
  pendingRemove.value = serial
}

async function confirmRemove(): Promise<void> {
  const serial = pendingRemove.value
  if (serial === null) return
  if (await devices.remove(serial)) pendingRemove.value = null
}
</script>

<template>
  <div class="p-6">
    <div class="flex items-center justify-between mb-4">
      <h1 class="text-2xl font-bold">Devices</h1>
      <button class="btn btn-primary btn-sm" @click="openAdd">Add devices</button>
    </div>

    <DeviceTabs />

    <div v-if="devices.error" role="alert" class="alert alert-error mb-4">{{ devices.error }}</div>
    <div v-if="log.error" role="alert" class="alert alert-error mb-4">{{ log.error }}</div>
    <div v-if="sessions.error" role="alert" class="alert alert-error mb-4">{{ sessions.error }}</div>

    <!-- A save that failed after its dialog was dismissed would otherwise go unseen. -->
    <div
      v-if="devices.saveError && !showAddModal && editTarget === null && pendingRemove === null"
      role="alert"
      class="alert alert-error mb-4"
    >
      <span>{{ devices.saveError }}</span>
      <button class="btn btn-sm" @click="devices.saveError = null">Dismiss</button>
    </div>

    <div v-if="addNotice && !showAddModal" role="status" class="alert alert-success mb-4">
      <span class="wrap-anywhere">{{ addNotice }}</span>
      <button class="btn btn-sm" @click="addNotice = null">Dismiss</button>
    </div>

    <div v-if="devices.items.length > 0" class="flex flex-wrap items-center gap-x-4 gap-y-2 mb-4">
      <input
        v-model="search"
        type="search"
        class="input input-sm w-72 max-w-full"
        aria-label="Search devices"
        placeholder="Serial, description, version or config"
      />
      <div role="group" aria-label="Filter by status" class="flex flex-wrap gap-1">
        <button
          v-for="f in FILTERS"
          :key="f.value"
          class="btn btn-sm"
          :class="statusFilter === f.value ? 'btn-neutral' : 'btn-ghost'"
          :aria-pressed="statusFilter === f.value"
          :disabled="f.value !== 'all' && !statusLoaded"
          @click="statusFilter = f.value"
        >
          {{ f.label }}
          <span v-if="f.value === 'all' || statusLoaded" class="tabular-nums">{{ filterCounts.get(f.value) }}</span>
        </button>
      </div>
    </div>

    <div class="overflow-x-auto">
      <table class="table">
        <thead>
          <tr>
            <th>Serial</th>
            <th>Desired version</th>
            <th>Config</th>
            <th>Added</th>
            <th>Status</th>
            <th><span class="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="d in visibleDevices"
            :key="d.serial"
            class="cursor-pointer row-hover"
            @click="openDetail(d.serial)"
          >
            <td class="font-mono">
              <!-- The row click is a mouse shortcut; this button is the keyboard way in. -->
              <button type="button" class="link link-hover" aria-haspopup="dialog" @click.stop="openDetail(d.serial)">
                {{ d.serial === '*' ? '* (allow all)' : d.serial }}
              </button>
              <div v-if="d.description" class="max-w-64 truncate font-sans text-base-content/60" :title="d.description">
                {{ d.description }}
              </div>
            </td>
            <td class="font-mono">{{ d.version || '—' }}</td>
            <td>{{ d.config_file || '—' }}</td>
            <td :title="d.added_at">{{ formatTimestamp(d.added_at) }}</td>
            <td>
              <!-- Runs are logged under the device's real serial, never '*' -->
              <span v-if="d.serial === '*'" class="text-base-content/60">—</span>
              <template v-else-if="statusLoaded && statuses.get(d.serial)">
                <div class="flex flex-wrap items-center gap-x-2">
                  <span class="badge" :class="statuses.get(d.serial)?.badgeClass">{{ statuses.get(d.serial)?.label }}</span>
                  <span class="text-base-content/60" :title="statuses.get(d.serial)?.timestamp">
                    {{ formatTimestamp(statuses.get(d.serial)?.timestamp) }}
                  </span>
                </div>
                <div v-if="statuses.get(d.serial)?.note" class="mt-1 max-w-72 truncate" :title="statuses.get(d.serial)?.note ?? ''">
                  {{ statuses.get(d.serial)?.note }}
                </div>
              </template>
              <span v-else class="text-base-content/60">{{ statusFallback }}</span>
            </td>
            <td>
              <div class="flex gap-2">
                <button class="btn btn-xs" :aria-label="`Edit ${d.serial}`" @click.stop="openEdit(d)">Edit</button>
                <button class="btn btn-ghost btn-xs" :aria-label="`Remove ${d.serial}`" @click.stop="openRemove(d.serial)">Remove</button>
              </div>
            </td>
          </tr>
          <tr v-if="visibleDevices.length === 0">
            <td colspan="6" class="text-center text-base-content/60">
              <template v-if="devices.items.length > 0">
                No devices match.
                <button class="btn btn-sm ml-2" @click="clearFilters">Clear filters</button>
              </template>
              <template v-else-if="devices.loaded">No devices registered</template>
              <template v-else>{{ devices.error ? 'Devices could not be loaded' : 'Loading devices…' }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Add device modal -->
    <AppDialog :open="showAddModal" title="Add devices" box-class="max-w-3xl" @close="showAddModal = false">
      <form @submit.prevent="submitAdd">
        <label class="label cursor-pointer justify-start gap-2 mb-4 whitespace-normal text-sm">
          <input v-model="wildcardMode" type="checkbox" class="checkbox checkbox-sm shrink-0" />
          <span>
            Allow all devices (wildcard) — only for a local deployment with devices directly connected
          </span>
        </label>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-4">
          <label class="flex flex-col sm:col-span-2">
            <span>Serials *</span>
            <textarea
              v-model="form.serials"
              autofocus
              rows="4"
              class="textarea w-full font-mono"
              spellcheck="false"
              autocapitalize="characters"
              aria-describedby="serials-hint"
              :disabled="wildcardMode"
              :required="!wildcardMode"
            ></textarea>
            <span id="serials-hint" class="block mt-1 text-sm text-base-content/70">
              One per line. Several serials share the version and config below.
            </span>
          </label>
          <template v-if="!isBatch">
            <label class="flex flex-col">
              <span>MAC</span>
              <input v-model="form.mac" type="text" class="input w-full" />
            </label>
            <label class="flex flex-col">
              <span>Description</span>
              <input v-model="form.description" type="text" class="input w-full" />
            </label>
          </template>
        </div>

        <div class="flex flex-wrap gap-4 mt-4">
          <label class="flex flex-col">
            <span>Desired version</span>
            <select v-model="form.version" class="select max-w-64 truncate">
              <option :value="null">{{ defaultLabel(settings.defaults.version) }}</option>
              <option v-if="settings.error || settings.defaults.version" value="">None</option>
              <option v-for="v in imageVersions" :key="v" :value="v">{{ v }}</option>
            </select>
            <span class="block mt-1 max-w-64 text-sm text-base-content/70">
              The image is downloaded but not installed yet. The device keeps its current version.
            </span>
          </label>
          <label class="flex flex-col">
            <span>Config file</span>
            <select v-model="form.config_file" class="select max-w-64 truncate">
              <option :value="null">{{ defaultLabel(settings.defaults.config_file) }}</option>
              <option v-if="settings.error || settings.defaults.config_file" value="">None</option>
              <option v-for="f in configs" :key="f.filename" :value="f.filename">{{ f.filename }}</option>
            </select>
          </label>
        </div>

        <div v-if="duplicate" role="alert" class="alert alert-warning mt-4">
          <span>
            {{ duplicate.serial === '*' ? 'The wildcard entry already exists.' : `${duplicate.serial} is already registered.` }}
          </span>
          <button type="button" class="btn btn-sm" @click="editDuplicate(duplicate)">Edit it instead</button>
        </div>
        <div v-else-if="duplicates.length > 0" role="status" class="alert alert-warning mt-4">
          <span class="wrap-anywhere">Already registered, will be skipped: {{ duplicates.join(', ') }}</span>
        </div>
        <div v-if="addFailures.length > 0" role="alert" class="alert alert-error mt-4">
          <div class="max-h-40 overflow-y-auto">
            <p v-if="addNotice">{{ addNotice }}</p>
            <p v-for="[message, serials] in failuresByMessage" :key="message" class="wrap-anywhere">
              Not added: {{ serials.join(', ') }}. {{ message }}
            </p>
          </div>
        </div>

        <div class="modal-action">
          <button type="button" class="btn" @click="showAddModal = false">Cancel</button>
          <button type="submit" class="btn btn-primary" :disabled="devices.saving || newSerials.length === 0">
            {{ devices.saving ? 'Adding…' : newSerials.length > 1 ? `Add ${plural(newSerials.length)}` : 'Add' }}
          </button>
        </div>
      </form>
    </AppDialog>

    <!-- Edit device modal -->
    <AppDialog :open="editTarget !== null" title="Edit device" box-class="max-w-3xl" @close="editTarget = null">
      <form @submit.prevent="submitEdit">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-4">
          <label class="flex flex-col">
            <span>Serial</span>
            <input :value="editTarget" type="text" class="input w-full font-mono" disabled />
          </label>
          <label class="flex flex-col">
            <span>MAC</span>
            <input v-model="editForm.mac" type="text" class="input w-full" />
          </label>
          <label class="flex flex-col sm:col-span-2">
            <span>Description</span>
            <input v-model="editForm.description" type="text" class="input w-full" />
          </label>
        </div>

        <div class="flex flex-wrap gap-4 mt-4">
          <label class="flex flex-col">
            <span>Desired version</span>
            <select v-model="editForm.version" class="select max-w-64 truncate">
              <option value="">— none —</option>
              <option v-for="v in imageVersions" :key="v" :value="v">{{ v }}</option>
            </select>
            <span class="block mt-1 max-w-64 text-sm text-base-content/70">
              The image is downloaded but not installed yet. The device keeps its current version.
            </span>
          </label>
          <label class="flex flex-col">
            <span>Config file</span>
            <select v-model="editForm.config_file" class="select max-w-64 truncate">
              <option value="">— none —</option>
              <option v-for="f in configs" :key="f.filename" :value="f.filename">{{ f.filename }}</option>
            </select>
          </label>
        </div>

        <div v-if="devices.saveError" role="alert" class="alert alert-error mt-4">{{ devices.saveError }}</div>

        <div class="modal-action">
          <button type="button" class="btn" @click="editTarget = null">Cancel</button>
          <button type="submit" class="btn btn-primary" :disabled="devices.saving">Save</button>
        </div>
      </form>
    </AppDialog>

    <!-- Remove confirmation modal -->
    <AppDialog :open="pendingRemove !== null" title="Remove device?" @close="pendingRemove = null">
      <p class="pb-4">
        This removes <span class="font-mono">{{ pendingRemove }}</span> from the allowlist. This cannot be undone.
      </p>
      <div v-if="devices.saveError" role="alert" class="alert alert-error">{{ devices.saveError }}</div>
      <div class="modal-action">
        <button class="btn" @click="pendingRemove = null">Cancel</button>
        <button class="btn btn-error" :disabled="devices.saving" @click="confirmRemove">Remove</button>
      </div>
    </AppDialog>

    <!-- Detail modal: everything not shown on the row, plus the live log feed -->
    <AppDialog
      :open="detailSerial !== null"
      :title="detailSerial ?? ''"
      box-class="max-w-3xl"
      title-class="font-mono"
      @close="closeDetail"
    >
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-2 text-sm mb-4">
        <div><span class="text-base-content/60">Description:</span> {{ detailDevice?.description || '—' }}</div>
        <div><span class="text-base-content/60">MAC:</span> {{ detailDevice?.mac || '—' }}</div>
        <div>
          <span class="text-base-content/60">Current version:</span>
          {{ detailSession?.version ?? '— (not currently provisioning)' }}
        </div>
        <div><span class="text-base-content/60">Device model:</span> {{ detailSession?.model ?? '—' }}</div>
        <div><span class="text-base-content/60">Image file:</span> {{ detailSession?.image ?? '—' }}</div>
        <div v-if="detailSession">
          <span class="text-base-content/60 mr-1">Session state:</span>
          <span class="badge badge-sm" :class="stateBadgeClass(detailSession.state)">
            {{ formatStateLabel(detailSession.state) }}
          </span>
        </div>
      </div>

      <div v-if="detailLastRun" class="text-sm mb-4">
        <div class="font-semibold mb-1">{{ detailSession ? 'Previous run' : 'Last run' }}</div>
        <div class="flex flex-wrap items-center gap-2">
          <span class="badge badge-sm" :class="eventBadgeClass(detailLastRun.event)">{{ formatEventLabel(detailLastRun) }}</span>
          <span class="text-base-content/60" :title="detailLastRun.timestamp">{{ formatTimestamp(detailLastRun.timestamp) }}</span>
        </div>
        <p v-if="detailLastRun.detail" class="mt-1 wrap-anywhere">{{ detailLastRun.detail }}</p>
        <p class="mt-1"><span class="text-base-content/60">Config:</span> {{ detailLastRun.config_file || '—' }}</p>
      </div>

      <div class="text-sm font-semibold mb-1">Live log feed</div>
      <div v-if="deviceLogs.error" role="alert" class="alert alert-error mb-2 text-sm">{{ deviceLogs.error }}</div>
      <div class="overflow-y-auto max-h-64 border border-base-300 rounded">
        <table class="table table-sm">
          <tbody>
            <tr v-for="e in deviceLogs.entries" :key="e.id">
              <td :title="e.timestamp" class="whitespace-nowrap">{{ formatTimestamp(e.timestamp) }}</td>
              <td>
                <span class="badge badge-sm" :class="e.source === 'script' ? 'badge-info' : 'badge-neutral'">
                  {{ e.source }}
                </span>
              </td>
              <td class="wrap-anywhere">{{ e.message }}</td>
            </tr>
            <tr v-if="deviceLogs.entries.length === 0">
              <td colspan="3" class="text-center text-base-content/60">
                {{ deviceLogs.hasFetched ? 'No log entries' : deviceLogs.error ? 'Log could not be loaded' : 'Loading log…' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="modal-action">
        <button class="btn" @click="closeDetail">Close</button>
      </div>
    </AppDialog>
  </div>
</template>
