"""Light studio theme. All illustrations are painted locally at the current DPI."""
import math

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QFont, QPixmap
from PySide6.QtWidgets import QWidget

STYLE = """
QWidget {color:#142540; font: 14px "Segoe UI"; }
QMainWindow, QWidget#Shell, QDialog {background:#f2f5fb;}
QFrame#Paper { background:white; border:1px solid #dce3f1; border-radius:16px; }
QFrame#Toolbar { background:white; border:1px solid #dce3f1; border-radius:12px; }
QLabel { background:transparent; }
QLabel#Logo {font-size:19px; font-weight:700; letter-spacing:-0.6px;}
QLabel#Title { font-size:17px; font-weight:700; }
QLabel#Large {font-size:24px; font-weight:700; }
QLabel#Hint { color:#526582; font-size:13px; }
QLabel#Tag { color:#604ad9; font-size:12px; font-weight:700; letter-spacing:1px; }
QLabel#Mint { color:#087461; font-size:13px; font-weight:600; }
QLabel#Error { color:#b5334e; font-weight:600; }
QPushButton, QComboBox, QSpinBox { background:white; border:1px solid #d7dfee;
    padding:6px 11px; border-radius:8px; font-weight:600; min-height:20px; }
QPushButton:hover, QComboBox:hover {background:#efefff; border-color:#ab9ff4;}
QPushButton#Primary, QPushButton:checked {background:#6047db; color:white; border-color:#6047db; }
QPushButton#Primary:hover, QPushButton:checked:hover {background:#4930c1;}
QPushButton#Quiet { background:#f1efff; color:#4a37be; border-color:transparent; }
QPushButton#Quiet:hover {background:#e6e2ff;}
QPushButton:disabled, QPushButton#Primary:disabled, QPushButton#Quiet:disabled {color:#8793ae; background:#eef1f7; border-color:#e6eaf4;}
QComboBox {padding-right:23px;}
QComboBox QAbstractItemView { background:white; selection-background-color:#6047db; selection-color:white; }
QSpinBox {padding:4px; min-width:62px;}
QListView {background:white; border:none; outline:none; padding:0; }
QListView::item {color:#314561; padding:6px 7px; border-radius:7px;}
QListView::item:hover {background:#f3f6fc;}
QListView::item:selected {background:#eeecff; color:#4633bc;}
QListView::indicator {width:16px; height:16px; border:1px solid #899bbd; border-radius:4px; background:white; }
QListView::indicator:checked {background:#6047db; border-color:#6047db; }
QPlainTextEdit, QLineEdit {background:#f8f9fd; border:1px solid #dfe4f1; border-radius:8px; padding:6px;}
QPlainTextEdit {font-size:15px;}
QPushButton:focus, QComboBox:focus, QPlainTextEdit:focus, QSpinBox:focus, QLineEdit:focus {border:1px solid #7051f4;}
QProgressBar {background:#e4e8f3; border:none; border-radius:3px;}
QProgressBar::chunk {background:#6954e5; border-radius:3px;}
QToolTip { background:#182441; color:white; padding:5px; border:0; }
QScrollBar:vertical { background:#f4f6fb; width:9px; border-radius:4px; }
QScrollBar::handle:vertical { background:#bbc5dc; border-radius:4px; min-height:24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {background:transparent;}
QCheckBox { spacing:7px; }
QCheckBox::indicator {width:15px; height:15px; border:1px solid #899bbd; border-radius:4px; background:white;}
QCheckBox::indicator:checked {background:#6047db; border:1px solid #6047db;}
QSlider::groove:horizontal { height:6px; background:#dfe5f2; border-radius:3px; }
QSlider::sub-page:horizontal { background:#6047db; border-radius:3px; }
QSlider::handle:horizontal { background:#6047db; width:16px; height:16px; margin:-5px 0; border-radius:8px; }
QSlider::handle:horizontal:hover { background:#4930c1; }
QTabWidget::pane { background:#f2f5fb; border:1px solid #dce3f1; border-radius:14px; top:-1px; }
QTabWidget::tab-bar { left:6px; }
QTabBar::tab { background:#e7ecf7; color:#3b4f6e; border:1px solid #d5ddee; border-bottom:none;
    border-top-left-radius:10px; border-top-right-radius:10px; padding:8px 16px; margin-right:4px; font-weight:600; }
QTabBar::tab:hover { background:#efefff; color:#4930c1; }
QTabBar::tab:selected { background:#ffffff; color:#6047db; border-color:#dce3f1; }
QListWidget { background:white; border:1px solid #dce3f1; border-radius:14px; padding:6px; outline:none; }
QScrollArea, QWidget#ScrollBody { background:#f2f5fb; border:none; }
"""


def app_icon():
    """Paint a crisp multi-resolution studio icon locally without external binary assets."""
    icon = QIcon()
    for size in (32, 64, 128):
        pix = QPixmap(size, size)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        margin = size * 0.06
        rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
        path = QPainterPath()
        path.addRoundedRect(rect, size * 0.24, size * 0.24)
        grad = QLinearGradient(0, 0, size, size)
        grad.setColorAt(0.0, QColor("#182544"))
        grad.setColorAt(0.55, QColor("#4934bd"))
        grad.setColorAt(1.0, QColor("#735cf0"))
        p.fillPath(path, grad)
        bars = (0.28, 0.54, 0.78, 0.44, 0.68, 0.34)
        bar_w = size * 0.075
        gap = size * 0.055
        total_w = len(bars) * bar_w + (len(bars) - 1) * gap
        x0 = (size - total_w) / 2.0
        for idx, frac in enumerate(bars):
            bh = size * 0.56 * frac
            bx = x0 + idx * (bar_w + gap)
            by = (size - bh) / 2.0
            color = QColor("#8ef5df") if idx in (2, 4) else QColor("#ffffff")
            p.setBrush(color)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(bx, by, bar_w, bh), bar_w / 2, bar_w / 2)
        p.end()
        icon.addPixmap(pix)
    return icon


class Banner(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(88)
        self.setMaximumHeight(98)
        self.describe("LOCAL AUDIOBOOK STUDIO", "Bring a book to life.",
                      "From PDF to chaptered audio, entirely on your computer.", "", "")

    def describe(self, tag, title, subtitle, length, detail):
        self.lines = tag, title, subtitle, length, detail
        self.setAccessibleName(" ".join(self.lines))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 17, 17)
        gradient = QLinearGradient(0, 0, w, h)
        for pos, color in [(0, "#121f38"), (.54, "#242550"), (1, "#463790")]:
            gradient.setColorAt(pos, QColor(color))
        p.fillPath(path, gradient)
        p.setClipPath(path)
        for i in range(40):
            curve = QPainterPath()
            tint = QColor.fromHslF(.69 - i * .002, .91, .77, .40)
            p.setPen(QPen(tint, 1))
            for n in range(0, 540, 3):
                a = (n - 248) / 117
                y = (h * .52 + math.exp(-a*a) * h *
                     (.31 * math.sin(a * 2.8 + .07 * i) + (i - 20) * .008))
                point = QPointF(w - 682 + n, y)
                if n == 0:
                    curve.moveTo(point)
                else:
                    curve.lineTo(point)
            p.drawPath(curve)
        shadow = QLinearGradient(0, 0, w, 0)
        for pos, shade in [(0, "#121f38"), (.38, "#202449"), (.62, "#00202449"),
                           (.81, "#00463790"), (1, "#443789")]:
            shadow.setColorAt(pos, QColor(shade))
        p.fillPath(path, shadow)

        def line(text, x, y, width, size, color, bold=False, right=False):
            font = QFont("Segoe UI")
            font.setPixelSize(size)
            font.setBold(bold)
            p.setFont(font)
            p.setPen(QColor(color))
            align = Qt.AlignRight if right else Qt.AlignLeft
            p.drawText(x, int(y) - 17, int(width), 34, align | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(text, Qt.ElideRight, int(width)))
        tag, name, subtitle, length, detail = self.lines
        line(tag, 24, h/2 - 26, w-270, 11, "#bdb6ff", True)
        line(name, 23, h/2 - 1, w-280, 24, "#ffffff", True)
        line(subtitle, 24, h/2 + 25, w-255, 13, "#e0e5ff")
        if length:
            line("ESTIMATED AUDIO", w-228, h/2 - 26, 204, 11, "#dad7ff", True, True)
            line(length, w-228, h/2 - 1, 204, 24, "white", True, True)
            line(detail, w-228, h/2 + 25, 204, 12, "#96f4df", True, True)
        p.end()
