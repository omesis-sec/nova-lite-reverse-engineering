"""Every controller that can be tested: the ones of XInput and one paired by Bluetooth as a DualShock 4."""
from . import ds4, xinput

BLUETOOTH = 4           # the slot after the four of XInput


class Pads:
    def __init__(self):
        self._stream = None

    def connected_slots(self):
        return xinput.connected_slots() + ([BLUETOOTH] if self._bluetooth() else [])

    def _bluetooth(self):
        if self._stream is None or not self._stream.heard:
            self.release()
            if info := ds4.find():
                self._stream = ds4.Stream(info.path)
        return self._stream is not None and self._stream.state is not None      # Windows may keep a device that is gone

    def release(self):
        """Stops listening to Bluetooth."""
        if self._stream:
            self._stream.close()
            self._stream = None

    def get_state(self, slot):
        if slot != BLUETOOTH:
            return xinput.get_state(slot)
        return self._stream.state if self._stream and self._stream.heard else None

    def describe(self, slot):
        """(name, when known; where it is; the standard it follows)"""
        if slot != BLUETOOTH:
            return "", str(slot + 1), "XInput"
        return "GameSir Nova Lite" if self._stream and self._stream.nova else "", "Bluetooth", "DualShock 4"

    def has_vibration(self, slot):
        if slot != BLUETOOTH:
            return xinput.has_vibration(slot)
        return bool(self._stream and self._stream.nova)

    def vibrate(self, slot, left, right):
        if slot != BLUETOOTH:
            return xinput.vibrate(slot, left, right)
        return bool(self._stream and self._stream.vibrate(left, right))
