# DHCP setup

Drawbridge doesn't run or require a DHCP server. Keep using the one you
already have. A device only needs two things from DHCP:

- an address that can reach the Drawbridge host, and
- **Option 67** (boot file name) set to `http://<drawbridge-host>:8080/ztp.py`.

Drawbridge serves `/ztp.py` with the URL the device used filled in, so the
address in Option 67 is the only place the Drawbridge address is
configured. If you change the published port, change it in Option 67 too.

Cisco IOS XE devices with no startup config send a DHCP request with
Option 60 (vendor class) starting with `ciscopnp` or `Cisco`. You can use
that to hand Option 67 only to ZTP devices, but it isn't required.

The examples below assume Drawbridge runs on `192.168.100.1`. They're
starting points, not the only valid setups.

## Kea

```json
"option-data": [
  { "name": "boot-file-name", "data": "http://192.168.100.1:8080/ztp.py" }
]
```

## ISC dhcpd

```
option bootfile-name "http://192.168.100.1:8080/ztp.py";
```

## dnsmasq

```
dhcp-option=67,http://192.168.100.1:8080/ztp.py
```

## Cisco IOS / IOS XE DHCP server

```
ip dhcp pool ZTP
 network 192.168.100.0 255.255.255.0
 default-router 192.168.100.1
 option 67 ascii http://192.168.100.1:8080/ztp.py
```

## Windows Server DHCP

Scope Options → **067 Bootfile Name** → `http://192.168.100.1:8080/ztp.py`.

## Syslog

The ZTP script configures the device to send syslog to the Drawbridge host
on UDP port 514 (`SYSLOG_PORT`) while it provisions, then removes that
setting again. Nothing needs configuring on the DHCP side for this, but
UDP 514 must be reachable from the devices.
