#!/bin/bash
# Example Bash payload: record environment info as loot.
set -euo pipefail

LOOT_DIR="${PLATYPUS_LOOT_DIR:-/opt/platypus/state/loot/manual}"
mkdir -p "$LOOT_DIR"
{
  echo "mode=${PLATYPUS_MODE:-manual}"
  echo "udc=${PLATYPUS_UDC:-}"
  echo "functions=${PLATYPUS_USB_FUNCTIONS:-}"
} > "$LOOT_DIR/bash_hello.txt"
echo "wrote $LOOT_DIR/bash_hello.txt"
