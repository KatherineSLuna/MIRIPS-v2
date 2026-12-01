"""Windows entry point for the MIRIPS evidence-review desktop app."""

from __future__ import annotations

import argparse
from pathlib import Path

from app.ui import MIRIPSApp


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='MIRIPS v2 · Evidence review workspace')
    parser.add_argument(
        "--project",
        type=Path,
        default=None,
        help=argparse.SUPPRESS,
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    app = MIRIPSApp(initial_project=args.project)
    app.mainloop()


if __name__ == "__main__":
    main()
