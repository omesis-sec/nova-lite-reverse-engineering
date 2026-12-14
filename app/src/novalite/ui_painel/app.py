"""Panel window, tray icon and program entry."""
import csv
import logging
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QMainWindow, QMenu, QStackedWidget, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from novalite import VERSION, log
from novalite.battery.store import Store
from novalite.device import dongle
from novalite.device.pads import Pads
from novalite.i18n import mark, tr
from novalite.ui import dialogs, icons, prefs, theme
from novalite.ui.controls import Layer
from novalite.ui.tokens import Size
from novalite.ui_instalador.app import Installer, StatusThread

from .controller import ON_BLUETOOTH, ON_DONGLE, PANEL, Controller, Notice
from .icons import battery_icon, notice_icon, number_icon, tooltip
from .nav import Sidebar
from .pages.adjust import Adjuster
from .pages.battery import BatteryPage
from .pages.device import DevicePage
from .pages.settings import SettingsPage, Startup
from .pages.tester import TesterPage
from .poller import Poller
from .single import Listener, may_start
from .updates import Updates

TITLE = mark("Nova Lite Painel")


def controller_off(status):
    """Whether the dongle is known to be without its controller: waiting for it, or with the patch and no battery."""
    return status.battery is None and (status.patch != dongle.ORIGINAL or (status.vid, status.pid) == dongle.WAITING)

events = logging.getLogger(__name__)


class Window(QMainWindow):
    def __init__(self, directory, reader=None, xinput_api=None, startup=None, updates=None, adjuster=None):
        """adjuster: the controller's settings by cable (pages.adjust.Adjuster)."""
        super().__init__()
        self.setMinimumSize(540, 480)
        self.resize(1200, 760)
        self.directory = directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.settings = prefs.load(directory)
        prefs.apply(self.settings)
        self.controller = Controller(directory / "history.db")
        self.poller = Poller(reader)
        self.status, self.exiting, self._clearing = None, False, False
        self._logged = {}          # what the log last said about the dongle and the controller
        self._xinput, self._startup, self._history = xinput_api or Pads(), startup or Startup(), None
        self.updates = updates or Updates()
        self.adjuster = adjuster or Adjuster()          # outside the pages: what it read survives a change of language
        self.nav = self.installer = None
        self.tray, self.menu, self._actions = QSystemTrayIcon(self), QMenu(), []
        self.menu.setWindowFlags(self.menu.windowFlags() | Qt.WindowType.FramelessWindowHint
                                 | Qt.WindowType.NoDropShadowWindowHint)
        self.menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)      # for its rounded corners
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._tray_activated)
        self._build()
        for i in range(self.pages.count()):
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self).activated.connect(lambda row=i: self.nav.setCurrentRow(row))
        QShortcut(QKeySequence("F5"), self).activated.connect(self.poller.refresh)
        if geometry := self.settings.value("window"):
            self.restoreGeometry(geometry)

        QApplication.instance().styleHints().colorSchemeChanged.connect(self._theme)
        self.controller.changed.connect(self.set_status)
        self.controller.history.connect(self._set_history)
        self.controller.notice.connect(self._notify)
        self.poller.status.connect(self.controller.accept)
        self.tray.show()
        self.controller.load()

    def _build(self, row=0):
        """Everything with text in it. Runs again when the language changes."""
        self.setWindowTitle(tr(TITLE))
        self.battery = BatteryPage(self.open_installer)
        self.tester = TesterPage(self._xinput, self.adjuster)
        self.device = DevicePage(self.poller.refresh, self.open_installer)
        self.preferences = SettingsPage(self.settings, self.controller.alerts, self._startup, self.updates,
                                        self.export_history, self.clear_history, self.directory)
        self.preferences.language_changed.connect(lambda: QTimer.singleShot(0, self._rebuild))
        self.preferences.icon_changed.connect(self._show_tray)
        self.preferences.alerts_changed.connect(self.battery.set_threshold)
        self.battery.set_threshold(self.preferences.low_level())
        self.sidebar, self.pages = Sidebar(), QStackedWidget()
        self.nav = self.sidebar.list
        for label, icon, page in ((tr("Bateria"), "battery", self.battery), (tr("Controle"), "pad", self.tester),
                                  (tr("Dongle"), "usb", self.device), (tr("Ajustes"), "settings", self.preferences)):
            self.nav.add(label, icon)
            self.pages.addWidget(page)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.pages.currentChanged.connect(self._update_tester)
        center, layer = QWidget(), Layer()
        columns = QHBoxLayout(center)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(0)
        columns.addWidget(self.sidebar)
        columns.addWidget(layer, 1)
        inside = QVBoxLayout(layer)
        inside.setContentsMargins(1, 1, 0, 0)
        inside.addWidget(self.pages)
        self.setCentralWidget(center)

        self.menu.clear()
        self._actions = []
        for label, icon, action in ((tr("Abrir painel"), "window", self.show_window),
                                    (tr("Atualizar agora"), "refresh", self.poller.refresh), (tr("Sair"), "power", self.leave)):
            item = self.menu.addAction(label)
            item.triggered.connect(lambda _=False, a=action: a())
            self._actions.append((item, icon))
        self.menu.insertSeparator(self._actions[-1][0])
        self._theme()
        self._fit()
        self.set_status(self.status)
        if self._history:
            self._set_history(*self._history)
        self.nav.setCurrentRow(row)

    def _rebuild(self):
        self.tester.set_active(False)
        self._build(self.nav.currentRow())
        self.preferences.language.setFocus()

    def _theme(self, *_):
        for item, icon in self._actions:
            item.setIcon(icons.icon(icon, theme.colors().ink_2))
        self._show_tray()

    def _show_tray(self):
        status = self.status or dongle.Status(False)
        draw = number_icon if status.battery and self.settings.value("tray_number", False, type=bool) else battery_icon
        self.tray.setIcon(draw(status.battery, theme.taskbar_is_light()))
        estimate, charge = (self._history[1], self._history[3]) if self._history else (None, None)
        self.tray.setToolTip(tooltip(status, estimate, charge))

    def set_status(self, status):
        """None: not known yet."""
        self.status = status
        self.battery.set_status(status)
        self.device.set_status(status)
        self.tester.set_dongle(bool(status and status.connected))
        self.adjuster.set_cable(bool(status and status.cable))
        on = bool(status and status.connected)
        wireless = bool(status and status.bluetooth)
        cable = bool(status and status.cable and status.battery is None)      # a battery came through a dongle
        self.sidebar.connection.set(tr("Procurando o dongle…") if status is None else tr("Controle por Bluetooth") if wireless else
                                    tr("Controle pelo cabo") if cable else
                                    tr("Dongle: controle desligado") if on and controller_off(status) else
                                    tr("Dongle conectado") if on else tr("Dongle não conectado"), on or wireless or cable)
        self._show_tray()
        self._log_connection(status)

    def _log_connection(self, status):
        """One line when the dongle comes or goes and when the controller connects or disconnects; nothing per reading."""
        if status is None:
            return
        plugged = (status.vid, status.pid) if status.connected else None
        if plugged != self._logged.get("dongle"):       # its USB identity changes when it finds or loses the controller
            self._logged["dongle"] = plugged
            if plugged:
                known = f", firmware V{status.identity.version}, patch {status.patch}" if status.identity else ""
                events.info("Dongle connected (%04X:%04X%s)", status.vid or 0, status.pid or 0, known)
            else:
                events.info("Dongle removed")
        if status.cable != self._logged.get("cable", False):
            self._logged["cable"] = status.cable
            events.info("Controller by cable %s", "plugged in" if status.cable else "removed")
        # The same reckoning as the connection notices, which waits out a reading that fails or a dongle changing identity.
        state, before = self.controller.alerts.presence.state, self._logged.get("controller")
        if state is None or state == before:
            return
        self._logged["controller"] = state
        if state in (ON_DONGLE, ON_BLUETOOTH):
            events.info("Controller connected %s", "by Bluetooth" if state == ON_BLUETOOTH else "through the dongle")
        elif before in (ON_DONGLE, ON_BLUETOOTH):
            events.info("Controller disconnected")

    def _set_history(self, readings, estimate, health, charge):
        self._history = (readings, estimate, health, charge)
        self.battery.set_history(readings, estimate, health, charge)
        self._show_tray()
        if self._clearing and not readings:
            self._clearing = False
            self.preferences.history_status.set("success", tr("Histórico apagado."))

    def _notify(self, notice):
        """A notification of Windows. Its header is the description of the exe ("Python" when run from the code)."""
        self.tray.showMessage(notice.title, notice.body, notice_icon(notice))

    def open_installer(self, patch=False):
        if self.installer is None:
            events.info("Installer opened%s", " with the patch chosen" if patch else "")
            self.installer = Installer(self, patch)
            self.installer.setWindowModality(Qt.WindowModality.WindowModal)
            self.installer.finished.connect(lambda _: QTimer.singleShot(0, self._installer_closed))
            self.installer.show()
        self.installer.raise_()
        self.installer.activateWindow()

    def _installer_closed(self):
        if self.installer:
            events.info("Installer closed")
            self.installer.deleteLater()
            self.installer = None
            self.poller.refresh()

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def show_window(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        (self.installer or self).activateWindow()

    def _update_tester(self, *_):
        self.tester.set_active(self.isVisible() and not self.isMinimized() and self.pages.currentWidget() is self.tester)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._update_tester()
            if self.isMinimized():
                QTimer.singleShot(0, self._minimized)       # hiding during the event confuses Windows

    def _minimized(self):
        if self.isMinimized() and not self.installer:       # the installer stays within reach, in the taskbar
            self._to_tray()

    def _to_tray(self):
        self.hide()
        if not self.settings.value("tray_notice", False, type=bool):
            self.settings.setValue("tray_notice", True)
            self._notify(Notice(PANEL, tr("O painel continua aberto"),
                                tr("Ele fica perto do relógio. Para encerrar, use Sair no menu do ícone.")))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        narrow = self.width() < Size.NAV_BREAK
        if narrow != self.nav.narrow:
            self.sidebar.set_narrow(narrow)

    def showEvent(self, event):
        super().showEvent(event)
        theme.paint_title_bar(self)
        self._update_tester()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._update_tester()

    def closeEvent(self, event):
        self.settings.setValue("window", self.saveGeometry())
        if self.exiting:
            event.accept()
            return
        event.ignore()
        self._to_tray()

    def export_history(self):
        report = self.preferences.history_status
        path = QFileDialog.getSaveFileName(self, tr("Exportar histórico"), "nova-lite-bateria.csv", "CSV (*.csv)")[0]
        if not path:
            return
        try:
            with Store(self.controller.path) as store, open(path, "w", newline="", encoding="utf-8-sig") as f:
                readings = store.readings()
                writer = csv.writer(f, delimiter=";")
                writer.writerow([tr("data e hora"), tr("bateria (%)"), tr("carregando")])
                writer.writerows((datetime.fromtimestamp(r.ts).isoformat(" ", "seconds"), r.percent,
                                  tr("sim") if r.charging else tr("não")) for r in readings)
            report.set("success", tr("Histórico salvo em {path} (leituras: {count})", path=path, count=len(readings)))
        except OSError as e:
            report.set("error", tr("Não foi possível salvar: {error}", error=e))

    def clear_history(self):
        if dialogs.confirm(self, tr("Apagar todo o histórico?"), tr("As leituras da bateria serão apagadas e a estimativa de saúde "
                           "recomeça do zero. Não dá para desfazer."), tr("Apagar histórico")):
            self._clearing = True
            self.preferences.history_status.set("busy", tr("Apagando…"))
            self.controller.clear.emit()

    def leave(self):
        if self.installer and self.installer.busy:
            self.show_window()
            self.installer.warn_busy()
        else:
            self.shutdown()

    def shutdown(self):
        if self.exiting:
            return
        self.exiting = True
        events.info("Panel closing")
        if self.installer:
            self.installer.done(0)
        for thread in StatusThread.leaving:
            thread.wait()
        self.tester.set_active(False)
        self.tray.hide()
        self.close()
        self.poller.close()
        self.adjuster.close()
        self.controller.close()
        QApplication.instance().quit()


def main(argv=None):
    args = list(sys.argv if argv is None else argv)
    app = QApplication(args)
    theme.setup(app)
    app.setWindowIcon(icons.app_icon())
    app.setApplicationName("Nova Lite Painel")
    app.setQuitOnLastWindowClosed(False)
    if not may_start(VERSION):
        return 0
    log.setup(prefs.folder(), VERSION)
    Startup().follow()
    window = Window(prefs.folder())

    def replaced():
        """By another version of the panel."""
        if window.installer:        # perhaps writing the firmware
            return False
        events.info("Replaced by another version of the panel")
        QTimer.singleShot(100, window.shutdown)         # after the answer is sent
        return True
    _listener = Listener(VERSION, window.show_window, replaced)
    if "--tray" not in args:
        window.show()
    else:
        events.info("Started in the tray")
    app.aboutToQuit.connect(window.shutdown)
    code = app.exec()
    log.close()
    return code
