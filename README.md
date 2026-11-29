# Platypus

**Multi-vector USB attack & automation platform for the Raspberry Pi Zero**

Platypus brings Bash Bunny-style capabilities to the Raspberry Pi Zero family. It uses USB gadget mode to present multiple device functions (HID, Ethernet, mass storage, serial, etc.), supports DuckyScript and Python/Bash payloads, remembers modes across reboots, and exposes a web management interface over Bluetooth.

> **Status**: Phase 2 complete – mode system, active-mode pointer, and boot orchestrator implemented and verified on Pi Zero W v1.1 (kernel 6.18)  
> **Hardware**: Raspberry Pi Zero / Zero W / Zero 2 W  
> **Base OS**: 32-bit Raspberry Pi OS Lite (required for Pi Zero W v1.1)

## Quick Start

```bash
# On a fresh Raspberry Pi OS Lite install
sudo apt update
sudo apt install -y git
git clone https://github.com/Th3S3cr3tAg3nt/platypus.git
cd platypus
sudo ./install.sh
sudo reboot
```

Rebooting is required before the USB device controller (`/sys/class/udc`) appears.

After reboot:

```bash
sudo platypus gadget check
platypus gadget list
sudo platypus gadget apply hid_only
sudo platypus gadget teardown
```

`gadget check` verifies the UDC, configfs mount, kernel modules, and firmware overlay settings before you try to apply a profile. All gadget profiles can be dry-run off-device with `platypus gadget plan <profile>`.

Phase 2 adds persistent modes. After the first reboot, the `platypus-mode` service applies the active mode automatically:

```bash
platypus mode list
sudo platypus mode set arming
sudo platypus boot
sudo platypus mode apply hid_ecm
```

See [Mode System](docs/mode-system.md) for the YAML schema and `on_finish` behaviour. Payload execution arrives in Phase 3.

## Documentation

- [Project Plan](docs/project-plan.md)
- [Architecture](docs/architecture.md)
- [USB Gadget Engine](docs/usb-gadget-engine.md)
- [Mode System](docs/mode-system.md)

## Project Layout

```
platypus/               # Python package
modes/                  # Human-editable mode definitions
payloads/               # DuckyScript, Python, and Bash payloads
systemd/                # Service units
docs/                   # Documentation
install.sh              # Bootstrap & update script
deps.yaml               # External GitHub module declarations
```

## Development Phases

See the [Project Plan](docs/project-plan.md) for the full roadmap.

## License

MIT (planned)

## Author

Th3S3cr3tAg3nt
