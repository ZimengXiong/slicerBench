#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

mkdir -p work
if [[ ${1:-} == --arm64 ]]; then
    [[ $(uname -sm) == "Darwin arm64" ]]
    sysctl machdep.cpu.brand_string hw.ncpu
    (
        cd work/panasm
        git rev-parse HEAD
        ./build.sh --arm64
        [[ $(lipo -archs panasm-arm64) == arm64 ]]
        otool -L panasm-arm64
        [[ $(otool -L panasm-arm64 | awk 'NR > 1 {print $1}') == /usr/lib/libSystem.B.dylib ]]
        nm -u panasm-arm64
        otool -tV panasm-arm64 > ../arm64.txt
        if grep -Ei '[[:space:]](smstart|smstop|rdvl|addvl|ptrue|pfalse|fmopa|fmops|\.long|\.word)[[:space:]]|[[:space:],{](za|zt0|[zp][0-9]+)([.,/[:space:]]|$)' ../arm64.txt; then
            echo "Unexpected instruction in panasm-arm64" >&2
            exit 1
        fi
        shasum -a 256 panasm-arm64
    )
elif [[ ${1:-} == --avx2 ]]; then
    export LC_ALL=C
    lscpu
    for flag in avx2 fma popcnt bmi1 bmi2; do
        grep -qw "$flag" /proc/cpuinfo || { echo "CPU missing $flag" >&2; exit 1; }
    done
    (
        cd work/panasm
        git rev-parse HEAD
        if [[ ! -f verify-avx2.py || ! -f src/gyroid.asm ]]; then
            echo "The checked-out PancakeASM revision lacks the v2 AVX2 build or verifier" >&2
            exit 1
        fi
        nasm -v
        ./build.sh --avx2
        python3 verify-avx2.py
        linkage=$(ldd ./panasm-avx2 2>&1 || true)
        echo "$linkage"
        grep -q 'not a dynamic executable' <<<"$linkage"
        sha256sum panasm-avx2
    )
else
    git init -q work/panasm
    git -C work/panasm fetch --depth 1 https://github.com/ZimengXiong/PancakeSlicer.git 8e954c43676a81b61d836ee93e00f2a70ee53fa3
    git -C work/panasm checkout -q --detach FETCH_HEAD
    work/panasm/build.sh
fi
cc -O2 bench/measure.c -o work/measure

bash bench/setup_extras.sh --one dev
bash bench/setup.sh --kit
python3 bench/cases.py benchy pi4_case mini_z_bottom gridfinity_5x3 nema23_gearbox moon_tycho tree_arm xl_benchy xl_plate
python3 bench/pack.py --nine
