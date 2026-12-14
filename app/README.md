# Nova Lite battery panel and dongle installer

[Versão em português](README.pt-BR.md)

An unofficial Windows program for the GameSir Nova Lite with its USB dongle. It is available in
English, Portuguese, Spanish, German and Simplified Chinese.

- **Panel**: battery level by the clock, history, time remaining, time until the charge is complete, a battery health
  estimate, low-battery warnings, alerts when the controller connects or disconnects, and a button, stick and vibration test,
  with a circularity test for each stick. With the controller plugged in by cable, it changes the dead zone of each stick and
  the turbo of each button. It also works with the controller paired by Bluetooth, where the level comes in 10% steps.
- **Installer**: installs the official firmware on the dongle, with or without the battery patch.

The dongle's original firmware does not report the battery, so seeing it through the dongle needs the patch, and so do the
connection alerts. The controller's firmware is not modified; by cable, the panel only changes its dead zone and turbo
settings, which HOME + START on the controller sets back to the factory ones.

## What you need

64-bit Windows; it was tested on Windows 11. There is nothing else to install.

| To | You need |
|---|---|
| See the battery through the dongle | The dongle with the battery patch |
| See the battery over Bluetooth | The controller in Bluetooth mode (**HOME + B**), paired as "Wireless Controller". No dongle or patch |
| Test the controller | XInput mode, or Bluetooth as above |
| Change the dead zone and the turbo | The controller plugged into the PC by a USB data cable, in XInput mode |
| Install the firmware or the patch | The dongle, an internet connection and administrator rights |

**You do not need to find any firmware or DLL.** The installer downloads them for you.

## Before you start

> [!WARNING]
> Writing firmware can leave the dongle unusable, and there may be no way to recover it. It probably also voids the warranty. You do
> it at your own risk.

- It only supports the dongle's **V16** firmware. Any other file is refused.
- Do not unplug the dongle while it is being written.
- The program is not signed, so Windows may show a SmartScreen warning.

## Installing the firmware

Extract the zip, run `NovaLite.exe`, go to **Dongle** and click **Install firmware**. To include the battery patch, turn it on at the bottom of the first
step. Only the step that writes the firmware asks for administrator rights.

The firmware and the writing tool (`jl_firmware_upgrade_x64.dll`) belong to GameSir and JieLi, so they are not in the zip. The installer
downloads both from the addresses on [GameSir's update page](https://shop.gamesir.com/pages/nova-lite-dongle-and-controller-manual-firmware-update-tutorial)
and only accepts the exact files it knows.

Without internet access, get these on another computer:

1. [The official V16 firmware for the dongle](https://cdn.shopify.com/s/files/1/2241/8433/files/T4N_dog_V16_update_2025-07-16.ufw), a `.ufw` file. In the first step, choose **File on my computer**.
2. [GameSir's manual updater](https://doc.xiaoji.com/ueditor/php/upload/file/20231208/1702035432333431.zip) (35 MB), which contains the DLL. Extract it. When the download of the tool fails, click
   **Choose folder…** and pick the extracted folder.

## Uninstalling

Turn off **Start with Windows** in the settings, quit from the icon by the clock and delete the program's folder. Its data is in
`%LOCALAPPDATA%\NovaLitePainel` and `%LOCALAPPDATA%\NovaLiteInstalador`.

To remove the patch from the dongle, install the firmware again with the patch turned off.

## How it stays safe

- The installer only writes files with a known SHA-256: the original V16 or the patch tested on real hardware.
- It stops if it finds the controller instead of the dongle, more than one device, or a file that does not match the device.
- The panel only sends three read-only queries to the dongle and, during the test, the vibration. To tell the dongle from the controller plugged in by cable, which look the same to Windows, it first sends each one a read-only query. By cable, the controller only gets its settings read, and written or saved when you click **Apply**, **Undo** or **Save**. Battery readings stay on your computer.
- It only uses the internet to download those two files and, when you click **Check for updates**, to ask GitHub for the latest version.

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
