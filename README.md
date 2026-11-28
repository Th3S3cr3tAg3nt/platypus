# Platypus

**Multi-vector USB attack & automation platform for the Raspberry Pi Zero**

Platypus brings Bash Bunny-style capabilities to the Raspberry Pi Zero family. It uses USB gadget mode to present multiple device functions (HID, Ethernet, mass storage, serial, etc.), supports DuckyScript and Python/Bash payloads, remembers modes across reboots, and exposes a web management interface over Bluetooth.

> **Status**: Phase 1 – USB gadget engine implemented; installer verified on Pi Zero W  
> **Note**: USB gadget enumeration still requires a visible UDC after reboot  
> **Hardware**: Raspberry Pi Zero / Zero W / Zero 2 W  
> **Base OS**: Raspberry Pi OS Lite (recommended)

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
platypus status
platypus gadget list
sudo platypus gadget apply hid_only
sudo platypus gadget teardown
```

All gadget profiles can be dry-run off-device with `platypus gadget plan <profile>`.

## Documentation

- [Project Plan](docs/project-plan.md)
- [Architecture](docs/architecture.md)
- [USB Gadget Engine](docs/usb-gadget-engine.md)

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
