#!/usr/bin/env bash
# Free wlan0 from the home Wi-Fi client so the Wi-Fi AP (hostapd) can use it.
#
# Run this once the Bluetooth PAN is working and you no longer need the home
# network on the Pi. It disables the wpa_supplicant client and tells
# NetworkManager to ignore wlan0. Any SSH session over home Wi-Fi drops; use
# the Bluetooth PAN (10.42.0.1) afterwards.
#
# To give the home network back, run restore-wifi.sh.

set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run as root: sudo $0" >&2
    exit 1
fi

systemctl disable --now wpa_supplicant.service >/dev/null 2>&1 || true
if systemctl is-active --quiet NetworkManager.service; then
    nmcli device set wlan0 managed no >/dev/null 2>&1 || true
fi
ip link set wlan0 down 2>/dev/null || true

echo "wlan0 released: wpa_supplicant disabled, NetworkManager ignores wlan0."
echo "Start the Wi-Fi AP with: sudo platypus wifi start"
