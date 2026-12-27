#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

mkdir -p work
git init -q work/panasm
git -C work/panasm fetch --depth 1 https://github.com/ZimengXiong/PancakeSlicer.git 8e954c43676a81b61d836ee93e00f2a70ee53fa3
git -C work/panasm checkout -q --detach FETCH_HEAD
work/panasm/build.sh
cc -O2 bench/measure.c -o work/measure

bash bench/setup_extras.sh --one dev
bash bench/setup.sh --kit
python3 bench/cases.py benchy pi4_case mini_z_bottom gridfinity_5x3 nema23_gearbox moon_tycho tree_arm xl_benchy xl_plate
python3 bench/pack.py --nine
