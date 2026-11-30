# Boot Performance

This page records why a Platypus Pi Zero W took about three minutes to become
usable, what was changed, what was measured, and what is still slow. Times are
from `systemd-analyze` on a Pi Zero W with a standard-speed SD card.

## What "usable" means

The useful moment is when the Bluetooth PAN and the web UI are up, because that
is how you reach the device. The USB gadget should be up before that, so the
host sees the keyboard or drive. Payloads run after both, in their own unit.

## Measurements

| Measure | Before | After | Notes |
|---|---|---|---|
| Kernel | 20.1 s | 10.1 s | Partly due to the headless `config.txt` changes. |
| Userspace | 2 min 43 s | 2 min 29 s | `systemd-analyze` total. |
| `sysinit.target` reached | about 60 s | about 40 s | cloud-init no longer blocks it. |
| Bluetooth PAN and web UI up (`platypus-bluetooth`) | 1 min 27 s | 1 min 06 s | Payloads no longer delay it. |
| Gadget applied (`platypus-mode`) | 12 s, blocking Bluetooth | about 4 s warm, 13 s after a cold boot | Now separate from payloads. |
| Payloads (`platypus-payloads`) | inside the mode unit | runs after the gadget, in parallel with the UI | The LED-only test payload finished its own work in under 2 s. The unit then waited about 22 s for a systemd reload (see NetworkManager below). |
| NetworkManager | 1 min 33 s | 1 min 40 s | Unchanged in effect; see below. |

The `netplan` permission warnings are gone, so NetworkManager no longer retries
`netplan generate` in a loop.

## Causes found

1. **cloud-init was on the critical path.** `cloud-init-network.service` is part
   of `sysinit.target`, and the rpi-imager image passed `ds=nocloud` on the
   kernel command line. On this image it held the whole boot for about 20 s.
2. **Payloads blocked Bluetooth.** `platypus-mode.service` ran the boot payloads
   before `bluetooth.service`, so the PAN and UI waited for every DELAY in them.
3. **NetworkManager retried `netplan generate` for over a minute.** The file
   `/lib/netplan/00-network-manager-all.yaml` was readable by other users, and
   netplan refused to run until its mode was 0600.
4. **Unused firmware features.** The vc4 KMS overlay, camera and display
   auto-detection, and audio were all probed on every boot on a headless device.

## What `install.sh` changes

`install.sh` (run on install and on `--update`) applies these, each idempotently:

- Disables the cloud-init services and writes `/etc/cloud/cloud-init.disabled`.
- Removes `ds=nocloud` from `cmdline.txt`.
- Sets `/lib/netplan/*.yaml` and `/etc/netplan/*.yaml` to 0600.
- In `config.txt`: comments out `dtoverlay=vc4-kms-v3d` and `max_framebuffers`,
  sets `dtparam=audio=off`, `camera_auto_detect=0`, `display_auto_detect=0`, and
  adds `disable_splash=1`.

`cmdline.txt` and `config.txt` changes take effect on the next reboot. To undo the
display changes, remove the `#` on the commented lines and restore the old values.

It also splits the boot into two units:

- `platypus-mode.service` runs `platypus boot --stage gadget` before Bluetooth.
- `platypus-payloads.service` runs `platypus boot --stage payloads` after it, in
  parallel with the PAN and UI. Each payload waits only for its own declared
  [requirements](payload-runtime.md#requirements).

## Still slow, and options

- **NetworkManager (about 1 min 40 s).** NetworkManager's netplan integration runs
  `netplan generate` at startup, which takes about 27 s on this Pi. The journal
  also shows systemd reloading `NetworkManager.service` on its own, each reload
  taking 12 to 23 s, and some of those reloads happen after boot. That is the
  likely cause of the slow `systemctl` commands on the device. Wi-Fi
  auto-activation follows the netplan step. `NetworkManager-wait-online` then delays
  `network-online.target`, which `dnsmasq.service` waits for. Platypus does not
  need either to reach the PAN, so this does not delay the UI. Options:
  - Keep netplan but reduce what it parses, which is a change to rpi-imager's
    network setup.
  - Switch NetworkManager off netplan. That would affect the Wi-Fi profile on the
    device, so it needs a test on hardware first.
  - Disable `NetworkManager-wait-online` and make `dnsmasq` start without it.
- **Cold SD reads.** After a reboot the Python venv is read from the SD card
  again, so the first `platypus boot` takes about 13 s instead of about 4 s. A
  faster card helps most here. Trimming imports on the boot path (the CLI imports
  the bluetooth, gadget and web modules, and PyYAML costs about 1 s) would help
  too.
- **rpi-resize-swap-file (about 18 s).** It is not on the critical path. It can be
  masked if swap is not needed, but that trades memory headroom for boot time.
- **Pi Zero 2 W.** It has a quad-core CPU and the same SD interface. Expect large
  gains on the Python and NetworkManager steps.

## Measuring

```bash
systemd-analyze                                   # kernel + userspace totals
systemd-analyze blame | head -20                  # slowest units
systemd-analyze critical-chain multi-user.target  # what delayed the target
systemctl show platypus-bluetooth -p ActiveEnterTimestampMonotonic --value
journalctl -b -u platypus-mode -u platypus-payloads -o short-monotonic
```

Compare `platypus-bluetooth`'s active time with its previous value to see how
soon the PAN and UI are usable.
