import { defineStore } from 'pinia'
import client from '../api/client'
import type { ProvisioningSession } from '../types'

interface SessionsState {
  items: ProvisioningSession[]
  // False until the first successful fetch, so "nothing there" can be told
  // apart from "don't know yet".
  loaded: boolean
  loading: boolean
  error: string | null
}

export const useSessionsStore = defineStore('sessions', {
  state: (): SessionsState => ({
    items: [],
    loaded: false,
    loading: false,
    error: null,
  }),
  actions: {
    async list(): Promise<boolean> {
      this.loading = true
      this.error = null
      try {
        this.items = await client.get<ProvisioningSession[]>('/devices/sessions')
        this.loaded = true
        return true
      } catch (err) {
        this.error = (err as Error).message
        return false
      } finally {
        this.loading = false
      }
    },

    async cancel(serial: string): Promise<boolean> {
      this.error = null
      try {
        await client.delete(`/devices/sessions/${encodeURIComponent(serial)}`)
        this.items = this.items.filter((s) => s.serial !== serial)
        return true
      } catch (err) {
        this.error = (err as Error).message
        return false
      }
    },
  },
})
