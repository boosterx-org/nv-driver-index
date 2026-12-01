"""Entry point for the NVIDIA-only index builder (Python standard library)."""

import argparse
from pathlib import Path

from driver_index.build import build
from driver_index.validate import validate_directory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "validate"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    if args.command == "build":
        build(args.directory, args.previous)
    else:
        validate_directory(args.directory, args.previous)


if __name__ == "__main__":
    main()
