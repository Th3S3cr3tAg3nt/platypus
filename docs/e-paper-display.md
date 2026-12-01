# e-Paper Status Display

An optional Waveshare 2.13 inch V2 e-Paper HAT shows the device state at a
glance, so you can see that it is armed before you walk away.

```
  ARMED                      <- black banner when a payload is staged
  Payload  ducky/rickroll.txt
  Next     arming
  Current  hid_only
```

Without a staged payload the screen shows `PLATYPUS  NOT ARMED`, the payload as
`none`, and the current and staged modes. The **Next** mode is what will be
applied at the next boot; **Current** is the USB gadget attached right now.

The display is off by default. It does not sit on the boot critical path:
`platypus-display.service` starts after `platypus-mode.service` and only redraws
when the status changes, so Bluetooth PAN and the web UI are not delayed by an
e-Paper refresh.

## Install

With the HAT seated on the Pi's GPIO header:

```bash
cd /home/agent/platypus        # or wherever you cloned it
sudo ./install.sh --display
sudo reboot
```

`--display` does four things:

1. Enables SPI with `dtparam=spi=on` in `/boot/firmware/config.txt` (or
   `/boot/config.txt` on older images). This takes effect on reboot.
2. Installs `Pillow`, `spidev`, `gpiozero` and `lgpio` into
   `/opt/platypus/venv`.
3. Installs and enables `platypus-display.service`.
4. Sets `display.enabled: true` in `config/config.yaml`.

The existing config is never overwritten. To turn the display off again, set
`display.enabled: false` and stop the service:

```bash
sudo nano /opt/platypus/config/config.yaml      # set display.enabled: false
sudo systemctl disable --now platypus-display.service
```

## Configuration

`config/defaults.yaml` contains:

```yaml
display:
  enabled: false
  model: epd2in13_V2     # the only model with a vendored driver
  interval: 5            # seconds between status checks
```

`interval` is how often the service checks the state files. A check is cheap;
the panel itself is only refreshed when the current mode, staged mode or staged
payload changes. On failure the service backs off up to one minute so a loose
HAT does not flood the journal.

Only `epd2in13_V2` is supported. Its driver is vendored, unmodified, in
`platypus/display/waveshare` from the Waveshare `e-Paper` repository (MIT
licence, in each file's header). No network download is needed at runtime.

## What the service reads

The display reads the same files that the CLI and web UI use:

| Screen field | Source |
|---|---|
| Current | `state/current_mode` (legacy `state/applied_mode` fallback) |
| Next | `modes/staged` (legacy `modes/active` fallback, otherwise the default mode) |
| Payload | `state/staged_payload` |

You can edit those files on the SD card or change them through the web UI. The
next poll shows the new state.

## Commands

```bash
# Render the current state to a PNG. No SPI, HAT or root needed.
platypus display preview --out /tmp/display.png

# Force one refresh now (needs the HAT and SPI).
sudo platypus display show

# The loop used by the service; normally managed by systemd.
sudo platypus display run

sudo systemctl status platypus-display
sudo journalctl -u platypus-display -f
```

`display preview` is the quickest way to check what the panel will show without
touching hardware. It writes to `state/display-preview.png` by default.

## Troubleshooting

- `error: e-Paper driver unavailable ... Cannot find sysfs_software_spi.so`:
  the Python dependencies or SPI are missing. Run `install.sh --display` and
  reboot, then check `/dev/spidev0.0` exists.
- `panel did not initialise`: check the HAT is seated on the 2 x 20 header and
  that no other process has claimed the SPI bus.
- The screen never changes: check `display.enabled`, the service status and
  whether `state/current_mode`, `modes/staged` and `state/staged_payload` have
  the values you expect.
- The screen is upside down or mirrored: this build is for the 2.13 inch V2
  landscape orientation (250 x 122). Other panels need their own driver and an
  entry in `platypus.display.panel.MODELS`.
