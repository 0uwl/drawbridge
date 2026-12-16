# Decisions and Constraints

- **Simple local tool, not hardened ZTP (December 2026).** Drawbridge
  started as an attempt to make Classic ZTP as secure as the protocol
  allows: its own TLS listener with a self-signed cert, a CA trustpoint
  imported by the ZTP script, a bundled Kea DHCP config, IP/MAC session
  pinning, downloads gated by session, SAML, and optional Postgres. That
  cost a lot of complexity and still couldn't close the gaps that matter.
  A device has no credential on first contact, Option 67 itself can't be
  verified, and a hardware-rooted identity (Cisco SUDI / 802.1AR via
  RFC 8572 Secure ZTP) is the only real fix, which needs Cisco's MASA
  infrastructure. So Drawbridge is now a plain-HTTP provisioning GUI for
  trusted networks, and all of the above is gone. The last version of the
  hardened design is in git history before this change.

- **Any DHCP server.** Drawbridge needs nothing from DHCP beyond Option 67
  pointing at `/ztp.py`. It ships no DHCP config and installs no DHCP
  server. `/ztp.py` fills in the Drawbridge URL from the request, so
  Option 67 is the only place the address is configured, and changing the
  port needs no script edit.

- **One container, one gevent worker, one SQLite file.** The UI is
  compiled to static files and served by the same Flask app as the API, the
  device routes and the syslog receiver. A single gevent worker handles the
  concurrency Drawbridge needs (many devices downloading at once), and with
  one process there's exactly one writer to SQLite and no bootstrap race to
  lock against. A second container, a reverse proxy, Postgres or more
  workers would each add moving parts for no gain at this scale. See
  [database.md](database.md).

- **Built-in syslog receiver instead of rsyslog.** IOS XE can only send
  syslog over UDP/TCP, so Drawbridge needs a listener. A gevent UDP server
  inside the Gunicorn worker replaces rsyslog, a FIFO, a poller process and
  the s6 supervisor that ran them. See [logging.md](logging.md).

- **Unregistered serials get the defaults.** A registered serial gets its
  own image/config/script. An unknown serial gets the defaults from
  Settings, or a 404 when none are set, in which case the script exits
  without changing the device. Registration is configuration ("this switch
  gets that image"), not access control.

- **Unresponsive devices are detected by silence, not ping.** A session's
  `last_seen_at` is refreshed by everything the device sends (script calls,
  downloads, syslog), and a background greenlet ends sessions silent for
  longer than the timeout. That needs no extra traffic, works where ICMP is
  blocked, and doesn't depend on unprivileged ping being allowed in a
  rootless container. Only the session is ended; the registered device
  stays.

- **Serial number over MAC.** The serial the script reads from `show
  version` is the identifier. The MAC is recorded but not used for lookup.

- **Drawbridge isn't an inventory system.** A `Device` row stays until an
  operator deletes it (refused while that device is provisioning). The
  `ProvisioningSession` is deleted when `/api/provision-complete` fires, and
  a `ProvisioningLog` row (time, image, config) is kept in its place, subject
  to the retention window. A session that will never complete times out
  after the session timeout (default 60 minutes without contact from the
  device) and is logged as `provision_timed_out`, or an operator can cancel
  it (`provision_canceled`).

- **Log retention is an admin setting, default 30 days, purged lazily.**
  Changeable at runtime in Settings; `indefinite` disables purging. Rows are
  purged on the next insert rather than by a scheduled job, so expired rows
  can linger on an idle deployment.

- **Local accounts only.** Usernames and scrypt hashes, admin/operator
  roles, single-use claim tokens for new accounts, forced reset for an
  initial password that sat in plaintext, per-IP rate limiting on the
  password routes. SAML was removed with the rest of the hardened design.

- **C9200CX: all device HTTP goes through `copy`, so callbacks accept PUT.**
  The C9200CX Guestshell has no network stack of its own, so the script
  writes JSON to flash and runs `copy flash:x http://<drawbridge>/...` via
  `cli.execute()`. `copy` to an HTTP URL sends a PUT, often without a
  `Content-Type`, so `/api/v1/provision-complete` and `/api/v1/device-logs`
  accept PUT and parse the body as JSON regardless. Image and config
  downloads on that platform have to use `copy http://... flash:` as well.
  What `copy` does on a non-2xx response is unconfirmed without hardware;
  the script treats a missing result file as "nothing assigned".

- **Facts-first provisioning is deferred, not rejected.** A two-step flow,
  where a small script reports device facts (platform, version) and gets back
  the right provisioning script, suits mixed fleets. It needs a platform
  field on `Device` and an extra round trip, and is worth building once real
  per-device provisioning logic exists and has been tested on hardware.

- **File routes use `<path:filename>`, not `<string:filename>`.** With
  `<string:...>`, a request like `/files/images/../../main.py` doesn't match
  the file route at all and falls through to the SPA catch-all, which
  returns `200` with `index.html`. `<path:...>` sends it to the file
  blueprint, whose database lookup always misses for a traversal attempt
  (stored names go through `secure_filename()`), so it gets a clean `404`;
  `send_from_directory`'s `safe_join` is a second check. Don't change it
  back.

- **Initial admin password sources aren't treated equally.** A systemd
  credential skips the forced reset. `ADMIN_PASSWORD` and the generated
  password (printed to the container log) don't, because both leave the
  plaintext somewhere durable: a unit file, or journald and whatever ships
  logs from it. The reset uses its own unauthenticated
  `/auth/reset-password` route, since no session exists yet at that point.

- **`install.sh`'s curl one-liner fetches from `main`, not a release tag.**
  Fine while there are no releases. Once there are, point `RAW_BASE` and
  the README one-liner at a tag so the install is reproducible.

- **No message queue.** Every device interaction is a plain synchronous
  HTTP request.
