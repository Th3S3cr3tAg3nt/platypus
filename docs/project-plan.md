# Platypus – Project Plan

**Codename**: Platypus  
**Target hardware**: Raspberry Pi Zero / Zero W / Zero 2 W  
**Inspiration**: Hak5 Bash Bunny + PoisonTap-style USB gadget attacks  
**Primary language**: Python 3  
**Management channel**: Bluetooth (web UI)  
**GitHub**: https://github.com/Th3S3cr3tAg3nt/platypus (planned)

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
Orchestrator         →  Reads active mode → configures gadgets → runs payloads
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
> Status: complete and hardware-validated. YAML mode loading and validation, the `modes/active` pointer, `platypus mode` CLI commands, and a boot-time orchestrator are implemented in `platypus/modes` and `platypus/orchestrator.py`. The installer now enables `platypus-mode.service`, verified with `systemctl start` on Pi Zero W v1.1. Payload execution is intentionally deferred to Phase 3; `platypus boot` parses and reports queued payloads. See [mode-system.md](mode-system.md).

- YAML mode schema
- `modes/active` mechanism with validated `mode set`
- Boot-time orchestrator that applies the active mode's gadget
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

---

## 9. Success Criteria (MVP)

- Boot into a chosen mode and present the correct USB functions.
- Run a simple DuckyScript payload that types text.
- Switch modes via a file change + reboot.
- Connect over Bluetooth and open a basic web status page.
- Install cleanly from a fresh Lite image with one script.

---

## 10. License & Community

- Intended license: MIT (or similar permissive).
- Payloads and modes should remain easy for the community to contribute.
- Clear separation between core framework and community content.

---

*This project plan is a living document. Update it as major architectural or process decisions are made.*
