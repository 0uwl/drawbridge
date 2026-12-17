#!/usr/bin/env node
// Headless-Chromium check of the Devices page: the status column and adding
// several serials. The API is mocked, so it needs only the Vite dev server
// and changes no data. Run it the same way as browser-check.js (see README.md).

const assert = require('node:assert/strict')
const { chromium } = require('playwright')

const baseUrl = process.env.BASE_URL || 'http://localhost:5173'

const device = (serial) => ({ serial, mac: null, description: null, version: null, config_file: null, added_at: '2026-01-01T00:00:00Z', added_by: 'admin' })
const run = (id, serial, event, hour, extra = {}) => ({ id, serial, event, image: null, config_file: null, ip: null, detail: null, timestamp: `2026-01-02T0${hour}:00:00Z`, ...extra })

const devices = ['RELAPSED', 'DONE', 'RUNNING', 'UNTOUCHED'].map(device)
// Newest first, like the API.
const log = [
  run(3, 'RELAPSED', 'provision_failed', 3, { detail: 'CLI error' }),
  run(2, 'DONE', 'provision_complete', 2, { config_file: 'a.cfg', detail: 'image x.bin downloaded but not installed' }),
  run(1, 'RELAPSED', 'provision_complete', 1, { config_file: 'a.cfg' }),
]
const sessions = [{ ...device('RUNNING'), ip: null, image: null, model: null, state: 'downloading', approved_at: '2026-01-02T04:00:00Z', last_seen_at: '2026-01-02T04:00:00Z' }]
const posted = []

async function mockApi(route) {
  const request = route.request()
  const path = new URL(request.url()).pathname
  const ok = (payload) => route.fulfill({ json: { success: true, payload } })
  if (path.endsWith('/auth/me')) return ok({ id: 1, username: 'admin', role: 'admin' })
  if (path.endsWith('/settings/defaults')) return ok({ version: null, config_file: null })
  if (path.endsWith('/devices/sessions')) return ok(sessions)
  if (path.endsWith('/log')) return ok(log)
  if (path.endsWith('/devices/') && request.method() === 'POST') {
    const body = request.postDataJSON()
    posted.push(body)
    if (body.serial === 'BAD') return route.fulfill({ status: 500, json: { success: false, message: 'Nope' } })
    devices.push(device(body.serial))
    return ok(null)
  }
  if (path.endsWith('/devices/')) return ok(devices)
  return ok([])
}

async function main() {
  const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {})
  try {
    const page = await browser.newPage()
    await page.route('**/api/v1/**', mockApi)
    await page.route('**/files/**', (route) => route.fulfill({ json: { success: true, payload: [] } }))
    await page.goto(`${baseUrl}/devices`)
    await page.locator('.badge').first().waitFor()

    const row = (serial) => page.locator('tbody tr', { hasText: serial }).innerText()
    assert.match(await row('RELAPSED'), /Failed[\s\S]*CLI error/, 'the latest run wins over an earlier success')
    assert.match(await row('DONE'), /Config applied[\s\S]*Image not installed/)
    assert.match(await row('RUNNING'), /Downloading/)
    assert.match(await row('UNTOUCHED'), /No run recorded/)

    await page.getByRole('button', { name: 'Add devices' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.locator('textarea').fill('NEW1\nBAD, DONE\nNEW1')
    await dialog.getByText('will be skipped: DONE').waitFor()
    await dialog.getByRole('button', { name: 'Add 2 devices' }).click()
    await dialog.getByText('Not added: BAD. Nope').waitFor()
    assert.deepEqual(posted.map((d) => d.serial), ['NEW1', 'BAD'], 'registered serials are never posted')
    assert.equal(posted[0].version, null, 'blank must be null so the Settings defaults apply')
    assert.equal(await dialog.locator('textarea').inputValue(), 'BAD', 'only the failed serial is left to retry')

    console.log('PASS: device statuses and batch add')
  } finally {
    await browser.close()
  }
}

main().catch((err) => {
  console.error(`FAIL: ${err.message}`)
  process.exit(1)
})
