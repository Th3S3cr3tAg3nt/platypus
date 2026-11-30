# Contributing to Platypus

This guide covers day-to-day development: setting up an environment, running the
checks, adding modes and payloads, validating changes safely on hardware, and
preparing a pull request or release. Pure-Python work can be done on any machine
with Python 3.9+; gadget, boot orchestration and Bluetooth features require a
Raspberry Pi Zero (Pi Zero W v1.1, 32-bit Raspberry Pi OS Lite, kernel 6.18 is
the reference platform).

Run all commands from the repository root (`platypus/`). The canonical
documentation lives in [`docs/`](../README.md#documentation); see
[Documentation mirrors](#documentation-mirrors) below for the parent-directory
policy.

---

## Development setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt -r requirements-web.txt
python3 -m pip install -e .
```

`requirements.txt` keeps the core runtime small for the Pi Zero;
`requirements-web.txt` adds the FastAPI/Jinja2/Uvicorn management UI deps. The
editable install exposes the `platypus` console script while you edit the
source.

Install pytest separately when it is not already present:

```bash
python3 -m pip install -r requirements-dev.txt
```

`.venv/`, caches, compiled files and runtime outputs such as `state/loot/` are
gitignored. Never commit captured loot, PINs, paired-device addresses, or other
local configuration.

---

## Verify your change

```bash
python3 -m pytest -q -p no:cacheprovider
python3 -m compileall -q platypus tests
```

The tests use an in-memory configfs adapter, so no Pi, root access or configfs
mount is needed. `-p no:cacheprovider` avoids leaving `.pytest_cache` behind.
The web tests need the `-r requirements-web.txt` packages from the setup above.
`compileall` catches syntax errors in modules a given test run may not import.

Useful no-hardware smoke checks after an editable install:

```bash
platypus --version
platypus gadget plan hid_ecm        # dry-run; does not bind a gadget
platypus mode list --root .
platypus payload validate payloads/ducky/example.txt --root .
```

`--root .` points the CLI at the checkout instead of `/opt/platypus`. It is for
inspection only; do not change `modes/staged` in a source contribution.

---

## Safe hardware validation

> **Never execute a HID `STRING` payload against a connected host.** DuckyScript
> key statements write real boot-keyboard reports to `/dev/hidg0` and type into
> whatever computer is attached to the Pi's USB port.

| Rule | What to do instead |
|---|---|
| Never run a DuckyScript containing `STRING`, `STRINGLN`, key names or modifier combos while the Pi is connected to a host. | Use `platypus payload validate` for syntax coverage and unit tests for HID report generation. |
| Do not "just try" a new HID payload from the management UI either. | The UI uses the same runtime. Test locally with `platypus bluetooth web --host 127.0.0.1 --port 8081` and extension-only scripts. |
| Use safe, observable examples for live runs. | `payloads/ducky/led_signal.txt`, `payloads/ducky/loot_demo.txt`, `payloads/python/hello.py` and `payloads/bash/hello.sh` produce loot/state without typing. |
| Validate gadget wiring without payloads. | `platypus gadget plan <profile>`, `sudo platypus gadget check`, `sudo platypus boot --no-payloads`, then `sudo platypus gadget teardown`. |
| Keep hardware runs on a dedicated Pi with a host you control; unplug the host before any intentional HID test. | Record the board, kernel, commands and observed output in the PR so another contributor can reproduce it. |
| Keep management credentials out of logs and patches. | Change the default PIN from `config/config.yaml` before any deployment-style test; redact MAC addresses and PINs in reports. |

See [Payload Runtime](payload-runtime.md#duckyscript) for the statement list and
[Bluetooth Management](bluetooth-management.md) for PAN/UI validation. Managed
`bt-agent` handles paired-client authorization, while the `trust`/`untrust`
helpers are reconnect fallbacks; stop `platypus-bluetooth.service` when testing
is finished.

If you exercise the optional [Wi-Fi AP](wifi-ap-fallback.md), start it only on
demand with `sudo platypus wifi start`, join it with the passphrase printed by
`sudo platypus wifi status`, and tear it down with `sudo platypus wifi stop`. Keep
`wifi.service` disabled, change the default web PIN, and never test on an
untrusted wired network because the UI binds to `0.0.0.0`.

---

## Adding a mode

1. Start from a file in `modes/examples/` and follow the schema in
   [Mode System](mode-system.md). Keep names unique and prefer a safe example
   (for example, HID plus loot payloads) for new demos:

   ```yaml
   name: my_demo
   description: Safe loot-only demo – no keystrokes
   usb:
     functions:
       - hid
     vid: "0x1d6b"
     pid: "0x0104"
     manufacturer: "Platypus"
     product: "Platypus Demo"
     max_power: 250
   payload:
     - type: python
       file: payloads/python/hello.py
   led: solid_green
   on_finish: none
   ```

2. Check that the loader accepts it:

   ```bash
   platypus mode list --root .
   platypus mode show my_demo --root .
   platypus payload validate payloads/python/hello.py --root .
   ```

3. Add or update tests in `tests/` when loader, orchestrator or CLI behaviour
   changes. If the new mode is meant to be a shipped example, add it to the
   example table in [Mode System](mode-system.md).
4. On hardware, activate it only on the test device with
   `sudo platypus mode stage my_demo`, then use `sudo platypus boot --no-payloads`
   for the first pass. Do not commit a changed `modes/staged` pointer.

---

## Adding a payload

- Put DuckyScript under `payloads/ducky/`, Python under `payloads/python/` and
  Bash under `payloads/bash/`. Paths in a mode are relative to the install root
  (`/opt/platypus`) unless absolute.
- Prefer extension-only DuckyScript for examples that may be run live:

  ```text
  REM Safe validation payload – no HID keystrokes
  LED solid_green
  LOOT validation_ok
  ```

- Python and Bash scripts receive `PLATYPUS_MODE`, `PLATYPUS_LOOT_DIR`,
  `PLATYPUS_UDC` and `PLATYPUS_USB_FUNCTIONS`. Use `PayloadContext` or those
  variables to write under `state/loot/<mode>/`; see
  [Payload Runtime](payload-runtime.md).
- Save the snippet above as `payloads/ducky/safe_demo.txt`, then validate before
  running only the safe example:

  ```bash
  platypus payload validate payloads/ducky/safe_demo.txt --root .
  platypus payload run payloads/ducky/safe_demo.txt --root .
  platypus payload run payloads/python/hello.py --root .
  ```

- Add focused tests for new statements, runners or context helpers, and
  document any new statement or environment variable in
  [Payload Runtime](payload-runtime.md). Never commit generated loot.

---

## Documentation mirrors

| Location | Role | How to update |
|---|---|---|
| `docs/*.md` | Canonical project documentation. | Edit in the same PR as the code change. |
| `/home/pete/Code/Platypus/*.md` | Manually maintained mirrors of the lowercase `docs/` pages (for example `Architecture.md`, `Mode-System.md`). | There is no sync script: copy changes by hand only when a mirror is intended to change, then check both copies for parity. |
| `README.md` | User-facing overview, not an automatic mirror. | Update deliberately when the quick start or feature summary changes. |

The contributor guide, changelog and new Phase 5 guides are repository
documents only; do not create root-level mirrors for them. Root mirrors that
already exist (for example `Architecture.md` and `Platypus-Project-Plan.md`)
should be kept in sync when their canonical pages change. Test counts in those
documents may be updated as part of an intentional docs sync; avoid unrelated
test-count churn in feature PRs.

---

## Pull request checklist

- [ ] `python3 -m pytest -q -p no:cacheprovider` passes.
- [ ] `python3 -m compileall -q platypus tests` passes.
- [ ] New behaviour has unit tests or a reproducible safe example; no unrelated docs were edited.
- [ ] No HID `STRING`/key payload was executed against a connected host; validation used `payload validate` and LED/LOOT examples.
- [ ] Hardware validation notes (if any) include board/kernel, commands and results, plus teardown steps.
- [ ] Canonical docs in `docs/` were updated; the manual mirror policy was respected.
- [ ] `CHANGELOG.md` has an entry under `Unreleased` for user-visible changes.
- [ ] No loot, PINs, MAC addresses or local config were committed.
- [ ] The description states user-visible behaviour, compatibility risks and follow-up work.

---

## Release checklist

- [ ] All intended changes are listed under `[Unreleased]` in `CHANGELOG.md`; no version numbers are pre-assigned in feature PRs.
- [ ] Tests and `compileall` pass on the supported Python version and, for hardware-touching work, on the reference Pi Zero.
- [ ] Safe smoke validation completed: gadget plan/check, `boot --no-payloads`, mode listing, a LED/LOOT payload, and Bluetooth PAN plus authenticated UI.
- [ ] `install.sh --update` and `platypus update --dry-run` verified when `deps.yaml` changes.
- [ ] `platypus state` reflects the intended runtime paths and any read-only-root overrides.
- [ ] `docs/` and any intentionally maintained root mirrors agree; `README.md` reflects the current feature summary.
- [ ] The release version and tag are decided only when the release is cut, and the `Unreleased` entries are moved under that heading at that time.
