"""Copy stopped workbench data to a private snapshot or restore to a new directory."""

import argparse
from pathlib import Path

from backend.app.recovery import copy_snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "restore"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    copy_snapshot(args.source, args.destination, restore=args.action == "restore")


if __name__ == "__main__":
    main()
