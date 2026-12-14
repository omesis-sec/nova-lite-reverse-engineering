"""The panel's log: errors and the few events that help with a report, in painel.log next to its settings.

People may send the file, so it never holds their user name, a path into their profile, a device path (by Bluetooth it carries
the controller's address) or anything read on each poll. The texts are in English and are not translated: they are for whoever
reads the report."""
import logging
import os
import platform
import re
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

NAME = "painel.log"
MAX_BYTES = 1_000_000
BACKUPS = 2
BUDGET, PERIOD = 120, 3600      # lines at most per hour: a fault that repeats on every reading must not fill the file

_root = logging.getLogger("novalite")
_root.addHandler(logging.NullHandler())        # without setup(), as in the tests and the installer's worker, nothing is written
_state = {}


def _path_pattern(path):
    parts = [re.escape(p) for p in re.split(r"[\\/]+", str(path).rstrip("\\/")) if p]
    return r"[\\/]+".join(parts) + r"(?![^\\/\s'\"])"


def private_rules(environ=None):
    """(pattern, replacement) pairs, the most specific first."""
    environ = os.environ if environ is None else environ
    paths = {}
    for name, label in (("USERPROFILE", "~"), ("HOME", "~"), ("APPDATA", "%APPDATA%"), ("LOCALAPPDATA", "%LOCALAPPDATA%")):
        if len(value := environ.get(name, "").strip()) > 3:
            paths[value] = label
    if "USERPROFILE" not in environ:
        paths.setdefault(str(Path.home()), "~")
    rules = [(_path_pattern(p), paths[p]) for p in sorted(paths, key=len, reverse=True)]
    rules += [
        (r"[A-Za-z]:[\\/]+(?:Users|Documents and Settings)[\\/]+[^\\/\r\n'\"]+", "~"),     # another profile
        (r"\\\\[?.]\\[^\s'\",)]+", "<device>"),                                        # \\?\hid#... paths
        (r"\b[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}\b", "<address>"),
    ]
    if len(user := environ.get("USERNAME", "").strip()) >= 3:
        rules.append((r"(?<![\w%])" + re.escape(user) + r"(?!\w)", "<user>"))
    return [(re.compile(p, re.IGNORECASE), r) for p, r in rules]


def scrub(text, rules=None):
    for pattern, replacement in private_rules() if rules is None else rules:
        text = pattern.sub(replacement.replace("\\", "\\\\"), text)
    return text


class _Formatter(logging.Formatter):
    def __init__(self):
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")
        self.rules = private_rules()

    def format(self, record):
        return scrub(super().format(record), self.rules)


class _Budget(logging.Filter):
    """At most `limit` lines per `period`; then one line says how many were left out."""

    def __init__(self, limit=BUDGET, period=PERIOD, clock=time.monotonic):
        super().__init__()
        self.limit, self.period, self.clock = limit, period, clock
        self.start, self.used, self.dropped = clock(), 0, 0

    def filter(self, record):
        now = self.clock()
        if now - self.start >= self.period:
            if self.dropped:
                record.msg = f"({self.dropped} lines left out in the last hour) {record.msg}"
            self.start, self.used, self.dropped = now, 0, 0
        self.used += 1
        if self.used > self.limit:
            self.dropped += 1
            return False
        return True


class Failures:
    """A failure that repeats is one line, with the traceback; when it stops, one more line says how many times it happened."""

    def __init__(self, logger=_root):
        self.logger, self._counts, self._lock = logger, {}, threading.Lock()

    def failed(self, what, exc_info=True):
        """Call from inside the `except` block."""
        with self._lock:
            count = self._counts[what] = self._counts.get(what, 0) + 1
        if count == 1:
            self.logger.warning("%s failed", what, exc_info=exc_info)

    def worked(self, what):
        with self._lock:
            count = self._counts.pop(what, 0)
        if count:
            self.logger.info("%s works again, after %d failure%s", what, count, "" if count == 1 else "s")

    def flush(self):
        with self._lock:
            counts, self._counts = self._counts, {}
        for what, count in counts.items():
            self.logger.info("%s was still failing, %d time%s", what, count, "" if count == 1 else "s")


failures = Failures()


def _excepthook(kind, value, tb):
    _root.error("Unhandled exception", exc_info=(kind, value, tb))
    _call(_state.get("excepthook") or sys.__excepthook__, kind, value, tb)


def _thread_excepthook(args):
    if args.exc_type is not SystemExit:
        name = args.thread.name if args.thread else "?"
        _root.error("Unhandled exception in thread %s", name, exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    _call(_state.get("thread_excepthook") or threading.__excepthook__, args)


def _call(hook, *args):
    try:
        hook(*args)         # what happened before: Qt and Python go on as they did
    except Exception:
        pass


def setup(folder, version):
    """Starts writing to folder/painel.log. Only the panel calls it, once it knows it is the only copy running."""
    if "handler" in _state:
        return _state["handler"]
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(folder / NAME, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8", delay=True)
    handler.setFormatter(_Formatter())
    handler.addFilter(budget := _Budget())
    _root.addHandler(handler)
    _root.setLevel(logging.INFO)
    _state.update(handler=handler, budget=budget, excepthook=sys.excepthook, thread_excepthook=threading.excepthook)
    sys.excepthook, threading.excepthook = _excepthook, _thread_excepthook
    frozen = "exe" if getattr(sys, "frozen", False) else "source"
    _root.info("Panel %s started (%s); %s %s; Python %s", version, frozen, platform.platform(), platform.machine(),
               platform.python_version())
    return handler


def close():
    """Writes what is pending and lets go of the file."""
    handler = _state.pop("handler", None)
    if handler is None:
        return
    failures.flush()
    budget = _state["budget"]
    if budget.dropped:
        dropped, budget.used, budget.dropped = budget.dropped, 0, 0
        _root.info("%d lines left out in the last hour", dropped)
    if sys.excepthook is _excepthook:
        sys.excepthook = _state.get("excepthook") or sys.__excepthook__
    if threading.excepthook is _thread_excepthook:
        threading.excepthook = _state.get("thread_excepthook") or threading.__excepthook__
    _state.clear()
    _root.removeHandler(handler)
    handler.close()
