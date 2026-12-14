# GameSir Nova Lite: reverse engineering a wireless gamepad

[Versão em português](README.pt-BR.md)

I wanted to see my gamepad's battery level on the PC. The controller knew it, but the USB dongle was not passing it along. A small
firmware patch fixed that in one evening.

After that, the project was no longer just about the battery. Over the next four days, the firmware of both devices was fully
decompiled, despite how little public documentation there is on the processors.

```mermaid
flowchart LR
    C["Controller<br/>knows its battery level"] <-->|"Bluetooth LE"| D["USB dongle<br/>did not pass the question on"]
    D <-->|"USB: buttons and sticks"| P["PC"]
    D <-->|"USB: vendor commands"| P
```

**[Read the case study](docs/case-study.md)**

## The app

The battery fix turned into a Windows program that other Nova Lite owners can use. Download the zip from the
[latest release](https://github.com/omesis-sec/nova-lite-reverse-engineering/releases/latest), extract it and run `NovaLite.exe`. There
is nothing else to install. It is in English, Portuguese, Spanish, German and Simplified Chinese.

- Battery level by the clock, with history, time remaining, time until the charge is complete, a battery health estimate and
  low-battery warnings that say how long is left.
- Alerts when the controller connects or disconnects.
- A test for the buttons, sticks, triggers and vibration, and a circularity test for each stick.
- With the controller plugged in by cable, the dead zone of each stick and the turbo of each button.
- An installer that writes GameSir's official firmware: V16 to the dongle, with or without the battery patch, and V70 to the
  controller, with optional patches that block the turbo shortcut or make the LED show the battery level. Neither the firmware nor
  the writing tool is in this repository: the installer downloads them from the addresses on GameSir's update page.

Through the dongle, the battery and the connection alerts need the patch. With the controller paired by Bluetooth (HOME + B), they work
without the dongle or the patch, but the battery comes in 10% steps. Writing firmware can leave the dongle unusable, and if writing the
controller fails, there is no guarantee it can be recovered without opening it. So far the program has only been tested with one
dongle and one controller, on one Windows 11 PC. Read the [app's README](app) before installing.

## Results

| | Controller | Dongle |
|---|---:|---:|
| Chip | JieLi AC695X (pi32v2) | JieLi AC632N (q32s) |
| Functions decompiled | 2,551 | 1,474 |
| Decompiler failures | 0 | 0 |
| Functions with a name | 100% | 100% |
| Parameters with a name | 93% | 86% |

**Tools:** Ghidra, Java, Python and Claude Code.

## What is here

| Folder | Contents |
|---|---|
| [`docs/`](docs) | The [case study](docs/case-study.md), the [firmware map](docs/firmware-map.md) and the [vendor protocol](docs/protocol.md) |
| [`app/`](app) | The source code of the [app](#the-app), with its tests and the script that builds the zip |
| [`ghidra/`](ghidra) | Fixes for the JieLi processor module, and the analysis scripts |
| [`symbols/`](symbols) | Names for functions, parameters and data, by address |

This repository contains no firmware, and the only decompiled code is a short excerpt in the case study. To use the names, you need your own
copy of the firmware (dongle V16, controller V70). The names are interpretations, made without the source code. They help you read the
firmware, not rebuild it.

## Credits

This work stands on the JieLi research of [kagaimiq](https://github.com/kagaimiq) (Andrey Grigoryev), Damien Cauquil at
[Quarkslab](https://github.com/quarkslab/ghidra-jieli), [aleph-void](https://github.com/aleph-void/AV-Ghidra-SLEIGH-JieLi-PI32) and
[Julius Vitkauskas](https://github.com/jvitkauskas/pi32v2-isa). Details are in [NOTICE](NOTICE).

Licensed under [Apache 2.0](LICENSE). This is an independent project, not affiliated with GameSir or JieLi. Changing the
firmware of a device can break it.
