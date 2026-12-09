# The gamepad that would not show its battery

[Versão em português](estudo-de-caso.md)

The GameSir Nova Lite connects to the PC through a USB dongle, and in that mode Windows does not know how much battery is left. It sees a
wired controller that is always full.

The controller measures its own battery. The information was getting lost somewhere between it and the PC, inside the firmware of the two
devices, which has no public documentation.

GameSir publishes updates for both. The files are encrypted, but the community had already studied the cipher used by JieLi, the chip
maker, and the key could be recovered from the files themselves. To avoid mistaking garbage for code, it was enough to check the program's
checksums, and they all matched.

## One evening, two patches

On the evening of December 3, 2026, the firmware had been decrypted but was far from readable. The text inside it and a simple
disassembler, written that same evening, were enough to find the cause.

The controller and the dongle exchange [short messages](protocol.md), each with a command number. `0x04` asks for the battery level, and
the controller knows how to answer. But the dongle never asks. And when the PC asks, the dongle replies on its own that it does not know
the command, without checking with the controller.

The fix looked simple. The dongle only had to pass the question one way and the answer the other. Before anything was flashed, I set one
condition: there had to be a way back. So the patch leaves alone the part of the dongle that receives updates, to allow GameSir's original
file to be flashed again. Some risk remained, because the program being changed is also the one that notices the update button.

The new code replaced a block that the program never runs. It took 22 changed bytes, flashed with GameSir's own updater, which has its
buttons in Chinese. The dongle worked again and the controller connected, but the battery level did not show up.

Vibration gave a clue. It also goes from the dongle to the controller, and it still worked, so the controller was receiving messages. A
diagnostic version confirmed that the battery request was leaving the dongle. What remained was the way back.

The dongle talks to the PC over more than one channel. One carries the buttons and sticks, another carries the vendor's commands, and a
variable says which to use. It still held the value left by the buttons, so the battery reply was going out on the wrong channel.

The second patch picks the right channel before replying. With it came the first reading:

```text
A5 06 04 3B 00 EA
```

`3B` is hexadecimal for 59. The controller was at 59%, and the PC finally knew it, less than two hours after the search began. Buttons,
vibration and reconnection kept working as before.

## No longer just about the battery

Fixing the battery meant reading only a small part of the firmware. The next day, work started on the rest.

[Ghidra](https://github.com/NationalSecurityAgency/ghidra) turns machine code into something close to C, as long as it knows the
processor. For JieLi chips, it depends on a [community module](https://github.com/aleph-void/AV-Ghidra-SLEIGH-JieLi-PI32). With that
module, it found 185 functions in the dongle, far fewer than there should be.

The chip uses only 25 bits of a call address and drops the rest. The module did not, so calls to functions in the chip's internal memory
ended up at addresses that do not exist. With that line corrected, Ghidra found 826 functions.

In the controller, the problem was different. Some functions did not end and ran into the next one, because the module did not recognize
one form of the return instruction.

The main fixes are [in a list](../ghidra/README.md#what-the-module-fixes-change). With them and the analysis scripts, both firmwares
decompiled completely, with no failures.

## The part that was not in the files

One part was still missing. The chip leaves the factory with a program stored inside it, the ROM, which no update includes. The firmware
calls functions in the ROM all the time, but the files only show their addresses.

These chips have an update mode that accepts commands over USB, and the community had already
[documented](https://github.com/kagaimiq/jl-uboot-tool) many of them. One of the commands reads memory. When it was pointed at the dongle's
ROM, the chip froze.

On ordinary memory, the same command worked. The way out was to bring the ROM there, with a 26-byte program that copied one block at a time
to a place the command could read. Nine minutes after the first failure, all 28 KB were on the PC. The program only ever lived in temporary
memory, which is erased when the dongle is unplugged.

Confirmation came from the dongle's startup program, which had never been fully unpacked. It is compressed using the ROM as a reference, and
without it 1,668 of its 6,156 bytes were missing. With it, none were.

The controller took one more step. Because it has a battery, unplugging the cable does not take it out of update mode, so a second program
had to restart it at the end.

## Naming 4,025 functions

Decompiled code comes without names. The function that calculates the battery percentage, for example, shows up as `FUN_01e39458`, and
there were 4,025 functions to identify.

Some were recognized by the log messages left in the firmware. Many others came from JieLi's public SDK. Comparing text and calls showed
which parts were the chip maker's libraries. The rest came from reading the code, function by function, with help from AI.

A wrong name does more harm than no name, because it misleads the next reader. So every proposal carried its evidence and a confidence
level, a script rejected the ones that did not match the code, and the weakest were left out. The scripts needed checking too. One of them
was deleting parameters without warning, which only showed up when the functions were compared before and after.

The difference shows in a small piece of the controller's code. At first, Ghidra displayed it like this:

```c
uVar1 = Ram001e5044;
if (((uVar1 & 0x40) == 0) && ((bRam000063d8 & 1) != 0)) {
  bRam000063d8 = 0;
  FUN_01e22b7a(&UNK_01e50a64,0);
  FUN_01e358ba(2);
}
return uVar3;
```

After the fixes and the names, it became this:

```c
portb_input = JL_PORTB.IN;
if (((portb_input & 0x40) == 0) && ((g_usb_battery_connection_flags & 1) != 0)) {
  g_usb_battery_connection_flags = 0;
  ctrl_log_printf("on_battery_evt=%d",0);
  gamepad_set_application_state(2);
}
return battery_event;
```

Now it can be read. `JL_PORTB.IN` reads the chip's pins, and one of them shows whether the cable is connected. If the controller was
plugged into a PC and the cable comes out, it notes that in the log and turns off.

## What the code says about the controller

Reading the code also showed how the device itself works.

For players, what matters most is speed. Through the dongle, the controller sends its state 125 times per second, against a thousand over
the cable. [Gamepadla's measurements](https://gamepadla.com/gamesir-nova-lite.html), made with an earlier firmware, are close: about 120 and 940.

There is also no motion sensor, and GameSir [does not list one](https://gamesir.com/support/manuals/gamesir-nova-lite). Even so, the protocol sets
aside space for an accelerometer and a gyroscope. Those fields always carry the same values, as if the controller were lying still on a
table.

The Bluetooth mode is in the manual, under the name "DS4", after the PlayStation 4 controller. The code showed how far the imitation
goes: with HOME + B, the controller uses Sony's own identification and sends its data in Sony's format. This one was confirmed in
practice.

## Conclusion

The battery came down to a few dozen bytes. Everything else came from wanting to understand what was around them.

The level now shows in an icon next to the Windows clock. The program behind it is [in this repository](../app), and other people can
install it. The Ghidra fixes are already here and may save some work for anyone who opens up another device with a JieLi chip.
