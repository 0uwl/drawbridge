import { defineStore } from 'pinia'
import client from '../api/client'
import type { DefaultAssignment } from '../types'

interface SettingsState {
  // Backend always round-trips a string ('30'-style, or the literal
  // 'indefinite') — never a number, frontend never coerces it either.
  logRetentionDays: string | null
  defaults: DefaultAssignment
  // Minutes without device contact before a session times out; 0 = never.
  sessionTimeoutMinutes: number | null
  loading: boolean
  error: string | null
}

export const useSettingsStore = defineStore('settings', {
  state: (): SettingsState => ({
    logRetentionDays: null,
    defaults: { image: null, config_file: null, script: null },
    sessionTimeoutMinutes: null,
    loading: false,
    error: null,
  }),
  actions: {
    async fetchLogRetention(): Promise<boolean> {
      this.loading = true
      this.error = null
      try {
        const payload = await client.get<{ log_retention_days: string | null }>('/settings/log-retention')
        this.logRetentionDays = payload.log_retention_days
        return true
      } catch (err) {
        this.error = (err as Error).message
        return false
      } finally {
        this.loading = false
      }
    },

    async updateLogRetention(value: string): Promise<boolean> {
      this.loading = true
      this.error = null
      try {
        const payload = await client.put<{ log_retention_days: string }>('/settings/log-retention', {
          log_retention_days: value,
        })
        this.logRetentionDays = payload.log_retention_days
        return true
      } catch (err) {
        this.error = (err as Error).message
        return false
      } finally {
        this.loading = false
      }
    },

    async fetchSessionTimeout(): Promise<boolean> {
      this.error = null
      try {
        const payload = await client.get<{ session_timeout_minutes: number }>('/settings/session-timeout')
        this.sessionTimeoutMinutes = payload.session_timeout_minutes
        return true
      } catch (err) {
        this.error = (err as Error).message
        return false
      }
    },

    async updateSessionTimeout(minutes: number): Promise<boolean> {
      this.loading = true
      this.error = null
      try {
        const payload = await client.put<{ session_timeout_minutes: number }>('/settings/session-timeout', {
          session_timeout_minutes: minutes,
        })
        this.sessionTimeoutMinutes = payload.session_timeout_minutes
        return true
      } catch (err) {
        this.error = (err as Error).message
        return false
      } finally {
        this.loading = false
      }
    },

    async fetchDefaults(): Promise<boolean> {
      this.error = null
      try {
        this.defaults = await client.get<DefaultAssignment>('/settings/defaults')
        return true
      } catch (err) {
        this.error = (err as Error).message
        return false
      }
    },

    async updateDefaults(value: DefaultAssignment): Promise<boolean> {
      this.loading = true
      this.error = null
      try {
        this.defaults = await client.put<DefaultAssignment>('/settings/defaults', value)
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
