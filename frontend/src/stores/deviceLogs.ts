import { defineStore } from 'pinia'
import client from '../api/client'
import type { DeviceLogEntry } from '../types'

interface DeviceLogsState {
  entries: DeviceLogEntry[]
  serial: string | undefined
  hasFetched: boolean
  loading: boolean
  error: string | null
}

// Two overlapping polls would send the same after_id and prepend the same
// lines twice: Devices.vue polls on open and on its interval. So a poll joins
// the one in flight, and setSerial() bumps generation so a reply for an
// earlier selection (even of the same serial) is dropped.
// Same as DEVICE_LOG_LIMIT in drawbridge/api/device_logs.py: the first
// fetch returns this many, and polling drops the oldest past it, so a
// page left open for hours doesn't keep every line.
export const DEVICE_LOG_LIMIT = 500

let generation = 0
let inFlight: Promise<boolean> | null = null

export const useDeviceLogsStore = defineStore('deviceLogs', {
  state: (): DeviceLogsState => ({
    entries: [],
    serial: undefined,
    hasFetched: false,
    loading: false,
    error: null,
  }),
  actions: {
    // Resets to a fresh, unfetched state for the given serial — call before
    // the first poll() so it does a full fetch rather than treating an
    // empty entries array as "nothing new" for the previous serial.
    setSerial(serial?: string): void {
      generation++
      inFlight = null
      this.serial = serial
      this.entries = []
      this.hasFetched = false
    },

    // entries are newest-first (see drawbridge/queries.py's
    // list_device_logs), so entries[0] holds the highest id seen so far.
    // First call does a full fetch; every call after that only asks for
    // rows newer than that, and prepends them — avoids re-fetching (and
    // re-rendering) the whole, potentially long-running list on every poll.
    poll(): Promise<boolean> {
      if (inFlight) return inFlight
      const request = this._fetch().finally(() => {
        if (inFlight === request) inFlight = null
      })
      inFlight = request
      return request
    },

    async _fetch(): Promise<boolean> {
      const serial = this.serial
      const gen = generation
      this.loading = true
      this.error = null
      try {
        const afterId = this.hasFetched ? this.entries[0]?.id : undefined
        const newEntries = await client.get<DeviceLogEntry[]>('/device-logs', {
          params: { serial, after_id: afterId },
        })
        // Reselected while this was in flight: these lines may not fit.
        if (gen !== generation) return false
        this.entries = (this.hasFetched ? [...newEntries, ...this.entries] : newEntries).slice(0, DEVICE_LOG_LIMIT)
        this.hasFetched = true
        return true
      } catch (err) {
        if (gen === generation) this.error = (err as Error).message
        return false
      } finally {
        this.loading = false
      }
    },
  },
})
