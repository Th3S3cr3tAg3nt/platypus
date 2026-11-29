# DuckyScript examples

Harmless scripts demonstrating Platypus DuckyScript extensions:

- `led_signal.txt` — uses `REM`, `DELAY`, `LED` and `LOOT` to signal status and write a small loot note.
- `loot_demo.txt` — demonstrates an `LED` change alongside a `LOOT` write.
- `example.txt` — the older basic demo, which includes typed text.

The shipped safe examples (`led_signal.txt` and `loot_demo.txt`) intentionally
avoid `STRING` and all other HID keystroke commands, so they cannot type into a
connected host. They use only the `LED` and `LOOT` extensions plus harmless
comments and delays. `example.txt` is a syntax demo and is not part of the safe
set.

Validate syntax without executing anything:

```sh
platypus payload validate payloads/ducky/led_signal.txt
platypus payload validate payloads/ducky/loot_demo.txt
```

Run a script through the payload context (which supplies `LED` and `LOOT`):

```sh
sudo platypus payload run payloads/ducky/led_signal.txt
sudo platypus payload run payloads/ducky/loot_demo.txt
```

`state/` is root-owned after `install.sh`, so live runs need `sudo` unless you
redirect `PLATYPUS_STATE_DIR` to a writable location. Paths are resolved
relative to `--root` (default `/opt/platypus`). Do not run
payloads against a connected USB host; these examples are safe but still set
LED state and write loot files.
