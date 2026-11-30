# Bluetooth Management Plane (Phase 4)

Phase 4 adds an out-of-band management channel: a Bluetooth Personal Area
Network (PAN) plus an authenticated web UI. It lets an operator inspect the
device, switch modes, edit modes/payloads, run scripts, and download loot
without a serial cable or USB network gadget.

## Components

| Component | Role |
|---|---|
| BlueZ (`hciconfig`, `bt-network`) | Adapter configuration and NAP service |
| `bt-agent` | Headless authorization agent for paired PAN clients |
| Linux bridge (`br0`) | Private network for Bluetooth clients |
| `dnsmasq` | DHCP on the PAN only (DNS optional, off by default) |
| FastAPI + Jinja2 | Management UI and JSON API |
| Uvicorn | Lightweight ASGI server bound to the bridge IP |

The bridge defaults to `10.42.0.1/24` and hands out `10.42.0.2`–`10.42.0.50`.
No default route or NAT is installed: the PAN exists only to reach the
management UI on the Pi. DHCP-only mode avoids conflicting with the system
resolver on port 53; set `bluetooth.dns_enabled: true` if you want local DNS
names (`platypus`, `platypus.local`) as well.

## CLI

```bash
platypus bluetooth status                 # adapter, PAN, bridge and web URL
platypus bluetooth configure              # set name and discovery mode only
sudo platypus bluetooth network start     # bridge + NAP + dnsmasq
sudo platypus bluetooth network stop      # tear the PAN down
sudo platypus bluetooth start             # PAN + web UI in the foreground
sudo platypus bluetooth start --no-web    # PAN only
sudo platypus bluetooth web --host 127.0.0.1 --port 8081  # web only
sudo platypus bluetooth stop              # stop the PAN
sudo platypus bluetooth trust AA:BB:CC:DD:EE:FF    # Pi-side trust fallback
sudo platypus bluetooth untrust AA:BB:CC:DD:EE:FF  # remove that trust
```

`bluetooth start` is what `platypus-bluetooth.service` runs. The bind host
defaults to `0.0.0.0` so the same process also serves the Wi-Fi AP fallback;
use `--host` to restrict it to one address. The PAN URL below still uses the
bridge address.

## Web UI

Open `http://10.42.0.1:8080/` from a paired Bluetooth PAN client. Basic auth
uses user `platypus` and the PIN from `config/config.yaml` (default `123456` —
change it before deployment).

| Page | Capabilities |
|---|---|
| Status | Staged mode + queued payload, current mode, USB gadget, Bluetooth/PAN status |
| Modes | List parsed modes, upload, edit, stage for next boot, apply now, delete |
| Payloads | List, upload, edit, validate, run, delete |
| Loot | List, download, delete files captured by payloads |
| Logs | Last 200 lines of `state/platypus.log` |

JSON endpoints are available under `/api/status`, `/api/modes`,
`/api/payloads`, and `/api/loot`. All write operations use explicit PUT/POST
requests and are protected by the same basic auth.

## Connecting a client

The Pi is the **NAP** and the client is the **PANU** client. Pairing alone does
not create an IP link; the client must also connect to the PAN service.
`platypus bluetooth start` launches `bt-agent -c NoInputNoOutput` with an
automatic yes responder, so a paired client is authorized without manually
setting `Trusted: yes` on the Pi. Check `Auth agent: running` in
`platypus bluetooth status`. If automatic authorization is unavailable, the
Pi-side fallback is `sudo platypus bluetooth trust <MAC>`.

### Linux laptop

```bash
bluetoothctl
agent on
default-agent
scan on
pair B8:27:EB:31:AB:28      # use the address from `platypus bluetooth status`
trust B8:27:EB:31:AB:28     # optional; helps with automatic reconnects
scan off
quit

sudo nmcli connection add type bluetooth \
  con-name PlatypusPAN \
  autoconnect no \
  bluetooth.type panu \
  bluetooth.bdaddr B8:27:EB:31:AB:28 \
  ipv4.method auto

sudo nmcli connection up PlatypusPAN
ip addr show bnep0          # should show a 10.42.0.x address
```

If NetworkManager is unavailable, use `sudo bt-pan client <address>` followed
by `sudo dhclient -v bnep0`.

On Ubuntu desktop you can do the same from the GUI: pair with `Platypus-XXXX`
under **Settings → Bluetooth**, then open the paired device's network options
and enable **Tether** (PANU). That creates the same `bnep0` link and 10.42.0.x
lease; the `nmcli` commands above are the scriptable equivalent.

### Windows laptop

Settings → **Bluetooth & devices** → pair with `Platypus-XXXX`, then expand the
device and choose **Join** under **Personal Area Network (PAN)** → **Access
Point** → **Connect**. If that control is missing, try `ncpa.cpl` → **Bluetooth
Network Connection** → **Connect to Device Network**. Support depends on the
Bluetooth driver.

### iPhone / iPad

iOS cannot join an external Bluetooth PAN as a PANU client. It can pair, but it
will not get a `10.42.0.x` address. Use a laptop for Bluetooth PAN access, or
temporarily run `platypus bluetooth web --host <LAN-IP>` for Wi-Fi access.

Staging a mode changes `modes/staged` for the next boot. It does **not**
automatically reboot or tear down the current USB gadget. Running a DuckyScript
from the UI really types into the attached USB host; validate first and use
harmless extension-only scripts for testing.

## Configuration

Settings are merged from embedded defaults, `config/defaults.yaml`, and an
optional `config/config.yaml`:

```yaml
device:
  name_prefix: Platypus
bluetooth:
  adapter: hci0
  discoverable: true
  pairable: true
  bridge: br0
  address: 10.42.0.1/24
  dhcp_start: 10.42.0.2
  dhcp_end: 10.42.0.50
  dns_enabled: false
  pin: "change-me"
  web_port: 8080
web:
  enabled: true
  host: 0.0.0.0
  port: 8080
  auth_enabled: true
  user: platypus
  pin: "change-me"
```

The Bluetooth name is `Platypus-XXXX`, where `XXXX` comes from the adapter's
BD address (or `/etc/machine-id` if the adapter is unavailable). Set
`bluetooth.name` to override it.

`bluetooth.pin` and `web.pin` are the management web password; the legacy
`bluetooth.pin` key is only a fallback for `web.pin`. They are **not** a
Bluetooth pairing PIN. Modern pairing uses Secure Simple Pairing with the
passkey shown on the client; the headless Pi normally uses Just Works.

## Service

`install.sh` installs and enables `platypus-bluetooth.service`:

```ini
[Unit]
Wants=bluetooth.service
After=bluetooth.service platypus-mode.service

[Service]
Type=simple
ExecStart=/usr/local/bin/platypus bluetooth start
ExecStop=/usr/local/bin/platypus bluetooth stop
Restart=on-failure
```

The service can run in parallel with the USB mode orchestrator. Bluetooth PAN
clients receive an address on `br0`; the USB gadget still presents whatever
functions the current mode applied. Boot payloads run in their own unit
(`platypus-payloads.service`), so the PAN and web UI come up without waiting for
them.

## Security Notes

- The web server binds to `0.0.0.0` by default so the same UI also serves the
  optional [Wi-Fi AP fallback](wifi-ap-fallback.md). Restrict `web.host` if the
  Pi has an untrusted wired network.
- The headless `bt-agent` auto-authorizes PAN service requests from **paired**
  devices only; it does not bypass pairing or expose the web UI. Explicit Pi-side
  trust is still available with `platypus bluetooth trust <MAC>`.
- Basic auth uses `hmac.compare_digest`; change the default PIN.
- File operations are confined to `modes/`, `payloads/` and `state/loot/`;
  absolute paths and `..` traversal are rejected.
- Mode saves must contain a YAML mapping with a `usb` section; DuckyScript
  saves are validated before being written.
- No auto-reboot endpoint is exposed. Mode switching is explicit and visible.
- `platypus bluetooth network stop` unregisters the NAP, stops `dnsmasq` via
  its pid file, kills the `bt-network` daemon for that bridge, stops the
  headless agent and removes the bridge.

## Troubleshooting

- **`hciconfig hci0` shows DOWN** — check `bluetooth.service`. The manager
  brings the adapter up on `configure`/`start` and clears a software-only
  rfkill block automatically; a hardware rfkill block must be removed manually.
- **Client reports `Failed to pair: org.bluez.Error.AuthenticationFailed`** —
  check `bluetoothctl show` on the Pi: `Pairable` must be `yes`. Newer BlueZ
  releases keep `Pairable` separate from the `hciconfig` page-scan flag, so
  `configure`/`start` now sets the BlueZ property explicitly over D-Bus and
  `platypus bluetooth status` reports that value. Restart the service if an
  older install still shows `Pairable: no`.
- **`NAP connect request failed ... Input/output error`** — the Pi denied the
  service authorization. Confirm `Auth agent: running` in
  `platypus bluetooth status`; `bt-agent` comes from `bluez-tools`. If running
  an older install manually, pair the client and run
  `sudo platypus bluetooth trust <MAC>` on the Pi, then retry the PAN connection.
- **`bt-network: command not found`** — install `bluez-tools`.
- **`ip: command not found`** — install `iproute2`.
- **Bridge address already in use** — another network is using `10.42.0.1/24`;
  change `bluetooth.address` and DHCP range.
- **Port 8080 busy** — set `web.port`/`bluetooth.web_port` or use `--port`.
- **`dnsmasq: failed to create listening socket ... Address already in use`** —
  the system resolver owns port 53; leave `dns_enabled: false` (DHCP only).
- **Web UI not reachable from phone** — confirm the phone joined the
  `Platypus-XXXX` PAN and received a `10.42.0.x` address. On a Pi Zero W the
  first request can take ~10 s while FastAPI imports; wait before retrying.

## Testing

Unit tests cover config merging, adapter/PAN command sequences, status parsing,
Basic auth, mode and payload editing, path-traversal rejection, loot download,
payload execution, Bluetooth device trust, update/deps, runtime paths and CLI dispatch (176 tests after Phase 5).

Hardware validation on the Pi Zero W v1.1 (32-bit OS Lite, kernel 6.18) confirmed:

```text
platypus bluetooth status
    -> hci0 B8:27:EB:31:AB:28, name Platypus-AB28, Web UI http://10.42.0.1:8080/
sudo platypus bluetooth configure
    -> soft rfkill block cleared; name, scan flags and BlueZ Pairable property applied
sudo platypus bluetooth network start
    -> br0 10.42.0.1/24 up, NAP registered, dnsmasq DHCP running
sudo platypus bluetooth network stop
    -> NAP/bridge/DHCP removed, no bt-network process left behind
sudo systemctl start platypus-bluetooth.service
    -> service active; uvicorn listening on http://10.42.0.1:8080
platypus bluetooth status
    -> Auth agent: running; Discoverable/Pairable: yes
Linux laptop paired with Pi, Trusted: no on the Pi
    -> managed bt-agent auto-authorized the NAP service
sudo nmcli connection up PlatypusPAN
    -> connected; bnep0 received a 10.42.0.x lease
sudo platypus bluetooth trust 18:1D:EA:8A:F1:0F
    -> Trusted: yes; `untrust` returned it to Trusted: no
Ubuntu GUI paired-device Tether                     -> bnep0 up, PAN reachable
curl -u platypus:123456 http://10.42.0.1:8080/api/status  -> 200
curl http://10.42.0.1:8080/                              -> 401
/, /modes, /payloads, /loot, /logs                        -> 200 with auth
mode upload/activate/delete, safe LED/LOOT DuckyScript run,
loot download, `../` traversal -> 400                    -> all as designed
sudo systemctl stop platypus-bluetooth.service
    -> inactive (not failed), PAN fully torn down
```

Two Pi-specific findings were fixed during validation: the adapter boots
soft-blocked by rfkill, and the system dnsmasq already owns port 53. The
manager now clears software-only rfkill blocks and runs its PAN dnsmasq in
DHCP-only mode by default. No HID `STRING` payloads were executed; all test
payloads used only `LED` and `LOOT` extensions.
