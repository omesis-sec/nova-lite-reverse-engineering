"""The controller however it is connected: through the dongle or by Bluetooth. By cable it is only noticed (`Status.cable`)."""
from dataclasses import replace

from . import ds4, dongle, hid, xinput


def read_status(dongle_status=dongle.read_status, bluetooth_battery=ds4.read_battery):
    status = dongle_status()
    if status.battery is None and (battery := bluetooth_battery()):
        return replace(status, battery=battery, bluetooth=True)
    return status


def present(kinds=dongle.KINDS):
    """What is plugged in or paired right now, without talking to it. A change means it is time to read again.

    It also forgets what the interfaces that left the USB were, so one that comes back at the same path between two
    readings is asked again."""
    found = hid.candidates()
    kinds.keep(info.path for info in found)
    return found, ds4.find(), tuple(xinput.connected_slots())
