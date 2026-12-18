# Changelog

## 0.7.0 (2026-12-18)

### Added

- With the controller plugged in by cable, the **Battery** page and the tray icon show its level and whether it is
  charging, and the full charge notice works. Charges by cable go into the history, so the time to a full charge can
  appear. The page also explains how the estimates are made.
- By cable, the **Controller** page shows and changes the inner and outer dead zone of LT and RT, like the sticks.

### Changed

- The **Dongle** tab is now **Firmware**: the dongle and the controller side by side, each with its version, its
  patches and an **Install firmware** button that opens the installer on that device. The controller's patches are the
  ones this app last wrote to it, since the controller does not report them.
- The battery LED patch of the controller (v2): in the color mode, the color fades from green to red and the LED only
  blinks at 10% or less, every 90 s; in the steps mode, it blinks once at 50%, then every 5 min from 25% and every
  90 s from 10%. In both,
  the level shown never goes back up during a discharge, so the color no longer flickers between two levels.
- Closing the window asks whether to exit or keep running in the background, with "Don't ask again". The
  choice can be changed in **Settings**, under "When closing the window". Minimizing still sends the panel to the tray.
- The installer shows each device's patches on its first step, says which firmware will be written, and tells you when
  this app already wrote the same choice (for the dongle, also when it already has it).
- The READMEs describe the **Firmware** tab, the battery and the trigger dead zones by cable and the LED v2.

## 0.6.0 (2026-12-14)

### Added

- The installer can also write the controller firmware: choose **Dongle** or **Controller** on its first page. For the
  controller, it writes the official V70 after checking by cable that the controller has V70, with optional patches, off by
  default: block the turbo shortcut (M + button and M twice; turbo stays in the **Controller** tab), and the battery LED in
  one of two modes, stepped low battery alerts (more frequent at 25, 15 and 5%) or LED color by battery level. Every image is
  pinned by SHA-256 and tied to its device. The battery protection shutdown is unchanged.

### Changed

- The **Controller** tab no longer says that M + button always changes the turbo: with the turbo patch it does not.
- The READMEs describe the controller installer: what it writes, the optional patches, the risk and the update mode.
- The low battery notices say about how long the battery has left, when the panel has an estimate ("15% left · about
  40 min").

## 0.5.0 (2026-12-14)

### Added

- The panel keeps a small error log (`painel.log`, at most about 3 MB, with no user names or device addresses) to send with a
  problem report. **Settings** > **About** has a button that opens its folder.
- While the controller charges through the dongle, the **Battery** page and the icon near the clock show about how long until
  the charge is complete, learned from earlier charges.
- With the controller plugged in by cable, the **Controller** page shows and changes the inner and outer dead zone of each
  stick and the turbo of each button, with Apply, Undo and Save on the controller.

### Changed

- Notifications now say what happened in the title and the detail below it, with a picture of the battery at its level,
  and no longer say "unofficial" in the header. The window title no longer says it either; it stays in **About**.
- By cable, the **Battery** page and the tray icon say that the panel does not read the battery that way, and the sidebar
  says when the dongle is waiting with the controller off.

### Fixed

- The controller plugged in by cable is no longer taken for the dongle or sent its queries, and the sidebar and the
  **Dongle** page show it.
- Through the dongle, the battery level no longer jumps a point up and down between readings. It only moves when the level
  has really changed.

## 0.4.0 (2026-12-13)

### Added

- Alerts when the controller connects or disconnects, through the dongle (with the battery patch) or by Bluetooth. Both are on,
  and each has its own switch in **Settings**. Through the dongle, a controller that turns off is now noticed in about 4 seconds
  instead of up to 10.
- A circularity test on the **Controller** page. Turn each stick slowly along its edge: the panel draws the outline it reached
  and its average error against a perfect circle, as hardwaretester.com/gamepad does.

### Fixed

- The battery health line no longer claims how long a new controller lasts. No official figure exists.
- When a write fails, the installer no longer promises that the dongle returns to update mode by itself. It now says the write
  did not finish and to reconnect the dongle while holding the button.
- `THIRD_PARTY.md` now lists every third-party file in the zip, including SQLite, libffi and the Microsoft Visual C++ runtime.
  `licenses/` has the notices for the code built into the Qt and Python files.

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
