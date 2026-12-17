import { defineStore } from 'pinia'
import client from '../api/client'
import type { ProvisioningLog } from '../types'

interface LogState {
  entries: ProvisioningLog[]
  // False until the first successful fetch, so "nothing there" can be told
  // apart from "don't know yet".
  loaded: boolean
  loading: boolean
  error: string | null
}

export const useLogStore = defineStore('log', {
  state: (): LogState => ({
    entries: [],
    loaded: false,
    loading: false,
    error: null,
  }),
  actions: {
    async fetchLog(): Promise<boolean> {
      this.loading = true
      this.error = null
      try {
        this.entries = await client.get<ProvisioningLog[]>('/log')
        this.loaded = true
        return true
      } catch (err) {
        this.error = (err as Error).message
        return false
      } finally {
        this.loading = false
      }
    },
  },
})
