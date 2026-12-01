# Boot Performance

This page records why a Platypus Pi Zero W took about three minutes to become
usable, what changed, what was measured, and what is still slow. Times come
from `systemd-analyze` on a Pi Zero W with a standard SD card.

## What "usable" means

The Bluetooth PAN and the web UI are how you reach the device, and the USB gadget
should be up before them so the host sees the keyboard or drive. Payloads run
after both, in their own unit.

## Measurements

| Measure | Start | After payload split | After NetworkManager/netplan change |
|---|---|---|---|
| Kernel | 20.1 s | 10.1 s | 10.1 s |
| Userspace total | 2 min 43 s | 2 min 29 s | **43 s** |
| Gadget applied (`platypus-mode`) | runs inside the 12 s payload unit before Bluetooth | 13 s, before Bluetooth | 13 s, before Bluetooth |
| Bluetooth PAN and web UI up | 1 min 27 s | 1 min 06 s | **46 s** |
| Payloads finished (`platypus-payloads`) | inside the mode unit | separate unit, in parallel with the UI | done at about 53 s |
| NetworkManager start | 1 min 33 s | 1 min 40 s | not started at boot |
| `systemctl daemon-reload` | about 17 s | about 17 s | about 7 s |

The "After NetworkManager/netplan change" column is the current state. Times in
the middle column come from the earlier boot.

## Causes found

1. **cloud-init was on the critical path.** `cloud-init-network.service` is part
   of `sysinit.target`, and the rpi-imager image passed `ds=nocloud` on the
   kernel command line. It held the boot for about 20 s.
2. **Payloads blocked Bluetooth.** `platypus-mode.service` ran the boot payloads
   before `bluetooth.service`, so the PAN and UI waited for every DELAY in them.
3. **NetworkManager's netplan integration.** NetworkManager ran `netplan
   generate` at startup. That took about 27 s on this Pi, and netplan reloads
   systemd each time it runs, so every reload cost another 12 to 23 s. The
   generator also runs at boot.
4. **Slow `daemon-reload`.** Every reload runs all the systemd generators.
   `rpi-swap-generator` alone took about 4 s, and the swap it manages is not
   needed on a Platypus device.
5. **Unused firmware features.** The vc4 KMS overlay, camera and display
   auto-detection, and audio were all probed on every boot on a headless device.

## What `install.sh` changes

`install.sh` (run on install and on `--update`) applies these. Each step is
idempotent.

- **cloud-init** is disabled (`/etc/cloud/cloud-init.disabled` and its services),
  and `ds=nocloud` is removed from `cmdline.txt`.
- **netplan** is masked at boot (`/etc/systemd/system-generators/netplan` is a
  symlink to `/dev/null`), and its YAML moves to `/etc/platypus/netplan-backup`.
  The originals are kept there, and `restore-wifi.sh` puts them back.
- **NetworkManager** is disabled at boot (it can still be started on demand).
  `NetworkManager-wait-online` is disabled too. A drop-in marks `wlan0` as
  unmanaged so the Wi-Fi AP can use it.
- **swap generator** `rpi-swap-generator` is masked, which speeds up every
  `daemon-reload`.
- **Bytecode** is precompiled, so the first boot does not compile the package on
  the SD card.
- **Firmware** (`config.txt`): the vc4 KMS overlay and `max_framebuffers` are
  commented out, `dtparam=audio=off`, `camera_auto_detect=0`,
  `display_auto_detect=0`, and `disable_splash=1` is added.

`cmdline.txt` and `config.txt` changes take effect on the next reboot.

The boot is also split into two units:

- `platypus-mode.service` runs `platypus boot --stage gadget` before Bluetooth.
- `platypus-payloads.service` runs `platypus boot --stage payloads` after it, in
  parallel with the PAN and UI. Each payload waits only for its own declared
  [requirements](payload-runtime.md#requirements).

The optional [e-Paper display](e-paper-display.md) starts after the gadget unit
but is not on the critical path. Its first refresh can take a few seconds, and
subsequent refreshes happen only when the status changes, so it does not delay
the PAN or web UI.

## Home Wi-Fi and the Wi-Fi AP

The Pi no longer joins your home Wi-Fi at boot. Platypus manages its own
Bluetooth bridge, and the AP uses `wlan0` through `hostapd`, so NetworkManager
is not needed for either.

- `sudo /opt/platypus/scripts/release-wifi.sh` frees `wlan0` for the AP. It
  disables the `wpa_supplicant` client and tells NetworkManager to leave
  `wlan0` alone. Run it once the Bluetooth PAN works. Any SSH session over Wi-Fi
  drops.
- `sudo /opt/platypus/scripts/restore-wifi.sh` puts the home network back. It
  restores the netplan profile, starts NetworkManager and reconnects `wlan0`.
  Expect about 75 seconds for the connection to return, because NetworkManager
  runs netplan at startup. This was measured on the device.

Keep the PAN as the management path for work over Wi-Fi, and use
`restore-wifi.sh` when you need the internet.

## Still slow, and options

- **Gadget stage, about 13 s.** This is mostly Python and SD card reads. A warm
  import of the orchestrator takes about 2 s, and the same import after
  dropping the page cache takes about 3.6 s. `yaml` alone is about 0.9 s. Options
  are fewer imports on the boot path and a smaller module set for the gadget
  stage.
- **SD root device, about 12 s.** `dev-mmcblk0p2.device` waits for the SD card
  to appear. A faster card, or a Pi Zero 2 W, helps here most.
- **Internet over Bluetooth.** With Wi-Fi released, the only uplink is the PAN.
  Routing the Pi's default route through the laptop (laptop NAT) is planned but
  not built. Until then the `network` capability means any IPv4 interface,
  including the PAN bridge, not internet access.
- **rfkill and DNS.** `systemd-rfkill` takes about 5 s, and the system `dnsmasq`
  unit about 6 s. Neither is on the payload path.

## Measuring

```bash
systemd-analyze                                   # kernel + userspace totals
systemd-analyze blame | head -20                  # slowest units
systemd-analyze critical-chain multi-user.target  # what delayed the target
systemctl show platypus-bluetooth -p ActiveEnterTimestampMonotonic --value
journalctl -b -u platypus-mode -u platypus-payloads -o short-monotonic
time sudo systemctl daemon-reload                 # generator cost
```

Compare `platypus-bluetooth`'s active time with its previous value to see how
soon the PAN and UI are usable.
