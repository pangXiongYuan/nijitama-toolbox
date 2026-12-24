# -*- coding: utf-8 -*-
"""
uiwidgets.py —— 通用界面控件

卡片、开关、勾选列表、计划方块这些「跟主窗口无关」的控件放这里，
app.py 只留页面和主窗口，省得一个文件两三千行。

依赖：PySide6、paths、config（PlanChip 要用 ckey）
"""
import sys

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPixmap)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

# 通用外观交给 PySide6-Fluent-Widgets；PlanChip / ChipSpinBox / CheckList / Banner
# 这些带专门交互或自绘的控件仍保留原实现，由 app.py 里的 QSS 统一配色。
from qfluentwidgets import (CardWidget, ComboBox as FluentComboBox,
                            DoubleSpinBox as FluentDoubleSpinBox,
                            SpinBox as FluentSpinBox, SwitchButton)


class DataComboBox(FluentComboBox):
    """Fluent 下拉框的 addItem 第二项是图标，老代码习惯第二项传 userData。

    这里把参数顺序改回 Qt 的老习惯 addItem(显示文字, 数据)，其余 findData /
    currentData / itemData / setItemText 都由 FluentComboBox 自己提供。
    """

    def addItem(self, text, userData=None, icon=None):
        super().addItem(text, icon=icon, userData=userData)


class _SpinEditLayoutFix:
    """qfluentwidgets 1.11.3 的 SpinBox 在 PySide6 6.12 上内部输入框会被布局挤成 1px 宽，
    数字看不见。这里在每次尺寸变化后把输入区摆回左侧、给右边两个步进按钮让位。"""

    def _fix_spin_edit(self):
        le = self.lineEdit()
        if le is None:
            return
        right = 4 + self.upButton.width() + 5 + self.downButton.width() + 4
        le.setGeometry(10, 1, max(12, self.width() - right - 10), self.height() - 2)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fix_spin_edit()

    def showEvent(self, e):
        super().showEvent(e)
        self._fix_spin_edit()


class SpinBox(_SpinEditLayoutFix, FluentSpinBox):
    pass


class DoubleSpinBox(_SpinEditLayoutFix, FluentDoubleSpinBox):
    pass

import config
import paths

HERE = paths.HERE
ASSETS = paths.ASSETS_DIR
CDP_PORT = 9222


def cdp_port_open(port: int = CDP_PORT) -> bool:
    """
    调试端口有没有人在听——用来判断「游戏窗口还在不在」。

    ConnProbe 里一直调的是这个名字，但文件里没有实现（重构时漏了），
    异常被 except 吞掉，界面上就永远显示「未检测到」。
    """
    import socket
    s = socket.socket()
    s.settimeout(0.6)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


_ICON_CACHE = {}


def svg_pixmap(name: str, size: int = 20, color: str = "#95a0b0") -> QPixmap:
    key = (name, size, color)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    p = ASSETS / "icons" / f"{name}.svg"
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    if p.exists():
        try:
            data = p.read_text(encoding="utf-8").replace("#c9cdd4", color)
            r = QSvgRenderer(QByteArray(data.encode("utf-8")))
            painter = QPainter(pm)
            painter.setRenderHint(QPainter.Antialiasing)
            r.render(painter, QRectF(0, 0, size, size))
            painter.end()
        except Exception:
            pass
    _ICON_CACHE[key] = pm
    return pm


def icon(name: str) -> QIcon:
    return QIcon(svg_pixmap(name, 20))




class ConnProbe(QThread):
    """
    后台探测游戏窗口端口。
    本机连 9222 单次要 60ms 左右，放在 UI 线程里每 3 秒顿一下，
    所以丢到后台线程，结果用信号回传。
    """
    sig_result = Signal(bool)

    def __init__(self, port=CDP_PORT, parent=None):
        super().__init__(parent)
        self.port = port

    def run(self):
        try:
            self.sig_result.emit(cdp_port_open(self.port))
        except Exception:
            self.sig_result.emit(False)


class ToggleSwitch(SwitchButton):
    """兼容原有 .toggled 信号的 Fluent 开关。"""

    toggled = Signal(bool)

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        # 原界面开关只有滑块不带 On/Off 文字
        self.setOnText("")
        self.setOffText("")
        self.setChecked(bool(checked))
        self.setText("")
        self.checkedChanged.connect(self.toggled.emit)


class CheckList(QListWidget):
    """
    点整行就能勾选的列表。
    自己处理按下事件、不交给父类：父类会把点击变成「选中」，
    选中又会让 Qt 自动把该项滚到完整可见（点最后一行时列表就跳）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setFocusPolicy(Qt.NoFocus)
        self.setUniformItemSizes(True)

    def mousePressEvent(self, e):
        idx = self.indexAt(e.pos())
        if idx.isValid():
            it = self.item(idx.row())
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
                it.setCheckState(Qt.Unchecked if it.checkState() == Qt.Checked
                                 else Qt.Checked)
                return              # 不调父类：没有选中，就不会自动滚动
        super().mousePressEvent(e)

    def wheelEvent(self, e):
        """鼠标在关卡列表上只滚列表，滚到尽头也别带动外层整页"""
        sb = self.verticalScrollBar()
        if sb is not None and sb.maximum() > sb.minimum():
            super().wheelEvent(e)
        e.accept()


class ChipSpinBox(QSpinBox):
    """
    计划方块里的次数框。
    - 点进去就全选数字：QSpinBox 默认把光标放在点到的位置，经常落在数字前面，
      敲一个数字就变成「新数字 + 旧数字」，得先自己挪光标
    - 关掉右键菜单：这里只有复制/粘贴/全选这类标准项，用不上
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        # 整个数字框都显示文本输入光标，别露出旁边计划块的拖动小手
        self.setCursor(Qt.IBeamCursor)
        le = self.lineEdit()
        if le is not None:
            le.setContextMenuPolicy(Qt.NoContextMenu)
            le.setCursor(Qt.IBeamCursor)

    def focusInEvent(self, e):
        super().focusInEvent(e)
        QTimer.singleShot(0, self.selectAll)   # 等光标落定再全选，不然会被随后的定位覆盖

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        le = self.lineEdit()
        if (e.button() == Qt.LeftButton and le is not None
                and le.geometry().contains(e.position().toPoint())):
            self.selectAll()


class PlanChip(QFrame):
    """
    刷本计划里的一个方块：序号 + 关卡名 + 次数 + 取消。
    没走 Qt 的拖放框架：自己看按下/移动/抬起，松手时把全局坐标交给上层算落在哪个方块上，
    这两个方块的位置直接对调（不是插入挪位），这样次数框一定跟着关卡走，
    也不会出现模型被删两次的问题。
    """

    moved = Signal(int, object)        # 自己是第几个, 松手时的全局坐标
    dragging = Signal(int, object)     # 拖的过程中，随时报自己在哪
    removed = Signal(int)              # 自己是第几个
    timesChanged = Signal(str, int)    # 关卡键, 新次数

    def __init__(self, index, stage, times, draggable=True, parent=None):
        super().__init__(parent)
        self.setObjectName("Chip")
        self.index = index
        self.key = config.ckey(stage)
        self._draggable = draggable
        self._press = None
        self._moved = False
        self._hint = False
        self.setCursor(Qt.OpenHandCursor if draggable else Qt.ArrowCursor)

        self.setFixedHeight(28)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 6, 3)
        lay.setSpacing(6)

        no = QLabel(str(index + 1))
        no.setObjectName("ChipNo")
        no.setFixedWidth(14)
        no.setAlignment(Qt.AlignCenter)

        name = QLabel(stage.get("title", ""))
        name.setObjectName("ChipName")
        name.setMaximumWidth(104)
        if stage.get("sub"):
            name.setToolTip("%s / %s" % (stage.get("title", ""), stage.get("sub")))

        self.spin = ChipSpinBox()
        self.spin.setObjectName("ChipSpin")
        self.spin.setRange(1, 999)
        self.spin.setValue(max(1, int(times)))
        self.spin.setFixedWidth(46)
        self.spin.setFixedHeight(20)
        self.spin.setAlignment(Qt.AlignCenter)
        self.spin.valueChanged.connect(lambda v: self.timesChanged.emit(self.key, v))

        x = QPushButton("✕")
        x.setObjectName("ChipX")
        x.setFixedSize(18, 18)
        x.setToolTip("取消这一关")
        x.clicked.connect(lambda: self.removed.emit(self.index))

        lay.addWidget(no)
        lay.addWidget(name)
        lay.addWidget(self.spin)
        lay.addWidget(x)

    def set_hint(self, on: bool):
        """拖动时高亮「会插到这里」的方块"""
        if self._hint == on:
            return
        self._hint = on
        self.setObjectName("ChipDrop" if on else "Chip")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._draggable:
            self._press = e.position().toPoint()
            self._moved = False
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press is not None:
            if (e.position().toPoint() - self._press).manhattanLength() > 8:
                self._moved = True
            if self._moved:
                self.dragging.emit(self.index,
                                   self.mapToGlobal(e.position().toPoint()))
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._press is not None:
            self.setCursor(Qt.OpenHandCursor if self._draggable else Qt.ArrowCursor)
            if self._moved:
                self.moved.emit(self.index,
                                self.mapToGlobal(e.position().toPoint()))
            self._press = None
        super().mouseReleaseEvent(e)


class Card(CardWidget):
    """Fluent 卡片，保留原工具箱「左图标 + 标题/副标题 + 右侧控件」的排法。"""

    clicked = Signal()

    def __init__(self, icon_name: str, title: str, subtitle: str = "",
                 parent=None, clickable: bool = False):
        super().__init__(parent)
        self.setBorderRadius(10)
        self._clickable = clickable
        self.setClickEnabled(bool(clickable))
        if clickable:
            self.setCursor(Qt.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(14)

        self.ico = QLabel()
        self.ico.setPixmap(svg_pixmap(icon_name, 22))
        self.ico.setFixedSize(26, 26)
        self.ico.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.ico)

        col = QVBoxLayout()
        col.setSpacing(3)
        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("CardTitle")
        col.addWidget(self.lbl_title)
        self.lbl_sub = QLabel(subtitle)
        self.lbl_sub.setObjectName("CardSub")
        self.lbl_sub.setWordWrap(True)
        if subtitle:
            col.addWidget(self.lbl_sub)
        lay.addLayout(col, 1)

        self.right = QHBoxLayout()
        self.right.setSpacing(8)
        lay.addLayout(self.right)

    def mouseReleaseEvent(self, e):
        # CardWidget 自带的 clicked 信号和外层同名信号会重复触发，这里自己发一次
        if self._clickable and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        QFrame.mouseReleaseEvent(self, e)

    def add_right(self, w):
        self.right.addWidget(w)
        return w


class Accordion(CardWidget):
    """可点击展开/收起的 Fluent 卡片，内容区仍可塞任意布局。"""

    def __init__(self, icon_name: str, title: str, parent=None):
        super().__init__(parent)
        self.setBorderRadius(10)
        self._open = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 头部（可点击）
        self.head = QWidget()
        self.head.setCursor(Qt.PointingHandCursor)
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(16, 14, 16, 14)
        hl.setSpacing(14)

        ic = QLabel()
        ic.setPixmap(svg_pixmap(icon_name, 22))
        ic.setFixedSize(26, 26)
        ic.setAlignment(Qt.AlignCenter)
        hl.addWidget(ic)

        self.title = QLabel(title)
        self.title.setObjectName("CardTitle")
        hl.addWidget(self.title)
        hl.addStretch(1)

        self.chev = QLabel()
        self.chev.setPixmap(svg_pixmap("chevron-down", 18))
        self.chev.setFixedSize(20, 20)
        hl.addWidget(self.chev)

        outer.addWidget(self.head)

        # 内容区
        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(56, 0, 16, 16)
        bl.setSpacing(10)
        self.body_layout = bl
        self.body.setVisible(False)
        outer.addWidget(self.body)

        self.head.mousePressEvent = self._toggle

    def _toggle(self, e):
        self.set_open(not self._open)

    def set_open(self, v: bool):
        self._open = bool(v)
        self.body.setVisible(self._open)
        # 箭头旋转用不同图标代替
        self.chev.setPixmap(svg_pixmap("chevron-down" if self._open else "chevron-down", 18))
        self.chev.setStyleSheet("" if not self._open else "margin-top:-2px;")


    def add_layout(self, lay):
        self.body_layout.addLayout(lay)
        return lay


class Banner(QFrame):
    """顶部横幅：优先用 assets/banner.png 做背景，没有就退回渐变"""

    def __init__(self, title: str, subtitle: str, parent=None):
        super().__init__(parent)
        self.setObjectName("Banner")
        self.setMinimumHeight(186)
        self._title = title
        self._sub = subtitle
        self._pix = None
        p = ASSETS / "banner.png"
        if p.exists():
            pm = QPixmap(str(p))
            if not pm.isNull():
                self._pix = pm

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        r = self.rect()
        path = QPainterPath()
        path.addRoundedRect(QRectF(r), 12, 12)
        p.setClipPath(path)

        if self._pix is not None:
            # 等比铺满（超出裁掉），人物不变形
            scaled = self._pix.scaled(r.size(), Qt.KeepAspectRatioByExpanding,
                                      Qt.SmoothTransformation)
            dx = (r.width() - scaled.width()) // 2
            dy = (r.height() - scaled.height()) // 2
            p.drawPixmap(dx, dy, scaled)
            # 左侧压暗，标题才看得清
            ov = QLinearGradient(0, 0, r.width() * 0.75, 0)
            ov.setColorAt(0.0, QColor(0, 0, 0, 170))
            ov.setColorAt(0.45, QColor(0, 0, 0, 95))
            ov.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.fillRect(r, ov)
        else:
            g = QLinearGradient(0, 0, r.width(), r.height())
            g.setColorAt(0.0, QColor("#2b3f6b"))
            g.setColorAt(0.55, QColor("#3a2f56"))
            g.setColorAt(1.0, QColor("#5b3a52"))
            p.fillRect(r, g)

        f = QFont(); f.setPointSize(20); f.setBold(True)
        p.setFont(f)
        ty = r.height() * 0.44
        p.setPen(QColor(0, 0, 0, 130))
        p.drawText(QRectF(30, ty - 15, r.width() - 60, 40),
                   Qt.AlignLeft | Qt.AlignVCenter, self._title)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(28, ty - 17, r.width() - 60, 40),
                   Qt.AlignLeft | Qt.AlignVCenter, self._title)

        if self._sub:
            f2 = QFont(); f2.setPointSize(10)
            p.setFont(f2)
            p.setPen(QColor("#e8ecf5"))
            p.drawText(QRectF(29, ty + 22, r.width() - 60, 30),
                       Qt.AlignLeft | Qt.AlignTop, self._sub)

