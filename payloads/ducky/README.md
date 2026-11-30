# DuckyScript examples

Harmless scripts demonstrating Platypus DuckyScript extensions:

- `led_signal.txt` — uses `REM`, `DELAY`, `LED` and `LOOT` to signal status and write a small loot note.
- `loot_demo.txt` — demonstrates an `LED` change alongside a `LOOT` write.
- `rickroll.txt` — HID demo: `GUI r`, `STRING`, `ENTER` open the classic video in the host's Run dialog.
- `example.txt` — the older basic demo, which includes typed text.

The shipped safe examples (`led_signal.txt` and `loot_demo.txt`) intentionally
avoid `STRING` and all other HID keystroke commands, so they cannot type into a
connected host. They use only the `LED` and `LOOT` extensions plus harmless
comments and delays. `rickroll.txt` and `example.txt` are HID demos: they really
type keystrokes into the attached host and are **not** part of the safe set.
Validate them, but only run them on a test machine you own.

Validate syntax without executing anything:

```sh
platypus payload validate payloads/ducky/led_signal.txt
platypus payload validate payloads/ducky/loot_demo.txt
platypus payload validate payloads/ducky/rickroll.txt
platypus payload validate payloads/ducky/example.txt
```

Run a safe script through the payload context (which supplies `LED` and `LOOT`):

```sh
sudo platypus payload run payloads/ducky/led_signal.txt
sudo platypus payload run payloads/ducky/loot_demo.txt
```

Keystroke payloads (`rickroll.txt`, `example.txt`) additionally need a USB mode
with a `hid` function applied *now*, not just selected for the next boot:

```sh
sudo platypus mode apply hid_only   # or: attack, hid_ecm, hid_storage
sudo platypus payload run payloads/ducky/rickroll.txt
```

Without that, `/dev/hidg0` does not exist and Platypus reports the failure
instead of discarding the keystrokes. The web UI's Run button behaves the same
way and shows the result in the bordered box above the payload table.

`state/` is root-owned after `install.sh`, so live runs need `sudo` unless you
redirect `PLATYPUS_STATE_DIR` to a writable location. Paths are resolved
relative to `--root` (default `/opt/platypus`). Do not run
payloads against a connected USB host; the safe examples still set LED state
and write loot files, and the HID demos really type into the host.
