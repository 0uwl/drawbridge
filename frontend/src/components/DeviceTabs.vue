<script setup lang="ts">
import { useRoute } from 'vue-router'

const route = useRoute()
</script>

<template>
  <!-- Links between two pages, so navigation rather than ARIA tabs. -->
  <nav aria-label="Devices" class="tabs tabs-box mb-4 w-fit">
    <router-link to="/sessions" class="tab" :class="route.path === '/sessions' ? 'tab-active' : 'text-base-content/80'">
      Active Sessions
    </router-link>
    <router-link to="/devices" class="tab" :class="route.path === '/devices' ? 'tab-active' : 'text-base-content/80'">
      Allowlist
    </router-link>
  </nav>
</template>
