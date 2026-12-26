# -*- coding: utf-8 -*-
"""
app.py —— にじたま 工具箱（PySide6 深色卡片式界面）

左侧导航：启动游戏 / 刷本 / 设置 / 日志
详细功能说明见同目录的「功能说明.txt」
"""
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import (QByteArray, QRectF, QSize, Qt, QThread, QTimer, QUrl,
                            Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPixmap, QTextCursor)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QFrame,
    QHBoxLayout, QAbstractItemView, QAbstractSpinBox, QGridLayout, QHeaderView, QLabel,
    QListWidget, QListWidgetItem, QScrollArea,
    QStackedWidget, QStatusBar, QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser,
    QVBoxLayout, QWidget,
)

# Fluent 组件。输入类沿用原来的变量名，页面里的读写、信号槽不用改；
# 按钮、对话框这些外观差异大的在下面对应位置逐个换成了 Fluent 版本。
from qfluentwidgets import (
    BodyLabel, CaptionLabel, CardWidget, CheckBox, FluentIcon,
    FluentWindow, InfoBar, InfoBarPosition, LineEdit, MessageBoxBase, Pivot,
    PlainTextEdit, PrimaryPushButton, ProgressBar, PushButton,
    SubtitleLabel, Theme, setTheme, setThemeColor,
)
QLineEdit = LineEdit
QProgressBar = ProgressBar
QPlainTextEdit = PlainTextEdit

import account
import config
import gamebot
import paths
import sessionlog
import updater
import weekdaylog
from version import APP_NAME, VERSION

HERE = paths.HERE
from uiwidgets import (ASSETS, CDP_PORT, svg_pixmap, icon, ConnProbe, ToggleSwitch,
                        CheckList, ChipSpinBox, PlanChip, Card, Accordion, Banner,
                        DataComboBox, SpinBox, DoubleSpinBox)
QComboBox = DataComboBox      # 兼容老代码 addItem(文字, 数据) 的写法
QDoubleSpinBox = DoubleSpinBox   # 带 PySide6 6.12 输入框布局修正的 Fluent 数值框
QSpinBox = SpinBox

GAME_URL = "https://nijitama.app/switchSession/tamacolle"
from ui_common import _button, load_doc


"""独立弹窗、帮助遮罩、登录探测和滚轮区域，保持原类名可导入。"""
class DarkMsg(MessageBoxBase):
    """
    工具箱内弹窗，改用 qfluentwidgets 的 MessageBoxBase：
    标题 + 正文 + 底部按钮，自带深/浅色主题和遮罩。接口与原来保持一致：
      info / warn 只有一个「确定」；confirm 返回 True/False。
    """

    def __init__(self, parent, title: str, text: str,
                 ask=False, ok_text="确定", cancel_text="取消"):
        super().__init__(parent)
        self.setWindowTitle(title)
        title_label = SubtitleLabel(title, self)
        body_label = BodyLabel(text, self)
        body_label.setWordWrap(True)
        body_label.setMinimumWidth(360)
        body_label.setMaximumWidth(520)
        self.viewLayout.addWidget(title_label)
        self.viewLayout.addWidget(body_label)
        self.yesButton.setText(ok_text)
        self.cancelButton.setText(cancel_text)
        if not ask:
            self.hideCancelButton()
        self.widget.adjustSize()

    @staticmethod
    def info(parent, title, text):
        DarkMsg(parent, title, text).exec()

    @staticmethod
    def warn(parent, title, text):
        DarkMsg(parent, title, text).exec()

    @staticmethod
    def confirm(parent, title, text, ok_text="退出", cancel_text="继续刷") -> bool:
        return DarkMsg(parent, title, text, ask=True,
                       ok_text=ok_text, cancel_text=cancel_text).exec() == QDialog.Accepted


class UpdateMsg(MessageBoxBase):
    """
    更新提示：稍后 / 去 Releases 下载 / 立即更新。
    关掉窗口 = 稍后；choice 1 = 立即更新，2 = 去网页。
    """

    def __init__(self, parent, title, text, can_auto=True):
        super().__init__(parent)
        self.choice = 0
        self.setWindowTitle(title)
        title_label = SubtitleLabel(title, self)
        from qfluentwidgets import TextEdit
        self.viewLayout.addWidget(title_label)
        self.notes = TextEdit(self)
        self.notes.setReadOnly(True)
        self.notes.setPlainText(text)
        self.notes.setFixedSize(min(510, max(300, parent.width()-96)), min(310, max(150, parent.height()-230)))
        self.viewLayout.addWidget(self.notes)
        self.yesButton.setText("立即更新")
        self.cancelButton.setText("稍后")
        self.webButton = PushButton()
        self.webButton.setText("去 Releases 下载")
        self.webButton.clicked.connect(lambda: self._pick(2))
        self.buttonLayout.insertWidget(1, self.webButton)
        if can_auto:
            self.yesButton.clicked.connect(lambda: self._pick(1))
        else:
            self.yesButton.hide()
        self.widget.adjustSize()

    def _pick(self, n):
        self.choice = n
        self.accept()


class UpdateProgress(MessageBoxBase):
    """点「立即更新」后显示的下载进度窗（Fluent 遮罩对话框 + ProgressBar）"""

    def __init__(self, parent, version):
        super().__init__(parent)
        self._done = False
        self.setWindowTitle("正在更新")
        self.yesButton.hide()
        self.cancelButton.hide()
        self.buttonGroup.hide()
        head = SubtitleLabel(("正在更新到 v%s" % version) if version else "正在更新", self)
        self.lbl_stage = BodyLabel("正在连接更新服务器…", self)
        self.lbl_stage.setWordWrap(True)
        self.bar = ProgressBar(self, useAni=False)
        self.bar.setFixedHeight(12)
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.lbl_progress = CaptionLabel("正在准备…", self)
        self.viewLayout.addWidget(head)
        self.viewLayout.addWidget(self.lbl_stage)
        self.viewLayout.addWidget(self.bar)
        self.viewLayout.addWidget(self.lbl_progress)
        self.stopButton = PushButton('取消下载')
        self.viewLayout.addWidget(self.stopButton)
        self.widget.setFixedWidth(480)

    def set_stage(self, text):
        self.lbl_stage.setText(text)
        if '下载完成' in text:
            self.stopButton.setEnabled(False)

    def set_progress(self, got, total):
        if total > 0:
            pct = max(0, min(100, int(got * 100 / total)))
            self.bar.setRange(0, 100)
            self.bar.setValue(pct)
            self.lbl_progress.setText("%.1f / %.1f MB（%d%%）" % (
                got / 1048576, total / 1048576, pct))
        else:
            self.bar.setRange(0, 0)
            self.lbl_progress.setText("已下载 %.1f MB" % (got / 1048576))

    def finish(self):
        self._done = True
        self.accept()

    def reject(self):
        if not self._done:
            return
        super().reject()

    def closeEvent(self, e):
        if not self._done:
            e.ignore()
            return
        super().closeEvent(e)


class HelpOverlay(QWidget):
    """
    内置帮助面板：盖在主窗口上面，不另开窗口。
    关闭时发出 closed 信号（带「不再提示」勾选状态）。
    """
    closed = Signal(bool)     # suppress

    def __init__(self, parent, first_run=False):
        super().__init__(parent)
        self.setObjectName("Overlay")
        self.first_run = first_run
        self.suppress_checked = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 30, 40, 30)
        outer.addStretch(1)

        panel = QFrame()
        panel.setObjectName("HelpPanel")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(18, 16, 18, 14)
        pv.setSpacing(10)

        head = SubtitleLabel("欢迎使用 · 使用说明" if first_run else "使用说明")
        pv.addWidget(head)

        if first_run:
            tip = BodyLabel("第一次使用，先看一遍：① 启动游戏并登录　② 刷新关卡 → 开始刷本")
            tip.setWordWrap(True)
            tip.setStyleSheet("color:#60cdff; font-size:14px;")
            pv.addWidget(tip)

        tabs = QTabWidget()
        for title, name in (("使用说明", "使用说明"), ("功能说明", "功能说明")):
            tb = QTextBrowser()
            tb.setOpenExternalLinks(True)
            f = QFont()
            f.setPointSize(11)
            tb.setFont(f)
            tb.document().setDefaultFont(f)
            text = load_doc(name)
            if text.lstrip().startswith("#"):
                tb.setMarkdown(text)
            else:
                tb.setPlainText(text)
            tabs.addTab(tb, title)
        pv.addWidget(tabs, 1)

        row = QHBoxLayout()
        if first_run:
            box = QFrame(); box.setObjectName("SuppressBox")
            bl = QHBoxLayout(box); bl.setContentsMargins(12, 8, 12, 8)
            ck = QCheckBox("下次启动不再自动弹出")
            ck.setObjectName("SuppressCk")
            ck.setCursor(Qt.PointingHandCursor)
            ck.toggled.connect(lambda on: setattr(self, "suppress_checked", on))
            bl.addWidget(ck)
            row.addWidget(box)
        row.addStretch(1)
        close = _button("稍后再说" if first_run else "关闭")
        close.clicked.connect(self._close)
        row.addWidget(close)
        if first_run:
            ok = _button("开始使用", primary=True)
            ok.clicked.connect(self._close)
            row.addWidget(ok)
        pv.addLayout(row)

        outer.addWidget(panel, 8)
        outer.addStretch(1)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 150))

    def show_overlay(self):
        parent = self.parentWidget()
        if parent:
            self.setGeometry(0, 0, parent.width(), parent.height())
        self.show()
        self.raise_()
        self.setFocus()

    def _close(self):
        self.hide()
        self.closed.emit(self.suppress_checked)


class LoginProbe(QThread):
    """启动游戏后看一眼是不是停在登录页，是就用保存的账号登一下"""

    sig_log = Signal(str)
    sig_done = Signal(bool, str)

    def run(self):
        email, pw = account.load()
        if not email or not pw:
            self.sig_done.emit(True, "")
            return
        p = None
        try:
            from playwright.sync_api import sync_playwright
            p = sync_playwright().start()
            _b, _c, page = gamebot.attach(p, CDP_PORT)
            if not gamebot.on_login_page(page):
                self.sig_done.emit(True, "")
                return
            st = gamebot.auto_login(page, email, pw, log=self.sig_log.emit)
            if st == "ok":
                self.sig_done.emit(True, "")
            elif st == "no_cred":
                self.sig_done.emit(True, "")
            else:
                self.sig_done.emit(False, "自动登录没成功，请到【设置】里检查账号密码，"
                                          "或者手动在浏览器窗口里登录一次。")
        except Exception as e:
            self.sig_done.emit(False, f"自动登录出错：{str(e)[:120]}")
        finally:
            try:
                if p is not None:
                    p.stop()
            except Exception:
                pass


class InnerScrollArea(QScrollArea):
    """嵌套在整页滚动区里的小滚动区：滚到尽头也别带动外层页面"""

    def wheelEvent(self, e):
        sb = self.verticalScrollBar()
        if sb is not None and sb.maximum() > sb.minimum():
            super().wheelEvent(e)
        e.accept()
