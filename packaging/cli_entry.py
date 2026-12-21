"""Frozen entry point of photolib.exe (the command line)."""

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from photolib.cli import main

    sys.exit(main())
