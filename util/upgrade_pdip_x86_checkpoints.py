#!/usr/bin/env python3
"""Create a gem5-25-compatible, non-destructive copy of PDIP x86 checkpoints."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Original x86.ckpts directory")
    parser.add_argument(
        "destination",
        type=Path,
        help="New directory for upgraded m5.cpt files and data-file symlinks",
    )
    args = parser.parse_args()

    source = args.source.resolve()
    destination = args.destination.resolve()
    if not source.is_dir():
        parser.error(f"source directory does not exist: {source}")
    if destination.exists():
        parser.error(f"destination must not exist: {destination}")

    checkpoints = sorted(source.rglob("m5.cpt"))
    if not checkpoints:
        parser.error(f"no m5.cpt files found under: {source}")

    upgrader = Path(__file__).with_name("cpt_upgrader.py")
    destination.mkdir()
    try:
        for checkpoint in checkpoints:
            relative = checkpoint.relative_to(source)
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(checkpoint, target)

            for data_file in checkpoint.parent.iterdir():
                if data_file.name == "m5.cpt":
                    continue
                link = target.parent / data_file.name
                link.symlink_to(data_file)

            subprocess.run(
                [sys.executable, str(upgrader), "--no-backup", str(target)],
                check=True,
            )

        boot_source = source / "boot"
        if boot_source.is_dir():
            (destination / "boot").symlink_to(boot_source, target_is_directory=True)
    except Exception:
        shutil.rmtree(destination)
        raise

    print(f"Upgraded {len(checkpoints)} checkpoints into {destination}")


if __name__ == "__main__":
    main()
