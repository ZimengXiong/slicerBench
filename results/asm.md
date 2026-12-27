# panasm and pancakeslicer 0.6.2-dev

local run on a shared ryzen 9 9900x, linux x86-64, 24 hardware threads. the one-minute load average ranged from 94 to 218. other jobs competed for cpu time, so wall times varied a lot. [raw trials](asm.csv) include the load before each slice.

both programs read the same binary stl and write g-code. the settings are a 0.4 mm nozzle, pla, 0.2 mm layers, two walls, four top and bottom layers and 15% rectilinear infill. supports are off. panasm has a single profile and no bridge detection. pancakeslicer runs with `--force-planar` and still loads profiles, plans variable-width walls and handles bridges.

timings and peak memory are medians of five runs. cpu time adds user and system time across threads. memory is peak rss in mib. the executables alone were 33,768 bytes for panasm and 68,414,633 bytes for pancakeslicer. this excludes shared libraries and profiles.

| model | panasm wall ms | pancake wall ms | panasm cpu ms | pancake cpu ms | panasm mib | pancake mib | vm (panasm / pancake) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| knight | 32.8 | 1,253.2 | 7.8 | 353.0 | 2.8 | 81.3 | pass / pass |
| clamp | 14.1 | 646.9 | 2.9 | 239.7 | 1.5 | 75.0 | pass / pass |
| planetary | 87.9 | 5,626.2 | 87.2 | 8,904.4 | 37.4 | 224.6 | pass / pass |
| gearbox | 142.4 | 11,317.8 | 198.5 | 24,403.3 | 53.3 | 264.0 | pass / pass |
| vesta | 116.0 | 6,408.6 | 99.2 | 8,826.0 | 60.3 | 219.9 | pass / pass |
| cube | 38.0 | 1,220.1 | 22.7 | 789.1 | 6.9 | 102.2 | pass / pass |
| benchy | 62.9 | 2,416.8 | 58.7 | 2,301.7 | 25.2 | 127.5 | pass / pass |
| pi4 case | 16.7 | 569.2 | 14.6 | 596.8 | 6.6 | 107.0 | pass / pass |
| mini z bottom | 74.3 | 2,272.2 | 132.1 | 4,473.3 | 67.2 | 187.9 | pass / pass |
| gridfinity 5x3 | 53.6 | 3,368.6 | 87.6 | 6,746.5 | 37.4 | 320.4 | pass / pass |
| nema23 gearbox | 171.8 | 4,440.6 | 226.8 | 22,530.6 | 63.5 | 351.8 | pass / pass |
| moon tycho | 144.4 | 13,039.0 | 175.4 | 41,802.0 | 110.8 | 615.4 | pass / pass |
| tree arm | 118.7 | 4,235.9 | 209.4 | 16,483.3 | 69.4 | 294.9 | pass / pass |
| xl benchy | 76.8 | 3,364.3 | 141.9 | 8,607.5 | 57.5 | 229.4 | pass / pass |
| xl plate | 337.9 | 18,208.1 | 776.8 | 66,776.3 | 259.6 | 624.3 | pass / pass |
| voron 1 | 102.2 | 3,485.4 | 153.2 | 6,760.1 | 60.8 | 215.0 | pass / pass |
| voron 2 | 96.1 | 3,263.7 | 93.8 | 6,392.2 | 45.6 | 187.3 | pass / pass |
| voron 3 | 245.5 | 10,045.5 | 190.4 | 19,260.9 | 99.8 | 300.3 | pass / pass |
| voron 4 | 176.7 | 8,933.1 | 271.5 | 19,689.6 | 118.7 | 315.4 | pass / pass |
| voron 5 | 115.7 | 9,070.0 | 299.1 | 27,306.3 | 120.1 | 331.2 | pass / pass |
| voron 6 | 93.4 | 4,651.6 | 239.8 | 17,004.0 | 100.3 | 300.0 | pass / pass |
| voron 7 | 346.3 | 12,364.1 | 589.8 | 48,660.9 | 207.7 | 509.8 | pass / pass |
| voron 8 | 271.1 | 14,196.1 | 603.7 | 38,561.4 | 210.2 | 482.0 | pass / pass |
| voron 9 | 46.0 | 1,228.3 | 46.7 | 1,567.3 | 13.8 | 110.6 | pass / pass |
| plattertest | 412.1 | 17,192.6 | 804.2 | 61,555.8 | 220.8 | 559.6 | pass / pass |

each slicer warmed up once on knight. each timed slice used a fresh process and a new output file, with the order reversed every trial. the timer runs from process launch through exit. the firmware vm ran separately on the last file from each slicer for each model. a pass means no findings of severity 2 or higher. the vm checks g-code execution. mesh coverage and print quality are outside this check. the benchmark start code for pancakeslicer omits hotend commands, so the vm skips its temperature checks.

vesta is scaled to 20% to fit the bed. gearbox uses the original orientation and nema23 gearbox uses the rotated benchmark orientation. tree arm uses the arm geometry with supports off. the nine voron plates contain 155 parts. [source stls](../bench/asm.json) and [plate checksums](../bench/plates.sha256) identify the inputs.

## reproduce

linux x86-64 with avx-512 including ifma, vbmi and vbmi2, nasm, gnu ld, a c compiler, git, curl, python 3.11+ and matplotlib. supply the prover v3 firmware vm separately. the setup script builds [panasm](https://github.com/ZimengXiong/PancakeSlicer/tree/8e954c43676a81b61d836ee93e00f2a70ee53fa3) and checks the pancakeslicer download against [dev.sha256](../bench/dev.sha256).

```sh
bash bench/setup_asm.sh
python3 bench/asm.py --vm /path/to/prove_vm_fast
```

the run writes `work/asm.csv`. to render the checked-in results, run `python3 charts/asm.py`.
