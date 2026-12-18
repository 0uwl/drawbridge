<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useFilesStore } from '../stores/files'
import AppDialog from '../components/AppDialog.vue'
import { formatTimestamp, formatBytes } from '../utils/format'
import { inferFileType, acceptAttr, TYPE_LABELS } from '../utils/fileTypes'
import type { FileType, StagedFile, UploadStatus, ZTPFile } from '../types'

const files = useFilesStore()
onMounted(() => {
  files.list()
})

const showUploadModal = ref(false)
// inUseMessage is null until a delete attempt comes back 409 image_in_use —
// at that point the confirmation modal switches to a "delete anyway" prompt
// carrying the backend's message (which names the affected serials).
const pendingRemove = ref<{ fileType: FileType; filename: string; inUseMessage: string | null } | null>(null)
const staged = ref<StagedFile[]>([]) // pre-submit selection, not yet queued
const skippedCount = ref(0)

const HEX64 = /^[0-9a-fA-F]{64}$/
const editingFile = ref<ZTPFile | null>(null)
const editHashValue = ref('')
const editHashError = ref<string | null>(null)

function openUploadModal(): void {
  files.clearFinished()
  staged.value = []
  skippedCount.value = 0
  showUploadModal.value = true
}

function onSelect(event: Event): void {
  const target = event.target as HTMLInputElement
  const picked = Array.from(target.files ?? [])
  const valid: StagedFile[] = []
  let skipped = 0
  for (const file of picked) {
    const fileType = inferFileType(file.name)
    if (fileType) {
      valid.push({ file, fileType })
    } else {
      skipped++
    }
  }
  staged.value = valid
  skippedCount.value = skipped
  target.value = ''
}

function removeStaged(index: number): void {
  staged.value.splice(index, 1)
}

function startUpload(): void {
  files.enqueueAndStart(staged.value)
  staged.value = []
  skippedCount.value = 0
}

async function confirmRemove(): Promise<void> {
  if (!pendingRemove.value) return
  const { fileType, filename, inUseMessage } = pendingRemove.value
  const ok = await files.remove(fileType, filename, inUseMessage !== null)
  if (ok) {
    pendingRemove.value = null
  } else if (files.errorCode === 'image_in_use') {
    pendingRemove.value = { fileType, filename, inUseMessage: files.error }
  } else {
    pendingRemove.value = null
  }
}

function openEditHash(f: ZTPFile): void {
  editingFile.value = f
  editHashValue.value = f.sha256
  editHashError.value = null
}

async function saveEditHash(): Promise<void> {
  if (!editingFile.value) return
  if (!HEX64.test(editHashValue.value)) {
    editHashError.value = 'Must be 64 hex characters'
    return
  }
  const { file_type, filename } = editingFile.value
  const ok = await files.updateHash(file_type, filename, editHashValue.value)
  if (ok) editingFile.value = null
  else editHashError.value = files.error
}

function statusBadgeClass(status: UploadStatus): string {
  return {
    queued: 'badge-ghost',
    uploading: 'badge-info',
    done: 'badge-success',
    error: 'badge-error',
    canceled: 'badge-ghost',
  }[status]
}

function statusProgressClass(status: UploadStatus): string {
  return {
    queued: '',
    uploading: 'progress-info',
    done: 'progress-success',
    error: 'progress-error',
    canceled: '',
  }[status]
}
</script>

<template>
  <div class="p-6">
    <div class="flex items-center justify-between mb-4">
      <h1 class="text-2xl font-bold">Files</h1>
      <button class="btn btn-primary btn-sm" @click="openUploadModal">Upload files</button>
    </div>

    <div v-if="files.error" role="alert" class="alert alert-error mb-4">{{ files.error }}</div>

    <div class="overflow-x-auto">
      <table class="table">
        <thead>
          <tr>
            <th>Filename</th>
            <th>Type</th>
            <th>Version</th>
            <th>Size</th>
            <th>Uploaded</th>
            <th>Uploaded by</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="f in files.items"
            :key="`${f.file_type}:${f.filename}`"
            class="cursor-pointer row-hover"
            @click="openEditHash(f)"
          >
            <td class="font-mono wrap-anywhere">
              <!-- The row click is a mouse shortcut; this button is the keyboard way in. -->
              <button type="button" class="link link-hover text-left" aria-haspopup="dialog" @click.stop="openEditHash(f)">
                {{ f.filename }}
              </button>
            </td>
            <td><span class="badge badge-outline">{{ TYPE_LABELS[f.file_type] }}</span></td>
            <td class="font-mono">{{ f.version ?? '—' }}</td>
            <td>{{ formatBytes(f.size_bytes) }}</td>
            <td :title="f.uploaded_at">{{ formatTimestamp(f.uploaded_at) }}</td>
            <td>{{ f.uploaded_by ?? '-' }}</td>
            <td>
              <button
                class="btn btn-error btn-xs"
                :aria-label="`Delete ${f.filename}`"
                @click.stop="pendingRemove = { fileType: f.file_type, filename: f.filename, inUseMessage: null }"
              >
                Delete
              </button>
            </td>
          </tr>
          <tr v-if="files.items.length === 0">
            <td colspan="7" class="text-center text-base-content/60">
              <template v-if="files.loaded">No files uploaded</template>
              <template v-else>{{ files.error ? 'Files could not be loaded' : 'Loading files…' }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Upload modal -->
    <AppDialog :open="showUploadModal" title="Upload files" box-class="max-w-2xl" @close="showUploadModal = false">
      <input
        type="file"
        multiple
        :accept="acceptAttr()"
        aria-label="Choose files to upload"
        class="file-input file-input-bordered w-full mb-3"
        @change="onSelect"
      />
      <p v-if="skippedCount > 0" class="text-warning text-sm mb-3">
        {{ skippedCount }} file{{ skippedCount === 1 ? '' : 's' }} skipped - unsupported type.
      </p>

      <div v-if="staged.length > 0" class="mb-4">
        <div class="text-sm font-semibold mb-1">Ready to upload</div>
        <ul class="flex flex-col gap-1 max-h-48 overflow-y-auto">
          <li
            v-for="(s, i) in staged"
            :key="s.file.name + i"
            class="flex flex-wrap items-center justify-between text-sm bg-base-200 rounded px-2 py-1 gap-2"
          >
            <span class="font-mono truncate min-w-0 flex-1" :title="s.file.name">{{ s.file.name }}</span>
            <input
              v-if="s.fileType === 'image'"
              v-model="s.version"
              type="text"
              placeholder="XX.YY.ZZ (auto-detected if blank)"
              :aria-label="`Version of ${s.file.name}`"
              class="input input-bordered input-xs font-mono w-48"
            />
            <input
              v-model="s.sha256"
              type="text"
              placeholder="sha256 (optional)"
              :aria-label="`SHA-256 of ${s.file.name}`"
              spellcheck="false"
              class="input input-bordered input-xs font-mono w-40"
            />
            <span class="flex items-center gap-2 shrink-0">
              <span class="badge badge-outline badge-sm">{{ TYPE_LABELS[s.fileType] }}</span>
              <span class="text-base-content/60">{{ formatBytes(s.file.size) }}</span>
              <button class="btn btn-ghost btn-xs" @click="removeStaged(i)">Remove</button>
            </span>
          </li>
        </ul>
        <button class="btn btn-primary btn-sm mt-3" @click="startUpload">
          Start upload ({{ staged.length }})
        </button>
      </div>

      <div v-if="files.queue.length > 0">
        <div class="text-sm font-semibold mb-1">Queue</div>
        <ul class="flex flex-col gap-2 max-h-64 overflow-y-auto">
          <li v-for="item in files.queue" :key="item.id" class="text-sm bg-base-200 rounded px-2 py-2">
            <div class="flex items-center justify-between gap-2 mb-1">
              <span class="font-mono truncate min-w-0" :title="item.filename">{{ item.filename }}</span>
              <span class="flex items-center gap-2 shrink-0">
                <span class="badge badge-outline badge-sm">{{ TYPE_LABELS[item.fileType] }}</span>
                <span v-if="item.status !== 'error'" class="badge badge-sm" :class="statusBadgeClass(item.status)">
                  {{ item.status }}
                </span>
                <button
                  v-if="item.conflict"
                  class="btn btn-warning btn-xs"
                  @click="files.retryUploadWithReplace(item.id)"
                >
                  Replace mapping
                </button>
                <button
                  class="btn btn-ghost btn-xs"
                  :disabled="item.status === 'done' || item.status === 'error' || item.status === 'canceled'"
                  @click="files.cancelUpload(item.id)"
                >
                  Cancel
                </button>
              </span>
            </div>
            <p v-if="item.status === 'error'" role="alert" class="text-error text-xs mb-1 wrap-anywhere">{{ item.error }}</p>
            <progress class="progress w-full" :aria-label="`Upload progress of ${item.filename}`" :class="statusProgressClass(item.status)" :value="item.progress" max="100"></progress>
          </li>
        </ul>
      </div>

      <div class="modal-action">
        <button type="button" class="btn" @click="showUploadModal = false">Close</button>
      </div>
    </AppDialog>

    <!-- Remove confirmation modal -->
    <AppDialog :open="pendingRemove !== null" title="Delete file?" @close="pendingRemove = null">
      <p v-if="pendingRemove?.inUseMessage" role="alert" class="pb-4 text-warning wrap-anywhere">{{ pendingRemove.inUseMessage }}</p>
      <p v-else class="pb-4 wrap-anywhere">
        This permanently deletes <span class="font-mono">{{ pendingRemove?.filename }}</span> from disk.
        This cannot be undone.
      </p>
      <div class="modal-action">
        <button class="btn" @click="pendingRemove = null">Cancel</button>
        <button class="btn btn-error" :disabled="files.loading" @click="confirmRemove">
          {{ pendingRemove?.inUseMessage ? 'Delete anyway' : 'Delete' }}
        </button>
      </div>
    </AppDialog>

    <!-- Edit hash modal -->
    <AppDialog :open="editingFile !== null" title="Edit hash" @close="editingFile = null">
      <form @submit.prevent="saveEditHash">
        <p class="pb-2 font-mono text-sm wrap-anywhere">{{ editingFile?.filename }}</p>
        <input
          v-model.trim="editHashValue"
          type="text"
          class="input input-bordered font-mono w-full"
          placeholder="sha256"
          aria-label="SHA-256"
          spellcheck="false"
          autocomplete="off"
        />
        <p v-if="editHashError" role="alert" class="text-error text-sm mt-1">{{ editHashError }}</p>
        <div class="modal-action">
          <button type="button" class="btn" @click="editingFile = null">Cancel</button>
          <button type="submit" class="btn btn-primary" :disabled="files.loading">Save</button>
        </div>
      </form>
    </AppDialog>
  </div>
</template>
