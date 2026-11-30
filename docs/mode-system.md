# Mode System & Boot Orchestrator (Phase 2)

Phase 2 adds human-editable YAML modes, the `modes/staged` pointer, CLI mode
commands, and a boot orchestrator that builds the selected USB gadget. Phase 3
extends that orchestrator to execute the mode's payloads after the gadget is
applied. See [payload-runtime.md](payload-runtime.md) for payload details.

Two terms are used throughout:

- **Staged** – the mode selected for the next boot. It lives in
  `/opt/platypus/modes/staged` and persists across reboots until changed.
- **Current** – the mode whose gadget is attached to the USB port right now. It
  is recorded in `/opt/platypus/state/current_mode` after every apply or boot.

There is no automatic switch-back. Once a mode is staged it stays staged until a
person or payload changes it.

## Mode Files

Modes are discovered recursively under `/opt/platypus/modes` with the suffixes
`.yaml`, `.yml`, and `.conf`. A mode is a single YAML mapping:

```yaml
name: attack
description: Example attack mode – HID keyboard plus ECM network
usb:
  functions:
    - hid
    - ecm
  vid: "0x1d6b"
  pid: "0x0104"
  manufacturer: "Platypus"
  product: "Platypus Attack"
  max_power: 250
payload:
  - type: ducky
    file: payloads/ducky/example.txt
led: blink_amber
on_finish: none
```

### Fields

| Field | Required | Meaning |
|---|---|---|
| `name` | no | Mode name; defaults to the filename stem. |
| `description` | no | Human-readable description. |
| `usb` | yes | Gadget definition; accepts the same keys as a Phase 1 profile. |
| `usb.functions` | yes | List of function names or `{name, ...options}` mappings. An empty list is allowed and means **present no USB device at all**. |
| `payload` | no | List of payload mappings, or bare strings. Bare strings infer the type from the extension (`.py`, `.sh`, otherwise DuckyScript). Mapping entries accept `requires` and `requires_timeout`; see [payload-runtime.md](payload-runtime.md#requirements). |
| `led` | no | Declarative LED state (recorded, not driven in Phase 2). |
| `on_finish` | no | `none`, `switch_to <mode>`, `reboot`, or `poweroff`. |

The configfs gadget is always named `platypus`, regardless of mode name. This
guarantees that switching modes tears down and rebuilds one stable gadget
instead of leaving stale gadget directories behind. A mode with
`usb.functions: []` is the **stealth** default: the orchestrator tears the
gadget down instead of building an empty one, so the Pi looks like nothing was
plugged in.

Mass-storage functions need a backing file relative to the install root, for
example:

```yaml
usb:
  functions:
    - name: mass_storage
      file: state/arming.img
      removable: true
```

`install.sh` creates `/opt/platypus/state/arming.img` (64 MiB) if it is absent.

## Staged and Current Modes

The persistent selection is `/opt/platypus/modes/staged`, a single mode name:

```text
stealth
```

A fresh install starts with `stealth`, which presents no USB gadget. The
selection is written once by the installer and then left alone: the device does
**not** switch back to another mode on its own. Change it with:

```bash
sudo platypus mode stage attack
```

`mode stage` resolves and parses the mode before writing the pointer, so a typo
cannot leave the device configured to boot into a missing mode. You can also
edit `modes/staged` by hand when the SD card is mounted from another machine.

The mode whose gadget is attached right now is recorded in
`/opt/platypus/state/current_mode`. It can differ from the staged mode after
`mode apply` until the next reboot. Both pointers are readable from the CLI:

```bash
platypus mode staged              # staged mode, queued payload and exact file paths
platypus mode current             # mode attached to the USB port right now
```

Legacy installs that still have `modes/active` or `state/applied_mode` continue
to work: those files are read as fallbacks and replaced with the new names the
next time a mode is staged or applied. `install.sh --update` migrates
`modes/active` to `modes/staged` once and never overwrites an existing staged
selection.

## CLI

```bash
platypus mode list                 # list modes; '*' marks the staged one
platypus mode staged               # staged/next-boot mode + queued payload + files
platypus mode current              # current/gadget mode
platypus mode show attack          # parse and print a mode definition
sudo platypus mode stage arming    # validate and stage for the next boot
sudo platypus mode reset           # stage stealth and clear the queued payload
sudo platypus mode apply hid_ecm   # apply a mode's gadget immediately
sudo platypus boot                 # orchestrator entry point used by systemd
```

`mode stage` (alias `mode set`) and the web UI's **Stage for next boot** control
change only the next-boot pointer. `mode apply` changes only the current gadget
and records `state/current_mode`; it never changes the staged mode. The Modes
tab shows both boxes and puts **Apply now** and **Reboot now** in the Staged
box. `platypus status` prints the staged mode, staged payload and current mode
with the file paths to inspect or edit them.

All mode commands accept `--root /path/to/install` for development and tests.
The installed wrapper defaults to `/opt/platypus` and changes directory there
before importing, avoiding a `~/platypus` source checkout shadowing the
installed package.

## Boot Behaviour

Boot is split into two systemd units so the USB device comes up quickly and
payloads never hold up the Bluetooth PAN or the web UI:

| Unit | Command | Ordering |
|---|---|---|
| `platypus-mode.service` | `platypus boot --stage gadget` | Before `bluetooth.service`. Applies the USB gadget only. |
| `platypus-payloads.service` | `platypus boot --stage payloads` | After the gadget. Runs in parallel with the PAN and UI. |
| `platypus-bluetooth.service` | `platypus bluetooth start` | After Bluetooth and the gadget stage. Never waits for payloads. |

`platypus boot` with no `--stage` runs both stages in order, which is what you
want for a manual test. `--no-payloads` is the same as `--stage gadget`.

**Gadget stage** (`--stage gadget`):

1. Reads `modes/staged`. If it is missing or empty, the `stealth` mode is used
   when it exists; otherwise boot fails with a clear "no staged mode" error.
2. Loads and validates that mode.
3. Tears down and rebuilds the `platypus` gadget via the Phase 1 engine. For
   `stealth` (no functions) it simply tears the gadget down.
4. Records the mode in `state/current_mode`.

**Payload stage** (`--stage payloads`):

1. Reads the current mode from `state/current_mode` (falling back to the staged
   mode), so payloads always match the USB device that is actually attached.
2. Runs each payload in order. A payload staged with `platypus payload stage` is
   appended after the mode's own payloads and cleared after it succeeds.
3. Before each payload, waits for its declared [requirements](payload-runtime.md#requirements)
   (for example `hid`). If a requirement is still missing when its
   `requires_timeout` expires, the payload is reported as failed with the
   missing capability named, and it is **not** run. A blocked staged payload stays
   staged for the next boot.
4. Applies `on_finish`:
   - `switch_to <mode>` updates `modes/staged`.
   - `reboot` / `poweroff` are recorded but **not** executed automatically.
   - unknown values are reported without changing state.

Because `on_finish` belongs to the payload stage, `--stage gadget` never changes
the staged mode.

The shipped modes use `on_finish: none`, so nothing switches back by default.

`install.sh` installs and enables both units, plus the boot tuning described in
[boot-performance.md](boot-performance.md).

## Example Modes

| Mode | USB functions | Notes |
|---|---|---|
| `stealth` | none | Installer default. No USB device at all. |
| `arming` | mass storage | Presents a USB drive backed by `state/arming.img`. |
| `storage_only` | mass storage | Phase 1 profile mirrored as a mode. |
| `hid_ecm` | HID + ECM | Composite keyboard and network. |
| `attack` | HID + ECM | Runs one example DuckyScript file; stays staged afterwards. |
| `loot_demo` | HID | Safe Python + Bash loot payloads, no HID keystrokes. |

## Testing

The mode loader, staged pointer, current-mode recording, no-gadget stealth
behavior, orchestrator transitions, and CLI commands are covered by unit tests
using an in-memory configfs adapter. The Phase 4 web UI can stage a mode for the
next boot, apply a mode to the current gadget, or reboot the Pi from `/modes`;
it also stages payloads for the next boot from `/payloads` and shows the staged
mode, queued payload and current mode on the dashboard.

Hardware validation on the Pi Zero W v1.1 (kernel 6.18) confirmed:

```text
platypus mode list                 -> modes discovered; stealth marked staged
platypus mode staged               -> stealth (default), no queued payload
platypus mode show attack          -> HID + ECM, 1 payload, on_finish none
sudo platypus mode apply hid_ecm   -> /dev/hidg0 + /sys/class/net/usb0
sudo platypus boot (arming)        -> mass_storage.usb0 via /opt/platypus/state/arming.img
sudo platypus boot (stealth)       -> no gadget; USB detached
sudo platypus boot (loot_demo)     -> HID gadget + 2 payloads executed
sudo platypus boot --no-payloads   -> attack gadget applied without running DuckyScript
sudo systemctl restart platypus-mode.service -> service active; payloads executed
```

All commands were run from `~` to verify the installed wrapper does not get
shadowed by the `~/platypus` source checkout.
