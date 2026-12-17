import { onMounted, onUnmounted } from 'vue'

// Plain interval polling, not push (WebSockets/SSE) — Drawbridge's update
// frequency (device state changes, log lines) is on the order of seconds,
// not sub-second, so a poll interval is indistinguishable from "live" for
// a human watching the page, without the server-side broadcast machinery
// push would need. Pauses while the tab isn't visible so a forgotten
// background tab doesn't poll forever.
//
// A tick is skipped while the previous one is still pending, so a slow
// server doesn't pile up requests (or answers arriving out of order).
export function usePolling(callback: () => unknown, intervalMs: number): void {
  let timer: ReturnType<typeof setInterval> | null = null
  let pending = false

  async function tick(): Promise<void> {
    if (pending) return
    pending = true
    try {
      await callback()
    } finally {
      pending = false
    }
  }

  function start(): void {
    if (timer !== null) return
    tick()
    timer = setInterval(tick, intervalMs)
  }

  function stop(): void {
    if (timer === null) return
    clearInterval(timer)
    timer = null
  }

  function handleVisibilityChange(): void {
    if (document.hidden) {
      stop()
    } else {
      start()
    }
  }

  onMounted(() => {
    start()
    document.addEventListener('visibilitychange', handleVisibilityChange)
  })

  onUnmounted(() => {
    stop()
    document.removeEventListener('visibilitychange', handleVisibilityChange)
  })
}
