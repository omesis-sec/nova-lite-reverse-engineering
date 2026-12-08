"""The controller however it is connected: through the dongle or by Bluetooth."""
from dataclasses import replace

from . import ds4, dongle, hid, xinput


def read_status(dongle_status=dongle.read_status, bluetooth_battery=ds4.read_battery):
    status = dongle_status()
    if status.battery is None and (battery := bluetooth_battery()):
        return replace(status, battery=battery, bluetooth=True)
    return status


def present():
    """What is plugged in or paired right now, without talking to it. A change means it is time to read again."""
    return hid.find_dongle(), ds4.find(), tuple(xinput.connected_slots())
