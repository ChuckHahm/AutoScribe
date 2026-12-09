#!/usr/bin/env python3
"""Start the native Qt (PySide6) version of the review UI. No web server, no browser.

    python run_qt.py

Same extraction, validation and typing code as run.py; only the front end differs.
Set USREPORT_TYPING=dry to rehearse without pressing keys.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from usreport.qt_app import main

if __name__ == "__main__":
    main()
