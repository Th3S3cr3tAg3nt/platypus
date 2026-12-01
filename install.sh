#!/bin/bash
#
# Platypus install / bootstrap script
# Target: Raspberry Pi OS Lite on Pi Zero / Zero W / Zero 2 W
#
# Usage:
#   sudo ./install.sh              # Full install
#   sudo ./install.sh --update     # Update code + modules
#   sudo ./install.sh --dev        # Development mode (editable install)
#   sudo ./install.sh --display    # Also set up the Waveshare 2.13 inch V2 e-Paper status screen
#

set -euo pipefail

# ----- Configuration -----
INSTALL_ROOT="/opt/platypus"
SERVICE_USER="root"          # Can be changed later to a dedicated user
PYTHON="python3"
PIP="pip3"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Colours
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log()  { echo -e "${GREEN}[+]${NC} $*"; }
warn() { echo -e "${YELLOW}[!]${NC} $*"; }
err()  { echo -e "${RED}[x]${NC} $*" >&2; }

# ----- Helpers -----
check_root() {
    if [[ $EUID -ne 0 ]]; then
        err "This script must be run as root (sudo ./install.sh)"
        exit 1
    fi
}

check_platform() {
    if ! grep -q "Raspberry Pi" /proc/device-tree/model 2>/dev/null; then
        warn "This does not appear to be a Raspberry Pi. Continuing anyway..."
    fi
}

# ----- Main steps -----
install_system_packages() {
    log "Updating apt and installing system packages..."
    apt-get update -qq
    apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
        python3-venv \
        python3-yaml \
        git \
        rsync \
        bluez \
        bluez-tools \
        bluetooth \
        libbluetooth-dev \
        dnsmasq \
        hostapd \
        iproute2 \
        iptables \
        curl \
        ca-certificates
    # USB gadget related (usually already present on Pi OS)
    # dwc2 and libcomposite are kernel modules
}

create_directories() {
    log "Creating directory structure under ${INSTALL_ROOT}..."
    mkdir -p "${INSTALL_ROOT}"/{bin,config,modes,payloads/{ducky,python,bash},state/loot,state/wifi,systemd,third_party,web}
    # Copy or link current repo content
    # Never overwrite the persisted mode selection or queued payload on update.
    rsync -a --exclude='.git' --exclude='state' \
        --exclude='modes/staged' --exclude='modes/active' \
        "${REPO_DIR}/" "${INSTALL_ROOT}/" || {
        # Fallback if rsync not available
        cp -a "${REPO_DIR}"/* "${INSTALL_ROOT}/" 2>/dev/null || true
    }
    # Payload scripts are launched directly by name in some workflows.
    find "${INSTALL_ROOT}/payloads" -type f \( -name '*.sh' -o -name '*.py' \) -exec chmod +x {} + 2>/dev/null || true
}

install_python_package() {
    log "Installing Platypus Python package..."
    cd "${INSTALL_ROOT}"

    # Create a virtual environment (optional but cleaner)
    if [[ ! -d "${INSTALL_ROOT}/venv" ]]; then
        ${PYTHON} -m venv "${INSTALL_ROOT}/venv"
    fi
    # shellcheck disable=SC1091
    source "${INSTALL_ROOT}/venv/bin/activate"

    pip install --upgrade pip setuptools wheel
    pip install -r requirements.txt
    # Phase 4 management UI. Plain uvicorn avoids ARMv6 extension builds.
    pip install -r requirements-web.txt

    # Editable install so development is easy
    pip install -e .

    # Make sure the platypus command is available system-wide
    cat > /usr/local/bin/platypus << 'EOF'
#!/bin/bash
INSTALL_ROOT="/opt/platypus"
source "${INSTALL_ROOT}/venv/bin/activate"
# Avoid a ~/platypus source checkout shadowing the installed package.
cd "${INSTALL_ROOT}" || exit 1
exec python -m platypus "$@"
EOF
    chmod +x /usr/local/bin/platypus
}

setup_modes() {
    log "Setting up default mode..."
    # Migrate the old active pointer once, then persist the staged selection
    # across updates. A fresh install starts in the empty stealth mode.
    if [[ -f "${INSTALL_ROOT}/modes/active" && ! -f "${INSTALL_ROOT}/modes/staged" ]]; then
        mv "${INSTALL_ROOT}/modes/active" "${INSTALL_ROOT}/modes/staged"
    fi
    if [[ ! -f "${INSTALL_ROOT}/modes/staged" ]]; then
        echo "stealth" > "${INSTALL_ROOT}/modes/staged"
    fi

    # Empty default mode: no USB gadget, no payloads.
    if [[ ! -f "${INSTALL_ROOT}/modes/stealth.yaml" ]]; then
        cat > "${INSTALL_ROOT}/modes/stealth.yaml" << 'EOF'
name: stealth
description: Stealth default - no USB gadget and no payloads
usb:
  functions: []
payload: []
led: none
on_finish: none
EOF
    fi

    # Simple storage mode if none exist
    if [[ ! -f "${INSTALL_ROOT}/modes/arming.yaml" ]]; then
        cat > "${INSTALL_ROOT}/modes/arming.yaml" << 'EOF'
name: arming
description: Safe storage mode – presents as a USB drive
usb:
  functions:
    - name: mass_storage
      file: state/arming.img
      removable: true
  vid: "0x1d6b"
  pid: "0x0104"
payload: []
led: solid_green
on_finish: none
EOF
    fi

    # Backing image used by the storage test profiles.
    if [[ ! -f "${INSTALL_ROOT}/state/arming.img" ]]; then
        log "Creating 64 MiB mass-storage backing image..."
        truncate -s 64M "${INSTALL_ROOT}/state/arming.img"
    fi
}

ensure_configfs() {
    log "Ensuring configfs is mounted for USB gadgets..."

    # libcomposite creates /sys/kernel/config/usb_gadget when loaded.
    local modules="/etc/modules"
    if [[ -f "${modules}" ]] && ! grep -qE '^[[:space:]]*libcomposite([[:space:]]|$)' "${modules}"; then
        log "Adding libcomposite to ${modules}"
        echo "libcomposite" >> "${modules}"
    fi

    # Mount configfs now and on every boot.
    local fstab="/etc/fstab"
    if [[ -f "${fstab}" ]] && ! grep -qE '^[[:space:]]*configfs[[:space:]]+/sys/kernel/config([[:space:]]|$)' "${fstab}"; then
        log "Adding configfs mount to ${fstab}"
        echo "configfs /sys/kernel/config configfs defaults 0 0" >> "${fstab}"
    fi

    if ! mountpoint -q /sys/kernel/config; then
        log "Mounting configfs at /sys/kernel/config"
        if ! mount -t configfs none /sys/kernel/config; then
            warn "Could not mount configfs; gadget apply will fail until it is mounted"
        fi
    fi
}

enable_modules() {
    log "Ensuring USB gadget modules are available..."
    modprobe dwc2 || true
    modprobe libcomposite || true
    ensure_configfs

    local config_file="/boot/firmware/config.txt"
    [[ -f "${config_file}" ]] || config_file="/boot/config.txt"
    if [[ -f "${config_file}" ]]; then
        # Only an overlay in the global section or [all] applies to a Pi Zero.
        # A line like 'dtoverlay=dwc2,dr_mode=host' under [cm5] must not be
        # mistaken for an enabled gadget overlay.
        local already_enabled
        already_enabled="$(awk '
            /^\[/ { section=$0; next }
            /^dtoverlay=dwc2([,[:space:]]|$)/ {
                if (section == "" || section == "[all]") found=1
            }
            END { print found+0 }
        ' "${config_file}")"

        if [[ "${already_enabled}" == "1" ]]; then
            log "dtoverlay=dwc2 already enabled in ${config_file}"
        else
            log "Adding dtoverlay=dwc2 to ${config_file} under [all]"
            local tmp
            tmp="$(mktemp)"
            awk '
                { print }
                /^\[all\][[:space:]]*$/ && !inserted {
                    print "dtoverlay=dwc2"
                    inserted=1
                }
                END {
                    if (!inserted) {
                        print ""
                        print "[all]"
                        print "dtoverlay=dwc2"
                    }
                }
            ' "${config_file}" > "${tmp}"
            cat "${tmp}" > "${config_file}"
            rm -f "${tmp}"
        fi
    else
        warn "Could not find config.txt; add 'dtoverlay=dwc2' manually under [all]."
    fi

    # g_ether is the legacy gadget driver and conflicts with configfs gadgets.
    local cmdline="/boot/firmware/cmdline.txt"
    [[ -f "${cmdline}" ]] || cmdline="/boot/cmdline.txt"
    if [[ -f "${cmdline}" ]] && grep -q 'g_ether' "${cmdline}"; then
        warn "g_ether is present in ${cmdline} and conflicts with configfs gadgets."
        warn "Remove 'modules-load=dwc2,g_ether' from that line, then reboot."
    fi
}

install_systemd_units() {
    log "Installing the USB gadget systemd unit (applies the staged mode)..."
    cat > /etc/systemd/system/platypus-mode.service << EOF
[Unit]
Description=Platypus USB Gadget (staged mode)
After=local-fs.target
Before=bluetooth.service
RequiresMountsFor=/sys/kernel/config

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=${INSTALL_ROOT}
ExecStart=/usr/local/bin/platypus boot --stage gadget
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

    # Payloads run in their own unit, so the Bluetooth PAN and web UI do not
    # wait for them. Each payload waits only for its own declared requirements.
    log "Installing the boot payload systemd unit..."
    cat > /etc/systemd/system/platypus-payloads.service << EOF
[Unit]
Description=Platypus Boot Payloads (current mode and staged payload)
After=platypus-mode.service
Requires=platypus-mode.service

[Service]
Type=oneshot
RemainAfterExit=yes
TimeoutStartSec=infinity
WorkingDirectory=${INSTALL_ROOT}
ExecStart=/usr/local/bin/platypus boot --stage payloads
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

    log "Installing the Bluetooth management plane systemd unit..."
    cat > /etc/systemd/system/platypus-bluetooth.service << EOF
[Unit]
Description=Platypus Bluetooth Management Plane
Wants=bluetooth.service
After=bluetooth.service platypus-mode.service

[Service]
Type=simple
WorkingDirectory=${INSTALL_ROOT}
ExecStart=/usr/local/bin/platypus bluetooth start --root ${INSTALL_ROOT}
ExecStop=/usr/local/bin/platypus bluetooth stop --root ${INSTALL_ROOT}
Restart=on-failure
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

    log "Installing the optional Wi-Fi AP systemd unit (left disabled)..."
    cat > /etc/systemd/system/platypus-wifi.service << EOF
[Unit]
Description=Platypus Wi-Fi AP Fallback
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=${INSTALL_ROOT}
ExecStart=/usr/local/bin/platypus wifi start --root ${INSTALL_ROOT}
ExecStop=/usr/local/bin/platypus wifi stop --root ${INSTALL_ROOT}
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

    systemctl daemon-reload
    systemctl enable platypus-mode.service
    systemctl enable platypus-payloads.service
    systemctl enable platypus-bluetooth.service
}

optimise_boot() {
    # Trims boot-time work a headless Platypus does not need. Every change is
    # idempotent; see docs/boot-performance.md for the measurements behind it.
    log "Trimming boot-time work for a headless device..."

    # cloud-init blocks sysinit.target for ~20-60 s on Raspberry Pi OS images.
    if systemctl list-unit-files cloud-init-main.service >/dev/null 2>&1; then
        mkdir -p /etc/cloud
        touch /etc/cloud/cloud-init.disabled
        systemctl disable cloud-init-main.service cloud-init-local.service \
            cloud-init-network.service cloud-config.service cloud-final.service \
            >/dev/null 2>&1 || true
    fi
    local cmdline="/boot/firmware/cmdline.txt"
    [[ -f "${cmdline}" ]] || cmdline="/boot/cmdline.txt"
    if [[ -f "${cmdline}" ]] && grep -q ' ds=nocloud' "${cmdline}"; then
        sed -i -E 's/ ds=nocloud[^ ]*//' "${cmdline}"
        warn "Removed ds=nocloud from ${cmdline}."
    fi

    # NetworkManager's netplan integration runs 'netplan generate' at boot.
    # That takes 20-30 s on a Pi Zero and reloads systemd each time, and it
    # is what made NetworkManager take over a minute. Platypus does not use
    # netplan, so the generator is masked and the YAML is moved aside. The
    # originals are kept in /etc/platypus/netplan-backup. Copy them back to
    # restore the home Wi-Fi profile.
    mkdir -p /etc/platypus/netplan-backup /etc/systemd/system-generators
    ln -sfn /dev/null /etc/systemd/system-generators/netplan
    if compgen -G "/etc/netplan/*.yaml" >/dev/null; then
        mv /etc/netplan/*.yaml /etc/platypus/netplan-backup/
    fi
    if [[ -f /lib/netplan/00-network-manager-all.yaml ]]; then
        mv /lib/netplan/00-network-manager-all.yaml /etc/platypus/netplan-backup/
    fi

    # Precompile bytecode so the first boot does not compile the package on
    # the SD card.
    "${INSTALL_ROOT}/venv/bin/python" -m compileall -q "${INSTALL_ROOT}/platypus" >/dev/null 2>&1 || true

    # Platypus configures its own Bluetooth bridge (br0) and the Wi-Fi AP
    # (wlan0, via hostapd), so nothing needs NetworkManager at boot. It is
    # left installed and can still be started on demand. restore-wifi.sh
    # re-enables it. The wlan0 rule keeps it away from the AP if it starts.
    mkdir -p /etc/NetworkManager/conf.d
    cat > /etc/NetworkManager/conf.d/90-platypus.conf << 'NMCONF'
# Platypus uses wlan0 for the optional Wi-Fi AP (hostapd), so leave it alone.
[keyfile]
unmanaged-devices=interface-name:wlan0
NMCONF
    systemctl disable NetworkManager-wait-online.service NetworkManager.service >/dev/null 2>&1 || true

    # rpi-swap-generator adds about 4 s to every systemd daemon-reload. Swap is
    # unused on a Platypus device, so its generator is masked.
    ln -sfn /dev/null /etc/systemd/system-generators/rpi-swap-generator

    # Headless: no KMS display, camera or audio probing on every boot.
    local config="/boot/firmware/config.txt"
    [[ -f "${config}" ]] || config="/boot/config.txt"
    if [[ -f "${config}" ]]; then
        sed -i -E \
            -e 's/^dtoverlay=vc4-kms-v3d/#dtoverlay=vc4-kms-v3d  # disabled by Platypus (headless)/' \
            -e 's/^max_framebuffers=/#max_framebuffers=/' \
            -e 's/^dtparam=audio=on/dtparam=audio=off/' \
            -e 's/^camera_auto_detect=1/camera_auto_detect=0/' \
            -e 's/^display_auto_detect=1/display_auto_detect=0/' \
            "${config}"
        grep -q '^disable_splash=' "${config}" || echo "disable_splash=1" >> "${config}"
    fi
    warn "cmdline.txt and config.txt changes take effect on the next reboot."
}

setup_display() {
    log "Setting up the e-Paper status display (Waveshare 2.13 inch V2)..."
    local config="/boot/firmware/config.txt"
    [[ -f "${config}" ]] || config="/boot/config.txt"
    # The panel talks to the Pi over SPI. The overlay takes effect after a reboot.
    if grep -q '^#\?dtparam=spi=' "${config}"; then
        sed -i -E 's/^#?dtparam=spi=.*/dtparam=spi=on/' "${config}"
    else
        echo "dtparam=spi=on" >> "${config}"
    fi

    if ! "${INSTALL_ROOT}/venv/bin/pip" install -q -r "${INSTALL_ROOT}/requirements-display.txt"; then
        warn "Display packages failed to install; the status screen will not work until they do."
        return 0
    fi

    cat > /etc/systemd/system/platypus-display.service << EOF
[Unit]
Description=Platypus e-Paper status display
After=platypus-mode.service

[Service]
Type=simple
WorkingDirectory=${INSTALL_ROOT}
ExecStart=/usr/local/bin/platypus display run --root ${INSTALL_ROOT}
Restart=on-failure
RestartSec=30
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
    systemctl enable platypus-display.service

    (cd "${INSTALL_ROOT}" && "${INSTALL_ROOT}/venv/bin/python" -c \
        "from pathlib import Path; from platypus.config import save_config_value; save_config_value(Path('${INSTALL_ROOT}'), 'display', 'enabled', True)")
    warn "SPI is enabled in ${config}. Reboot before the screen will work."
}

process_deps() {
    log "Processing external modules from deps.yaml (if any)..."
    if [[ -f "${INSTALL_ROOT}/deps.yaml" ]]; then
        if ! "${INSTALL_ROOT}/venv/bin/python" -m platypus update --root "${INSTALL_ROOT}"; then
            warn "Some external modules failed to update; continuing with installed code."
        fi
    fi
}

configure_wifi() {
    log "Ensuring a per-device Wi-Fi AP passphrase exists..."
    if ! "${INSTALL_ROOT}/venv/bin/python" -m platypus wifi configure --root "${INSTALL_ROOT}" >/dev/null; then
        warn "Could not generate the Wi-Fi passphrase; run 'platypus wifi configure' later."
    fi
}

print_final_message() {
    echo
    log "Platypus installation complete (Phase 5 polish)."
    echo
    echo "Next steps:"
    echo "  1. Reboot so the mode service and dtoverlay=dwc2 take effect"
    echo "  2. sudo platypus gadget check"
    echo "  3. platypus mode list"
    echo "  4. platypus payload validate payloads/ducky/example.txt"
    echo "  5. sudo platypus boot --no-payloads"
    echo "  6. platypus bluetooth status"
    echo "  7. sudo systemctl start platypus-bluetooth.service"
    echo "  8. sudo platypus wifi status   # on-demand AP fallback"
    echo
    echo "Documentation: ${INSTALL_ROOT}/docs/"
    echo
}

# ----- Argument parsing -----
UPDATE=false
DEV_MODE=false
DISPLAY=false

while [[ $# -gt 0 ]]; do
    case $1 in
        --update) UPDATE=true; shift ;;
        --dev)    DEV_MODE=true; shift ;;
        --display) DISPLAY=true; shift ;;
        -h|--help)
            echo "Usage: sudo ./install.sh [--update] [--dev] [--display]"
            exit 0
            ;;
        *) err "Unknown option: $1"; exit 1 ;;
    esac
done

# ----- Main -----
check_root
check_platform

log "Starting Platypus installation from ${REPO_DIR}"

install_system_packages
create_directories
install_python_package
setup_modes
enable_modules
install_systemd_units
optimise_boot
process_deps
if [[ "${DISPLAY}" == true ]]; then
    setup_display
fi
configure_wifi

print_final_message
