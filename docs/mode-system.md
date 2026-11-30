# Mode System & Boot Orchestrator (Phase 2)

Phase 2 adds human-editable YAML modes, the `modes/active` pointer, CLI mode
commands, and a boot orchestrator that builds the selected USB gadget. Phase 3
extends that orchestrator to execute the mode's payloads after the gadget is
applied. See [payload-runtime.md](payload-runtime.md) for payload details.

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
on_finish: switch_to arming
```

### Fields

| Field | Required | Meaning |
|---|---|---|
| `name` | no | Mode name; defaults to the filename stem. |
| `description` | no | Human-readable description. |
| `usb` | yes | Gadget definition; accepts the same keys as a Phase 1 profile. |
| `usb.functions` | yes | List of function names or `{name, ...options}` mappings. |
| `payload` | no | List of payload mappings, or bare strings treated as DuckyScript files. |
| `led` | no | Declarative LED state (recorded, not driven in Phase 2). |
| `on_finish` | no | `none`, `switch_to <mode>`, `reboot`, or `poweroff`. |

The configfs gadget is always named `platypus`, regardless of mode name. This
guarantees that switching modes tears down and rebuilds one stable gadget
instead of leaving stale gadget directories behind.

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

## Active Mode

`/opt/platypus/modes/active` contains a single mode name, for example:

```text
arming
```

Set it with:

```bash
sudo platypus mode set attack
```

`mode set` resolves and parses the mode before writing the pointer, so a typo
cannot leave the device configured to boot into a missing mode. You can also
edit `modes/active` by hand when the SD card is mounted from another machine.

## CLI

```bash
platypus mode list                 # list modes; '*' marks the active one
platypus mode active               # print the active mode name
platypus mode show attack          # parse and print a mode definition
sudo platypus mode set arming      # validate and select the boot mode
sudo platypus mode apply hid_ecm   # apply a mode's gadget immediately
sudo platypus boot                 # orchestrator entry point used by systemd
```

`modes/active` is the mode selected for the **next boot**. The mode currently
applied to the USB gadget is recorded separately in `state/applied_mode` and
shown as **Applied mode** in `platypus status` and the web UI. `mode apply`
changes only the applied gadget; `mode set` and the web UI's **Set next boot**
control change only the next-boot pointer. The Modes tab also offers **Apply
now** (rebuild the gadget immediately) and **Reboot now**.

All mode commands accept `--root /path/to/install` for development and tests.
The installed wrapper defaults to `/opt/platypus` and changes directory there
before importing, avoiding a `~/platypus` source checkout shadowing the
installed package.

## Boot Behaviour

`platypus boot`:

1. Reads `modes/active`.
2. Loads and validates that mode.
3. Tears down and rebuilds the `platypus` gadget via the Phase 1 engine.
4. Runs each payload in order and reports per-payload results. A payload staged
   with `platypus payload stage` is appended after the mode's own payloads and
   cleared after it succeeds. Use `platypus boot --no-payloads` to apply the
   gadget without executing payloads.
5. Applies `on_finish`:
   - `switch_to <mode>` updates `modes/active` after the gadget is applied.
   - `reboot` / `poweroff` are recorded but **not** executed automatically.
   - unknown values are reported without changing state.

`install.sh` installs and enables `platypus-mode.service`, a oneshot unit that
runs `platypus boot` after local filesystems (including the configfs mount) are
ready and before Bluetooth starts.

## Example Modes

| Mode | USB functions | Notes |
|---|---|---|
| `arming` | mass storage | Safe default; backed by `state/arming.img`. |
| `storage_only` | mass storage | Phase 1 profile mirrored as a mode. |
| `hid_ecm` | HID + ECM | Composite keyboard and network. |
| `attack` | HID + ECM | Runs one example DuckyScript file; switches back to `arming` via `on_finish`. |
| `loot_demo` | HID | Safe Python + Bash loot payloads, no HID keystrokes. |

## Testing

The mode loader, active pointer, orchestrator transitions, and CLI commands are
covered by unit tests using an in-memory configfs adapter (176 tests after Phase 5). The Phase 4 web UI can activate a mode for the next boot, apply a mode to the current gadget, or reboot the Pi from `/modes`; it also stages payloads for the next boot from `/payloads`.

Hardware validation on the Pi Zero W v1.1 (kernel 6.18) confirmed:

```text
platypus mode list                 -> 9 modes discovered; arming marked active
platypus mode show attack          -> HID + ECM, 1 payload, switch_to arming
sudo platypus mode apply hid_ecm   -> /dev/hidg0 + /sys/class/net/usb0
sudo platypus boot (arming)        -> mass_storage.usb0 via /opt/platypus/state/arming.img
sudo platypus boot (loot_demo)     -> HID gadget + 2 payloads executed
sudo platypus boot --no-payloads   -> attack gadget applied without running DuckyScript
sudo systemctl restart platypus-mode.service -> service active; payloads executed
```

All commands were run from `~` to verify the installed wrapper does not get
shadowed by the `~/platypus` source checkout.
