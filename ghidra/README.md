# Ghidra fixes and scripts

| Folder | Contents |
|---|---|
| `run.py` | Runs everything with one command |
| `module-patch/` | One patch for the JieLi processor module |
| `scripts/common/` | Scripts for both firmwares |
| `scripts/dongle/`, `scripts/controller/` | Scripts for one firmware |
| `config/` | Memory map, chip registers, known labels and hand-checked corrections for each firmware |

## What the module fixes change

| Symptom | Cause | Effect of the fix |
|---|---|---|
| Calls pointed to addresses that do not exist | The chip uses only 25 bits of a call address; the module did not cut off the rest | On the dongle, Ghidra went from 185 to 826 functions found |
| Functions had the wrong parameters | The module did not list the registers in the order the compiler uses them | Parameters became consistent between a function and its callers |
| 64-bit values came out in pieces | Register pairs were handled as a single block | Most of the `CONCAT` fragments disappeared |
| Loops looked endless or split in two | The hardware loop instruction (`rep`) was described incompletely | Functions stopped breaking in the middle of a loop |
| Functions ran into the next one | One form of the return instruction was not recognized | The controller's last decompiler failure was solved |

Two kinds of decompiler output show that it is misreading the processor. The fixes and the scripts reduced both:

| | Controller | Dongle |
|---|---:|---:|
| Register fragments (`CONCAT`) | 1,794 → 312 | 563 → 202 |
| Values from an unknown source (`extraout_`) | 1,210 → 38 | 488 → 17 |

These numbers are from the full project, which also had the boot ROMs and more types from the JieLi SDK.

## Requirements

- Ghidra 12.1.4, JDK 21 and Python 3.
- The [aleph-void JieLi module](https://github.com/aleph-void/AV-Ghidra-SLEIGH-JieLi-PI32/releases) for Ghidra 12.1.4
  (`ghidra_12.1.4_PUBLIC_20261027_JieLi.zip`).
- Your own copy of `app.bin`, extracted from the dongle V16 or controller V70 update.
  [jl-misctools](https://github.com/kagaimiq/jl-misctools) unpacks JieLi firmware. The setup scripts check the SHA-256 in
  `config/*/memory_map.json`, so a different version is refused.

## Install the module fixes

From the `JieLi` folder inside `Ghidra/Processors`:

```sh
patch -p1 < jieli-module-fixes.patch
<ghidra>/support/sleigh data/languages/pi32v2.slaspec
<ghidra>/support/sleigh data/languages/q32s.slaspec
```

## Run

```sh
python run.py dongle <ghidra-folder> <app.bin> <output-folder>
python run.py controller <ghidra-folder> <app.bin> <output-folder>
```

The decompiled code is written to `decomp_all.c`, and the Ghidra project is saved in the `project` subfolder. Ghidra does not accept an
output folder whose path has a name starting with a dot.

A run from scratch, with a fresh Ghidra and only the files in this repository, gives:

| | Controller | Dongle |
|---|---:|---:|
| Functions found | 2,431 of 2,431 | 1,103 of 1,103 |
| Decompiler failures | 0 | 0 |
| Time | 8 minutes | 22 minutes |

The tables in [`symbols/`](../symbols) have 120 and 371 more functions, all from the boot ROMs, which the update files do not contain. The
other 55 ROM functions listed there are already in the counts above.

## What it does

1. **Sets up the memory:** `SetupDongle` or `SetupCtrl`, before the analysis.
2. **Finds the code:** `SeedCode` or `SeedCtrl`.
3. **Repairs the flow:** jump tables, lost references, split functions and data decoded as code.
4. **Applies the names:** `ApplySfr` for the chip registers, so that `DAT_001e0500` becomes `JL_TIMER1.CON`, and `ApplySymbols` for
   everything else, with the tables in [`symbols/`](../symbols).
5. **Repairs parameters and results:** `ApplySignatures`, `ApplyCallFacts`, `FixParams`, `FixReturns` and `FormatCalls`.
6. **Exports:** `ExportDecomp` or `ExportDecompCtrl`.

Most of step 3 and all of the rest run on the saved project, without Ghidra's automatic analysis, which can undo some repairs. The exact
order is in [`run.py`](run.py). The remaining `Apply*` scripts read tables that are not published here, such as more types from the JieLi
SDK.
