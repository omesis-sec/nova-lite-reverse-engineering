# Changelog

## 0.3.0 (2026-12-08)

### Added

- The icon by the clock can show the battery percentage instead of a drawing. Choose it in **Settings**.
- Hovering over the icon now also shows the time remaining.
- A second low-battery warning, at 5%.
- The vibration test now works over Bluetooth.
- **Check for updates**, in **Settings**. It contacts GitHub only when you click it.

### Changed

- Minimizing the panel now sends it to the icon by the clock, like closing it. It no longer stays in the taskbar.

### Fixed

- **Start with Windows** kept opening the old version after an update to another folder. Opening the new version now fixes it.
- Over Bluetooth, where the battery comes in 10% steps, the low-battery warning showed the lowest value of the step. It now shows the
  whole range, such as 10–19%.
- The installer left a copy of the firmware on the computer after each installation. It now deletes them, including the old ones.

## 0.2.2 (2026-12-08)

- First public version.
