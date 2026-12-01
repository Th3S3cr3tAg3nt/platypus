"""Keep the e-Paper screen in step with the device state.

The panel takes a few seconds to refresh, so it is only redrawn when the
status (current mode, staged mode or staged payload) actually changes. After a
failure the loop waits longer each time, up to one minute, so a loose HAT does
not flood the journal.
"""

import sys
import time
from pathlib import Path
from typing import Callable, Optional, Union

from .panel import EPaperPanel, PanelError
from .render import render
from .status import DisplayStatus, gather_status

MAX_BACKOFF = 60.0


def refresh(
    root: Union[str, Path],
    panel: EPaperPanel,
    last: Optional[DisplayStatus],
) -> Optional[DisplayStatus]:
    """Redraw if the status differs from ``last``. Return the status now shown."""

    status = gather_status(root)
    if status == last:
        return last
    panel.show(render(status))
    return status


def run_loop(
    root: Union[str, Path],
    panel: EPaperPanel,
    interval: float,
    *,
    once: bool = False,
    iterations: Optional[int] = None,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = lambda message: print(message, file=sys.stderr),
) -> int:
    """Refresh the panel whenever the status changes. Return a process exit code."""

    last: Optional[DisplayStatus] = None
    failures = 0
    count = 0
    while True:
        try:
            last = refresh(root, panel, last)
            failures = 0
        except (PanelError, OSError) as exc:
            failures += 1
            log(f"display: {exc}")
            if once:
                return 1
        if once:
            return 0
        count += 1
        if iterations is not None and count >= iterations:
            return 0 if failures == 0 else 1
        wait = interval if failures == 0 else min(interval * (2 ** failures), MAX_BACKOFF)
        sleep(wait)
