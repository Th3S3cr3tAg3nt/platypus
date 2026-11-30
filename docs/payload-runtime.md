# Payload Runtime (Phase 3)

Phase 3 executes the payload entries declared in a mode after its USB gadget is
applied. It provides a pure-Python DuckyScript interpreter, Python and Bash
runners, a small helper library, and a predictable loot directory.

## Payload Types

Payload entries in a mode may be strings or mappings:

```yaml
payload:
  - payloads/python/hello.py             # type inferred from .py
  - type: ducky
    file: payloads/ducky/example.txt
  - type: bash
    file: payloads/bash/hello.sh
    args: ["--verbose"]
    env:
      EXTRA: value
    timeout: 120
```

| Type | Aliases | Runner |
|---|---|---|
| `ducky` | `duckyscript`, `.txt`, `.duck` | In-process interpreter writing HID reports |
| `python` | `py`, `.py` | `sys.executable <file> [args...]` |
| `bash` | `shell`, `sh`, `.sh` | `bash <file> [args...]` |

Paths are resolved relative to the install root (`/opt/platypus`) unless they
are absolute. One failing payload does not stop later payloads; failures are
reported in `platypus boot` output and give the command a non-zero exit status.

## Staging a Payload for the Next Boot

One payload can be staged to run automatically after the staged mode's gadget is
applied at boot. The reference is stored in `state/staged_payload` and appended
after the mode's own payload list, so a mode such as `hid_only` can stay
unchanged while an ad-hoc DuckyScript file runs once after the next reboot.

```bash
platypus payload stage payloads/ducky/rickroll.txt
platypus payload staged            # print the staged reference
platypus payload unstage           # clear it
platypus mode staged               # staged mode, staged payload and exact files
```

The web **Payloads** tab exposes the same Stage/Unstage controls. Staging is
one-shot: a successful `platypus boot` clears it, while a failed run leaves it in
place for inspection. `payload run` and `mode apply` never consume the staged
payload. A DuckyScript payload still needs a staged/current mode with the `hid`
function so `/dev/hidg0` exists when the boot orchestrator reaches it.

To inspect or edit staging from another computer, mount the SD card and look at:

```text
modes/staged           # one mode name; the next-boot selection
state/staged_payload   # one root-relative payload path, or absent
state/current_mode     # mode attached to USB right now
```

## DuckyScript

The interpreter writes standard 8-byte boot-keyboard reports to `/dev/hidg0`.
The HID device is opened lazily, so scripts without keystrokes also work on
modes that do not expose a keyboard. **A keystroke payload needs a mode with a
`hid` function applied right now** (for example `sudo platypus mode apply
hid_only`); web mode activation only changes the next boot. The device node
must be a character device — Platypus refuses to write to a missing path or a
regular file and reports `HID device /dev/hidg0 is unavailable` rather than
silently discarding keystrokes.

Supported standard statements:

| Statement | Example | Effect |
|---|---|---|
| `REM` | `REM comment` | Ignored |
| `STRING` | `STRING Hello world` | Type text |
| `STRINGLN` | `STRINGLN hi` | Type text then press Enter |
| `DELAY` / `PAUSE` | `DELAY 500` | Wait milliseconds |
| `DEFAULT_DELAY` | `DEFAULT_DELAY 20` | Delay after each keypress |
| `REPEAT` | `REPEAT 3` | Repeat the previous statement 3 more times |
| `ENTER` / `RETURN` | `ENTER` | Press Enter |
| `ESC`, `TAB`, `BACKSPACE`, `SPACE` | `ESC` | Press named key |
| `UP`, `DOWN`, `LEFT`, `RIGHT`, `HOME`, `END`, `INSERT`, `DELETE`, `PAGEUP`, `PAGEDOWN`, `F1`–`F12` | `F1` | Press named key |
| Modifier combos | `GUI r`, `CTRL ALT DEL`, `SHIFT TAB` | Press with modifier bitmask |

Platypus extensions:

| Extension | Example | Effect |
|---|---|---|
| `LED` | `LED blink_amber` | Record declarative LED state in `state/led` |
| `SWITCH_MODE` | `SWITCH_MODE arming` | Change `modes/staged` |
| `WAIT_FOR_IP` | `WAIT_FOR_IP usb0 30` | Wait for IPv4 on an interface (or any non-loopback interface) |
| `LOOT` | `LOOT note captured text` | Write a loot file |
| `RUN_PYTHON` | `RUN_PYTHON payloads/python/hello.py` | Run a Python payload |
| `RUN_BASH` | `RUN_BASH payloads/bash/hello.sh` | Run a Bash payload |

`DELAY` values are milliseconds. Unknown keys or commands produce a
`DuckySyntaxError` attributed to the source line.

> **Safety**: `STRING` really types into the host attached to the USB port.
> Use `platypus payload validate` to check scripts without executing them, and
> test HID payloads only against hardware you control.

## Python and Bash Payloads

Scripts run with the install root as their working directory. Environment:

| Variable | Meaning |
|---|---|
| `PLATYPUS_ROOT` | Install root, normally `/opt/platypus` |
| `PLATYPUS_MODE` | Current mode name, or `manual` for `payload run` |
| `PLATYPUS_LOOT_DIR` | Per-mode loot directory |
| `PLATYPUS_UDC` | Bound USB device controller (empty if no gadget status) |
| `PLATYPUS_USB_FUNCTIONS` | Comma-separated configfs function names |
| `PYTHONPATH` | Includes the install root so `platypus.payloads` is importable |

Example Python payload:

```python
import os
from pathlib import Path
from platypus.payloads import PayloadContext

context = PayloadContext(os.environ["PLATYPUS_ROOT"], mode_name=os.environ["PLATYPUS_MODE"])
context.write_loot("result.txt", "captured")
```

## Helper Library

`platypus.payloads.PayloadContext` exposes:

- `write_loot(name, data)` — write text or bytes under `state/loot/<mode>/`;
  path traversal in `name` is stripped.
- `list_loot()` — enumerate captured files.
- `set_led(state)` — record LED state in `state/led`.
- `switch_mode(name)` — update the `modes/staged` pointer.
- `interfaces()` — IPv4/IPv6/MAC information parsed from `ip -o addr show`.
- `wait_for_ip(interface=None, timeout=30, interval=1)` — polling helper used
  by `WAIT_FOR_IP`.

The Phase 4 management UI lists, downloads and deletes these files at `/loot`.

## CLI

```bash
platypus payload validate payloads/ducky/example.txt
platypus payload validate payloads/python/hello.py --type python
platypus payload run payloads/python/hello.py
platypus payload run payloads/ducky/example.txt --device /dev/hidg0
platypus payload stage payloads/ducky/rickroll.txt   # run once after next boot
platypus payload staged                              # show the staged payload
platypus payload unstage                             # clear the staged payload
platypus capabilities                              # what is ready right now
platypus payload requirements payloads/ducky/rickroll.txt
sudo platypus boot                 # gadget + payloads + on_finish
sudo platypus boot --stage gadget  # gadget only (what platypus-mode.service runs)
sudo platypus boot --stage payloads  # payloads only (what platypus-payloads.service runs)
```

On an installed Pi, `state/` is root-owned, so payloads that write loot or LED
state need `sudo platypus payload run ...` unless `PLATYPUS_STATE_DIR` is
redirected to a writable location.

## Boot Integration

Boot runs in two stages, each with its own systemd unit (see
[mode-system.md](mode-system.md#boot-behaviour)):

1. `platypus-mode.service` (`platypus boot --stage gadget`) applies the staged
   mode's USB gadget before Bluetooth starts.
2. `platypus-payloads.service` (`platypus boot --stage payloads`) runs the
   current mode's payloads, then applies `on_finish`. It runs alongside the
   Bluetooth PAN and web UI, so a slow payload does not delay them.

Each payload first checks its requirements (below), then runs. Failures are
reported per payload and make the unit exit non-zero, but later payloads still
run.

## Requirements

A payload can declare the hardware or network it needs. Before it runs, the
orchestrator waits for each declared capability to become ready, up to the
payload's timeout. A payload whose requirements are still missing is reported
as failed, naming the missing capability, and is **not** executed. A blocked
staged payload stays staged, so it is tried again on the next boot.

Declare requirements in the mode entry:

```yaml
payload:
  - file: payloads/ducky/rickroll.txt
    requires: [hid]
    requires_timeout: 30        # seconds to wait; default 30, 0 = check once
```

…or in a header line inside the payload file, which travels with a staged
payload that has no mode entry:

```text
REM requires: hid               # DuckyScript
# requires: network             # Python or Bash
```

Header lines are only read from the first 40 lines of the file. The two sources
are combined.

| Capability | Ready when |
|---|---|
| `usb-gadget` | A USB gadget is bound to a USB device controller. |
| `hid` | `/dev/hidg0` (the keyboard) exists. |
| `storage` | A mass-storage function is part of the gadget. |
| `usb-net` | An ECM/RNDIS/EEM interface from the gadget is up. |
| `network` | Some interface other than loopback has an IPv4 address. |
| `bluetooth` | A Bluetooth controller (`hci0`) is present. |
| `wifi` | A Wi-Fi interface (`wlan0`) is present. |

Unknown capability names are rejected when a mode is parsed, so a typo fails at
`mode stage` time rather than at boot. Check what is ready right now with:

```bash
platypus capabilities
platypus payload requirements payloads/ducky/rickroll.txt
```

Manual `payload run` and the web **Run** button apply the same check without
waiting, so they refuse a payload whose requirements are missing.

## Examples

| File | Purpose |
|---|---|
| `payloads/ducky/example.txt` | Small HID example (REM/DELAY/STRING/ENTER) |
| `payloads/ducky/led_signal.txt` | Safe LED/LOOT example; no HID keystrokes |
| `payloads/ducky/loot_demo.txt` | Safe LED + LOOT example; no HID keystrokes |
| `payloads/python/hello.py` | Writes mode/gadget info as loot |
| `payloads/python/network_inventory.py` | Writes a local interface inventory as JSON loot |
| `payloads/bash/hello.sh` | Bash equivalent |
| `payloads/bash/system_inventory.sh` | Writes uname/hostname/uptime and local addresses |
| `modes/examples/loot_demo.yaml` | HID gadget plus both loot payloads |

See [`payloads/ducky/README.md`](../payloads/ducky/README.md) for the safe
extension-only DuckyScript examples and how to validate them.

## Testing

The runtime is covered by unit tests for parsing, HID reports, extensions,
context helpers, runners, failure handling, staged-mode integration and CLI
commands.

Hardware validation on the Pi Zero W v1.1 (kernel 6.18) confirmed:

```text
platypus payload validate payloads/ducky/example.txt -> 3 commands parsed
platypus payload run payloads/python/hello.py        -> state/loot/manual/python_hello.txt
platypus payload run payloads/bash/hello.sh          -> state/loot/manual/bash_hello.txt
platypus payload run /tmp/safe_ducky.txt             -> LED + LOOT extensions, no HID writes
sudo platypus mode stage loot_demo && sudo platypus boot
    -> HID gadget applied, 2 payloads executed, loot under state/loot/loot_demo/
sudo systemctl restart platypus-mode.service
    -> same two payloads executed from the systemd unit
sudo platypus boot --no-payloads (attack mode)       -> gadget applied, payload not run
```

HID keystroke payloads were validated end-to-end through both the CLI and web
Run action against an attached laptop: the host enumerated the 63-byte boot
keyboard gadget, safe LED/LOOT payloads succeeded, and the rickroll DuckyScript
typed the video URL. `/dev/hidg0` must be a character device; Platypus fails
loudly instead of writing to a regular file when the HID gadget is absent.
