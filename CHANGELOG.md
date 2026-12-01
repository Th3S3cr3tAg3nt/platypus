# Changelog

All notable changes to Platypus are documented in this file. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The project
has not published a numbered release yet, so all work is tracked under
`Unreleased`.

---

## [Unreleased]

### Added — Optional e-Paper status display

- A Waveshare 2.13 inch V2 e-Paper HAT can show the device state at a glance:
  a large `ARMED` banner when a payload is staged, the staged payload name, the
  next-boot mode and the current USB mode. Without a staged payload it shows
  `PLATYPUS  NOT ARMED`.
- `install.sh --display` enables SPI, installs the small set of Python display
  dependencies, enables `platypus-display.service` and turns the feature on in
  `config/config.yaml`. It is off by default and is not on the boot critical
  path. The Waveshare driver is vendored, unmodified, in
  `platypus/display/waveshare` so no network download is needed at runtime.
- New commands: `platypus display preview` (writes a PNG with no hardware),
  `platypus display show` (one forced refresh) and `platypus display run` (the
  service loop). The service polls every `display.interval` seconds, redraws
  only when the status changes and backs off after failures. See
  `docs/e-paper-display.md`.

### Changed — Stealth default and staged/current terminology

- A fresh install now stages the new empty `stealth` mode, whose
  `usb.functions: []` detaches the USB gadget entirely so the Pi presents no
  USB device by default. Applying a no-function mode tears the gadget down
  instead of failing.
- Mode selection no longer switches back automatically. The staged choice is
  persisted in `modes/staged` (with `modes/active` read as a legacy fallback)
  and survives reboots until it is explicitly changed. The shipped
  `attack.yaml` example no longer uses `on_finish: switch_to arming`.
- Terminology now matches what each value means: **staged** is the mode for the
  next boot, **current** is the gadget attached right now. The Modes tab shows
  both boxes, with **Apply now** and **Reboot now** moved into the Staged box,
  and the dashboard adds a Staged box with the next-boot mode and queued
  payload.
- The current gadget mode is recorded in `state/current_mode`
  (`state/applied_mode` remains a read fallback). `platypus status` prints the
  staged mode, staged payload and current mode with the exact files to inspect
  or edit on the SD card. New CLI helpers: `mode staged`, `mode current`,
  `mode stage` (alias `mode set`) and `mode reset`; `mode active` remains an
  alias for `mode staged`.
- `install.sh --update` migrates `modes/active` to `modes/staged` once and never
  overwrites an existing staged selection or clears the queued payload.

### Changed — Faster boot and payload requirements

- The USB gadget and the management plane no longer wait for payloads. Boot is
  split into `platypus-mode.service` (`platypus boot --stage gadget`, before
  Bluetooth) and a new `platypus-payloads.service` (`platypus boot --stage
  payloads`) that runs the current mode's payloads and `on_finish` in parallel
  with the PAN and web UI. `platypus boot --no-payloads` is now the same as
  `--stage gadget`.
- Payloads can declare requirements with `requires: [hid, network, ...]` and an
  optional `requires_timeout` in the mode entry, or with a `REM requires: hid` /
  `# requires: network` header line in the file. The orchestrator waits for each
  capability, then reports a payload as failed, naming what is missing, instead
  of running it blind. A blocked staged payload stays staged. Manual `payload
  run` and the web Run button refuse missing requirements at once.
  New commands: `platypus capabilities` and `platypus payload requirements <file>`.
- `install.sh` trims boot work on a headless device: cloud-init is disabled (it
  held up `sysinit.target`), `ds=nocloud` is dropped from `cmdline.txt`,
  netplan is masked at boot and its YAML moved to `/etc/platypus/netplan-backup`,
  NetworkManager and its wait-online unit are no longer started at boot, the
  swap generator is masked (it slowed every `daemon-reload`), the package is
  precompiled, and the vc4/camera/display/audio firmware probing is turned off.
  Userspace boot time went from 2 min 43 s to 43 s, and the PAN and UI are up
  about 46 s after power-on. See `docs/boot-performance.md`.
- New `scripts/release-wifi.sh` frees `wlan0` from the home Wi-Fi client for the
  Wi-Fi AP. `scripts/restore-wifi.sh` gives the home network back (about 75
  seconds to reconnect). Platypus no longer joins home Wi-Fi at boot.
- Fixed: a bare string payload in a mode (for example
  `payloads/python/hello.py`) was forced to type `ducky`. The type is now inferred
  from the extension as documented.

### Added — Management UI controls and payload staging

- The Modes tab shows **Current mode** (the gadget attached right now) and
  **Staged mode** (selected for next boot) side by side, with **Apply now** and
  **Reboot now** actions backed by `POST /api/modes/<path>/apply` and
  `POST /api/system/reboot`.
- One payload can be staged for the next boot from the Payloads tab, from
  `platypus payload stage|staged|unstage`, or by writing
  `state/staged_payload`. The orchestrator appends it to the staged mode's
  payload list and clears it after a successful boot run; failed runs keep it
  for inspection.
- Payload listings now show only real payload extensions (`.txt`, `.duck`,
  `.ducky`, `.py`, `.sh`, `.bash`) and hide dotfiles, so stale `.gitkeep` files
  and Markdown notes no longer appear. Uploads with other extensions are
  rejected.
- Management responses send no-cache headers, and every page polls
  `/api/status` with a grey reconnect overlay, centered pinging spinner and a
  progress bar estimating Bluetooth PAN recovery after a reboot.

### Fixed — HID payloads

- The HID report descriptor is now the canonical 63-byte boot keyboard
  descriptor. It previously declared the modifier byte as *constant*, so the
  host ignored `GUI`, `CTRL`, `ALT` and `SHIFT`. The function also advertises
  boot-interface subclass/protocol `1/1` by default.
- CLI and web status distinguish **Staged mode (next boot)** from
  **Current mode (USB gadget right now)**. `platypus mode apply` and boot record
  the current mode in state, so using `mode apply` no longer looks like the
  wrong mode is staged. The Modes tab and `/api/status` report both values.
- `HidKeyboard` no longer creates a regular file at `/dev/hidg0` when the HID
  gadget is missing. It opens with `O_WRONLY` (never `O_CREAT`), requires a
  character device, and returns an actionable `PayloadError` naming the mode to
  apply. Previously a "successful" run silently wrote keystrokes into a regular
  file and the connected host saw nothing.
- Web run results are now displayed in a visible bordered block instead of easy
  to miss inline text.
- Fixed a browser syntax error on the Payloads, Modes, editor and Loot pages.
  `|tojson` emits double-quoted JSON, which was embedded in double-quoted HTML
  `onclick` attributes and broke the inline handler. Those attributes now use
  single quotes around the handler, so Run/Delete/Activate buttons work again.

### Added — Tidy-up (post-plan)

- A HID rickroll DuckyScript demo (`payloads/ducky/rickroll.txt`) that opens the
  classic video via `GUI r`, `STRING` and `ENTER`. It is syntax-validated in
  tests but explicitly marked unsafe to run against a real host.
- A small append-only activity log (`platypus/log.py`) written by every CLI
  command and by web auth failures, mode/payload/loot changes and payload runs.
  Secret-looking fields are redacted and write failures are ignored. The `/logs`
  page now tails the last 200 entries.

### Changed — Tidy-up (post-plan)

- Removed the now-redundant `.gitkeep` files from `payloads/bash`, `payloads/ducky`
  and `payloads/python`; each directory already contains tracked examples.
- Corrected stale "Phase 4" / "planned" wording in the README, project plan and
  activity-log documentation.

### Added — Phase 4 (complete, hardware-validated)

- Bluetooth PAN (BNEP): the Pi acts as a NAP on the private `br0` bridge
  (`10.42.0.1/24`) with DHCP-only `dnsmasq`, launched and torn down by
  `platypus bluetooth network start|stop`.
- Managed headless `bt-agent` (`-c NoInputNoOutput` with an automatic yes
  responder) started with `platypus bluetooth start`, so paired PAN clients are
  authorized without manual Pi-side trust.
- `platypus bluetooth trust <MAC>` and `platypus bluetooth untrust <MAC>` as
  explicit Pi-side trust/untrust helpers for reconnect issues, reported by
  `platypus bluetooth status`.
- Authenticated FastAPI + Jinja2 management UI bound to the Bluetooth bridge,
  served by Uvicorn and started by `platypus-bluetooth.service`. Pages cover
  status, mode activation for the next boot, mode/payload editing and upload,
  payload validation/run, loot download/delete and logs, with JSON endpoints
  under `/api/`.
- HTTP Basic authentication using a configurable user/PIN from
  `config/config.yaml` and path-traversal protections on file operations.
- CLI surface: `platypus bluetooth status|configure|network|start|stop|web|trust|untrust`,
  with `--root` overrides for development.
- Phase 4 validation on Pi Zero W v1.1 (kernel 6.18): rfkill unblock, adapter
  naming, NAP start/stop, DHCP-only networking, web auth/pages/API, safe payload
  run, loot download, traversal rejection, headless PAN authorization, GUI
  tethering, and a clean service start/stop cycle. Keystroke payloads were
  validated offline, never typed into an attached host.

### Changed — Phase 4

- The installer now enables both `platypus-mode.service` and
  `platypus-bluetooth.service`; boot ordering applies the staged mode's gadget
  before the management plane starts.
- Documentation gained a Phase 4 Bluetooth management guide and updated
  mode/payload validation guidance for safe hardware testing.

### Added — Phase 5 (complete, hardware-validated)

- `platypus update` with `--dry-run`, `--status` and `--module`: parses
  `deps.yaml`, caches checkouts under `third_party/`, pins refs, syncs content
  into the install root and installs `pip: true` modules into the active venv.
  `install.sh` now calls the same code path instead of printing a placeholder.
- `platypus state` with `--prepare`: reports runtime write paths and active
  environment overrides, and creates the volatile directories on demand.
- Centralised runtime path resolution with `PLATYPUS_STATE_DIR`,
  `PLATYPUS_BLUETOOTH_STATE_DIR`, `PLATYPUS_LOOT_DIR`, `PLATYPUS_LOG_FILE`,
  `PLATYPUS_LED_FILE` and `PLATYPUS_ARMING_IMAGE`, so a read-only root can keep
  volatile state on tmpfs.
- Safe example payloads: `led_signal.txt`, `loot_demo.txt`,
  `network_inventory.py`, `system_inventory.sh` and a DuckyScript examples
  README. None of the shipped safe examples types HID keystrokes.
- Contributor guide, PR/release checklists and this changelog.
- Optional Wi-Fi AP fallback management channel following the manual, isolated
  decisions: `platypus wifi status|configure|psk|start|stop` runs a WPA2-PSK
  `hostapd` AP and DHCP-only `dnsmasq` on a separate `br1` (`10.43.0.1/24`) with
  no route or NAT to Bluetooth `br0`. The per-device passphrase is generated
  into `config/config.yaml`, the systemd unit is installed but disabled, and
  web state under `PLATYPUS_WIFI_STATE_DIR` is isolated in `state/wifi/`.
- The web UI now binds to `0.0.0.0` so one Uvicorn process serves both PAN and
  AP clients; `/api/status` reports only `wifi.psk_configured`, never the secret.

### Changed — Phase 5

- The management web UI host default changed from the Bluetooth bridge address
  to `0.0.0.0`; restrict `web.host` if the Pi has an untrusted wired network.

---

*When a release is cut, move the relevant `Unreleased` entries under the agreed
version heading; do not pre-assign version numbers in feature changes.*
