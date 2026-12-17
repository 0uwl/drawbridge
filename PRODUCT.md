# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Network engineers preparing batches of Cisco IOS XE switches on a staging
bench before they're shipped or installed. They use the web UI on a laptop or
desktop. Their job: decide which software version and config each device should
get, then watch the devices provision themselves and spot the ones that fail.

## Product Purpose

Provisions Cisco IOS XE devices with Classic Zero Touch Provisioning (ZTP) on
a local network. Engineers register devices by serial number, upload images
and configs, assign them, and follow progress. Success is a device that ends
up with the right config without anyone typing on its console.

## Positioning

A small, self-contained tool: one container, one SQLite file, and any DHCP
server that can set Option 67. It isn't an inventory system
(`docs/decisions.md`).

## Operating Context

- Trusted local networks such as a lab or staging bench. Devices aren't
  authenticated and traffic isn't encrypted.
- Provisioning runs unattended. The UI polls for changes while sessions are
  active, and device logs arrive live.
- Areas of the UI: active sessions and registered devices, files, provisioning
  log, device logs, settings, login.

## Capabilities and Constraints

- **Must work without internet access.** Don't load fonts, scripts, styles or
  images from outside; bundle everything with the app.
- Vue 3 single-page app, built to static files and served by Flask
  (`docs/frontend.md`). Currently styled with Tailwind CSS v4 and DaisyUI v5;
  that's the existing setup, not a confirmed constraint.
- Installing software images is currently disabled: an assigned image is
  downloaded, but the device keeps its current version. The UI must not imply
  otherwise.
- v0.4.0 hasn't been tested on a real switch, only with simulated ones.
- Terms: device, serial, session, image, config, desired version, wildcard
  (serial `*`), defaults, provisioning log, device log.

## Brand Commitments

- Name: Drawbridge.
- Existing asset: `frontend/public/favicon.svg`.

## Evidence on Hand

Product facts are in `README.md` and `docs/`. There are no testimonials, usage
numbers or case studies; don't invent any.

## Product Principles

Inferred from the confirmed answers and the docs, open to correction:

1. Make a failed or stuck device easy to find among many that are fine.
2. Optimise for handling batches of devices, not one at a time.
3. Say exactly what happened on the device, including what wasn't done.
4. Stay small and self-contained; everything works on an isolated network.

## Accessibility & Inclusion

No required standard has been set (undecided).
