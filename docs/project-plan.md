# Platypus – Project Plan

**Codename**: Platypus  
**Target hardware**: Raspberry Pi Zero / Zero W / Zero 2 W  
**Inspiration**: Hak5 Bash Bunny + PoisonTap-style USB gadget attacks  
**Primary language**: Python 3  
**Management channel**: Bluetooth (web UI)  
**GitHub**: https://github.com/Th3S3cr3tAg3nt/platypus

---

## 1. Vision

Platypus is a multi-vector USB attack and automation platform that runs on a Raspberry Pi Zero. It aims to provide Bash Bunny-like functionality (multi-function USB gadget + payload system + mode switching) while adding:

- Human-editable mode definitions
- Persistent mode memory across reboots
- Bluetooth-based web management interface
- First-class DuckyScript support
- Easy extensibility via Python and external GitHub modules

The device should be able to present itself as different combinations of USB devices (HID keyboard, Ethernet, mass storage, serial, etc.), run payloads, and be managed without requiring a direct network cable or Wi-Fi AP in the basic configuration.

---

## 2. Core Design Principles

- **Python-first** where it adds value (orchestration, web UI, DuckyScript interpreter, gadget helpers).
- **Modes are data, not code** – plain YAML/text files that a human can edit by mounting the SD card or via the web UI.
- **Reboot-to-switch** is the reliable way to change USB personality.
- **Minimal base OS** – Raspberry Pi OS Lite (or equivalent).
- **Declarative external dependencies** – pull useful libraries/payload collections from GitHub at install or update time.
- **Reproducible installs** – a single `install.sh` should take a fresh Lite image to a working Platypus.

---

## 3. High-Level Architecture (Summary)

```
Management Plane     →  Bluetooth PAN + FastAPI/Flask web UI
Orchestrator         →  Reads staged mode → configures gadgets → runs payloads
USB Gadget Engine    →  configfs / libcomposite wrappers (Python)
Payload Runtime      →  DuckyScript interpreter + Python + Bash runners
Base                 →  Minimal Raspberry Pi OS Lite + dwc2 + Bluetooth
```

Full architecture details are maintained in `docs/architecture.md` (derived from the earlier PiBunny design).

---

## 4. Repository Structure

```
platypus/
├── README.md
├── LICENSE
├── install.sh                 # Bootstrap / install / update script
├── requirements.txt
├── deps.yaml                  # Declarative external GitHub modules
├── config/
│   └── defaults.yaml
├── bin/                       # Small helper scripts
├── platypus/                  # Main Python package
│   ├── __init__.py
│   ├── cli.py
│   ├── orchestrator.py
│   ├── gadget/
│   ├── modes/
│   ├── payloads/
│   ├── ducky/
│   ├── bluetooth/
│   └── web/
├── modes/                     # Human-editable mode definitions
│   ├── active                 # Currently selected mode
│   └── examples/
├── payloads/                  # Payloads (ducky / python / bash)
├── systemd/                   # Unit files
├── docs/
├── third_party/               # Cloned external repos (gitignored or managed)
└── state/                     # Runtime loot, logs (often tmpfs)
```

---

## 5. Development Phases & Roadmap

### Phase 0 – Skeleton & Install
> Status: complete.

- Repository layout
- Basic `install.sh`
- Minimal Python package that can be installed editable
- `platypus --version` / `platypus status` stubs
- Project plan + architecture docs

### Phase 1 – USB Gadget Engine
> Status: complete. Implemented in `platypus/gadget` and verified on Raspberry Pi Zero W v1.1 (32-bit OS Lite, kernel 6.18). All seven built-in profiles apply and tear down cleanly, including the composite `hid_ecm` and `hid_storage` profiles. `sudo platypus gadget check` reports all prerequisites satisfied.

- Python helpers for configfs
- Support for HID, RNDIS/ECM, Mass Storage, ACM
- Reliable composite device creation and teardown
- Test modes that only present one or two functions

### Phase 2 – Mode System & Orchestrator
> Status: complete and hardware-validated. YAML mode loading and validation, the `modes/staged` pointer, `platypus mode` CLI commands, and a boot-time orchestrator are implemented in `platypus/modes` and `platypus/orchestrator.py`. The installer now enables `platypus-mode.service`, verified with `systemctl start` on Pi Zero W v1.1. Payload execution is intentionally deferred to Phase 3; `platypus boot` parses and reports queued payloads. See [mode-system.md](mode-system.md).

- YAML mode schema
- `modes/staged` mechanism with validated `mode stage`
- Boot-time orchestrator that applies the staged mode's gadget
- Simple “arming” / “storage” / “attack” example modes
- systemd unit enabled at install time

### Phase 3 – Payload Runtime
> Status: complete and hardware-validated. `platypus/payloads` implements the DuckyScript parser/interpreter, Python and Bash runners, `PayloadContext` helpers (network info, loot paths, LED, mode switch), and per-mode loot collection. `platypus boot` now executes payloads after applying the gadget. See [payload-runtime.md](payload-runtime.md).

- Pure-Python DuckyScript interpreter with standard keys, delays, modifiers and Platypus extensions
- Python and Bash payload runners with environment injection
- Helper library for payloads (network info, loot paths, LED, mode switch)
- Basic loot collection under `state/loot/<mode>/`
- `platypus payload validate` / `payload run` CLI commands

### Phase 4 – Bluetooth Management Plane
> Status: complete and hardware-validated. `platypus/bluetooth` configures the adapter and a `br0` NAP (BlueZ `bt-network` + `dnsmasq`), starts a headless `bt-agent` for paired PAN clients, and `platypus/web` provides an authenticated FastAPI UI bound to the bridge address. See [bluetooth-management.md](bluetooth-management.md).

- Bluetooth PAN (BNEP) via `bt-network --server nap` on `br0` (10.42.0.1/24)
- Headless `bt-agent -c NoInputNoOutput` so paired clients need no manual Pi-side trust
- FastAPI + Jinja2 web UI bound to the Bluetooth bridge, launched by `platypus-bluetooth.service`
- Mode switching for next boot, in-browser mode/payload editor, status and loot download
- HTTP Basic authentication with configurable user/PIN and path-traversal protections
- CLI: `platypus bluetooth status|configure|network|start|stop|web|trust|untrust`

Validation on Pi Zero W v1.1 (kernel 6.18): soft rfkill unblock, adapter naming,
`br0` NAP start/stop, DHCP-only dnsmasq, web auth/pages/API, mode activation,
safe payload run, loot download, traversal rejection, headless PAN authorization
with the laptop untrusted on the Pi, Ubuntu GNOME GUI tethering, and a clean
`platypus-bluetooth.service` start/stop cycle. Details in
[bluetooth-management.md](bluetooth-management.md).

### Phase 5 – Polish & Ecosystem
> Status: complete and hardware-validated. All items below are implemented; the
> Wi-Fi AP follows the manual, isolated, WPA2-PSK decisions recorded in
> [wifi-ap-fallback.md](wifi-ap-fallback.md).

- systemd units (complete from Phases 2 and 4)
- `platypus update` with dry-run/status/module filtering and real `deps.yaml` processing — see [external-modules.md](external-modules.md)
- Runtime path overrides and `platypus state` for read-only-root installs — see [read-only-root.md](read-only-root.md)
- Example payloads that mirror common Bash Bunny use cases with safe LED/LOOT variants
- Documentation and contribution guide — see [contributing.md](contributing.md)
- Optional Wi-Fi AP fallback management channel on isolated `br1`/`10.43.0.1/24`, with per-device WPA2-PSK and a single web process on `0.0.0.0`

### Phase 6 – Fast Boot, Staged Modes & Payload Requirements
> Status: in progress. The items below are committed (`775d68f`, `392be8b`, `def3db4`, `3ebdce2`) and were validated on a Pi Zero W v1.1 (kernel 6.18) between 30 Nov and 1 Dec 2026. Open items are listed in the handoff below.

Done:

- **Staged and current modes.** `modes/staged` is the next-boot selection and `state/current_mode` records the gadget attached right now. Legacy `modes/active` and `state/applied_mode` are read as fallbacks and migrated. Nothing switches back automatically. See [mode-system.md](mode-system.md).
- **Stealth default.** A fresh install stages `stealth`, a mode with `usb.functions: []`. The gadget is torn down, so the Pi presents no USB device.
- **Management UI.** The Modes page has Current and Staged boxes. **Apply now** and **Reboot now** are in the Staged box. The dashboard has a Staged-for-next-boot box showing the queued payload.
- **One-shot staged payload.** `payload stage` queues one payload. A successful boot clears it. A blocked or failed one stays queued for inspection.
- **Split boot.** `platypus-mode.service` runs `boot --stage gadget` before Bluetooth. `platypus-payloads.service` runs `boot --stage payloads` in parallel with the PAN and web UI. See [mode-system.md](mode-system.md#boot-behaviour).
- **Payload requirements.** Payloads declare `requires: [hid, network, ...]` in the mode YAML, or a `REM requires:` / `# requires:` header in the file. Before running, the orchestrator waits up to `requires_timeout` for each capability. A payload that is still blocked is reported as failed, naming the missing capability, and is not run. The capabilities are `usb-gadget`, `hid`, `storage`, `usb-net`, `network`, `bluetooth` and `wifi`. Commands: `platypus capabilities`, `platypus payload requirements <file>`. Manual run and the web Run button refuse missing requirements at once. See [payload-runtime.md](payload-runtime.md#requirements).
- **Bug fix.** Bare string payloads in a mode now infer their type from the extension instead of running as DuckyScript.
- **Boot tuning** in `install.sh`. cloud-init is disabled, `ds=nocloud` is removed, netplan is masked and its YAML moved to `/etc/platypus/netplan-backup`, NetworkManager and its wait-online unit are not started at boot, `rpi-swap-generator` is masked, the package is precompiled, and headless firmware probing is turned off. See [boot-performance.md](boot-performance.md).
- **Home Wi-Fi is optional.** `scripts/release-wifi.sh` frees `wlan0` for the Wi-Fi AP. `scripts/restore-wifi.sh` gives the home network back. See [wifi-ap-fallback.md](wifi-ap-fallback.md).
- **Measured result.** Userspace boot time went from 2 min 43 s to 43 s. The Bluetooth PAN and web UI are up about 46 s after power-on (they took about 1 min 27 s before this phase, because payloads ran first), and the payloads finish about 53 s after power-on.
- **Optional e-Paper status display.** A Waveshare 2.13 inch V2 HAT shows a large `ARMED` banner when a payload is staged, plus the staged payload, next mode and current mode. `install.sh --display` enables SPI, installs the Python packages, enables `platypus-display.service` and sets `display.enabled: true`. It is off by default, polls the same files as the CLI/UI and never blocks the PAN. See [e-paper-display.md](e-paper-display.md). Rendering, config and CLI are unit-tested; real panel validation is still open.

### Handoff – where to pick up

**Read this first in a new session.** The Phase 6 commits through `d8e369e` are pushed. The e-Paper work in this repository has 226 passing tests locally, but has not been validated on the panel yet. The Pi is in the state below.

*Device state at handoff (Pi Zero W, test device):*
- Normally reached over the Bluetooth PAN at `10.42.0.1` (the laptop side gets an address such as `10.42.0.38`). The home Wi-Fi is **released**, so `192.168.0.12` is no longer reachable. The web UI runs on port 8080 with HTTP basic auth.
- After the e-Paper setup reboot, the PAN is **not answering**: BlueZ sees NAP on the Pi but the Pi refuses the PAN connection. The Pi needs local/physical checks (console, HDMI or a USB network) before further remote work. `platypus-bluetooth.service` and the reason it did not register the NAP server should be checked first.
- `dtparam=spi=on` is set in `/boot/firmware/config.txt`, `platypus-display.service` is enabled, `display.enabled: true` is in `/opt/platypus/config/config.yaml`, and the display packages install in `/opt/platypus/venv`. `/dev/spidev0.0` and a real panel refresh have not been verified.
- NetworkManager, its wait-online unit and `wpa_supplicant` are disabled at boot. `wlan0` is unmanaged.
- Staged mode `hid_only`, no staged payload. Current mode `hid_only`. Keep these unless the user asks for a change.
- Credentials are not stored in this repository. Use the account and PIN set on the device, and change the default web PIN in `config/config.yaml` before any real deployment.

*Deploying to the Pi from the laptop:* rsync the repo to `/home/agent/platypus/` (excluding `.git`, `__pycache__`, `state`, `venv`). Then copy it to `/opt/platypus/` with sudo, excluding `state`, `venv`, `modes/staged` and `modes/active`. Restart `platypus-bluetooth.service` for web changes; that drops the PAN for about 20 s. Boot tuning from `install.sh` can be applied by running the `optimise_boot` function alone. A full `install.sh --update` also works but spends about 8 minutes in pip. Reboot to apply `cmdline.txt` and `config.txt` changes.

*Open items, in priority order:*
1. **Recover the Pi's management plane.** The PAN was reachable before the e-Paper setup reboot and is now refused. Check the device locally, confirm `platypus-bluetooth.service` is active and that `bt-network --server nap br0` registered, then verify `/dev/spidev0.0`.
2. **Validate the real panel.** With SPI up, run `sudo platypus display show`, then stage a payload and force a refresh to confirm the `ARMED` banner. Check two refreshes in a row work after `sleep()` closes SPI.
3. **Gadget stage speed (about 13 s).** This runs before Bluetooth and is mostly Python startup and SD card reads. A warm import of the orchestrator takes about 2 s and a cold import about 3.6 s. Build a gadget-only entry point that imports only the gadget and mode code, and consider caching the parsed mode.
4. **Internet over Bluetooth.** With Wi-Fi released, the only uplink is the PAN. Plan: NAT on the laptop, a default route on the Pi via the laptop's PAN address, and DNS through the laptop. Add a `platypus bluetooth uplink` command or script, and an `internet` capability that is separate from `network`. This is needed before updates can run without the home network.
5. **Wi-Fi AP payloads.** Decide the first Wi-Fi payload types and their requirements. Build a preflight into `wifi start` that checks `wpa_supplicant`, NetworkManager and the `wlan0` state, instead of relying on `release-wifi.sh` being run first.
6. **Restoring home Wi-Fi is slow (about 75 s).** NetworkManager runs netplan at startup. If home Wi-Fi returns often, configure `wpa_supplicant` directly and drop netplan.
7. **Fresh-image test.** Most of the installer changes were tested piecemeal on the existing device: the `optimise_boot` function, the units and a `--update` run. A full install from a fresh Raspberry Pi OS Lite image has not been done.
8. **Web UI.** Show the capability state on the dashboard and on the Payloads page, so a blocked payload can be seen before it is run.
9. **Shell scripts have no tests.** `release-wifi.sh`, `restore-wifi.sh` and the installer's `optimise_boot` are only checked by hand on the device. Consider a test harness or a manual checklist.
10. **Zero 2 W and faster storage.** Measure the same boot on a Pi Zero 2 W and an A2 card. The SD card root wait (about 12 s) and the Python start are the main costs left.
11. **Root Markdown mirrors.** `Architecture.md`, `Mode-System.md`, `Payload-Runtime.md`, `Bluetooth-Management.md` and `Boot-Performance.md` are updated for Phase 6, but they are not byte-identical to `platypus/docs/`. `Architecture.md` also has older `/opt/pibunny` references.

*Known limits and caveats:*
- The `network` capability means any non-loopback interface with an IPv4 address. That includes the PAN bridge `br0`, so it does not mean internet access.
- `platypus payload run` on a laptop, with `--root .`, reports `hid` as missing. This is expected because there is no gadget.
- `state/` on the Pi is root-owned, so payload staging needs `sudo`.
- `systemctl daemon-reload` still takes about 7 s on the Pi, because of the remaining generators.
- The `rickroll.txt` demo types into the host through `GUI r`, which does not open a Run dialog on Linux. It is only for a host you own.

---

## 6. External Module Strategy (`deps.yaml`)

External functionality is declared in `deps.yaml`:

```yaml
modules:
  - name: example-ducky-payloads
    repo: https://github.com/hak5/usbrubberducky-payloads.git
    ref: master
    path: payloads/community/ducky
    type: content

  - name: some-gadget-helper
    repo: https://github.com/example/usb-gadget-py.git
    ref: v0.3.1
    pip: true          # install as Python package
```

The install/update script clones or updates to the pinned `ref` and places or installs the content appropriately. This keeps the core Platypus repository focused while allowing the latest community payloads and libraries to be pulled in.

---

## 7. Getting Started (for contributors)

1. Flash 32-bit Raspberry Pi OS Lite to an SD card (required for Pi Zero W v1.1).
2. Boot the Pi Zero, enable SSH, connect to network.
3. Install `git` and clone the repository:
   ```bash
   sudo apt update
   sudo apt install -y git
   git clone https://github.com/Th3S3cr3tAg3nt/platypus.git
   cd platypus
   sudo ./install.sh
   ```
4. Reboot. This is required before `/sys/class/udc` appears.
5. Verify:
   ```bash
   platypus status
   platypus gadget list
   ls /sys/class/udc
   ```
6. Begin implementing the gadget engine and mode loader.

Development of pure-Python components can happen on any machine; gadget and Bluetooth features require real hardware.

---

## 8. Key Decisions Log

| Decision                    | Choice                                      | Reason |
|----------------------------|---------------------------------------------|--------|
| Name                       | Platypus                                    | Unused animal name, hybrid nature fits multi-function gadget |
| Mode switching             | File write + reboot                         | Cleanest USB re-enumeration |
| Config format              | YAML                                        | Human readable & editable |
| Management                 | Bluetooth web UI                            | No extra cable or Wi-Fi required for basic use |
| External code              | Declarative `deps.yaml` + git clone/pip     | Stay current without heavy vendoring |
| Base OS                    | Raspberry Pi OS Lite                        | Best driver & community support for Zero |
| Default mode               | `stealth` (no USB functions)                | Presents nothing to a host until a mode is chosen |
| Mode persistence           | Stays staged until changed; no switch-back  | Predictable device state; easy to inspect and edit on the SD card |
| Staged vs current          | `modes/staged` (next boot) vs `state/current_mode` (attached now) | Clear terms for the UI and CLI |
| Boot split                 | Gadget before Bluetooth; payloads in a separate unit | Payloads must not delay the management plane |
| Payload preconditions      | Declared `requires:` capabilities, waited on before running | Payloads for Wi-Fi and other hardware need a clear failure mode |
| Management path            | Bluetooth PAN first; home Wi-Fi optional    | Wi-Fi is needed for the AP; the PAN works without it |
| Boot networking            | NetworkManager and netplan off at boot      | netplan adds about 25 s per start and reloads systemd each time |
| Status display             | Optional Waveshare 2.13 inch V2, off by default | A visible `ARMED` warning is useful, but not every device has a HAT |
| Display driver             | Two vendored Waveshare files                | Avoid copying the whole external repository onto the SD card |

---

## 9. Success Criteria (MVP)

- Boot into a chosen mode and present the correct USB functions.
- Run a simple DuckyScript payload that types text.
- Switch modes via a file change + reboot.
- Connect over Bluetooth and open a basic web status page.
- Install cleanly from a fresh Lite image with one script.
- Boot to the Bluetooth PAN and web UI in about a minute, with payloads starting within seconds of the gadget (measured: about 46 s to the UI on the Pi Zero W).
- Payloads that need missing hardware are refused with a clear message, not run half-way.

---

## 10. License & Community

- Intended license: MIT (or similar permissive).
- Payloads and modes should remain easy for the community to contribute.
- Clear separation between core framework and community content.

---

*This project plan is a living document. Update it as major architectural or process decisions are made.*
