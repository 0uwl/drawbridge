import type { ProvisioningLog, ProvisioningSession } from '../types'

// Session states are produced by drawbridge/device_events.py (Cisco today,
// Juniper planned — see docs/logging.md, "Provisioning state
// (multi-vendor)") and aren't a
// closed set from the frontend's perspective: new vendor states can appear
// without a matching frontend release. Stays a plain Record with a `??`
// fallback, not an exhaustive union — deliberately different from
// TYPE_LABELS (fileTypes.ts), whose FileType union IS closed.
export const STATE_BADGES: Record<string, string> = {
  lease_approved: 'badge-ghost',
  script_fetched: 'badge-info',
  downloading: 'badge-info',
  updating_software: 'badge-warning',
  rebooting: 'badge-warning',
  configuring: 'badge-info',
  error: 'badge-error',
}

export function stateBadgeClass(state: string): string {
  return STATE_BADGES[state] ?? 'badge-neutral'
}

// No state->label map to maintain: unlike badge color (which needs
// explicit intent per state), "snake_case -> Title case" needs none, so
// it already handles any future/unrecognized value for free.
export function formatStateLabel(state: string): string {
  return state.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())
}

// Outcomes in the provisioning log. Anything unrecognized counts as a
// failure: better a false alarm than a broken device that looks fine.
export function eventBadgeClass(event: string): string {
  if (event === 'provision_complete') return 'badge-success'
  if (event === 'provision_canceled' || event === 'provision_timed_out') return 'badge-warning'
  return 'badge-error'
}

const EVENT_LABELS: Record<string, string> = {
  provision_failed: 'Failed',
  provision_canceled: 'Canceled',
  provision_timed_out: 'Timed out',
}

// A completed run only proves the config was applied: installing images is
// disabled (docs/architecture.md), and a device may have had no config.
export function formatEventLabel(entry: ProvisioningLog): string {
  if (entry.event === 'provision_complete') return entry.config_file ? 'Config applied' : 'Completed, no config'
  return EVENT_LABELS[entry.event] ?? formatStateLabel(entry.event)
}

// ponytail: matches the wording in scripts/ztp_script.py's
// build_status_payload(); use a real field once installing images works.
function completedNote(entry: ProvisioningLog): string | null {
  return entry.detail?.includes('not installed') ? 'Image not installed' : null
}

// What the operator should do about it: look into it, wait, or nothing.
export type StatusGroup = 'attention' | 'active' | 'done'

export interface DeviceStatus {
  group: StatusGroup
  label: string
  badgeClass: string
  timestamp: string
  // Why the last run ended badly, or what a completed run left undone.
  note: string | null
}

// What a device is doing now, or how its latest run ended. null when there's
// no session and no log entry (never run, or purged by log retention).
export function deviceStatus(
  session: ProvisioningSession | undefined,
  lastRun: ProvisioningLog | undefined,
): DeviceStatus | null {
  if (session) {
    return {
      group: session.state === 'error' ? 'attention' : 'active',
      label: formatStateLabel(session.state),
      badgeClass: stateBadgeClass(session.state),
      timestamp: session.last_seen_at,
      note: null,
    }
  }
  if (!lastRun) return null
  return {
    group: lastRun.event === 'provision_complete' ? 'done' : 'attention',
    label: formatEventLabel(lastRun),
    badgeClass: eventBadgeClass(lastRun.event),
    timestamp: lastRun.timestamp,
    note: lastRun.event === 'provision_complete' ? completedNote(lastRun) : lastRun.detail,
  }
}
