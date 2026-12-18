import sys
import winreg

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QWidget

from novalite import VERSION, log
from novalite.i18n import tr
from novalite.ui import prefs, theme
from novalite.ui.controls import Button, Page, Row, Segmented, SpinBox, Status, Switch, Text
from novalite.ui.language import LanguageBox
from novalite.ui.tokens import Size, Space

from .. import updates

# What the X of the window does, kept in the settings as "close". Minimizing always goes to the tray.
ASK, QUIT, TRAY = "ask", "quit", "tray"


def on_close(settings):
    value = settings.value("close", ASK)
    return value if value in (ASK, QUIT, TRAY) else ASK


class Startup:
    """The per-user "run at logon" entry."""
    KEY, VALUE = r"Software\Microsoft\Windows\CurrentVersion\Run", "NovaLitePainel"

    def _command(self):
        own = "" if getattr(sys, "frozen", False) else " -m novalite.ui_painel"
        return f'"{sys.executable}"{own} --tray'

    def _current(self):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.KEY) as key:
                return winreg.QueryValueEx(key, self.VALUE)[0]
        except OSError:
            return None

    def enabled(self):
        return self._current() is not None

    def follow(self):
        """If enabled, makes it open this copy of the program: a new version may be in another folder."""
        if getattr(sys, "frozen", False) and self._current() not in (None, self._command()):
            try:
                self.set_enabled(True)
            except OSError:
                pass        # the old entry stays, and Settings can still change it

    def set_enabled(self, enabled):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.KEY) as key:
            if enabled:
                winreg.SetValueEx(key, self.VALUE, 0, winreg.REG_SZ, self._command())
            elif self.enabled():
                winreg.DeleteValue(key, self.VALUE)


class SettingsPage(Page):
    alerts_changed = Signal(object)         # the low-battery level, or None when that warning is off
    language_changed = Signal()
    icon_changed = Signal()

    def __init__(self, settings, alerts, startup, updates_, export, clear, folder=None):
        super().__init__(tr("Ajustes"), Size.MEASURE)
        self.settings, self.alerts, self.startup, self.updates = settings, alerts, startup, updates_
        self.folder = folder or prefs.folder()
        self.language = LanguageBox(prefs.language(settings))
        self.language.chosen.connect(self._set_language)
        self.box.addWidget(Row(tr("Idioma"), self.language))
        self.theme = Segmented(tr("Tema"), ((tr("Sistema"), theme.SYSTEM), (tr("Claro"), theme.LIGHT_MODE),
                                            (tr("Escuro"), theme.DARK_MODE)), prefs.theme_mode(settings))
        self.theme.changed.connect(lambda mode: prefs.set_theme(settings, mode))
        self.box.addWidget(Row(tr("Tema"), self.theme, tr("Sistema acompanha o tema do Windows.")))
        self.icon = Segmented(tr("Ícone perto do relógio"), ((tr("Bateria"), False), (tr("Número"), True)),
                              settings.value("tray_number", False, type=bool))
        self.icon.changed.connect(self._set_icon)
        self.box.addWidget(Row(tr("Ícone perto do relógio"), self.icon,
                               tr("Número mostra a porcentagem. Por Bluetooth, 60+ é de 60% a 69%.")))
        self.closing = Segmented(tr("Ao fechar a janela"), ((tr("Perguntar"), ASK), (tr("Sair"), QUIT),
                                                            (tr("Segundo plano"), TRAY)), on_close(settings))
        self.closing.changed.connect(lambda choice: settings.setValue("close", choice))
        self.box.addWidget(Row(tr("Ao fechar a janela"), self.closing,
                               tr("Em segundo plano, ele fica perto do relógio, como ao minimizar.")))
        self.autostart = Switch(tr("Iniciar com o Windows"), startup.enabled())
        self.autostart.toggled.connect(self._set_startup)
        self.box.addWidget(Row(tr("Iniciar com o Windows"), self.autostart, tr("Abre só o ícone perto do relógio.")))
        self.startup_status = Status()
        self.box.addWidget(self.startup_status)

        self.section(tr("Avisos"))
        self.low = Switch(tr("Bateria baixa"), settings.value("low", True, type=bool))
        self.box.addWidget(Row(tr("Bateria baixa"), self.low, tr("Avisa no nível abaixo e de novo em 5%.")))
        self.threshold = SpinBox()
        self.threshold.setRange(5, 50)
        self.threshold.setSuffix("%")
        self.threshold.setFixedWidth(88)
        self.threshold.setAccessibleName(tr("Nível do aviso de bateria baixa"))
        self.threshold.setValue(settings.value("threshold", 15, type=int))
        self.box.addWidget(Row(tr("Nível do aviso"), self.threshold, tr("De 5% a 50%.")))
        self.full = Switch(tr("Carga completa"), settings.value("full", False, type=bool))
        self.box.addWidget(Row(tr("Carga completa"), self.full, tr("Avisa quando a carga terminar.")))
        self.joined = Switch(tr("Controle conectado"), settings.value("connect", True, type=bool))
        self.box.addWidget(Row(tr("Controle conectado"), self.joined,
                               tr("Avisa quando ele liga. Pelo dongle, só com o patch da bateria.")))
        self.left = Switch(tr("Controle desconectado"), settings.value("disconnect", True, type=bool))
        self.box.addWidget(Row(tr("Controle desconectado"), self.left,
                               tr("Avisa quando ele desliga ou fica fora de alcance.")))
        for signal in (self.low.toggled, self.full.toggled, self.threshold.valueChanged, self.joined.toggled,
                       self.left.toggled):
            signal.connect(self._change_alerts)

        self.section(tr("Histórico"))
        actions = QWidget()
        row = QHBoxLayout(actions)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(Space.S)
        row.addWidget(Button(tr("Exportar CSV…"), export, "export"))
        row.addWidget(Button(tr("Apagar…"), clear, "delete", "danger"))
        self.box.addWidget(Row(tr("Leituras da bateria"), actions, tr("Ficam só neste computador.")))
        self.history_status = Status()
        self.box.addSpacing(Space.S)
        self.box.addWidget(self.history_status)

        self.section(tr("Sobre"))
        self.box.addWidget(Row("Nova Lite", Text(tr("Versão {version}", version=VERSION), tone=2, wrap=False),
                               tr("Programa não oficial, sem ligação com a GameSir.")))
        self.update_button = Button(tr("Procurar atualizações"), self._update, "refresh")
        self.box.addWidget(Row(tr("Atualizações"), self.update_button, tr("Consulta o GitHub só quando você clica.")))
        self.update_status = Status()
        self.box.addSpacing(Space.S)
        self.box.addWidget(self.update_status)
        self.log_button = Button(tr("Abrir pasta"), self._open_log, "folder")
        self.box.addWidget(Row(tr("Registro de erros"), self.log_button,
                               tr("Para relatar um problema, envie o arquivo {file} desta pasta.", file=log.NAME)))
        self.box.addStretch()
        self.updates.changed.connect(self._show_update)
        self._show_update()
        self._change_alerts()

    def show_close(self):
        """After the question of the window kept an answer."""
        self.closing.group.button(self.closing.values.index(on_close(self.settings))).setChecked(True)

    def low_level(self):
        return self.alerts.threshold if self.alerts.low_enabled else None

    def _change_alerts(self, *_):
        a = self.alerts
        a.low_enabled, a.full_enabled, a.threshold = self.low.isChecked(), self.full.isChecked(), self.threshold.value()
        a.connect_enabled, a.disconnect_enabled = self.joined.isChecked(), self.left.isChecked()
        self.threshold.setEnabled(a.low_enabled)
        for name, value in (("low", a.low_enabled), ("full", a.full_enabled), ("threshold", a.threshold),
                            ("connect", a.connect_enabled), ("disconnect", a.disconnect_enabled)):
            self.settings.setValue(name, value)
        self.alerts_changed.emit(self.low_level())

    def _set_icon(self, number):
        self.settings.setValue("tray_number", number)
        self.icon_changed.emit()

    def _update(self):
        if self.updates.state == updates.AVAILABLE:
            QDesktopServices.openUrl(QUrl(updates.PAGE))
        else:
            self.updates.check()

    def _show_update(self):
        state = self.updates.state
        self.update_button.set_busy(state == updates.BUSY)
        self.update_button.icon_name = "open" if state == updates.AVAILABLE else "refresh"
        self.update_button.setText(tr("Baixar") if state == updates.AVAILABLE else tr("Procurar atualizações"))
        self.update_status.set(*{
            updates.BUSY: ("busy", tr("Procurando…")),
            updates.LATEST: ("success", tr("Você já tem a versão mais recente.")),
            updates.AVAILABLE: ("info", tr("A versão {version} está disponível.", version=self.updates.version)),
            updates.FAILED: ("error", tr("Não foi possível procurar atualizações. Verifique a internet e tente de novo.")),
        }.get(state, ("", "")))

    def _open_log(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))

    def _set_language(self, code):
        if code != prefs.language(self.settings):
            prefs.set_language(self.settings, code)
            self.language_changed.emit()

    def _set_startup(self, enabled):
        self.startup_status.clear()
        try:
            self.startup.set_enabled(enabled)
        except OSError as e:
            self.startup_status.set("error", tr("Não foi possível alterar a inicialização: {error}", error=e))
            self.autostart.blockSignals(True)
            self.autostart.setChecked(not enabled)
            self.autostart.blockSignals(False)
            self.autostart.settle()
