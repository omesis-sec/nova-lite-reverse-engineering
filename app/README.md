# Nova Lite battery panel and firmware installer

[Versão em português](README.pt-BR.md)

An unofficial Windows program for the GameSir Nova Lite controller and its USB dongle. It is available in
English, Portuguese, Spanish, German and Simplified Chinese.

- **Panel**: battery level by the clock, history, time remaining, time until the charge is complete, a battery health
  estimate, low-battery warnings with the time left, alerts when the controller connects or disconnects, and a
  button, stick and vibration test, with a circularity test for each stick. With the controller plugged in by cable, it changes the dead zone of each stick and
  the turbo of each button. It also works with the controller paired by Bluetooth, where the level comes in 10% steps.
- **Installer**: installs the official firmware on the dongle, with or without the battery patch, and on the controller,
  with optional patches that block the turbo shortcut or make the LED show the battery level.

The dongle's original firmware does not report the battery, so seeing it through the dongle needs the patch, and so do the
connection alerts. The panel never changes the controller's firmware; only the installer does, when you choose the
controller. By cable, the panel only changes its dead zone and turbo settings, which HOME + START on the controller sets back
to the factory ones.

## What you need

64-bit Windows; it was tested on Windows 11. There is nothing else to install.

| To | You need |
|---|---|
| See the battery through the dongle | The dongle with the battery patch |
| See the battery over Bluetooth | The controller in Bluetooth mode (**HOME + B**), paired as "Wireless Controller". No dongle or patch |
| Test the controller | XInput mode, or Bluetooth as above |
| Change the dead zone and the turbo | The controller plugged into the PC by a USB data cable, in XInput mode |
| Install the dongle firmware or the patch | The dongle, an internet connection and administrator rights |
| Install the controller firmware or its patches | The controller with the V70 firmware, a USB data cable, an internet connection and administrator rights |

**You do not need to find any firmware or DLL.** The installer downloads them for you.

## Before you start

> [!WARNING]
> Writing firmware can leave the dongle unusable, and there may be no way to recover it. If writing the controller fails, there is
> no guarantee the controller can be recovered without opening it. It probably also voids the warranty. You do it at your own risk.

- It only supports the dongle's **V16** firmware and the controller's **V70**. Any other file is refused, and the controller is only
  written after it reports V70 by cable.
- Do not unplug the device while it is being written. For the controller, charge the battery first, plug the cable straight into
  the computer and do not touch the controller until it ends.
- The program is not signed, so Windows may show a SmartScreen warning.

## Installing the firmware

Extract the zip, run `NovaLite.exe`, go to **Dongle** and click **Install firmware**. In the first step, choose **Dongle** or
**Controller**. The patches are in the menu at the bottom of that step, all off by default. Only the step that writes the firmware
asks for administrator rights.

### The controller

The installer writes the official V70, alone or with these patches:

- **Block the turbo shortcut**: M + button and M twice no longer change the turbo. The turbo is still set in the panel's
  **Controller** tab, by cable.
- **LED**, in one of two modes. **Stepped alerts**: the LED keeps the mode color and blinks twice every 10 s at 25% battery or
  less, every 7 s at 15% or less and every 4 s at 5% or less. **Color by battery**: the LED color shows the level instead of the
  mode color (green above 50%, yellow up to 50%, orange up to 25%, red up to 10%), with the same alerts.

The patches do not change the shutdown that protects an empty battery. HOME + START does not undo them; installing the firmware
again does.

1. Turn the controller on and plug it in by cable, straight into a USB port, without a hub. The installer checks that it reports V70.
2. When the installer asks for the update mode, turn the controller off and unplug the cable. Hold **M + B + X** (M is below the
   D-pad) and plug the cable back in; let go when the light goes off. The shortcut only works in the first 5 seconds after the
   controller turns on, so it has to be really off.
3. If Windows offers to format a disk called "UBOOT", click **Cancel**.
4. At the end, the controller restarts by itself. The installer cannot tell by cable which patches it has: to check the turbo
   patch, press M + a button and see that the turbo does not change.

### Files from GameSir

The firmware and the writing tool (`jl_firmware_upgrade_x64.dll`) belong to GameSir and JieLi, so they are not in the zip. The installer
downloads both from the addresses on [GameSir's update page](https://shop.gamesir.com/pages/nova-lite-dongle-and-controller-manual-firmware-update-tutorial)
and only accepts the exact files it knows.

Without internet access, get these on another computer:

1. [The official V16 firmware for the dongle](https://cdn.shopify.com/s/files/1/2241/8433/files/T4N_dog_V16_update_2025-07-16.ufw)
   or [the official V70 firmware for the controller](https://cdn.shopify.com/s/files/1/2241/8433/files/T4N_lite_V70_2025-07-16.ufw),
   a `.ufw` file. In the first step, choose **File on my computer**.
2. [GameSir's manual updater](https://doc.xiaoji.com/ueditor/php/upload/file/20231208/1702035432333431.zip) (35 MB), which contains the DLL. Extract it. When the download of the tool fails, click
   **Choose folder…** and pick the extracted folder.

## Uninstalling

Turn off **Start with Windows** in the settings, quit from the icon by the clock and delete the program's folder. Its data is in
`%LOCALAPPDATA%\NovaLitePainel` and `%LOCALAPPDATA%\NovaLiteInstalador`.

To remove the patches, install the firmware again with them turned off.

## How it stays safe

- The installer only writes files with a known SHA-256: the official V16 or V70, or one of their patched versions, each only on
  its own device.
- It stops if it finds a device other than the one you chose, more than one device, or a file that does not match the device.
- The panel only sends three read-only queries to the dongle and, during the test, the vibration. To tell the dongle from the controller plugged in by cable, which look the same to Windows, it first sends each one a read-only query. By cable, the controller only gets its settings read, and written or saved when you click **Apply**, **Undo** or **Save**. Battery readings stay on your computer.
- It only uses the internet to download those files and, when you click **Check for updates**, to ask GitHub for the latest version.

## Battery health

The controller only reports its voltage as a percentage, so the real capacity cannot be measured. The panel times how long the battery
takes to go from 80% to 30% and compares it with the first three discharges it measured. If the battery was already worn then, that
wear is not visible.

## Running from source

Requires Python 3.13 and [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run python -m novalite.ui_painel
uv run pytest
uv run python packaging/build.py
```

Tests that need the original firmware are skipped unless `NOVALITE_DONGLE_UFW` points to it.

## License

Apache-2.0. See [THIRD_PARTY.md](THIRD_PARTY.md) for the components in the release.
