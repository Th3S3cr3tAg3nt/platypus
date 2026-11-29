# Read-Only Root Considerations

Platypus does not require a read-only root filesystem, but it is designed so
mutable runtime data is concentrated under `state/`. That makes an immutable
install practical: keep the OS and `/opt/platypus` code read-only and redirect
volatile state to `/run` (tmpfs) or another writable mount.

## Write-path inventory

| Path | Written by | Recommended treatment |
|---|---|---|
| `<root>/state/bluetooth/` | Bluetooth manager (PID files, `dnsmasq.conf`, leases) | Volatile; tmpfs is fine. |
| `<root>/state/loot/<mode>/` | Payload runners, web UI downloads/deletes | Volatile unless you explicitly persist captures. |
| `<root>/state/platypus.log` | CLI/web activity audit trail | Volatile; journald still persists service logs. |
| `<root>/state/led` | `LED` DuckyScript extension | Volatile. |
| `<root>/state/arming.img` | Mass-storage backing file | Keep persistent, or point elsewhere with `PLATYPUS_ARMING_IMAGE`. |
| `<root>/modes/` and `<root>/payloads/` | Web UI and operators | Persistent: these are user-editable definitions. |
| `<root>/config/config.yaml` | Operator | Persistent; contains the web PIN. |
| `/sys/kernel/config/usb_gadget/` | Gadget engine | Kernel configfs, not part of the root filesystem. |

## Environment overrides

`platypus.paths` resolves every runtime path once and honours these variables:

| Variable | Default |
|---|---|
| `PLATYPUS_STATE_DIR` | `<root>/state` |
| `PLATYPUS_BLUETOOTH_STATE_DIR` | `<state>/bluetooth` |
| `PLATYPUS_LOOT_DIR` | `<state>/loot` |
| `PLATYPUS_LOG_FILE` | `<state>/platypus.log` |
| `PLATYPUS_LED_FILE` | `<state>/led` |
| `PLATYPUS_ARMING_IMAGE` | `<state>/arming.img` |

```bash
platypus state                 # print resolved paths and active overrides
sudo platypus state --prepare  # create the directories before starting services
```

The Bluetooth manager, payload context, CLI/web activity log, web loot/log
pages and the default mass-storage backing file all use these resolved paths.

## Example systemd drop-in

Apply to both `platypus-mode.service` and `platypus-bluetooth.service`:

```ini
[Service]
Environment=PLATYPUS_STATE_DIR=/run/platypus/state
Environment=PLATYPUS_ARMING_IMAGE=/opt/platypus/state/arming.img
RuntimeDirectory=platypus
```

Install as
`/etc/systemd/system/platypus-bluetooth.service.d/10-runtime-state.conf`, then
run `sudo systemctl daemon-reload && sudo systemctl restart platypus-bluetooth`.
Use a matching drop-in path for `platypus-mode.service` so boot payloads see the
same loot and LED locations.

## Operational notes

- Loot written to tmpfs disappears on reboot. Set `PLATYPUS_LOOT_DIR` to a
  persistent mount (for example a small USB stick or separate partition) if you
  need to retain captures.
- Keep `config/`, `modes/` and `payloads/` writable only by the operator. The
  web UI edits modes and payloads; a read-only `/opt/platypus` prevents those
  edits.
- `modes/active` is a mode definition pointer, so it stays in `modes/` and must
  remain writable for `platypus mode set` and UI activation.
- Verify with `platypus state`, then start the services and check
  `platypus bluetooth status` plus the web `/loot` and `/logs` pages.

Unit tests cover default paths, environment overrides, directory preparation,
config/payload/web integration and the mass-storage redirect.
