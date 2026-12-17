<script setup lang="ts">
import { onMounted, ref, useId, watch } from 'vue'

// Opens with showModal() rather than the `open` attribute: that's what makes
// the browser move focus in, keep the page behind inert, close on Escape and
// hand focus back afterwards.
const props = defineProps<{ open: boolean; title: string; boxClass?: string; titleClass?: string }>()
const emit = defineEmits<{ close: [] }>()

const dialog = ref<HTMLDialogElement | null>(null)
const titleId = useId()

function sync(): void {
  if (props.open && !dialog.value?.open) dialog.value?.showModal()
  if (!props.open && dialog.value?.open) dialog.value.close()
}
onMounted(sync)
watch(() => props.open, sync, { flush: 'post' })
</script>

<template>
  <dialog ref="dialog" class="modal" :aria-labelledby="titleId" @close="emit('close')">
    <div class="modal-box" :class="boxClass">
      <h2 :id="titleId" class="font-bold text-lg mb-4" :class="titleClass">{{ title }}</h2>
      <slot />
    </div>
  </dialog>
</template>
