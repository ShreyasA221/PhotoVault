"""Frozen entry point of PhotoLibrary.exe (the app)."""

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()  # hashing worker processes re-enter here
    from photolib.ui.main import main

    sys.exit(main())
