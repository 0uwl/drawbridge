# Decisions and Constraints

One section per decision. Code comments cite these headings by name, so
update the citations when you rename one (`tests/test_docs.py` checks them).

## Simple local tool, not hardened ZTP (December 2026)

Drawbridge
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

## Any DHCP server

Drawbridge needs nothing from DHCP beyond Option 67
pointing at `/ztp.py`. It ships no DHCP config and installs no DHCP
server. `/ztp.py` fills in the Drawbridge URL from the request, so
Option 67 is the only place the address is configured, and changing the
port needs no script edit.

## One container, one gevent worker, one SQLite file

The UI is
compiled to static files and served by the same Flask app as the API, the
device routes and the syslog receiver. A single gevent worker handles the
concurrency Drawbridge needs (many devices downloading at once), and with
one process there's exactly one writer to SQLite and no bootstrap race to
lock against. A second container, a reverse proxy, Postgres or more
workers would each add moving parts for no gain at this scale. See
[database.md](database.md).

## Built-in syslog receiver instead of rsyslog

IOS XE can only send
syslog over UDP/TCP, so Drawbridge needs a listener. A gevent UDP server
inside the Gunicorn worker replaces rsyslog, a FIFO, a poller process and
the s6 supervisor that ran them. See [logging.md](logging.md).

## Syslog is matched by origin-id, not source IP

Syslog lines used to be matched to a session by the sender's IP. A DHCP
address can move to another device while a stale session still holds it,
and that device's lines then kept the stale session alive and changed its
state. The script now sets `logging origin-id string <serial>`, so every
message names its device, and the receiver ignores the source IP. UDP
syslog can be spoofed either way; Drawbridge assumes a trusted network.

## Unregistered serials get the defaults

A registered serial gets its
own version and config. An unknown serial gets the wildcard entry if there
is one, then the defaults from Settings, or a 404 when none are set, in which case the script exits
without changing the device. Registration is configuration ("this switch
gets that image"), not access control.

## Unresponsive devices are detected by silence, not ping

A session's
`last_seen_at` is refreshed by everything the device sends (script calls,
downloads, syslog), and a background greenlet ends sessions silent for
longer than the timeout. That needs no extra traffic, works where ICMP is
blocked, and doesn't depend on unprivileged ping being allowed in a
rootless container. Only the session is ended; the registered device
stays.

## Serial number over MAC

The serial the script reads from `show
version` is the identifier. The MAC is recorded but not used for lookup.

## Drawbridge isn't an inventory system

A `Device` row stays until an
operator deletes it (refused while that device is provisioning). The
`ProvisioningSession` is deleted when `/api/provision-complete` fires, and
a `ProvisioningLog` row (time, image, config) is kept in its place, subject
to the retention window. A session that will never complete times out
after the session timeout (default 60 minutes without contact from the
device) and is logged as `provision_timed_out`, or an operator can cancel
it (`provision_canceled`).

## Log retention is an admin setting, default 30 days, purged lazily

Changeable at runtime in Settings; `indefinite` disables purging. Rows are
purged on the next insert rather than by a scheduled job, so expired rows
can linger on an idle deployment.

## Local accounts only

Usernames and scrypt hashes, admin/operator
roles, single-use claim tokens for new accounts, forced reset for an
initial password that sat in plaintext, per-IP rate limiting on the
password routes. SAML was removed with the rest of the hardened design.

## C9200CX network stack isolation

All device HTTP goes through `copy`, so callbacks accept PUT. The C9200CX Guestshell has no network stack of its own, so the script
writes JSON to flash and runs `copy flash:x http://<drawbridge>/...` via
`cli.execute()`. `copy` to an HTTP URL sends a PUT, often without a
`Content-Type`, so `/api/v1/provision-complete` and `/api/v1/device-logs`
accept PUT and parse the body as JSON regardless. Image and config
downloads on that platform have to use `copy http://... flash:` as well.
What `copy` does on a non-2xx response is unconfirmed without hardware;
the script treats a missing result file as "nothing assigned".

## Facts-first provisioning

Reported, not acted on. Once it has a session, the script
reports its model and version (`PUT /api/v1/provision-request/facts`).
They're shown while the device provisions and go away with the session. A
full two-step flow, where facts pick a different script per platform, is
deferred until per-device provisioning logic has been tested on hardware.

## One script for every device

Per-device script selection was removed:
Option 67 always delivers `/ztp.py`, so an assigned script never ran.
To customise the script, point `ZTP_SCRIPT_PATH` at your own copy.

## Version-based image mapping

Since v0.4.0, allowlist entries name a desired version, not a file. An operator sets `Device.version` (e.g.
`17.09.01`), not an image filename; `/api/v1/provision-request` resolves it
to a `ZTPFile` via a `version` column enforced 1:1 with images at upload
time (`POST /files/images` — two images can't claim the same version;
uploading one that would is a `409 version_conflict` unless the operator
explicitly opts into replacing the mapping). The comparison against what
the device reports is exact string equality on the version string (format below),
not a "minimum version" check — deliberately: this is the exact version
a device should end up at, not a floor, so a device newer than desired is
still pushed to (and can be downgraded to) exactly what's set. **Fail
closed on a dangling mapping:** if `Device.version` is set but its
`ZTPFile` was deleted afterward (`DELETE /files/images/<filename>` warns
before this, requiring `confirm=true` — see [api.md](api.md)),
`/provision-request` denies the request outright rather than silently
proceeding with config only. **One spelling of a version:** the comparison is exact string equality,
so both sides use the form the first line of `show version` prints:
zero-padded `XX.YY.ZZ` plus an optional rebuild letter
(`Cisco IOS XE Software, Version 17.09.04a`). The script's regex only
matches that form, which skips the unpadded `Version 17.9.4a` further down
the output, and image uploads reject anything else (`422 invalid_version`).
Normalising instead (stripping zeros) was rejected: requiring the device's
own spelling is less code and there's nothing to get subtly wrong. Rows
stored before this rule (e.g. `17.9.1`) aren't migrated; re-upload or
re-enter them.

## Wildcard allowlist entry

A `Device` row with serial `*` applies
to every serial without its own row, and takes precedence over the
defaults in Settings. The session and log rows still use the device's real
serial. It overlaps with the defaults: the wildcard is managed in the
Devices view by any operator, the defaults in Settings by an admin, and
the defaults also fill in newly registered devices.

## File routes use `<path:filename>`, not `<string:filename>`

With
`<string:...>`, a request like `/files/images/../../main.py` doesn't match
the file route at all and falls through to the SPA catch-all, which
returns `200` with `index.html`. `<path:...>` sends it to the file
blueprint, whose database lookup always misses for a traversal attempt
(stored names go through `secure_filename()`), so it gets a clean `404`;
`send_from_directory`'s `safe_join` is a second check. Don't change it
back.

## Initial admin password sources aren't treated equally

A systemd
credential skips the forced reset. `ADMIN_PASSWORD` and the generated
password (printed to the container log) don't, because both leave the
plaintext somewhere durable: a unit file, or journald and whatever ships
logs from it. The reset uses its own unauthenticated
`/auth/reset-password` route, since no session exists yet at that point.

## Releases are tags on `main`; there is no `development` branch

Keeping
two long-lived branches in sync caused large merge conflicts and slowed
down small changes. Images are built only from `v*` tags, so merging to
`main` never changes what users run.

## `install.sh` comes from `main` but installs the latest release

It takes
the Quadlet unit from the release's tag, so the unit and the image match.
`DRAWBRIDGE_REF` pins another release tag.

## No message queue

Every device interaction is a plain synchronous
HTTP request.

## Uploads stream straight to `FILES_PATH`

Werkzeug spools each uploaded file to `/tmp` by default, which is a tmpfs
(RAM) in the container, and the handler then copied it to `FILES_PATH`. A
1-2 GB image could fill the tmpfs or the host's memory, and the copy was
one loop of disk I/O with no gevent yield, so every other request and the
syslog receiver stalled until it finished. `files.UploadRequest` makes
Werkzeug write each file part to a `.upload-*` temp file in `FILES_PATH`
and hash it as it arrives. Reading from the socket yields to gevent between
chunks, and the handler only checks the hash and moves the file into place
with `os.rename` on the same filesystem. Replacing an image's version
mapping removes the old file only after the new one is committed.

## Adding many devices uses one request per serial

The Devices page posts
each serial in a pasted list to `POST /api/v1/devices/` in turn, instead of
using a bulk route. One rejected serial then doesn't stop the rest, and no
new API is needed. `POST` overwrites a serial that's already registered, so
the page fetches the list first and skips those. Two operators adding the same
serial at the same moment can still overwrite each other. Add a bulk route if
batches grow to hundreds.
