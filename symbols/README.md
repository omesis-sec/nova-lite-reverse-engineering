# Symbols

Names for dongle firmware V16 and controller firmware V70. Addresses are the ones the processor uses. For the application code,
address = `0x01E00120` + position in `app.bin`.

| Table | Columns | Dongle | Controller |
|---|---|---:|---:|
| `*_functions.csv` | address, name, size in bytes, module | 1,474 | 2,551 |
| `*_parameters.csv` | function address, parameter number (from 1), name | 1,993 | 3,765 |
| `*_data.csv` | address, name, kind (variable or constant) | 878 | 1,587 |

- Most functions belong to the chip maker's Bluetooth, audio and system libraries. The boot ROMs account for 546 of them.
- Functions below `0x01E00000` run from RAM or from the chip's boot ROM. The ROM contents are not in the update files.
- The module column groups functions for navigation. Part of it is inferred from the address.
- Parameter numbers assume the corrected calling convention in [`ghidra/module-patch`](../ghidra/module-patch).

To load the tables into Ghidra, use [`ApplySymbols.java`](../ghidra/scripts/common/ApplySymbols.java).
