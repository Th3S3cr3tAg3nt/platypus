# Platypus Architecture Framework

A Bash Bunny–style multi-vector USB attack and automation platform built on the Raspberry Pi Zero (preferably Zero W / Zero 2 W).

**Status**: Phases 0–5 complete and verified on Pi Zero W v1.1 (kernel 6.18). See [usb-gadget-engine.md](usb-gadget-engine.md), [mode-system.md](mode-system.md), [payload-runtime.md](payload-runtime.md), [bluetooth-management.md](bluetooth-management.md), [external-modules.md](external-modules.md), [read-only-root.md](read-only-root.md) and [wifi-ap-fallback.md](wifi-ap-fallback.md) for the implemented layers.

---

## 1. Design Goals & Constraints

- Run on a **minimal Raspberry Pi OS Lite** (Bookworm or later) or a hardened derivative (DietPi / custom debootstrap).
- Prefer **Python 3** for orchestration, payload logic, web UI, and DuckyScript interpretation where practical.
- USB gadget mode via Linux `configfs` + `libcomposite` (or a thin Python wrapper around it).
- Modes are first-class, human-editable, and survive reboots.
- Bluetooth is the primary out-of-band management channel (web UI).
- Support DuckyScript payloads (and simple extensions) as first-class citizens.
- Keep the attack surface small: no unnecessary services, read-only root where feasible, payload isolation.

---

## 2. High-Level Layers

```
┌─────────────────────────────────────────────────────────────┐
│  Management Plane (Bluetooth Web UI + CLI)                  │
│  Flask/FastAPI + BLE/BNEP or Bluetooth PAN                  │
├─────────────────────────────────────────────────────────────┤
│  Mode & Payload Orchestrator (Python)                       │
│  Reads mode → configures gadgets → launches payload(s)      │
├─────────────────────────────────────────────────────────────┤
│  USB Gadget Engine                                          │
│  configfs / libcomposite + Python helpers                   │
│  (HID, RNDIS/ECM, Mass Storage, ACM, multi-function)        │
├─────────────────────────────────────────────────────────────┤
│  Payload Runtime                                            │
│  • DuckyScript interpreter (Python)                         │
│  • Native Python / Bash / shell payloads                    │
│  • Extension points (Python modules)                        │
├─────────────────────────────────────────────────────────────┤
│  Base OS + Kernel                                           │
│  Minimal RPi OS Lite + dwc2 + libcomposite + Bluetooth      │
└─────────────────────────────────────────────────────────────┘
```

---

## 3. Base System

### Operating System
- **Primary recommendation**: Raspberry Pi OS Lite (64-bit preferred on Zero 2 W).
- Strip to essentials. Avoid desktop components and unnecessary services.

### Required Kernel Support
- `dwc2`
- `libcomposite`
- Bluetooth stack (`bluetooth`, `bnep`, etc.)

### Boot Behaviour
- The USB gadget is applied by `platypus-mode.service` before Bluetooth starts. Payloads run in `platypus-payloads.service`, in parallel with the PAN and web UI, so a slow payload never delays management access.
- Each payload waits for its declared capabilities (`hid`, `network`, `bluetooth`, ...) before it runs; see [payload-runtime.md](payload-runtime.md#requirements).
- Boot time is tuned by `install.sh`; see [boot-performance.md](boot-performance.md).

### Suggested Filesystem Layout

```
/opt/platypus/
├── bin/                  # CLI tools, gadget helpers
├── lib/                  # Python packages (orchestrator, ducky, gadget)
├── modes/                # Human-editable mode definitions
│   ├── staged            # Mode selected for the next boot (plain text)
│   ├── stealth.yaml      # Default: no USB gadget at all
│   ├── 1.conf
│   ├── 2.conf
│   └── ...
├── payloads/             # Actual payload content
│   ├── ducky/
│   ├── python/
│   └── bash/
├── web/                  # Static assets + templates for management UI
├── state/                # Runtime state, loot, logs (tmpfs or persistent)
│   ├── current_mode      # USB gadget attached right now
│   └── staged_payload    # optional payload to run once after next boot
└── config/               # Global defaults
```

Modes and payloads should live in a location that is easy to mount and edit from another machine (or via the web UI).

---

## 4. Mode System (Core Abstraction)

A **mode** is a simple, hand-editable definition that answers:

- Which USB functions to present (and in what combination).
- Which payload(s) to run and in what order.
- Optional: LED behaviour, network settings, timeouts, extensions.

### Example Mode Definition (YAML)

```yaml
# /opt/platypus/modes/quickcreds.conf
name: QuickCreds
description: RNDIS + HID for credential harvesting
usb:
  functions:
    - rndis
    - hid
  vid: 0x1d6b
  pid: 0x0104
payload:
  - type: ducky
    file: payloads/ducky/quickcreds.txt
  - type: python
    file: payloads/python/responder_helper.py
    args: ["--interface", "usb0"]
on_finish: none                # or switch_to <mode>, reboot, poweroff
led: blink_purple
```

### Mode Lifecycle

1. The **staged** mode is stored in `modes/staged` as a single mode name. A
   fresh install stages `stealth`, whose empty function list means no USB
   gadget is presented. The selection persists until it is explicitly changed.
2. The **current** mode is recorded in `state/current_mode` after every apply or
   boot, so the UI can show what is attached right now.
3. On boot the orchestrator (`platypus boot`):
   - Reads `modes/staged`, falling back to `stealth` when no selection exists.
   - Loads and validates the corresponding YAML/`.conf` mode.
   - Tears down any existing gadget and builds the `platypus` composite gadget
     via configfs, or only tears down for a no-function stealth mode.
   - Records `state/current_mode`.
   - Executes the payload list through the Phase 3 runtime and reports results.
   - Applies `on_finish` (`switch_to` updates the staged pointer; `reboot` and
     `poweroff` are recorded, not executed).
   - Bringing up network interfaces from payload helpers is available via `WAIT_FOR_IP`.
4. Switching modes = write a new name to `modes/staged` + reboot (or
   `platypus mode apply` for a live gadget rebuild).  
   **Reboot is the reliable path** for clean USB re-enumeration.

Modes are intentionally plain text / YAML so they can be edited by hand on any machine.

---

## 5. USB Gadget Engine

- Thin Python library that talks to configfs (`/sys/kernel/config/usb_gadget/`).
- Supports simultaneous functions:
  - **HID** (keyboard / mouse / consumer control) → `/dev/hidgX`
  - **RNDIS** (Windows) + **ECM/NCM** (Linux/macOS)
  - **Mass Storage** (file-backed or block device)
  - **ACM** serial
  - Optional future functions (MIDI, printer, etc.)
- Pre-defined “personalities” (e.g. “ATTACK”, “storage only”, “serial console”) that modes can reference.
- VID/PID, serial number, manufacturer strings are configurable per mode so the device can present different identities.

---

## 6. Payload Runtime

### DuckyScript
- Pure-Python parser and interpreter in `platypus/payloads/ducky.py`.
- Maps standard commands (`STRING`, `DELAY`, `ENTER`, `GUI r`, etc.) to 8-byte HID reports written lazily to `/dev/hidg0`.
- Platypus-specific extensions:
  - `WAIT_FOR_IP`
  - `RUN_PYTHON` / `RUN_BASH`
  - `LED`
  - `SWITCH_MODE`
  - `LOOT`

### Python Payloads
- Run with `sys.executable` from the install root.
- `PLATYPUS_*` environment variables and `PayloadContext` expose mode, gadget, network and loot helpers.

### Bash / Shell Payloads
- Executed via `bash`.
- The same environment variables expose mode info, USB functions, UDC and loot paths.

### Payload Organisation
- Payload files live under `payloads/{ducky,python,bash}/`.
- Loot / results are written to `/opt/platypus/state/loot/<mode>/` for later download by the Phase 4 web UI.

---

## 7. Bluetooth Management Plane

Implemented in `platypus/bluetooth` and `platypus/web`. On boot (or on demand) the device:

1. Brings up `hci0`, sets the stable name `Platypus-XXXX`, and enables page/inquiry scan.
2. Creates bridge `br0` (10.42.0.1/24), registers a BlueZ NAP server via `bt-network`, and starts `dnsmasq` for DHCP on that bridge only (DNS off by default to avoid port 53 conflicts).
3. Runs the FastAPI UI with Uvicorn bound to `0.0.0.0` so the same process also
   serves the optional Wi-Fi AP fallback. Basic auth still applies.

### Web UI Capabilities (Minimum Viable)

- View status: staged mode (next boot) with any queued payload, current USB mode, Bluetooth/PAN state and Wi-Fi AP state.
- Change the staged mode for the next boot (no automatic reboot or gadget teardown). The choice persists until changed.
- Apply a mode to the current USB gadget or reboot the Pi when explicitly confirmed.
- Stage one payload to run automatically after the next boot.
- Upload, edit and delete modes and payloads; DuckyScript and YAML are validated before save.
- Run payloads with visible output/action reporting.
- Browse, download and delete loot; tail `state/platypus.log`.
- HTTP Basic authentication with configurable user/PIN and path allowlists.

**Fallback**: the CLI remains available over serial/SSH; `platypus bluetooth web --host 127.0.0.1` can run the UI locally for validation.

### Activity Log

`platypus/log.py` appends a one-line audit trail to `state/platypus.log` (or
`PLATYPUS_LOG_FILE`): every CLI command with its result, web mode/payload/loot
changes, payload runs and rejected auth attempts. Secret-looking fields
(`psk`, `pin`, `password`, `passphrase`, `secret`, `auth`) are redacted, and
write failures are ignored so a read-only root cannot break a command or
request. The `/logs` page shows the last 200 lines. This is an operator audit
trail, not a replacement for journald service logs.

## 7b. Wi-Fi AP Fallback

Implemented in `platypus/wifi` as an on-demand, isolated management network.
`platypus wifi start` creates `br1` (`10.43.0.1/24`), starts WPA2-PSK
`hostapd` on `wlan0` and a DHCP-only `dnsmasq`, and stops/reverses them with
`platypus wifi stop`. No NAT, DNS or forwarding connects `br1` to `br0`. The
per-device passphrase is generated into `config/config.yaml` and shown by
`platypus wifi status`; the systemd unit is installed but disabled. See
[wifi-ap-fallback.md](wifi-ap-fallback.md).

---

## 8. Boot & Service Flow (systemd)

| Service                    | Responsibility                                      | Notes |
|---------------------------|-----------------------------------------------------|-------|
| `platypus-early.service`   | Load modules, mount payload partition if needed     | Very early |
| `platypus-mode.service`    | Read staged mode, apply the USB gadget (`boot --stage gadget`) | Critical path; before Bluetooth |
| `platypus-payloads.service` | Run current mode's payloads and `on_finish` (`boot --stage payloads`) | Runs in parallel with the PAN/UI; payloads check their requirements first |
| `platypus-bluetooth.service` | Bring up Bluetooth PAN + web UI (`platypus bluetooth start`) | Implemented; never waits for payloads |
| `platypus-wifi.service`      | One-shot Wi-Fi AP fallback (`platypus wifi start`)           | Installed but disabled (manual) |
| `platypus-watchdog` (opt.) | Monitor for mode-switch requests or failed payloads | Optional |

Most conventional network services remain disabled until a mode explicitly enables them.

---

## 9. Security & Operational Considerations

- Root filesystem can be made mostly read-only; only `/opt/platypus/state` and a small config area are writable.
- Clear privilege boundaries for payloads.
- Bluetooth PAN is isolated: `dnsmasq` binds only to `br0` and no NAT/default route is installed. The web UI binds to `0.0.0.0` so the optional AP can reach it; protect it with Basic auth and restrict `web.host` on untrusted networks.
- The Wi-Fi AP is isolated on `br1` (`10.43.0.1/24`) with its own DHCP-only `dnsmasq` and WPA2-PSK client isolation; there is no route or NAT between `br1` and `br0`.
- An empty “stealth” default that presents no USB device, plus an “arming” mode that presents ordinary mass storage containing documentation and the mode editor.
- All mode and payload files remain plain text so they can be edited by mounting the SD card or via the web UI.

---

## 10. Extension Points

- Python plugin API for new USB functions or payload types.
- LED / status abstraction (GPIO or WS2812 on supported boards).
- Simple physical “switch” emulation via a GPIO button **or** via the web UI (write the new staged mode + reboot).
- Future possibilities: Cloud C2-style callbacks, additional management transports, etc. The Wi-Fi AP fallback is implemented (see [wifi-ap-fallback.md](wifi-ap-fallback.md)).

---

## 11. Key Design Decisions Summary

| Concern              | Choice                                      | Rationale                                      |
|----------------------|---------------------------------------------|------------------------------------------------|
| OS                   | Minimal Raspberry Pi OS Lite                | Familiar, solid gadget & Bluetooth support     |
| Language             | Python 3 core + DuckyScript interpreter     | Rapid development, easy payload authoring      |
| Mode storage         | Plain text / YAML files                     | Fully human-editable, no database required     |
| Mode switching       | Write `active` + reboot                     | Cleanest USB re-enumeration                    |
| Management           | Bluetooth PAN + web UI; optional Wi-Fi AP   | No cable needed; AP is an isolated manual fallback |
| USB                  | configfs + Python helpers                   | Full control, multi-function composites        |
| Payloads             | DuckyScript + Python + shell                | Maximum compatibility with existing ecosystem  |

---

## 12. Relationship to Existing Tools

| Feature                        | Bash Bunny          | PoisonTap              | Platypus (this design)          |
|--------------------------------|---------------------|------------------------|--------------------------------|
| Multi-function USB gadget      | Yes                 | Ethernet only          | Yes (configurable)             |
| Mode / switch system           | Hardware switch     | N/A                    | File-based + reboot            |
| DuckyScript                    | Native              | No                     | First-class Python interpreter |
| Management interface           | None (payload only) | None                   | Bluetooth web UI + optional AP |
| Base hardware                  | Custom              | Pi Zero                | Pi Zero / Zero W / Zero 2 W    |
| Human-editable configs         | Limited             | N/A                    | Primary design goal            |

---

*This document describes the architecture only. No implementation, code, or concrete payloads are included.*
