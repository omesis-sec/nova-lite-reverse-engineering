# Firmware map

[Versão em português](mapa-do-firmware.md)

This page shows how the two firmwares are organized, for anyone who wants to read them with the names in [`symbols/`](../symbols).
Everything here comes from reading the code of dongle V16 and controller V70.

## The path of a button press

```mermaid
flowchart TB
    subgraph C["Controller"]
        A["Buttons, sticks and triggers"] --> B["28-byte state"]
    end
    subgraph D["Dongle"]
        E["Copy of the state"] --> F["Report for the current USB mode"]
    end
    B -->|"Bluetooth LE"| E
    F -->|"Switch, XInput or DInput"| G["PC"]
```

1. The controller scans a grid of 3 by 5 buttons, plus four connected directly to the chip. The sticks and triggers are analog and
   go through filtering and calibration.
2. Everything is packed into 28 bytes and sent as one [vendor message](protocol.md).
3. The dongle receives the message, keeps a copy of the state and returns to its main loop. The USB report is built from that copy, not at
   the moment the message arrives.
4. The report depends on the mode. The dongle can appear to the PC as a Switch, XInput or DInput controller.

The state has no battery field, and in Switch mode the dongle fills the report's battery byte with a fixed value.

## What takes up the space

| Area | Controller | Dongle |
|---|---:|---:|
| Radio and Bluetooth | 46% | 46% |
| Operating system, power, memory and other basics | 22% | 35% |
| Reading the inputs and building reports | 9% | 9% |
| Audio | 10% | 0% |
| Firmware updates | 6% | 6% |
| USB | 4% | 5% |
| Encryption | 3% | in the boot ROM |

These are shares of the code, without the boot ROMs, and the grouping is approximate. On the controller, audio takes more room than the
buttons and sticks, with echo cancellation and microphone code.

## Tasks

Both run a small real-time operating system, and their task tables have the same names and priorities. These are the ones that matter
most:

| Task | Priority | Work |
|---|---:|---|
| `zikway_task` | 2 | The product itself: inputs, reports, vibration, battery and settings |
| `btstack` | 2 | Bluetooth protocols |
| `btctrler` | 4 | Bluetooth radio control |
| `sys_event`, `systimer` | 7 | System events and timers |
| `app_core` | 1 | Startup and application messages |

## Battery

At most every 400 milliseconds, the controller measures the voltage and saves the percentage. Off the charger, it reports a low battery
below about 3.5 V, and below 3.3 V the level becomes zero.

A battery request only reads the saved value. Connected straight to the PC over Bluetooth (HOME + B), the controller imitates a DualShock 4
and sends the level along with the buttons, in 10% steps. The code also has the standard Bluetooth battery service, which has not been
tested.

## Where to start reading

| Subject | Controller | Dongle |
|---|---|---|
| Main loop | `zikway_task` (`0x01E3BE36`) | `app_main_task` (`0x01E04F8C`) |
| Startup | `ctrl_entry` (`0x01E00120`) | `app_entry` (`0x01E00120`) |
| Reading the buttons | `gamepad_scan_inputs_build_cmd02_state` (`0x01E37782`) | |
| Stick calibration | `gamepad_analog_calibration_state_machine` (`0x01E38A3E`) | |
| Battery percentage | `battery_mv_to_percent_linear` (`0x01E39458`) | |
| Gamepad state | `a5_gamepad_state_to_big_endian` (`0x01E39866`) | `decode_gamepad_state_be` (`0x01E04722`) |
| Link between the two | `gamepad_bluetooth_event_bridge` (`0x01E3678A`) | `gamepad_ble_client_event_handler` (`0x01E01A3A`) |
| USB modes | `usbd_class_init` (`0x01E34F1E`) | `usbd_class_init` (`0x01E012EC`) |

The least understood part is the radio. Its functions have names, but the chip maker does not publish what most of the radio registers do.
