#!/usr/bin/env python3
"""Convenience entry point: ``python3 server.py`` (same as ``python3 -m immich_quick_rate``)."""
import sys

from immich_quick_rate.web import main

if __name__ == "__main__":
    sys.exit(main())
