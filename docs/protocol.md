# Vendor protocol (read-only subset)

The controller and the dongle exchange short messages that start with the byte `A5`. The same format is used over Bluetooth and over
USB. This page covers the format and the commands that only read. **Other commands can restart the device, write its settings or
change its pairing, so they are left out on purpose.** Do not try command numbers at random.

## Message format

| Byte | Field | Meaning |
|---|---|---|
| 0 | `A5` | Start marker |
| 1 | length | Total size in bytes, including the marker and the checksum |
| 2 | command | Command number |
| 3 to length − 2 | data | May be empty |
| length − 1 | checksum | Sum of all previous bytes, keeping the lowest 8 bits |

Example: `A5 06 04 3B 00 EA` is a battery reply. The level is `3B` (59%) and the charging flag is `00` (not charging).

Messages too large for one packet are split and start with `A4` instead, but the commands below are all short.

## Where it runs

| Link | Details |
|---|---|
| PC ↔ dongle | USB HID, usage page `0xFF7A`, 64-byte reports |
| Dongle ↔ controller | Bluetooth LE, service `0xFFE0`; writes go to `0xFFE1`, notifications come from `0xFFE2` |

On Windows, the HID write takes 65 bytes: a report ID of `00`, then the message, then zeros. Neither the report ID nor the zeros
count in the length or the checksum.

## Read commands

Both replies were observed on real hardware. The battery reply needs the modified dongle firmware.

| Command | Request | Reply | Meaning |
|---|---|---|---|
| `0x04` | `A5 04 04 AD` | `A5 06 04 <percent> <charging> <checksum>` | Battery. The original dongle replies `A5 05 FF 04 AD` (not supported) |
| `0xE2` | `A5 04 E2 8B` | version (`16` is V16), two other bytes, then the text `ZJ-T4N_DO` | Dongle version and name |

The controller calculates the battery percentage from the voltage, in a straight line: 3.3 V is 0% and 4.2 V is 100%.
