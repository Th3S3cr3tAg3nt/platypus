# Platypus

**Multi-vector USB attack & automation platform for the Raspberry Pi Zero**

Platypus brings Bash Bunny-style capabilities to the Raspberry Pi Zero family. It uses USB gadget mode to present multiple device functions (HID, Ethernet, mass storage, serial, etc.), supports DuckyScript and Python/Bash payloads, remembers modes across reboots, and exposes a web management interface over Bluetooth.

> **Status**: Phase 5 complete – external update flow, runtime-state controls and an isolated on-demand Wi-Fi AP. Phase 6 in progress – stealth default with staged/current modes, payload requirements, an optional e-Paper `ARMED` display, and a boot that reaches the Bluetooth PAN and web UI in about 46 s on Pi Zero W v1.1 (kernel 6.18). See [the project plan](docs/project-plan.md) and its handoff section to pick up.<br>
> **Hardware**: Raspberry Pi Zero / Zero W / Zero 2 W<br>
> **Base OS**: 32-bit Raspberry Pi OS Lite (required for Pi Zero W v1.1)

## Quick Start

```bash
# On a fresh Raspberry Pi OS Lite install
sudo apt update
sudo apt install -y git
git clone https://github.com/Th3S3cr3tAg3nt/platypus.git
cd platypus
sudo ./install.sh
sudo reboot
```

Rebooting is required before the USB device controller (`/sys/class/udc`) appears.

After reboot:

```bash
sudo platypus gadget check
platypus gadget list
sudo platypus gadget apply hid_only
sudo platypus gadget teardown
```

`gadget check` verifies the UDC, configfs mount, kernel modules, and firmware overlay settings before you try to apply a profile. All gadget profiles can be dry-run off-device with `platypus gadget plan <profile>`.

Phase 2 adds persistent modes and Phase 3 executes their payloads. After the first reboot, `platypus-mode.service` applies the **staged** (next-boot) USB gadget, and `platypus-payloads.service` runs its payloads in parallel with the Bluetooth PAN and web UI. Payloads declare what they need (for example `REM requires: hid`) and wait for it before running. A fresh install stages the empty `stealth` mode, so the Pi presents no USB device until you choose another mode; the selection then persists until you change it:

```bash
platypus mode list
platypus mode staged               # staged mode + queued payload + file paths
sudo platypus mode stage arming    # select for the next boot (persists)
sudo platypus boot                 # gadget + payloads (both stages, manual run)
sudo platypus boot --stage gadget  # USB gadget only (what boot runs first)
platypus capabilities              # which hardware capabilities payloads can use now
platypus payload validate payloads/ducky/example.txt
platypus payload run payloads/python/hello.py
platypus payload stage payloads/ducky/rickroll.txt  # run once after next boot
platypus payload staged                             # show the staged payload
platypus payload unstage                            # clear it
```

See [Mode System](docs/mode-system.md) for the YAML schema and [Payload Runtime](docs/payload-runtime.md) for DuckyScript, runners, environment variables, loot paths, next-boot payload staging and payload requirements. [Boot Performance](docs/boot-performance.md) explains what `install.sh` trims from a Pi Zero's boot and how to measure it.

Phase 4 adds a Bluetooth PAN and an authenticated management UI on `http://10.42.0.1:8080/`:

```bash
platypus bluetooth status
sudo systemctl start platypus-bluetooth.service
# Pair with Platypus-XXXX from a laptop and join its Bluetooth network
# Auth agent: running means paired clients are authorized without manual Pi-side trust
sudo platypus bluetooth trust AA:BB:CC:DD:EE:FF  # optional fallback for reconnect issues
```

The UI shows device status, side-by-side **Current mode** and **Staged mode**
boxes (with **Apply now** and **Reboot now** in the Staged box), stages a mode
for the next boot, edits modes/payloads, runs payloads, stages one payload for
the next boot, and downloads loot. The status page also shows the staged mode
and queued payload so the next boot is obvious before it happens. Live status is not cached, and pages
show a reconnect overlay with an estimated Bluetooth PAN recovery bar when the
Pi reboots. Change the default PIN in `config/config.yaml` before deployment.
Start/stop of `platypus-bluetooth.service`, PAN bring-up/teardown, headless
service authorization, auth, pages and API were verified on Pi Zero W v1.1
(kernel 6.18). See [Bluetooth Management](docs/bluetooth-management.md).

Phase 5 adds repeatable module updates and explicit runtime write paths:

```bash
platypus update --dry-run          # review deps.yaml plan without network access
sudo platypus update               # fetch pinned modules and install enabled pip packages
platypus state                     # show state/loot/log/PID locations and env overrides
```

An optional, isolated Wi-Fi AP gives a second way to reach the same UI when
Bluetooth PAN is unavailable. It is manual and disabled by default:

```bash
sudo platypus wifi configure         # generate the per-device WPA2 passphrase
sudo platypus wifi status            # show SSID, bridge state and passphrase
sudo platypus wifi start             # br1 10.43.0.1/24 + hostapd + DHCP
sudo platypus wifi stop              # tear it all down
```

The AP is on its own subnet with no route to Bluetooth `br0`. One web process
binds to `0.0.0.0`, so `http://10.42.0.1:8080/` (PAN) and
`http://10.43.0.1:8080/` (AP) serve the same UI. Change the default web PIN
before deployment and do not expose the Pi to an untrusted wired network.

An optional Waveshare 2.13 inch V2 e-Paper HAT shows **ARMED** when a payload
is staged, plus the payload, next-boot mode and current USB mode. It is off by
default and never blocks the PAN or web UI:

```bash
sudo ./install.sh --display     # enable SPI, install packages and the service
sudo reboot
platypus display preview        # check the screen image without hardware
sudo platypus display show      # force one panel refresh
```

See [e-Paper Display](docs/e-paper-display.md) for configuration and
troubleshooting.

See [External Modules](docs/external-modules.md),
[Read-Only Root](docs/read-only-root.md),
[Wi-Fi AP Fallback](docs/wifi-ap-fallback.md) and
[Contributing](docs/contributing.md).

## Documentation

- [Project Plan](docs/project-plan.md)
- [Architecture](docs/architecture.md)
- [USB Gadget Engine](docs/usb-gadget-engine.md)
- [Mode System](docs/mode-system.md)
- [Payload Runtime](docs/payload-runtime.md)
- [Bluetooth Management](docs/bluetooth-management.md)
- [Wi-Fi AP Fallback](docs/wifi-ap-fallback.md)
- [e-Paper Display](docs/e-paper-display.md)
- [External Modules](docs/external-modules.md)
- [Read-Only Root](docs/read-only-root.md)
- [Contributing](docs/contributing.md)
- [Changelog](CHANGELOG.md)

## Project Layout

```
platypus/               # Python package
modes/                  # Human-editable mode definitions
payloads/               # DuckyScript, Python, and Bash payloads
systemd/                # Service units
docs/                   # Documentation
install.sh              # Bootstrap & update script
deps.yaml               # External GitHub module declarations
```

## Development Phases

See the [Project Plan](docs/project-plan.md) for the full roadmap.

## License

MIT

## Author

Th3S3cr3tAg3nt
