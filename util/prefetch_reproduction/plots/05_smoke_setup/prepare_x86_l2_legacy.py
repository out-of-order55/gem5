"""Derive an L1-only, pre-keyVersion x86 checkpoint for compatibility smoke."""

import argparse
import configparser
import shutil
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--input", required=True, type=Path)
parser.add_argument("--output", required=True, type=Path)
args = parser.parse_args()
shutil.copytree(args.input, args.output)
config = configparser.ConfigParser(interpolation=None)
config.optionxform = str
config.read(args.output / "m5.cpt")
for section in list(config.sections()):
    if section == "system.cpu.mmu.l2" or section.startswith("system.cpu.mmu.l2."):
        config.remove_section(section)
        continue
    if section in ("system.cpu.mmu.itb", "system.cpu.mmu.dtb"):
        config.remove_option(section, "keyVersion")
    if section.startswith(("system.cpu.mmu.itb.Entry", "system.cpu.mmu.dtb.Entry")):
        key = int(config[section]["vaddr"], 0)
        config[section]["vaddr"] = str((key & ((1 << 52) - 1)) | (key >> 52))
with (args.output / "m5.cpt").open("w") as f:
    config.write(f, space_around_delimiters=False)
