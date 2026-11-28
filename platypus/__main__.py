"""
Entry point for `python -m platypus` and the `platypus` console script.
"""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
