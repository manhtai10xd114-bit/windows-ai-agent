"""Entry point for the Windows Computer Use AI Agent.

When double-clicked as a compiled Windows .exe (no CLI arguments), launches the GUI directly.
"""

import sys

from agent.cli import main

if __name__ == "__main__":
    argv = sys.argv[1:]
    if getattr(sys, "frozen", False) and not argv:
        argv = ["--gui"]
    raise SystemExit(main(argv))
