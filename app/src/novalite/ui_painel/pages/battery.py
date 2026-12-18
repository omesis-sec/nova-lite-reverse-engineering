from PySide6.QtCore import QRectF, QSize
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from novalite.battery.health import BASELINE_CYCLES
from novalite.device import dongle
from novalite.i18n import tr
from novalite.ui import theme
from novalite.ui.controls import Button, Page, Rule, Segmented, Text, box, painter
from novalite.ui.tokens import Space

from ..chart import HistoryChart
from ..scale import ChargeScale

CYCLES = BASELINE_CYCLES + 1


def duration(seconds):
    hours, minutes = divmod(max(0, round(seconds / 60)), 60)
    if not hours:
        return tr("{m} min", m=minutes)
    return tr("{h} h {m} min", h=hours, m=minutes) if minutes else tr("{h} h", h=hours)


def state_text(status):
    if status is None:
        return tr("Procurando o dongle…")
    if status.battery is None:
        if status.cable:           # its battery has not come yet; then a dongle, if any, has no controller
            return tr("Controle pelo cabo")
        if not status.connected:
            return tr("Dongle não conectado")
        if status.patch == dongle.ORIGINAL:
            return tr("Dongle com o firmware original")
        return tr("Controle desligado ou fora de alcance")
    if status.battery.charging:
        return tr("Carregando")
    return tr("Carga completa") if status.battery.percent == 100 else tr("Em uso")


def hint_text(status):
    """What to do when there is no level to show."""
    if status is None:
        return ""
    if status.battery is not None:
        return "" if status.battery.exact else tr("Por Bluetooth, o nível vem em faixas de 10% e não entra no histórico.")
    if status.cable:               # the state says it; the battery comes with the next reading
        return ""
    if not status.connected:
        return tr("Conecte o dongle USB ou ligue o controle por Bluetooth.")
    if status.patch == dongle.ORIGINAL:
        return tr("Esse firmware não informa a bateria. Instale o patch para ver o nível.")
    return tr("Ligue o controle para ver a bateria.")


def _guess(text, estimate):
    return f"{text} ({tr('estimativa inicial')})" if estimate.confidence == "low" else text


def charge_text(battery, charge):
    """The time to a full charge, only while charging with an exact level (through the dongle or by cable) and only when
    there is one to show."""
    if battery is None or not battery.charging or not battery.exact or charge is None or charge.seconds < 60:
        return ""
    return _guess(tr("Carga completa em cerca de {time}", time=duration(charge.seconds)), charge)


def estimate_text(status, estimate, charge=None):
    if status is None or status.battery is None:
        return ""
    if status.battery.charging:
        return charge_text(status.battery, charge)
    if estimate is None:
        return tr("Tempo restante: aprendendo com o seu uso")
    return _guess(tr("Cerca de {time} restantes", time=duration(estimate.seconds)), estimate)


def health_text(health):
    if health.status == "collecting":
        return tr("Coletando dados: {done} de {total} descargas completas", done=health.cycles, total=CYCLES)
    # measured from 80% to 30%: half of a charge
    return tr("Cerca de {percent}% da referência, ou aproximadamente {time} de uso por carga",
              percent=round(health.ratio * 100), time=duration(health.recent_seconds * 2))


class Cycles(QWidget):
    """How many of the discharges needed for the estimate were already measured."""

    def __init__(self):
        super().__init__()
        self.done = 0
        self.setFixedSize(QSize(CYCLES * 28 - 4, 8))

    def set(self, health):
        self.done = min(health.cycles, CYCLES)
        self.setVisible(health.status == "collecting")
        self.update()

    def paintEvent(self, _):
        c = theme.colors()
        with painter(self) as p:
            for i in range(CYCLES):
                box(p, QRectF(i * 28, 0, 24, 8), 3, c.charge if i < self.done else c.line_strong)


class BatteryPage(Page):
    def __init__(self, open_installer):
        super().__init__(tr("Bateria"))
        self._status, self._estimate, self._charge = None, None, None
        now = QWidget()
        now.setFixedHeight(84)
        row = QHBoxLayout(now)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(Space.L)
        self.percent = Text("–", "level", wrap=False)
        self.state, self.estimate = Text("", "subtitle"), Text("", tone=2)
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addStretch()
        column.addWidget(self.state)
        column.addWidget(self.estimate)
        column.addStretch()
        self.installer = Button(tr("Instalar patch"), lambda: open_installer(patch=True), "usb", "primary")
        row.addWidget(self.percent)
        row.addLayout(column, 1)
        row.addWidget(self.installer)
        self.box.addWidget(now)
        self.box.addSpacing(Space.M)
        self.scale = ChargeScale()
        self.box.addWidget(self.scale)
        self.box.addSpacing(Space.XL)

        row = QHBoxLayout()
        row.addWidget(Text(tr("Histórico"), "subtitle", wrap=False))
        row.addStretch()
        self.chart = HistoryChart()
        self.ranges = Segmented(tr("Período"), ((tr("24 h"), 1), (tr("7 dias"), 7), (tr("30 dias"), 30)), 1)
        self.ranges.changed.connect(self.chart.set_days)
        row.addWidget(self.ranges)
        self.box.addLayout(row)
        self.box.addSpacing(Space.M)
        self.box.addWidget(self.chart, 1)

        self.box.addSpacing(Space.L)
        self.box.addWidget(Rule())
        self.box.addSpacing(Space.L)
        row = QHBoxLayout()
        row.setSpacing(Space.XL)
        column = QVBoxLayout()
        column.setSpacing(2)
        self.health, self.cycles = Text(), Cycles()
        column.addWidget(Text(tr("Saúde da bateria"), "strong"))
        column.addWidget(self.health)
        column.addWidget(Text(tr("Estimativa comparada com as primeiras descargas medidas, de 80% a 30%. "
                                 "O controle não informa a capacidade real."), "caption", 2))
        row.addLayout(column, 1)
        row.addWidget(self.cycles)
        self.box.addLayout(row)
        self.box.addSpacing(Space.L)
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(Text(tr("Como é calculado"), "strong"))
        column.addWidget(Text(tr("O tempo restante soma, faixa a faixa de 10%, a mediana do tempo que cada uma levou nas "
                                 "descargas anteriores, só com o controle ligado. Sem histórico, usa o ritmo atual "
                                 "(estimativa inicial). O tempo até a carga completa faz o mesmo com as cargas e só "
                                 "aparece depois de uma carga completa registrada."), "caption", 2))
        self.box.addLayout(column)
        self.set_status(None)

    def set_status(self, status):
        """None: not known yet."""
        self._status = status
        battery = status.battery if status else None
        self.percent.setText(battery.text if battery else "–")
        self.percent.setVisible(battery is not None)
        self.state.setText(state_text(status))
        self.scale.set_battery(battery)
        self.installer.setVisible(bool(status and status.connected and status.battery is None and status.patch == dongle.ORIGINAL))
        self._show_estimate()

    def set_threshold(self, threshold):
        """The low-battery warning, or None when it is off."""
        self.scale.set_threshold(threshold)

    def set_history(self, readings, estimate, health, charge=None):
        self._estimate, self._charge = estimate, charge
        self.chart.set_data(readings)
        self.health.setText(health_text(health))
        self.cycles.set(health)
        self._show_estimate()

    def _show_estimate(self):
        value = hint_text(self._status) or estimate_text(self._status, self._estimate, self._charge)
        self.estimate.setText(value)
        self.estimate.setVisible(bool(value))
