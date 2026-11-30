#!/usr/bin/env bash
# Undo release-wifi.sh and the boot-time netplan changes: give wlan0 back to
# the home Wi-Fi client. Use it when the Pi needs the home network again, for
# example for updates. Expect a slow NetworkManager start (see
# docs/boot-performance.md) and stop any Wi-Fi AP first with: sudo platypus wifi stop

set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run as root: sudo $0" >&2
    exit 1
fi

BACKUP=/etc/platypus/netplan-backup

# Let NetworkManager manage wlan0 again. release-wifi.sh sets it back to unmanaged.
rm -f /etc/NetworkManager/conf.d/90-platypus.conf
rm -f /etc/systemd/system-generators/netplan
if compgen -G "${BACKUP}/*.yaml" >/dev/null; then
    mkdir -p /etc/netplan /lib/netplan
    for file in "${BACKUP}"/*.yaml; do
        name="$(basename "${file}")"
        if [[ "${name}" == "00-network-manager-all.yaml" ]]; then
            cp -p "${file}" "/lib/netplan/${name}"
        else
            cp -p "${file}" "/etc/netplan/${name}"
        fi
    done
fi
systemctl enable NetworkManager.service NetworkManager-wait-online.service >/dev/null 2>&1 || true
systemctl enable --now wpa_supplicant.service >/dev/null 2>&1 || true
systemctl restart NetworkManager.service
# release-wifi.sh also sets this at runtime, and NetworkManager remembers it.
for _ in $(seq 1 10); do
    nmcli device set wlan0 managed yes >/dev/null 2>&1 && break
    sleep 1
done

echo "Home Wi-Fi restored. Check with: nmcli device status"
