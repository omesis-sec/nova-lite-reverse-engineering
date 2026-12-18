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

A Windows program that shows the Nova Lite's battery by the clock and installs this project's patches. It is in English,
Portuguese, Spanish, German and Simplified Chinese.

**[Download the latest release](https://github.com/omesis-sec/nova-lite-reverse-engineering/releases/latest)**, extract the zip and
run `NovaLite.exe`. There is nothing else to install.

- Shows the controller's battery by the clock, with history, time remaining, time until the charge is complete and low-battery
  warnings.
- Tells you when the controller connects or disconnects.
- Tests the buttons, sticks, triggers and vibration.
- With the controller plugged in by cable, shows the battery while it charges and sets the stick and trigger dead zones and the
  turbo of each button.
- Shows the version of the dongle and the controller and the patches the app wrote.
- Installs GameSir's official firmware on the dongle and the controller, with the patches below if you want them.

### Patches

All of them are optional and off by default. The installer downloads the official firmware from GameSir's page and applies only
what you tick; neither the firmware nor the writing tool is in this repository. To remove a patch, install the firmware again
without it.

| Patch | Device | What changes | Tested on the device |
|---|---|---|---|
| Battery | Dongle | The dongle reports the controller's battery to the PC. Without it, the app shows the battery only with the controller by cable, or on Bluetooth in 10% steps. | Yes |
| Block the turbo shortcut | Controller | M + button no longer turns the turbo on by accident. The turbo stays in the app, by cable. | Yes |
| LED: stepped alerts | Controller | The LED keeps the mode color and blinks twice to warn of the battery: once at 50%, then every 5 min from 25% and every 90 s from 10%. | No |
| LED: color by battery | Controller | The LED color shows the level and changes little by little, from green to yellow and red. It only blinks at 10% or less, every 90 s. | Written; the previous version was watched following the battery |

The two LED modes do not go together; either one works with the turbo block. No patch changes the shutdown that protects the
battery when it runs out.

> [!WARNING]
> Writing firmware has risks. The dongle can become unusable and, if writing the controller fails, it may only be recoverable by
> opening it. So far the program has been tested with one dongle and one controller, on one Windows 11 PC. Read the
> [app's README](app) before installing.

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
