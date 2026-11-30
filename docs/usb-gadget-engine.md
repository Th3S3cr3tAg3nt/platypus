# USB Gadget Engine (Phase 1)

The Phase 1 gadget engine builds composite USB gadgets through Linux `configfs`. It is deliberately independent of the mode loader and payload runtime: Phase 2 calls the same API when booting the staged mode (and tears it down for the empty stealth mode).

## Fresh install

On a fresh Raspberry Pi OS Lite image, `git` is not installed by default. Install it before cloning:

```bash
sudo apt update
sudo apt install -y git
git clone https://github.com/Th3S3cr3tAg3nt/platypus.git
cd platypus
sudo ./install.sh
sudo reboot
```

The reboot is required before the USB device controller appears.

## Hardware prerequisites

This works on a **Raspberry Pi Zero W v1.1** running 32-bit Raspberry Pi OS Lite. That board is ARMv6, so use a 32-bit image; 64-bit images are not supported by the hardware. The Phase 1 core dependencies are just Python 3 and PyYAML, so the core install stays small and avoids extension modules that are painful to build on ARMv6. Phase 4 adds the optional FastAPI/Uvicorn web stack for the Bluetooth management UI.

On the Raspberry Pi:

1. Use Raspberry Pi OS Lite (Bookworm or later).
2. Ensure `/boot/firmware/config.txt` contains this line in the **global section or `[all]`**:

   ```text
   [all]
   dtoverlay=dwc2
   ```

   `install.sh` adds this line automatically. A `dtoverlay=dwc2` line inside `[cm4]`, `[cm5]`, or `[pi5]` does **not** apply to a Pi Zero and will not enable USB device mode.
3. Do **not** use the legacy `g_ether` module in `cmdline.txt`. It conflicts with configfs gadgets. Remove `modules-load=dwc2,g_ether` if present.
4. `configfs` must be mounted at `/sys/kernel/config` and `libcomposite` loaded so `/sys/kernel/config/usb_gadget` exists. `install.sh` adds a `libcomposite` entry to `/etc/modules` and a `configfs` mount to `/etc/fstab`, then mounts it immediately. On an existing install, run:
   ```bash
   sudo modprobe libcomposite
   sudo mount -t configfs none /sys/kernel/config
   ```
5. Reboot after running `install.sh` or changing `config.txt`/`cmdline.txt`. Without this reboot, `platypus gadget list` will report `UDCs: (none detected)`.
6. Run gadget commands as `root` (or with `sudo`) because configfs is root-owned. `platypus status` and `platypus gadget list` are safe to run as a normal user.

Verify everything with the built-in preflight check:

```bash
sudo platypus gadget check
```

This reports each prerequisite separately:

```text
Gadget preflight checks:
  [PASS] USB device controller: 20980000.usb
  [PASS] configfs mounted: /sys/kernel/config
  [PASS] usb_gadget configfs root: /sys/kernel/config/usb_gadget
  [PASS] libcomposite module: loaded
  [PASS] dwc2 module: loaded
  [PASS] dwc2 overlay: enabled in global/[all] section
  [PASS] legacy g_ether: not present
All checks passed – ready to apply a gadget profile.
```

For reference, the same paths can be inspected directly:

```bash
ls /sys/class/udc
# e.g. 20980000.usb
sudo ls /sys/kernel/config/usb_gadget
# e.g. functions  configs  udc
```

## Supported functions

| Mode name | configfs function | Attributes written | Host result |
|---|---|---|---|
| `hid` | `hid.usb0` | `report_desc`, `report_length` (8), optional `protocol`/`subclass` | `/dev/hidg0` boot keyboard |
| `ecm` | `ecm.usb0` | `ifname` pattern (default `usb%d`) | Ethernet over USB for Linux/macOS |
| `rndis` | `rndis.usb0` | `ifname` pattern, OS descriptors (`qw_sign`, `b_vendor_code`, `compatible_id`) | RNDIS networking for Windows |
| `mass_storage` | `mass_storage.usb0` | `lun.0/file`, optional `ro`/`removable`/`cdrom` | USB disk backed by a file |
| `acm` | `acm.usb0` | none | `/dev/ttyGS0` serial console |

Aliases: `keyboard` → `hid`, `ethernet` → `ecm`, `serial` → `acm`, `storage` → `mass_storage`.

Kernel notes:
- `ifname` must be a pattern containing `%d` on kernel 5.12+ (e.g. `usb%d`). Legacy exact names such as `usb0` are converted automatically.
- RNDIS OS descriptors moved to gadget-level `os_desc/` and `interface.rndis/` in newer kernels; older layouts are still supported.
- `lun.0` is created automatically by configfs for `mass_storage.usb0`.

## Hardware validation

Verified on Raspberry Pi Zero W v1.1, 32-bit Raspberry Pi OS Lite, kernel 6.18. All built-in profiles apply and tear down cleanly:

```text
acm_only      -> /dev/ttyGS0
storage_only  -> file-backed disk
ecm_only      -> /sys/class/net/usb0
rndis_only    -> /sys/class/net/usb0
hid_ecm       -> /dev/hidg0 + /sys/class/net/usb0
hid_storage   -> /dev/hidg0 + disk
hid_only      -> /dev/hidg0
```

By default `ecm` and `rndis` cannot be combined in one gadget. Pass `--allow-multiple-network` only if you have a specific reason.

## Built-in profiles

```bash
platypus gadget list
```

| Profile | Functions |
|---|---|
| `hid_only` | HID keyboard |
| `ecm_only` | ECM network |
| `rndis_only` | RNDIS network |
| `storage_only` | Mass storage |
| `acm_only` | ACM serial |
| `hid_ecm` | HID + ECM composite |
| `hid_storage` | HID + mass storage composite |

## CLI usage

Dry-run on any machine (no root, no hardware required):

```bash
platypus gadget plan hid_only
platypus gadget plan --functions hid,ecm
platypus gadget plan --profile-file modes/examples/hid_ecm.yaml
```

The `plan` command prints the exact configfs operations that would be performed.

Live use on the Pi:

```bash
platypus gadget status
sudo platypus gadget apply hid_only
sudo platypus gadget apply --profile-file modes/examples/hid_ecm.yaml
sudo platypus gadget apply --functions hid --vid 0x1d6b --pid 0x0104
sudo platypus gadget teardown
```

Override the configfs gadget directory with `--gadget NAME` (default: `platypus`). Using one stable directory means `apply` always tears down the previous gadget before building the new one.

For storage profiles, ensure the backing file exists:

```bash
ls -l /opt/platypus/state/arming.img
```

`install.sh` creates a 64 MiB sparse image if one is missing.

## Profile YAML format

A profile is a mode-shaped YAML file; only the `usb:` section is consumed in Phase 1:

```yaml
name: hid_ecm
description: HID keyboard plus ECM networking
usb:
  functions:
    - hid
    - name: mass_storage
      file: state/arming.img
      removable: true
  vid: "0x1d6b"
  pid: "0x0104"
  manufacturer: "Platypus"
  product: "Platypus HID + Storage"
  max_power: 250
  allow_multiple_network: false
payload: []
```

Relative backing-file paths are resolved against the install root (`/opt/platypus` by default).

Ready-to-copy examples live in `modes/examples/`.

## Python API

```python
from platypus.gadget import GadgetManager, GadgetSpec, FunctionRequest

spec = GadgetSpec(
    functions=[FunctionRequest("hid"), FunctionRequest("ecm")],
    product="My Composite Gadget",
)
manager = GadgetManager()  # root's view of /sys/kernel/config/usb_gadget
status = manager.apply(spec)
print(status.render())
manager.teardown()
```

`GadgetSpec.from_mapping(mode_dict)` accepts the `usb:` block of a full mode definition, so Phase 2 does not need to redefine the schema.

## Testing off-device

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Tests use `MemoryFS`, an in-memory adapter that records operations and can simulate UDC bind failures. No Pi or root access is needed.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `no USB device controller found` | `dtoverlay=dwc2` missing or not rebooted | Add the overlay under `[all]`, reboot, check `/sys/class/udc` |
| `configfs root is unavailable: /sys/kernel/config/usb_gadget` | configfs not mounted or `libcomposite` not loaded | `sudo modprobe libcomposite && sudo mount -t configfs none /sys/kernel/config`; re-run `sudo ./install.sh` to persist across reboots |
| `dtoverlay=dwc2` appears in `config.txt` but no UDC | Overlay is inside a conditional section (e.g. `[cm5]`, `[cm4]`, `[pi5]`) that does not apply to your board | Move/add `dtoverlay=dwc2` under `[all]` and reboot. Note that `[cm5]` lines such as `dtoverlay=dwc2,dr_mode=host` do **not** enable gadget mode on a Pi Zero. |
| `could not bind ... resource busy` | Another gadget owns the UDC | `sudo platypus gadget teardown`, or remove leftover gadget dirs |
| `backing file does not exist` | Storage profile without an image | Create `/opt/platypus/state/arming.img` |
| Host sees nothing after `apply` | USB re-enumeration taking time | Replug or wait a few seconds; check `dmesg` |
| `g_ether` appears in `dmesg` | Legacy module loaded from `cmdline.txt` | Remove it and reboot |

## Scope boundary

Phase 1 does **not** yet:

- load `modes/staged` on boot,
- run payloads,
- start the Bluetooth web UI, or
- enable the systemd service for real.

Those arrive in Phases 2–5. The `platypus boot` command remains an intentional stub.
