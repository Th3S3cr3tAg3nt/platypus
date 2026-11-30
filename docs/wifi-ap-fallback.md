# Wi-Fi AP Fallback

The optional Wi-Fi access point is a manual, isolated fallback for reaching the
management UI when Bluetooth PAN is unavailable. It does not replace the
Bluetooth NAP: the Pi still owns `br0` (`10.42.0.1/24`) for PAN clients, while
the AP gets its own bridge and subnet.

## Decisions

| Area | Choice |
|---|---|
| Activation | Manual only, via `platypus wifi start|stop`. A systemd unit is installed but left disabled. |
| Topology | `wlan0` on a separate `br1` at `10.43.0.1/24`. No NAT, DNS or forwarding to `br0`. |
| Security | WPA2-PSK with a per-device passphrase generated into `config/config.yaml`. |
| Web UI | One Uvicorn process binds to `0.0.0.0`, so the same UI serves PAN and AP clients. |

## Configuration

Defaults live in `config/defaults.yaml` and can be overridden in
`config/config.yaml`:

```yaml
wifi:
  enabled: true          # allow on-demand start; does not enable the service
  interface: wlan0
  bridge: br1            # isolated from Bluetooth br0
  address: 10.43.0.1/24
  dhcp_start: 10.43.0.2
  dhcp_end: 10.43.0.50
  dhcp_netmask: 255.255.255.0
  dhcp_lease: 24h
  ssid: ""               # blank derives Platypus-AP-XXXX from /etc/machine-id
  psk: ""                # generated on first configure/start
  channel: 6
  country: US
  client_isolation: true

web:
  host: 0.0.0.0          # one process for both management networks
```

State files (hostapd config, dnsmasq config, leases and PID files) live under
`<root>/state/wifi/` and can be redirected with `PLATYPUS_WIFI_STATE_DIR`.
`config/config.yaml` is written with owner-only permissions and holds the
passphrase; back it up securely if you need to retain it across reinstalls.

## CLI

```bash
sudo platypus wifi status                # show SSID, bridge, daemons and PSK
sudo platypus wifi configure             # generate the PSK if missing
sudo platypus wifi configure --regenerate
sudo platypus wifi configure --psk 'a-long-passphrase'
sudo platypus wifi psk                   # print only the stored passphrase
sudo platypus wifi start                 # br1 + hostapd + DHCP-only dnsmasq
sudo platypus wifi stop                  # stop daemons and remove br1
```

`wifi start` generates the PSK automatically if it is blank, so the first run
is self-contained. `wifi status` prints the passphrase for operator use; the
web dashboard and `/api/status` endpoint never return the secret (they report
only `wifi.psk_configured`). Reading the stored PSK needs the privileges that
wrote `config/config.yaml`: on an installed system that file is owner-only, so
use `sudo` as shown above.

The systemd unit is optional:

```bash
sudo systemctl start platypus-wifi.service     # one-shot, no enable required
sudo systemctl stop platypus-wifi.service
```

It is deliberately **not enabled** by `install.sh`, matching the manual
fallback decision.

## What start does

1. Ensures a valid 8–63 character WPA2 passphrase exists.
2. Writes `state/wifi/hostapd.conf` with WPA2-PSK, CCMP, `ap_isolate=1` and the
   configured channel/country.
3. Creates `br1`, assigns `10.43.0.1/24` and brings it up.
4. Starts `hostapd -B -P state/wifi/hostapd.pid`, which attaches `wlan0` to
   `br1`.
5. Writes `state/wifi/dnsmasq.conf` and starts a second DHCP-only `dnsmasq`
   (`port=0`) on `br1`.

`stop` reverses that: kills the tracked PIDs, removes the PID files, brings
`wlan0`/`br1` down and deletes `br1`.

## Web exposure and safety

- The management UI is Basic-auth protected, but binding to `0.0.0.0` means it
  is reachable from every interface on the Pi, including any wired LAN. Do not
  deploy this on an untrusted network; use a firewall if the Pi has Ethernet.
- The AP has `client_isolation: true`, so associated clients cannot talk to
  each other through the AP.
- There is no route between `br1` and `br0`, and no NAT to upstream networks.
  This is a management plane, not an internet hotspot.
- `wlan0` cannot be a Wi-Fi client and AP at the same time. On a device set up
  with `install.sh`, the one-time way to free it is `release-wifi.sh`. It
  disables the `wpa_supplicant` client and tells NetworkManager to leave `wlan0`
  alone. Run it once the Bluetooth PAN works and the home network is no longer
  needed:

  ```bash
  sudo /opt/platypus/scripts/release-wifi.sh   # home Wi-Fi drops; use the PAN (10.42.0.1)
  sudo platypus wifi start
  sudo platypus wifi stop
  ```

  `sudo /opt/platypus/scripts/restore-wifi.sh` gives the home network back. It
  restores the netplan profile from `/etc/platypus/netplan-backup`, starts
  NetworkManager and reconnects `wlan0`. Expect about 75 seconds for the
  connection to come back, because NetworkManager runs netplan at startup. See
  [boot-performance.md](boot-performance.md).

  Without the release step, the manual way is to stop any client use of `wlan0`
  first:

  ```bash
  sudo nmcli connection down <wlan0-client-profile>   # e.g. netplan-wlan0-<SSID>
  sudo platypus wifi start
  # ... use the AP ...
  sudo platypus wifi stop
  sudo nmcli connection up <wlan0-client-profile>
  ```

  **If SSH reaches the Pi over `wlan0`, it will drop while the AP is on.** Use a
  Bluetooth PAN client or the serial console as the management path for the
  test, and restore the Wi-Fi client as shown before finishing. Hostapd treats
  SIGHUP as a reload, so a stray foreground `hostapd` can survive a disconnected
  SSH session—verify with `pgrep -a -x hostapd` after stopping.
- Keep the default web PIN changed in `config/config.yaml`; the AP passphrase
  is separate from the web PIN and from the Bluetooth pairing PIN.

## Testing

Unit tests cover config defaults, PSK generation/persistence/regeneration,
hostapd and dnsmasq config content, bridge/daemon lifecycle with injected
commands, CLI dispatch, web API redaction, and runtime path overrides.

```bash
python3 -m pytest -q -p no:cacheprovider tests/test_wifi.py
sudo platypus wifi status
sudo platypus wifi start
# join Platypus-AP-XXXX with the PSK from `sudo platypus wifi psk`
curl -u platypus:123456 http://10.43.0.1:8080/api/status
sudo platypus wifi stop
```
