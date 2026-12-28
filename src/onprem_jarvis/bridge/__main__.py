"""`python -m onprem_jarvis.bridge` — run the bridge service."""

from __future__ import annotations

import sys

from onprem_jarvis.bridge.app import main

if __name__ == "__main__":
    sys.exit(main())
