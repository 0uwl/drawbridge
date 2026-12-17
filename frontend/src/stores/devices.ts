import { defineStore } from 'pinia'
import client from '../api/client'
import type { Device, DeviceCreatePayload, DeviceUpdatePayload } from '../types'

export interface AddFailure {
  serial: string
  message: string
}

interface DevicesState {
  items: Device[]
  loaded: boolean
  loading: boolean
  error: string | null
  // Saves have their own flags: list() runs every few seconds
  // and would otherwise wipe a save's error and re-enable its button.
  saving: boolean
  saveError: string | null
}

export const useDevicesStore = defineStore('devices', {
  state: (): DevicesState => ({
    items: [],
    loaded: false,
    loading: false,
    error: null,
    saving: false,
    saveError: null,
  }),
  actions: {
    async list(): Promise<boolean> {
      this.loading = true
      this.error = null
      try {
        this.items = await client.get<Device[]>('/devices/')
        this.loaded = true
        return true
      } catch (err) {
        this.error = (err as Error).message
        return false
      } finally {
        this.loading = false
      }
    },

    // One POST per device, in order, so a rejected serial doesn't stop the
    // rest. Returns the ones that failed and why.
    // ponytail: sequential requests; a bulk route if batches reach hundreds.
    async addMany(payloads: DeviceCreatePayload[]): Promise<AddFailure[]> {
      const failures: AddFailure[] = []
      this.saving = true
      this.saveError = null
      try {
        // POST overwrites a registered serial, so check against a fresh list
        // rather than one that may be a few seconds old.
        if (!(await this.list())) {
          const message = this.error ?? 'Could not load the registered devices'
          return payloads.map((d) => ({ serial: d.serial, message }))
        }
        const registered = new Set(this.items.map((d) => d.serial))
        for (const device of payloads) {
          if (registered.has(device.serial)) {
            failures.push({ serial: device.serial, message: 'Already registered' })
            continue
          }
          try {
            await client.post('/devices/', device)
          } catch (err) {
            failures.push({ serial: device.serial, message: (err as Error).message })
          }
        }
        await this.list()
        return failures
      } finally {
        this.saving = false
      }
    },

    async update(serial: string, device: DeviceUpdatePayload): Promise<boolean> {
      this.saving = true
      this.saveError = null
      try {
        await client.put(`/devices/${encodeURIComponent(serial)}`, device)
        await this.list()
        return true
      } catch (err) {
        this.saveError = (err as Error).message
        return false
      } finally {
        this.saving = false
      }
    },

    async remove(serial: string): Promise<boolean> {
      this.saving = true
      this.saveError = null
      try {
        await client.delete(`/devices/${encodeURIComponent(serial)}`)
        await this.list()
        return true
      } catch (err) {
        this.saveError = (err as Error).message
        return false
      } finally {
        this.saving = false
      }
    },
  },
})
