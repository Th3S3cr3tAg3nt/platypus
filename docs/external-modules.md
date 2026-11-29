# External Modules (`deps.yaml`)

Phase 5 replaces the `install.sh` placeholder with a real `platypus update`
command. `deps.yaml` declares optional community payload collections or Python
helpers; the core repository stays small and pinned revisions stay reproducible.

## Schema

```yaml
modules:
  - name: community-ducky
    repo: https://github.com/hak5/usbrubberducky-payloads.git
    ref: master                 # branch, tag or commit
    path: payloads/community/ducky
    type: content               # copy checkout into the install root
    enabled: true               # default; false skips the module

  - name: gadget-helper
    repo: https://github.com/example/usb-gadget-helpers.git
    ref: v0.3.1
    pip: true                   # install the checkout into the venv
```

| Key | Meaning |
|---|---|
| `name` | Friendly name; also the safe directory name under `third_party/`. |
| `repo` | Git URL for enabled modules. Required unless `enabled: false`. |
| `ref` | Branch, tag or commit. Defaults to `main`. |
| `path` | Destination under the install root for `type: content`. Must stay inside the root. |
| `type` | `content`, `python` or `pip`. `pip` is implied by `pip: true`. |
| `pip` | Install the checked-out package with the active venv's `pip`. |
| `enabled` | Set `false` to document a module without fetching it. |

The shipped `deps.yaml` contains only a disabled placeholder, so a fresh install
does not contact third-party repositories by default.

## CLI

```bash
platypus update --dry-run              # print the plan, no network or writes
platypus update                        # clone/fetch, checkout ref, apply modules
platypus update --status               # show cached module revisions
platypus update --module community-ducky
platypus update --root /opt/platypus   # explicit install root
```

## Behaviour

1. Checkout caches live in `third_party/<safe-name>`.
2. Existing caches are fetched with `git fetch --all --tags --prune`, then the
   requested ref is checked out with `--force` and `reset --hard`. A matching
   `origin/<ref>` branch is preferred over a local ref.
3. `type: content` copies the checkout into `path`, skipping `.git`,
   `__pycache__` and `*.pyc`. Existing files are overwritten; unrelated local
   files are **not** deleted.
4. `pip: true` installs the cached checkout with the same Python interpreter
   running Platypus (normally `/opt/platypus/venv/bin/python`).
5. Disabled modules print `skip` and are never cloned or installed.
6. Failures are collected per module. `platypus update` exits `1` if any enabled
   module failed; `install.sh` warns and continues so a bad optional module does
   not break the base install.

## Safety and pinning

- Prefer tags or commit SHAs for `ref`; branches move over time.
- Only enable repositories you trust: content is copied into `modes/`/`payloads/`
  and pip modules execute at install time.
- Paths containing `..` or absolute destinations outside the install root are
  rejected.
- Review a dry run before enabling a new module, and keep credentials out of
  `deps.yaml`.

Unit tests use an injectable command runner, so update planning, checkout
commands, content sync and failure handling are covered without network access.
