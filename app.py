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

from PySide6.QtCore import (QByteArray, QRectF, QSize, Qt, QThread, QTimer, QUrl,
                            Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPixmap, QTextCursor)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFrame,
    QHBoxLayout, QAbstractItemView, QAbstractSpinBox, QGridLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSpinBox,
    QStackedWidget, QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser,
    QVBoxLayout, QWidget,
)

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
                        CheckList, ChipSpinBox, PlanChip, Card, Accordion, Banner)

GAME_URL = "https://nijitama.app/switchSession/tamacolle"

# 副本入口（显示名 / 内部键）都在 gamebot.ENTRIES 里，界面只读那张表
ENTRIES = gamebot.ENTRIES
CHAPTERED = gamebot.CHAPTERED

WINDOW_PRESETS = [
    ("small", "小窗口（960 × 540）", 960, 540, False),
    ("max", "全屏（最大化）", 0, 0, True),
]

# 浏览器自身的标题栏+地址栏大约占这么高（实测 92px）
CHROME_UI_H = 92

def game_day(offset_hours: int = 0) -> str:
    """
    游戏日：按自然日算，0 点换天。

    游戏本体也是 0 点更新，两边一致，不用再对时差。
    """
    from datetime import datetime, timedelta
    return (datetime.now() + timedelta(hours=offset_hours)).strftime("%Y-%m-%d")


def cdp_port_open(port=CDP_PORT) -> bool:
    """
    轻量检查：只看端口通不通（本地 TCP，几微秒）。
    用来做 2 秒一次的轮询，避免每次都发 HTTP 请求卡住 UI。
    """
    s = socket.socket()
    s.settimeout(0.05)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def cdp_alive(port=CDP_PORT) -> bool:
    try:
        import json as _json
        import urllib.request as _ur
        with _ur.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=0.8) as r:
            data = _json.loads(r.read().decode("utf-8", "ignore"))
            return bool(data.get("webSocketDebuggerUrl"))
    except Exception:
        return False


QSS = """
QWidget { color: #d7dae0; font-size: 15px; }
QMainWindow, QWidget#Root { background: #1b1c1f; }
QWidget#Sidebar { background: #16171a; border-right: 1px solid #23252a; }
QLabel#AppTitle { color: #f0f2f5; font-size: 17px; font-weight: 600; padding: 4px 6px; }
QLabel#AppVer {
  color: #cfd6e2; font-size: 13px; background: #262a31;
  border: 1px solid #343a45; border-radius: 7px; padding: 2px 9px;
}

QPushButton#Nav {
  text-align: left; padding: 9px 12px; border: none; border-radius: 8px;
  color: #9aa1ad; font-size: 15.5px;
}
QPushButton#Nav:hover { background: #202226; color: #e8eaee; }
QPushButton#Nav:checked { background: #262a31; color: #ffffff; font-weight: 600; }

QFrame#Card { background: #24262b; border: 1px solid #2c2f35; border-radius: 10px; }
QLabel#CardTitle { color: #eceef2; font-size: 15.5px; }
QLabel#CardSub { color: #858c99; font-size: 13.5px; }

QFrame#Banner { border-radius: 12px; }

QPushButton#Primary {
  background: #3d6ff2; color: #ffffff; border: none; border-radius: 8px;
  padding: 10px 18px; font-size: 15px;
}
QPushButton#Primary:hover { background: #4d7cff; }
QPushButton#Primary:disabled { background: #32353b; color: #6b7280; }

QPushButton#Ghost {
  background: #2b2e34; color: #d7dae0; border: 1px solid #34383f; border-radius: 8px;
  padding: 9px 18px;
}
QPushButton#Ghost:hover { background: #33373e; }
QPushButton#Ghost:disabled { color: #6b7280; }

QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {
  background: #1e2024; border: 1px solid #32353c; border-radius: 7px;
  padding: 7px 10px; min-height: 22px; color: #e3e6ea;
}
QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QLineEdit:hover { border-color: #454a53; }
QLineEdit:focus { border-color: #4d7cff; }
QLineEdit:disabled { color: #6b7280; }
QComboBox::drop-down { border: none; width: 22px; }
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width: 0px; border: none; }
QComboBox QAbstractItemView {
  background: #23252a; border: 1px solid #34383f; selection-background-color: #3d6ff2;
  color: #e3e6ea; outline: none;
}

/* 右键菜单：日志框、输入框的「复制/全选」都用 QMenu，不给样式就是系统白底 */
QMenu {
  background: #23252a; border: 1px solid #34383f; border-radius: 8px;
  padding: 4px; color: #e3e6ea;
}
QMenu::item {
  padding: 5px 24px 5px 18px; border-radius: 5px; background: transparent;
}
QMenu::item:selected { background: #2b3f6e; color: #ffffff; }
QMenu::item:disabled { color: #6d727b; }
QMenu::separator { height: 1px; background: #34383f; margin: 4px 10px; }

QListWidget {
  background: #1e2024; border: 1px solid #32353c; border-radius: 7px;
  color: #e3e6ea; padding: 4px; outline: none;
}
QListWidget::item { padding: 4px 6px; border-radius: 5px; }
QListWidget::item:hover { background: #262a31; }
QListWidget::item:selected { background: #2b3f6e; color: #ffffff; }
QListWidget::indicator {
  width: 15px; height: 15px; border: 1px solid #5b6270;
  border-radius: 3px; background: #1b1c1f;
}
QListWidget::indicator:hover { border-color: #5b8bff; }
QListWidget::indicator:checked {
  background: #2f6bd6; border-color: #5b8bff;
  image: url("@ASSETS@/icons/check-on.svg");
}

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }

QFrame#Chip {
  background: #23262c; border: 1px solid #34383f; border-radius: 8px;
}
QFrame#Chip:hover { border-color: #4a505a; }
QFrame#ChipDrop {
  background: #26324a; border: 1px dashed #5b8bff; border-radius: 8px;
}
QSpinBox#ChipSpin {
  background: #17181b; border: 1px solid #3a3f47; border-radius: 5px;
  color: #e3e6ea; padding: 0px 2px; min-height: 16px;
}
QSpinBox#ChipSpin::up-button, QSpinBox#ChipSpin::down-button {
  width: 13px; border: none; background: transparent;
}
QLabel#ChipNo { color: #8fb4ff; font-weight: 600; }
QLabel#ChipName { color: #e3e6ea; }
QPushButton#ChipX {
  background: transparent; border: none; color: #7c828d; font-size: 14px;
  padding: 0px;
}
QPushButton#ChipX:hover { color: #ff8a8a; }

QProgressBar {
  background: #33363c; border: none; border-radius: 6px; height: 12px; text-align: center;
  color: transparent;
}
QProgressBar::chunk { background: #3d6ff2; border-radius: 6px; }

QPlainTextEdit {
  background: #16171a; border: 1px solid #2c2f35; border-radius: 8px;
  color: #b9bec7; padding: 8px;
}

QLabel#State { color: #9aa1ad; font-size: 14.5px; padding: 2px; }
QLabel#Hint { font-size: 13.5px; }

QDialog { background: #1b1c1f; }
QDialog QLabel { color: #d7dae0; }

QFrame#SuppressBox {
  background: #262a31; border: 1px solid #3a414d; border-radius: 8px;
}
QCheckBox#LoopCk {
  color: #9fc0ff; font-size: 15px; font-weight: 600; spacing: 10px; padding: 4px 10px;
  border: 1px solid #3a4a6b; border-radius: 8px; background: #202634;
}
QCheckBox#LoopCk:hover { border-color: #5b8bff; color: #cfe0ff; }
QCheckBox#LoopCk::indicator {
  width: 20px; height: 20px; border: 2px solid #6b7688;
  border-radius: 5px; background: #1b1c1f;
}
QCheckBox#LoopCk::indicator:checked {
  background: #4d7cff; border-color: #4d7cff; image: none;
}
QCheckBox#SuppressCk { color: #eef1f5; font-size: 15px; spacing: 10px; padding: 2px; }
QCheckBox#SuppressCk::indicator {
  width: 20px; height: 20px; border: 2px solid #6b7688;
  border-radius: 5px; background: #1b1c1f;
}
QCheckBox#SuppressCk::indicator:hover { border-color: #5b8bff; }
QCheckBox#SuppressCk::indicator:checked {
  background: #4d7cff; border-color: #4d7cff;
  image: none;
}
QTextBrowser {
  background: #16171a; border: 1px solid #2c2f35; border-radius: 8px;
  color: #d7dae0; padding: 14px; font-size: 17px;
}
QTabWidget::pane { border: 1px solid #2c2f35; border-radius: 8px; top: -1px; }
QTabBar::tab {
  background: #202226; color: #9aa1ad; padding: 7px 16px; margin-right: 4px;
  border-top-left-radius: 8px; border-top-right-radius: 8px;
}
QTabBar::tab:selected { background: #2b2f36; color: #ffffff; }
QTabBar::tab:hover { color: #e8eaee; }
QScrollBar:vertical { background: #14161a; width: 8px; margin: 12px 2px; border-radius: 4px; }
QScrollBar::handle:vertical { background: #e8eaee; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #ffffff; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: #14161a; height: 8px; margin: 2px 12px; border-radius: 4px; }
QScrollBar::handle:horizontal { background: #e8eaee; border-radius: 4px; min-width: 24px; }
QScrollBar::handle:horizontal:hover { background: #ffffff; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""

# 图标路径要用绝对路径：打包后程序所在目录会变
QSS = QSS.replace("@ASSETS@", str(ASSETS).replace("\\", "/"))


def app_icon() -> QIcon:
    """
    程序图标：把 app.ico（或 app.png）放进 assets/ 就会自动生效。
    优先级：app.ico > app.png > app.jpg > 内置 svg
    """
    for name in ("app.ico", "app.png", "app.jpg"):
        p = ASSETS / name
        if p.exists():
            ic = QIcon(str(p))
            if not ic.isNull():
                return ic
    p = ASSETS / "icons" / "gamepad-2.svg"
    if p.exists():
        return QIcon(svg_pixmap("gamepad-2", 64))
    return QIcon()


def load_doc(name: str) -> str:
    """
    读取说明文档。
    查找顺序：程序目录 → docs 子目录 → 打包内置资源。
    所以你可以把自己写的 使用说明.txt 放在 exe 旁边直接覆盖内置版。
    """
    cands = [paths.HERE / f"{name}.md", paths.HERE / f"{name}.txt",
             paths.HERE / "docs" / f"{name}.md", paths.HERE / "docs" / f"{name}.txt"]
    res = paths.resource_dir()
    if res != paths.HERE:
        cands += [res / "docs" / f"{name}.md", res / "docs" / f"{name}.txt",
                  res / f"{name}.md", res / f"{name}.txt"]
    for p in cands:
        if p.exists():
            try:
                return p.read_text(encoding="utf-8")
            except Exception:
                pass
    return f"（找不到说明文件：{name}）\n\n你可以自己新建一个 {name}.txt 放在程序旁边。"


class DarkMsg(QDialog):
    """
    工具箱内弹窗（替代系统 QMessageBox，保证深色主题下文字清晰）
      ask=True   -> 确定/取消，返回 bool
      ask=False  -> 只有确定
    """

    def __init__(self, parent, title: str, text: str,
                 ask=False, ok_text="确定", cancel_text="取消"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(420)
        self.setStyleSheet(QSS)

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(14)

        head = QLabel(title)
        head.setStyleSheet("color:#f0f2f5; font-size:17px; font-weight:600;")
        v.addWidget(head)

        body = QLabel(text)
        body.setWordWrap(True)
        body.setStyleSheet("color:#b9bec7; font-size:14.5px; line-height:150%;")
        v.addWidget(body)

        row = QHBoxLayout()
        row.addStretch(1)
        if ask:
            no = QPushButton(cancel_text)
            no.setObjectName("Ghost")
            no.clicked.connect(self.reject)
            row.addWidget(no)
        ok = QPushButton(ok_text)
        ok.setObjectName("Primary")
        ok.clicked.connect(self.accept)
        ok.setDefault(True)
        row.addWidget(ok)
        v.addLayout(row)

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


class UpdateMsg(QDialog):
    """
    更新提示：稍后 / 去 Releases 下载 / 立即更新。
    关掉窗口 = 稍后；choice 1 = 立即更新，2 = 去网页。
    """

    def __init__(self, parent, title, text, can_auto=True):
        super().__init__(parent)
        self.choice = 0
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(480)
        self.setStyleSheet(QSS)

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(14)

        head = QLabel(title)
        head.setStyleSheet("color:#f0f2f5; font-size:17px; font-weight:600;")
        v.addWidget(head)

        body = QLabel(text)
        body.setWordWrap(True)
        body.setStyleSheet("color:#b9bec7; font-size:14.5px; line-height:150%;")
        v.addWidget(body)

        row = QHBoxLayout()
        row.addStretch(1)
        later = QPushButton("稍后")
        later.setObjectName("Ghost")
        later.clicked.connect(self.reject)
        row.addWidget(later)
        web = QPushButton("去 Releases 下载")
        web.setObjectName("Ghost")
        web.clicked.connect(lambda: self._pick(2))
        row.addWidget(web)
        if can_auto:
            ok = QPushButton("立即更新")
            ok.setObjectName("Primary")
            ok.setDefault(True)
            ok.clicked.connect(lambda: self._pick(1))
            row.addWidget(ok)
        v.addLayout(row)

    def _pick(self, n):
        self.choice = n
        self.accept()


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

        head = QLabel("欢迎使用 · 使用说明" if first_run else "使用说明")
        head.setStyleSheet("color:#f0f2f5; font-size:18px; font-weight:600;")
        pv.addWidget(head)

        if first_run:
            tip = QLabel("第一次使用，先看一遍：① 启动游戏并登录　② 刷新关卡 → 开始刷本")
            tip.setWordWrap(True)
            tip.setStyleSheet("color:#9fc0ff; font-size:14.5px;")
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
        close = QPushButton("稍后再说" if first_run else "关闭")
        close.setObjectName("Ghost")
        close.clicked.connect(self._close)
        row.addWidget(close)
        if first_run:
            ok = QPushButton("开始使用")
            ok.setObjectName("Primary")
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


class MainWindow(QMainWindow):
    # 更新检查在后台线程跑，结果用信号送回主线程
    update_found = Signal(dict)
    update_done = Signal(bool, str)

    def __init__(self):
        super().__init__()
        self.cfg = config.load()
        self.worker = None

        self.setWindowTitle(f"{APP_NAME}  v{VERSION}")
        self.setWindowIcon(app_icon())
        # 按屏幕可用高度收一点：1366×768 的笔记本上 720 会顶到任务栏
        _scr = QApplication.primaryScreen()
        _avail = _scr.availableGeometry().height() if _scr else 720
        self.resize(1040, max(560, min(720, _avail - 96)))
        self.setStyleSheet(QSS)

        root = QWidget(); root.setObjectName("Root")
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_sidebar())

        self.stack = QStackedWidget()
        self.stack.addWidget(self._page_launch())
        self.stack.addWidget(self._page_farm())
        self.stack.addWidget(self._page_settings())
        self.stack.addWidget(self._page_log())
        lay.addWidget(self.stack, 1)

        self.setCentralWidget(root)
        self.statusBar().showMessage("就绪")
        self.nav_buttons[0].setChecked(True)
        self._ready = False          # 初始化期间不触发"回主界面"
        self._filling = False        # 填关卡勾选列表时不要把信号当成用户操作
        self._on_type_changed()
        self._ready = True

        # 连接状态自动检测（3 秒一次，只做轻量端口检查）
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_conn)
        self.timer.start(3000)
        self._refresh_conn()
        self._refresh_run_cfg()

        # 第一次使用：窗口显示后尽快弹出帮助
        QTimer.singleShot(600, self._maybe_show_help)

        # 说明文档自动留档：启动时 + 每 3 分钟检查一次内容变化
        # 这样你手动改的说明不会因为被覆盖而丢失
        try:
            import docwatch
            added = docwatch.snapshot()
            if added:
                self.append_log(f">>> 已备份说明文档 {len(added)} 个版本到 data/doc_history/")
            self.doctimer = QTimer(self)
            self.doctimer.timeout.connect(self._snapshot_docs)
            self.doctimer.start(3 * 60 * 1000)
        except Exception as e:
            self.append_log(f"!!! 文档备份不可用：{e}")

        # 更新检查：后台线程跑、结果用信号回主线程；顺手清掉上次更新留下的残渣
        self.update_found.connect(self._on_update_found)
        self.update_done.connect(self._on_update_done)
        updater.cleanup_leftovers()
        QTimer.singleShot(8000, self._check_update)

        # 每天提醒一次：曜日任務还没读（不再自动静默读取）
        QTimer.singleShot(2000, self._maybe_remind_weekday)
        self.daytimer = QTimer(self)
        self.daytimer.timeout.connect(self._maybe_remind_weekday)
        self.daytimer.start(30 * 60 * 1000)   # 每 30 分钟检查一次是否跨天

    # ---------------- 侧边栏 ----------------
    def _build_sidebar(self) -> QWidget:
        sb = QWidget(); sb.setObjectName("Sidebar")
        sb.setFixedWidth(196)
        v = QVBoxLayout(sb)
        v.setContentsMargins(12, 16, 12, 16)
        v.setSpacing(4)

        t = QLabel("にじたま 工具箱"); t.setObjectName("AppTitle")
        v.addWidget(t)
        ver_row = QHBoxLayout()
        ver_row.setContentsMargins(6, 0, 0, 0)
        ver = QLabel(f"v{VERSION}")
        ver.setObjectName("AppVer")
        ver_row.addWidget(ver)
        ver_row.addStretch(1)
        v.addLayout(ver_row)
        v.addSpacing(14)

        self.nav_buttons = []
        for i, (ic, text) in enumerate([("play", "启动游戏"), ("swords", "刷本"),
                                        ("settings", "设置"), ("scroll-text", "日志")]):
            b = QPushButton(text)
            b.setObjectName("Nav")
            b.setIcon(icon(ic))
            b.setIconSize(QSize(17, 17))
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, idx=i: self._goto(idx))
            v.addWidget(b)
            self.nav_buttons.append(b)

        v.addStretch(1)
        return sb

    def _goto(self, idx):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.nav_buttons):
            b.setChecked(i == idx)

    # ---------------- 页面1：启动游戏 ----------------
    def _page_launch(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(14)

        v.addWidget(Banner("にじたま 工具箱", ""))

        c1 = Card("gamepad-2", "启动游戏")
        self.btn_launch = QPushButton("启动")
        self.btn_launch.setObjectName("Primary")
        self.btn_launch.clicked.connect(self.open_game)
        c1.add_right(self.btn_launch)
        v.addWidget(c1)

        # 窗口大小直接在这里选，不再跳转设置
        c2 = Card("monitor", "窗口大小")
        self.cb_win_launch = QComboBox()
        for key, name, *_r in WINDOW_PRESETS:
            self.cb_win_launch.addItem(name, key)
        self.cb_win_launch.setMinimumWidth(220)
        self.cb_win_launch.setCurrentIndex(
            0 if self.cfg.get("window_mode", "small") == "small" else 1)
        self.cb_win_launch.currentIndexChanged.connect(self._sync_window_preset)
        c2.add_right(self.cb_win_launch)
        v.addWidget(c2)

        # 当前运行设置（只读展示）
        c3 = Card("power", "当前运行设置")
        self.lbl_run_cfg = QLabel("")
        self.lbl_run_cfg.setObjectName("CardSub")
        c3.add_right(self.lbl_run_cfg)
        v.addWidget(c3)

        # 连接状态（自动刷新）
        c4 = Card("circle-dot", "游戏窗口")
        self.lbl_conn = QLabel("")
        self.lbl_conn.setObjectName("CardSub")
        c4.add_right(self.lbl_conn)
        v.addWidget(c4)

        c5 = Card("scroll-text", "帮助", "点击这里查看使用说明和功能说明", clickable=True)
        c5.clicked.connect(self.show_docs)
        chev = QLabel()
        chev.setPixmap(svg_pixmap("chevron-down", 18))
        chev.setFixedSize(20, 20)
        c5.add_right(chev)
        v.addWidget(c5)

        c6 = Card("external-link", "项目主页", "GitHub 上的源码、更新日志和下载", clickable=True)
        c6.clicked.connect(self.open_project_page)
        chev2 = QLabel()
        chev2.setPixmap(svg_pixmap("external-link", 16))
        chev2.setFixedSize(20, 20)
        c6.add_right(chev2)
        v.addWidget(c6)

        v.addStretch(1)
        return w

    def show_docs(self):
        self._open_help(first_run=False)

    def open_project_page(self):
        QDesktopServices.openUrl(QUrl("https://github.com/pangXiongYuan/nijitama-toolbox"))

    def _refresh_browser_item(self):
        """「自定义」那一项直接显示选中的 exe 名，不另开输入框"""
        idx = self.cb_browser.findData("custom")
        if idx < 0:
            return
        name = os.path.basename(self._browser_path) if self._browser_path else ""
        self.cb_browser.setItemText(
            idx, ("自定义：%s" % name) if name else "自定义…")

    def _on_browser_changed(self, _i=None):
        """选中「自定义」当场弹文件选择框；取消就退回原来那个选项"""
        data = str(self.cb_browser.currentData() or "")
        if data != "custom":
            self._prev_browser = data
            return
        p, _f = QFileDialog.getOpenFileName(
            self, "选一个 Chromium 内核的浏览器",
            self._browser_path or "", "程序 (*.exe)")
        if not p:
            self.cb_browser.blockSignals(True)
            self.cb_browser.setCurrentIndex(
                max(0, self.cb_browser.findData(self._prev_browser)))
            self.cb_browser.blockSignals(False)
            return
        self._browser_path = p
        self._refresh_browser_item()

    def _open_help(self, first_run=False):
        """打开内置帮助面板（覆盖在主窗口上，不另开窗口）"""
        if getattr(self, "_help", None) is not None:
            try:
                self._help.deleteLater()
            except Exception:
                pass
        self._help = HelpOverlay(self, first_run=first_run)
        self._help.closed.connect(
            lambda sup: self._on_help_closed(sup, first_run))
        self._help.show_overlay()
        self.append_log(">>> 帮助面板已打开（看完点「开始使用」或按 Esc 关闭）")
        # 如果没显示出来（窗口还没就绪），300ms 后再试一次
        QTimer.singleShot(300, self._ensure_help_visible)

    def _ensure_help_visible(self):
        ov = getattr(self, "_help", None)
        if ov is None:
            return
        if not ov.isVisible() and not getattr(self, "_help_closed_once", False):
            self.append_log(">>> 帮助面板未显示，重试")
            ov.show_overlay()

    def _on_help_closed(self, suppress, first_run):
        self._help_closed_once = True
        self.append_log(f">>> 帮助面板已关闭（不再提示={suppress}）")
        if first_run:
            if suppress:
                self.cfg["show_help_on_start"] = False
                config.save(self.cfg)
                self.append_log(">>> 已关闭启动时自动显示帮助（随时可在【帮助】里打开）")
            else:
                self.append_log(">>> 下次启动仍会显示帮助（可在面板里勾选不再提示）")
        try:
            self._help.deleteLater()
            self._help = None
        except Exception:
            pass

    def _snapshot_docs(self):
        """定时检查说明文档是否被改过，改过就留一份历史"""
        try:
            import docwatch
            for item in docwatch.snapshot():
                self.append_log(
                    f">>> 说明文档有变化，已存档：{item['name']}"
                    f"（{item['size']} 字，{item['hash']}）")
        except Exception:
            pass

    def _maybe_show_help(self):
        """第一次使用自动弹出帮助；勾选「不再提示」后不再弹"""
        if not self.cfg.get("show_help_on_start", True):
            self.append_log(">>> 启动帮助已设为不再弹出（可在【帮助】里手动打开）")
            return
        if not self.isVisible() or self.isMinimized():
            self.append_log(">>> 窗口还没就绪，1 秒后再弹帮助")
            QTimer.singleShot(1000, self._maybe_show_help)
            return
        self._help_closed_once = False
        self._open_help(first_run=True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        ov = getattr(self, "_help", None)
        if ov is not None and ov.isVisible():
            ov.setGeometry(0, 0, self.width(), self.height())

    # ---------------- 页面2：刷本 ----------------
    def _page_farm(self) -> QWidget:
        # 整页套一层滚动区：内容比窗口高时能滚，矮屏（768 高）不会被任务栏切掉
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        self.farm_scroll = QScrollArea()
        self.farm_scroll.setWidgetResizable(True)
        self.farm_scroll.setFrameShape(QFrame.NoFrame)
        self.farm_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(14)

        head = QLabel("刷本")
        head.setStyleSheet("color:#f0f2f5; font-size:20px; font-weight:600;")
        v.addWidget(head)

        # 运行模式（可展开/收起，完成后并入其中）
        self.acc_mode = Accordion("swords", "运行设置")
        # 六个常用项排成两行三列。原来一行一个竖着摆，整页撑得比屏幕还高，
        # 矮屏（768 高）底下会被任务栏压掉一截。
        self.cb_mode = QComboBox()
        # 一条龙先不开放：worker 里那套启动浏览器的逻辑还在，只是界面上不给选；
        # 老配置里存着 oneclick 的，打开后也会归成「普通」，保存时写回 attach。
        self.cb_mode.addItem("普通", "attach")
        self.cb_mode.setMinimumWidth(150)
        self.cb_mode.setCurrentIndex(0)

        self.cb_after = QComboBox()
        self.cb_after.addItem("留在游戏里", "keep")
        self.cb_after.addItem("关闭游戏窗口", "close")
        self.cb_after.setMinimumWidth(150)
        self.cb_after.setCurrentIndex(0 if self.cfg.get("after") == "keep" else 1)

        self.sp_interval = QDoubleSpinBox()
        self.sp_interval.setRange(0, 120)
        self.sp_interval.setSingleStep(0.5)
        self.sp_interval.setDecimals(1)
        self.sp_interval.setFixedWidth(96)
        self.sp_interval.setValue(float(self.cfg.get("interval", 2.0)))

        self.cb_order = QComboBox()
        self.cb_order.addItem("按勾选先后", "picked")
        self.cb_order.addItem("按列表顺序", "list")
        self.cb_order.setMinimumWidth(150)
        self.cb_order.setCurrentIndex(
            max(0, self.cb_order.findData(self.cfg.get("stage_order", "picked"))))
        self.cb_order.setToolTip(
            "按勾选先后：计划区里拖动能调顺序\n"
            "按列表顺序：顺序固定跟游戏里的关卡排列，拖动变灰")
        self.cb_order.currentIndexChanged.connect(self._on_order_changed)

        self.sp_bath_accel = QSpinBox()
        self.sp_bath_accel.setRange(0, 600)
        self.sp_bath_accel.setValue(int(self.cfg.get("bath_accel_after", 5) or 0))
        self.sp_bath_accel.setFixedWidth(90)
        self.sp_bath_accel.setSuffix(" 分")
        self.sp_bath_accel.setToolTip(
            "剩余时间超过这个分钟数，就用 1 个道具把角色直接治好（默认 5 分钟）；\n"
            "填 0 = 不用加速，让它自然泡")

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        for _col, (_lab, _w) in enumerate((("模式", self.cb_mode),
                                           ("完成后", self.cb_after),
                                           ("间隔(秒)", self.sp_interval))):
            grid.addWidget(QLabel(_lab), 0, _col * 2)
            grid.addWidget(_w, 0, _col * 2 + 1)
        for _col, (_lab, _w) in enumerate((("刷本顺序", self.cb_order),
                                           ("入浴加速阈值", self.sp_bath_accel))):
            grid.addWidget(QLabel(_lab), 1, _col * 2)
            grid.addWidget(_w, 1, _col * 2 + 1)
        # 魂守：按数量（默认，等于老行为）还是按种类顺序
        self.cb_tm_order = QComboBox()
        self.cb_tm_order.addItem("按数量", "count")
        self.cb_tm_order.addItem("按种类", "kind")
        self.cb_tm_order.setMinimumWidth(150)
        self.cb_tm_order.setToolTip(
            "按数量：小/中魂守里挑所持最多的那款（默认）\n"
            "按种类：按右边选的顺序来，这一档没货才看下一档")
        self.cb_tm_order.setCurrentIndex(
            max(0, self.cb_tm_order.findData(self.cfg.get("tamamori_order", "count"))))
        self.cb_tm_order.currentIndexChanged.connect(self._on_tm_order_changed)

        self.cb_tm_kind = QComboBox()
        self.cb_tm_kind.addItem("小 → 中", ["small", "mid"])
        self.cb_tm_kind.addItem("中 → 小", ["mid", "small"])
        self.cb_tm_kind.setMinimumWidth(120)
        _ord = self.cfg.get("tamamori_kind_order") or ["small", "mid"]
        self.cb_tm_kind.setCurrentIndex(0 if list(_ord) == ["small", "mid"] else 1)
        self.cb_tm_kind.setEnabled(self.cb_tm_order.currentData() == "kind")

        grid.addWidget(QLabel("魂守优先级"), 2, 0)
        grid.addWidget(self.cb_tm_order, 2, 1)
        grid.addWidget(self.cb_tm_kind, 2, 3)

        grid.setColumnStretch(6, 1)     # 右边留白，别把控件拉变形
        self.acc_mode.add_layout(grid)

        self.cb_mode.currentIndexChanged.connect(self._on_mode_changed)
        self.cb_after.currentIndexChanged.connect(lambda _i: self._refresh_mode_title())
        self._refresh_mode_title()
        v.addWidget(self.acc_mode)
        self.acc_mode.set_open(True)      # 运行设置默认展开，里面装的是常用项

        # 任务设置
        c3 = Card("gamepad-2", "任务设置")
        c3.layout().setStretch(1, 0)      # 标题列不再吃掉宽度
        c3.layout().insertSpacing(2, 40)  # 控件块离标题的间距（想让整块往右就调大）
        c3.layout().addStretch(1)         # 剩下的空白留到右边，控件整块靠左
        col = QVBoxLayout(); col.setSpacing(8)

        row0 = QHBoxLayout()
        self.cb_type = QComboBox()
        for _name, _key, _node in ENTRIES:
            self.cb_type.addItem(_name, _key)
        self.cb_type.setMinimumWidth(120)
        _idx = self.cb_type.findData(self.cfg.get("entry", "junreki"))
        self.cb_type.setCurrentIndex(_idx if _idx >= 0 else 0)
        self.cb_type.currentIndexChanged.connect(self._on_type_changed)
        self.lbl_copy = QLabel("副本")
        self.lbl_copy.setFixedWidth(44)     # 和下面「话」等宽，两个下拉框才能左边界对齐
        # 「读取」放在副本这一行：关卡那行只留标签和列表，按钮挪上来位置够
        self.btn_read_stages = QPushButton("读取")
        self.btn_read_stages.setObjectName("Ghost")
        self.btn_read_stages.setFixedWidth(64)
        self.btn_read_stages.setToolTip(
            "重新读取关卡列表（曜日任務就重新读今天的关卡）")
        self.btn_read_stages.clicked.connect(self.read_stages_list)
        row0.addWidget(self.lbl_copy); row0.addWidget(self.cb_type)
        row0.addSpacing(10)
        row0.addWidget(self.btn_read_stages)
        row0.addStretch(1)
        col.addLayout(row0)

        # 话：只有分话的副本才有这一层
        rowc = QHBoxLayout()
        self.lbl_chapter = QLabel("话")
        self.lbl_chapter.setFixedWidth(44)  # 和「副本」同宽
        self.cb_chapter = QComboBox()
        self.cb_chapter.setMinimumWidth(420)   # 和关卡列表同宽（最小/最大都一样），窄窗口也不跑偏
        self.cb_chapter.setMaximumWidth(600)   # 和下面关卡列表同宽，两行右边界才对得齐
        self.cb_chapter.currentIndexChanged.connect(self._on_chapter_changed)
        self.btn_read_chapters = QPushButton("读取话列表")
        self.btn_read_chapters.setObjectName("Ghost")
        self.btn_read_chapters.setFixedWidth(96)   # 和「读取关卡」同宽
        self.btn_read_chapters.clicked.connect(self.read_chapters_list)
        # 曜日任務没有「话」这一层，那一行空着浪费，放个「金曜日（周五）」
        self.lbl_weekday = QLabel("")
        self.lbl_weekday.setObjectName("Hint")
        rowc.addWidget(self.lbl_chapter)
        rowc.addWidget(self.cb_chapter, 1)
        rowc.addWidget(self.btn_read_chapters)
        rowc.addWidget(self.lbl_weekday)
        col.addLayout(rowc)

        # 关卡：可勾多关，按列表顺序轮着刷
        row1 = QHBoxLayout()
        self.lst_stages = CheckList()
        self.lst_stages.setMinimumWidth(420)
        self.lst_stages.setMaximumWidth(600)
        self.lst_stages.setMinimumHeight(84)
        self.lst_stages.setMaximumHeight(132)
        self.lst_stages.itemChanged.connect(self._on_stage_item_changed)
        self.lbl_stage_tag = QLabel("关卡")
        self.lbl_stage_tag.setFixedWidth(44)     # 和「副本」「话」等宽，三行的左边界才齐
        row1.addWidget(self.lbl_stage_tag)
        row1.addWidget(self.lst_stages, 1)
        col.addLayout(row1)

        # 刷本计划：勾了的关卡排成一行小方块（序号 / 关卡名 / 次数 / 取消）
        rowplan = QHBoxLayout()
        self._plan_pad = QWidget()
        self._plan_pad.setFixedWidth(0)
        rowplan.addWidget(self._plan_pad)
        self.plan_scroll = QScrollArea()
        self.plan_scroll.setWidgetResizable(True)
        self.plan_scroll.setFrameShape(QFrame.NoFrame)
        # 只留竖向滚动条：横向的会盖住右列的字
        self.plan_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.plan_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.plan_scroll.setFixedHeight(90)     # 两行半：28 × 2 + 间距 6，再露出半行，一眼能看出下面还有
        self.plan_scroll.setMaximumWidth(560)
        self.chip_box = QWidget()
        self.chip_lay = QGridLayout(self.chip_box)
        self.chip_lay.setContentsMargins(0, 0, 12, 0)   # 右边留出滚动条的位置
        self.chip_lay.setHorizontalSpacing(6)
        self.chip_lay.setVerticalSpacing(6)
        self.plan_scroll.setWidget(self.chip_box)
        self._chips = []
        self._drag_pos = None          # 拖动中指针的全局坐标（自动滚动用）
        self._drag_src = None          # 正在拖第几个
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(30)
        self._auto_timer.timeout.connect(self._autoscroll_tick)
        rowplan.addWidget(self.plan_scroll)
        rowplan.addStretch(1)
        col.addLayout(rowplan)

        rowp = QHBoxLayout()
        self.lbl_pick = QLabel("")
        self.lbl_pick.setStyleSheet("color:#7c828d; font-size:13.5px;")
        rowp.addWidget(self.lbl_pick, 1)
        col.addLayout(rowp)

        c3.right.addLayout(col)
        v.addWidget(c3)

        ctl = QHBoxLayout()
        # 只勾一个关卡时出现：勾上一就不数场次，一直打这一关
        self.ck_loop = QCheckBox("一直刷")
        self.ck_loop.setObjectName("LoopCk")
        self.ck_loop.setToolTip(
            "只勾一个关卡时可用。勾上就不数场次，一直打这一关，直到点「停止」。\n"
            "负伤、魂守不足这些还是会照常停下来处理。")
        self.ck_loop.setVisible(False)
        self.ck_loop.toggled.connect(lambda _v: self._refresh_plan_text())
        ctl.addWidget(self.ck_loop)
        ctl.addSpacing(10)
        self.btn_start = QPushButton("开始刷本")
        self.btn_start.setObjectName("Primary")
        self.btn_start.setMinimumHeight(38)
        self.btn_start.clicked.connect(self.on_start)
        self.btn_pause = QPushButton("暂停")
        self.btn_pause.setObjectName("Ghost")
        self.btn_pause.setMinimumHeight(38)
        self.btn_pause.setEnabled(False)
        self.btn_pause.setToolTip("立刻停手；正在打的那一场会自己打完，停在结算界面，点「继续」接着刷")
        self.btn_pause.clicked.connect(self.on_pause)
        self.btn_stop = QPushButton("停止")
        self.btn_stop.setObjectName("Ghost")
        self.btn_stop.setMinimumHeight(38)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.on_stop)
        ctl.addWidget(self.btn_start, 2)
        ctl.addWidget(self.btn_pause, 1)
        ctl.addWidget(self.btn_stop, 1)
        v.addLayout(ctl)

        self.progress = QProgressBar()
        self.progress.setFixedHeight(12)
        self.progress.setTextVisible(False)
        self.progress.setValue(0)
        v.addWidget(self.progress)

        self.lbl_state = QLabel("未开始")
        self.lbl_state.setObjectName("State")
        v.addWidget(self.lbl_state)
        v.addStretch(1)
        self.farm_scroll.setWidget(w)
        outer.addWidget(self.farm_scroll)
        return page

    # ---------------- 页面3：设置 ----------------
    def _page_settings(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(14)

        head = QLabel("设置")
        head.setStyleSheet("color:#f0f2f5; font-size:20px; font-weight:600;")
        v.addWidget(head)

        c1 = Card("monitor", "窗口大小")
        self.cb_win_set = QComboBox()
        for key, name, *_r in WINDOW_PRESETS:
            self.cb_win_set.addItem(name, key)
        self.cb_win_set.setMinimumWidth(220)
        self.cb_win_set.setCurrentIndex(
            0 if self.cfg.get("window_mode", "small") == "small" else 1)
        self.cb_win_set.currentIndexChanged.connect(self._sync_window_preset)
        c1.add_right(self.cb_win_set)
        v.addWidget(c1)

        c2 = Card("power", "启动时打开声音")
        self.sw_sound = ToggleSwitch(bool(self.cfg.get("sound", True)))
        self.sw_sound.toggled.connect(lambda _v: self._refresh_run_cfg())
        c2.add_right(self.sw_sound)
        v.addWidget(c2)

        c3 = Card("gamepad-2", "无头模式")
        self.sw_headless = ToggleSwitch(bool(self.cfg.get("headless", False)))
        self.sw_headless.toggled.connect(lambda _v: self._refresh_run_cfg())
        c3.add_right(self.sw_headless)
        v.addWidget(c3)

        c4 = Card("settings", "显卡渲染")
        self.cb_gpu = QComboBox()
        self.cb_gpu.addItem("自动（推荐）", "auto")
        self.cb_gpu.addItem("强制独显", "force")
        self.cb_gpu.addItem("软件渲染", "swiftshader")
        self.cb_gpu.setCurrentIndex(max(0, self.cb_gpu.findData(self._gpu_mode())))
        self.cb_gpu.setToolTip(
            "自动：不传 GPU 参数，交给 Chrome 判断\n"
            "强制独显：D3D11，省 CPU，驱动不稳时可能冻画面\n"
            "软件渲染：应急用，部分游戏会白屏")
        c4.add_right(self.cb_gpu)
        v.addWidget(c4)

        cupd = Card("circle-dot", "启动时检查更新")
        self.sw_update = ToggleSwitch(bool(self.cfg.get("check_update", True)))
        self.sw_update.setToolTip(
            "打包版才有用：发现新版本弹窗，可以一键更新\n"
            "只换主程序和说明文档，不动运行库\n"
            "源码版（pythonw app.py）不检查，免得把自己换掉")
        cupd.add_right(self.sw_update)
        v.addWidget(cupd)

        cbr = Card("settings", "浏览器")
        self.cb_browser = QComboBox()
        for key, label in gamebot.BROWSERS:
            self.cb_browser.addItem(label, key)
        self._browser_path = str(self.cfg.get("browser_path") or "")
        self._prev_browser = str(self.cfg.get("browser") or "edge")
        self.cb_browser.blockSignals(True)
        self.cb_browser.setCurrentIndex(
            max(0, self.cb_browser.findData(self._prev_browser)))
        self.cb_browser.blockSignals(False)
        self.cb_browser.setToolTip(
            "自动：Edge 优先，没有再找 Chrome（Windows 一般都有 Edge）\n"
            "Edge / Chrome：只用指定的那个\n"
            "自定义：选中后直接弹文件选择框，挑 Chromium 内核的 exe\n"
            "         （Brave、Vivaldi、Chromium…；Firefox 不行）")
        cbr.add_right(self.cb_browser)
        v.addWidget(cbr)
        self._refresh_browser_item()
        self.cb_browser.currentIndexChanged.connect(self._on_browser_changed)

        cal = Card("settings", "自动登录")
        _mail, _pw = account.load()
        self.ed_email = QLineEdit(_mail)
        self.ed_email.setPlaceholderText("登录邮箱")
        self.ed_email.setFixedWidth(210)
        cal.add_right(self.ed_email)
        self.ed_pw = QLineEdit("")
        self.ed_pw.setEchoMode(QLineEdit.Password)
        self.ed_pw.setPlaceholderText("密码（已保存，留空不改）" if _pw else "密码")
        self.ed_pw.setFixedWidth(160)
        cal.add_right(self.ed_pw)

        self.btn_save_acc = QPushButton("保存")
        self.btn_save_acc.setObjectName("Ghost")
        self.btn_save_acc.setToolTip("只存这一行的登录账号；跟下面「保存设置」互不影响")
        self.btn_save_acc.clicked.connect(self.save_account)
        cal.add_right(self.btn_save_acc)
        v.addWidget(cal)

        save = QPushButton("保存设置")
        save.setObjectName("Primary")
        save.clicked.connect(self.save_settings)
        self.btn_restart = QPushButton("重启程序")
        self.btn_restart.setObjectName("Ghost")
        self.btn_restart.setToolTip(
            "先保存设置，再把自己关掉重开。\n"
            "源码版改完代码不用手动关窗口再双击，点这个就行。")
        self.btn_restart.clicked.connect(self.restart_app)
        row = QHBoxLayout(); row.addWidget(save); row.addWidget(self.btn_restart); row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        return w

    # ---------------- 页面4：日志 ----------------
    def _page_log(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)

        head = QLabel("日志")
        head.setStyleSheet("color:#f0f2f5; font-size:20px; font-weight:600;")
        v.addWidget(head)

        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMaximumBlockCount(5000)
        f = QFont("Consolas"); f.setPointSize(9)
        self.txt_log.setFont(f)
        v.addWidget(self.txt_log, 1)

        row = QHBoxLayout()
        b1 = QPushButton("清空"); b1.setObjectName("Ghost")
        b1.clicked.connect(lambda: self.txt_log.clear())
        b2 = QPushButton("复制全部"); b2.setObjectName("Ghost")
        b2.clicked.connect(self._copy_log)
        b3 = QPushButton("错误日志"); b3.setObjectName("Ghost")
        b3.setToolTip("打开 data/error.log（程序出错时自动记录）")
        b3.clicked.connect(self._open_error_log)
        b4 = QPushButton("会话日志"); b4.setObjectName("Ghost")
        b4.setToolTip("打开 data/session.log（完整操作记录，卡死时用它排查）")
        b4.clicked.connect(self._open_session_log)
        row.addWidget(b1); row.addWidget(b2); row.addWidget(b3); row.addWidget(b4)
        row.addStretch(1)
        v.addLayout(row)
        return w

    def _open_error_log(self):
        p = paths.DATA_DIR / "error.log"
        if not p.exists():
            DarkMsg.info(self, "没有错误记录", "程序还没有记录到异常。")
            return
        try:
            os.startfile(str(p))
        except Exception as e:
            DarkMsg.warn(self, "打不开", f"{e}\n\n文件位置：\n{p}")

    def _open_session_log(self):
        p = paths.DATA_DIR / "session.log"
        if not p.exists():
            DarkMsg.info(self, "还没有日志", "刷本一次后就会有记录。")
            return
        try:
            os.startfile(str(p))
        except Exception as e:
            DarkMsg.warn(self, "打不开", f"{e}\n\n文件位置：\n{p}")

    # ---------------- 行为 ----------------
    def _refresh_mode_title(self):
        if not hasattr(self, "acc_mode"):
            return
        self.acc_mode.title.setText(
            f"运行设置 · {self.cb_mode.currentText()} · {self.cb_after.currentText()}")

    def _on_type_changed(self, *_):
        """切换副本入口：分话的显示「话」这一行，曜日任務直接读关卡"""
        self._show_chapter_row()
        self._fill_chapters()
        self._fill_stages()
        self.cfg["entry"] = self._entry_key()
        config.save(self.cfg)
        self._ensure_home_after_switch("副本")

    def _show_chapter_row(self):
        need = self._entry_key() in CHAPTERED
        for w in (self.lbl_chapter, self.cb_chapter, self.btn_read_chapters):
            w.setVisible(need)
        self.btn_read_stages.setText("读取")   # 按钮挪到副本那行了，位置窄，固定两个字
        if need:
            self.lbl_weekday.setVisible(False)
        else:
            no = weekdaylog.day_no_now()
            self.lbl_weekday.setText("%s（%s）" % (weekdaylog.day_jp(no),
                                                   weekdaylog.day_name(no)))
            self.lbl_weekday.setVisible(True)

    def _fill_chapters(self):
        """用缓存的话列表填下拉框（不用内置、不联网）"""
        self.cb_chapter.blockSignals(True)
        self.cb_chapter.clear()
        entry = self._entry_key()
        saved = config.get_entry(self.cfg, entry).get("chapter") or {}
        if entry not in CHAPTERED:
            self.cb_chapter.blockSignals(False)
            return
        chapters = config.get_entry(self.cfg, entry).get("chapters") or []
        if not chapters:
            self.cb_chapter.addItem("（还没读过，点「读取话列表」）", {})
        else:
            for c in chapters:
                text = "%s　%s" % (c.get("title", ""), c.get("sub", "")) if c.get("sub") \
                    else c.get("title", "")
                self.cb_chapter.addItem(text, c)
            want = config.ckey(saved)
            for i in range(self.cb_chapter.count()):
                if config.ckey(self.cb_chapter.itemData(i) or {}) == want:
                    self.cb_chapter.setCurrentIndex(i)
                    break
        self.cb_chapter.blockSignals(False)

    def _fill_stages(self):
        """用缓存的关卡列表填勾选列表，勾上之前选过的那些"""
        self._filling = True
        try:
            entry = self._entry_key()
            self.lst_stages.clear()
            stages = config.entry_stages(self.cfg, entry)
            picked = [config.ckey({"title": s.get("title"), "sub": s.get("sub")})
                      for s in config.entry_selected(self.cfg, entry)]
            if not stages:
                tip = "（还没读过，点「读取关卡」）" if entry in CHAPTERED else \
                    "（还没读过，点「读取曜日关卡」）"
                it = QListWidgetItem(tip)
                it.setFlags(Qt.NoItemFlags)
                it.setForeground(QColor("#7c828d"))
                self.lst_stages.addItem(it)
            else:
                for s in stages:
                    text = "%s　%s" % (s.get("title", ""), s.get("sub", "")) if s.get("sub") \
                        else s.get("title", "")
                    it = QListWidgetItem(text)
                    it.setData(Qt.UserRole, s)
                    it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                    key = config.ckey({"title": s.get("title"), "sub": s.get("sub")})
                    it.setCheckState(Qt.Checked if key in picked else Qt.Unchecked)
                    self.lst_stages.addItem(it)
            self._fill_plan()
        finally:
            self._filling = False

    # ---------------- 刷本计划 ----------------
    def _order_mode(self) -> str:
        return str(self.cfg.get("stage_order", "picked"))

    def _ordered_selected(self, entry=None) -> list:
        """当前勾了的关卡，带次数，按「勾选先后」或「列表顺序」排好"""
        entry = entry or self._entry_key()
        sel = []
        for s in config.entry_selected(self.cfg, entry):
            if not isinstance(s, dict):
                continue
            sel.append({"title": s.get("title", ""), "sub": s.get("sub", ""),
                        "times": max(1, int(s.get("times", 1) or 1))})
        if self._order_mode() == "list":
            pos = {config.ckey(s): i
                   for i, s in enumerate(config.entry_stages(self.cfg, entry))}
            sel.sort(key=lambda s: pos.get(config.ckey(s), 999))
        return sel

    def _save_selected(self, sel: list):
        entry = self._entry_key()
        config.set_entry_selected(self.cfg, entry, list(sel))
        # 记一笔「用户自己动过勾选」，重启后别拿池子把勾选全选盖掉
        config.get_entry(self.cfg, entry)["picked"] = True
        config.save(self.cfg)

    def _refresh_plan_text(self):
        self.lbl_pick.setText(self._plan_text(self._ordered_selected()))

    def _plan_text(self, sel) -> str:
        if not sel:
            return "还没勾关卡（点关卡就能勾上，可以勾多关）"
        if len(sel) == 1 and getattr(self, "ck_loop", None) is not None \
                and self.ck_loop.isChecked():
            return "1 关 · 一直刷（不数场次，点「停止」才停）"
        total = sum(s["times"] for s in sel)
        if len(sel) == 1:
            return "1 关 · %d 场（%s ×%d）" % (total, sel[0]["title"], sel[0]["times"])
        tail = "（顺序跟列表）" if self._order_mode() == "list" else ""
        return "%d 关 · 共 %d 场%s" % (len(sel), total, tail)

    def _fill_plan(self):
        """把已选关卡画成一行方块"""
        self._plan_fill = True
        try:
            sel = self._ordered_selected()
            while self.chip_lay.count():
                it = self.chip_lay.takeAt(0)
                w = it.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
            self._chips = []
            locked = self._order_mode() == "list"
            for i, s in enumerate(sel):
                chip = PlanChip(i, s, s.get("times", 1), draggable=not locked)
                chip.moved.connect(self._chip_moved)
                chip.dragging.connect(self._chip_dragging)
                chip.removed.connect(self._chip_removed)
                chip.timesChanged.connect(self._set_times)
                self.chip_lay.addWidget(chip, i // 2, i % 2)   # 两列，往下排
                self._chips.append(chip)
            has = bool(sel)
            self.plan_scroll.setVisible(has)
            self._plan_pad.setVisible(has)
            # 左边空出「关卡」标签那么宽，跟上面的列表对齐
            self._plan_pad.setFixedWidth(self.lbl_stage_tag.sizeHint().width())
            # 宽度要跟着方块数长：QScrollArea 不会因为内部重建就重算 sizeHint，
            # 不显式设最小宽度的话它一直停在「一块方块」的宽度，第二块只能露个边
            # （1.8.11 之前就是这样，勾第 2 关时两块被压成一半宽）
            if has:
                # 不能读 chip_lay.sizeHint()：刚 addWidget 完它还没重算，会拿到旧值
                first_row = self._chips[:2]
                need = 12 + sum(ch.sizeHint().width() for ch in first_row) \
                    + 6 * (len(first_row) - 1)
                self.plan_scroll.setMinimumWidth(min(560, need))
            else:
                self.plan_scroll.setMinimumWidth(0)
            self.plan_scroll.updateGeometry()
            self.plan_scroll.setToolTip(
                "顺序跟关卡列表走，去【设置】里切回「按勾选先后」才能拖"
                if locked else "按住方块拖到另一关上，两关直接对调序号，✕ 取消这一关")
            single = len(sel) == 1
            self.ck_loop.setVisible(single)
            if not single and self.ck_loop.isChecked():
                self.ck_loop.setChecked(False)      # 多选时强制取消
            self.lbl_pick.setText(self._plan_text(sel))
        finally:
            self._plan_fill = False

    def _set_times(self, key, value):
        """次数改了：只存和更新汇总，不重建表（重建会把正在用的输入框干掉）"""
        if getattr(self, "_plan_fill", False):
            return
        sel = self._ordered_selected()
        for s in sel:
            if config.ckey(s) == key:
                s["times"] = max(1, int(value))
        self._save_selected(sel)
        self.lbl_pick.setText(self._plan_text(sel))

    def _target_index(self, global_pos):
        """指针离哪个方块最近，就是跟哪个换位置"""
        p = self.chip_box.mapFromGlobal(global_pos)
        best, best_d = None, None
        for i, ch in enumerate(self._chips):
            c = ch.geometry().center()
            d = (c.x() - p.x()) ** 2 + (c.y() - p.y()) ** 2
            if best_d is None or d < best_d:
                best, best_d = i, d
        return best

    def _clear_hint(self):
        for ch in self._chips:
            ch.set_hint(False)

    def _hint_only(self, src, tgt):
        """只把 tgt 那个方块点亮"""
        for i, ch in enumerate(self._chips):
            ch.set_hint(tgt is not None and i == tgt and i != src)

    def _chip_dragging(self, src: int, global_pos):
        """拖的过程中高亮「松手会跟它换位」的那个方块"""
        if self._order_mode() != "picked":
            return
        self._drag_pos = global_pos
        self._drag_src = src
        self._hint_only(src, self._target_index(global_pos))
        if not self._auto_timer.isActive():
            self._auto_timer.start()

    def _autoscroll_tick(self):
        """拖到计划区上下边缘就自己滚，指针停着也滚（否则一排 8 关根本拖不下去）"""
        if self._drag_pos is None or self._order_mode() != "picked":
            self._auto_timer.stop()
            return
        vp = self.plan_scroll.viewport()
        p = vp.mapFromGlobal(self._drag_pos)
        edge = 18
        step = 0
        if p.y() < edge:
            step = -max(2, int((edge - p.y()) / edge * 14))
        elif p.y() > vp.height() - edge:
            step = max(2, int((p.y() - (vp.height() - edge)) / edge * 14))
        if not step:
            return
        bar = self.plan_scroll.verticalScrollBar()
        bar.setValue(bar.value() + step)
        # 滚完可选区变了，高亮跟着更新（方块在 chip_box 里，坐标已跟着滚动变）
        self._hint_only(self._drag_src, self._target_index(self._drag_pos))

    def _chip_moved(self, src: int, global_pos):
        """方块松手：跟落点上那个方块互换序号（3 拖到 1 上，1 变 3、3 变 1）"""
        self._clear_hint()
        self._auto_timer.stop()
        self._drag_pos = None
        self._drag_src = None
        if self._order_mode() != "picked":
            return
        tgt = self._target_index(global_pos)
        if tgt is None or tgt == src:
            return
        sel = self._ordered_selected()
        if not (0 <= src < len(sel) and 0 <= tgt < len(sel)):
            return
        sel[src], sel[tgt] = sel[tgt], sel[src]
        self._save_selected(sel)
        self._fill_plan()

    def _chip_removed(self, index: int):
        """点 ✕：取消这一关（列表里的勾也一起去掉）"""
        sel = self._ordered_selected()
        if not (0 <= index < len(sel)):
            return
        key = config.ckey(sel[index])
        sel.pop(index)
        self._save_selected(sel)
        self._filling = True
        try:
            for i in range(self.lst_stages.count()):
                it = self.lst_stages.item(i)
                d = it.data(Qt.UserRole)
                if isinstance(d, dict) and config.ckey(d) == key:
                    it.setCheckState(Qt.Unchecked)
                    break
        finally:
            self._filling = False
        self._fill_plan()

    def _on_tm_order_changed(self, *_):
        self.cb_tm_kind.setEnabled(self.cb_tm_order.currentData() == "kind")

    def _on_order_changed(self, *_):
        self.cfg["stage_order"] = self.cb_order.currentData() or "picked"
        config.save(self.cfg)
        self._fill_plan()

    def _on_chapter_changed(self, *_):
        if getattr(self, "_filling", False):
            return
        entry = self._entry_key()
        chapter = self.cb_chapter.currentData() or {}
        if not isinstance(chapter, dict):
            chapter = {}
        config.get_entry(self.cfg, entry)["chapter"] = dict(chapter)
        config.save(self.cfg)
        self._fill_stages()

    def _on_stage_item_changed(self, item):
        """勾上就追加到计划末尾，取消就摘掉；已有次数保留"""
        if getattr(self, "_filling", False):
            return
        data = item.data(Qt.UserRole)
        if not isinstance(data, dict):
            return
        key = config.ckey(data)
        sel = self._ordered_selected()
        if item.checkState() == Qt.Checked:
            if all(config.ckey(s) != key for s in sel):
                sel.append({"title": data.get("title", ""),
                            "sub": data.get("sub", ""), "times": 1})
        else:
            sel = [s for s in sel if config.ckey(s) != key]
        self._save_selected(sel)
        self._fill_plan()

    # ---- 读取 ----
    def _need_game(self, what: str, silent: bool = False) -> bool:
        if cdp_alive():
            return True
        if silent:
            return False
        DarkMsg.info(
            self, "需要先打开游戏",
            f"读取{what}要连上游戏：\n"
            "先到【启动游戏】点「启动」，等画面出来后回来点读取。")
        return False

    def _busy(self) -> bool:
        lw = getattr(self, "lw", None)
        return bool(lw and lw.isRunning())

    def read_chapters_list(self):
        entry = self._entry_key()
        if entry not in CHAPTERED:
            return
        if not self._need_game("话列表") or self._busy():
            return
        from worker import ListWorker
        self.btn_read_chapters.setEnabled(False)
        self.btn_read_chapters.setText("读取中")
        self.append_log(">>> 正在读取「%s」的话列表…" % self.cb_type.currentText())
        self.lw = ListWorker(self.cfg, "chapters", entry=entry, parent=self)
        self.lw.sig_done.connect(self._on_list_done)
        self.lw.start()

    def read_stages_list(self, silent: bool = False):
        entry = self._entry_key()
        if not self._need_game("关卡列表", silent=silent) or self._busy():
            return
        from worker import ListWorker
        chapter = {} if entry not in CHAPTERED else (self.cb_chapter.currentData() or {})
        if entry in CHAPTERED and not chapter.get("title"):
            DarkMsg.info(self, "先选话", "先点「读取话列表」，然后选一话再读关卡。")
            return
        self.btn_read_stages.setEnabled(False)
        self.btn_read_stages.setText("读取中")
        what = "曜日任務" if entry == "weekday" else "「%s / %s」" % (
            self.cb_type.currentText(), chapter.get("title", ""))
        self.append_log(f">>> 正在读取{what}的关卡…")
        kind = "weekday" if entry == "weekday" else "stages"
        self.lw = ListWorker(self.cfg, kind, entry=entry, chapter=chapter, parent=self)
        self.lw.sig_done.connect(self._on_list_done)
        self.lw.start()

    def _sync_stages_silent(self):
        """勾选和今天的名单对不上时，静默从游戏读一次关卡名，把勾选对回去"""
        if not getattr(self, "_stage_sync", False):
            return
        if self.worker and self.worker.isRunning():
            return
        if not cdp_alive():
            self.append_log(">>> 游戏还没开，勾选等开刷前核对时再对")
            return
        self.append_log(">>> 自动读一次曜日关卡名，把勾选对回去…")
        self.read_stages_list(silent=True)

    def refresh_stages(self):
        """兼容旧按钮/提醒逻辑：按当前入口读该读的那一层"""
        entry = self._entry_key()
        if entry in CHAPTERED:
            self.read_stages_list()
        else:
            self.read_stages_list()

    def _on_list_done(self, cards, err):
        self.btn_read_chapters.setEnabled(True)
        self.btn_read_chapters.setText("读取话列表")
        self.btn_read_stages.setEnabled(True)
        self.btn_read_stages.setText("读取关卡" if self._entry_key() in CHAPTERED
                                     else "读取曜日关卡")
        if err:
            self.append_log(f"!!! 读取失败：{err}")
            DarkMsg.warn(self, "读取失败", err)
            return

        lw = getattr(self, "lw", None)
        kind = getattr(lw, "kind", "stages")
        entry = getattr(lw, "entry", self._entry_key())
        e = config.get_entry(self.cfg, entry)
        data = [{"title": c.get("title", ""), "sub": c.get("sub", ""),
                 "idx": c.get("idx", i)} for i, c in enumerate(cards)]

        if kind == "chapters":
            e["chapters"] = data
            # 之前选的话还在就保留；否则默认最后一话（列表是新的在上，最后一话是最早解锁的，
            # 通常才是有战场可打的那一话，最新一话常常还在剧情没推过去）
            old = config.ckey(e.get("chapter") or {})
            keep = next((c for c in data if config.ckey(c) == old), None)
            e["chapter"] = dict(keep or (data[-1] if data else {}))
            config.save(self.cfg)
            self._fill_chapters()
            self._fill_stages()
            self.append_log(f">>> 读到 {len(data)} 话")
            return

        if entry == "weekday":
            e["stages"] = data
            e["day"] = game_day()
            if getattr(self, "_stage_sync", False):
                # 勾选的名字和池子对不上（换了语言/池子更新），现在手里有游戏的真名单了，
                # 先按名字对，对不上按关卡顺序对，次数原样保留。
                self._stage_sync = False
                prev = [s for s in (e.get("stages_prev") or []) if isinstance(s, dict)]
                by_key = {(s.get("title"), s.get("sub", "")): s for s in data}
                pos = {}
                for i, s in enumerate(prev):
                    pos.setdefault((s.get("title"), s.get("sub", "")), i)
                new_sel = []
                for s in (e.get("selected") or []):
                    if not isinstance(s, dict):
                        continue
                    hit = by_key.get((s.get("title"), s.get("sub", "")))
                    if hit is None:
                        i = pos.get((s.get("title"), s.get("sub", "")))
                        if i is not None and i < len(data):
                            hit = data[i]
                    if hit is not None:
                        new_sel.append({"title": hit["title"], "sub": hit.get("sub", ""),
                                        "times": max(1, int(s.get("times", 1) or 1))})
                if new_sel:
                    e["selected"] = new_sel
                    self.append_log(
                        f">>> 勾选已按游戏里的关卡名对上 {len(new_sel)} 关（次数保留）")
                e.pop("stages_prev", None)
        else:
            e.setdefault("stage_lists", {})[config.ckey(e.get("chapter"))] = data
            # 重读后把已勾的关卡过滤一遍（关卡可能变了）
            old = e.get("selected", {}).get(config.ckey(e.get("chapter"))) or []
            keys = {config.ckey(s) for s in data}
            e["selected"][config.ckey(e.get("chapter"))] = [
                s for s in old if config.ckey(s) in keys]
        config.save(self.cfg)
        self._fill_stages()
        extra = f"（{e.get('day')} 有效）" if entry == "weekday" else ""
        self.append_log(f">>> 读到 {len(data)} 个关卡{extra}")

    def _on_mode_changed(self, *_):
        self._refresh_mode_title()
        self._ensure_home_after_switch("运行模式")

    def _ensure_home_after_switch(self, reason: str):
        """
        切换模式/副本类型后，确保游戏回到主界面。
        否则游戏可能停在编队/报告书/章末界面，直接开刷会定位失败。
        """
        if not getattr(self, "_ready", False):
            return
        if self.worker and self.worker.isRunning():
            return
        if not cdp_alive():
            return
        self.append_log(f">>> {reason}已切换，把游戏带回主界面…")
        from worker import HomeWorker
        self.hw = HomeWorker(self.cfg, self)
        self.hw.sig_done.connect(
            lambda ok, msg: self.append_log(
                ">>> 已回到主界面" if ok else f"!!! 未能回到主界面：{msg}"))
        self.hw.start()

    def _maybe_remind_weekday(self):
        """
        每天提醒一次：曜日任務的关卡列表还没读。
        不再自动静默读取，改成弹窗问用户。
        跨天时会先把上一游戏日读到的列表和勾选清掉——曜日任务每天轮换，
        旧关卡今天点不到，留着会让刷本一直撞「点不动」。
        """
        today = game_day()
        wk = config.get_entry(self.cfg, "weekday")
        old_day = wk.get("day") or ""
        # 今天已经从游戏里读到过真名单（source=game）就别拿池子盖掉；
        # 池子填的、或者老版本没标 source 的，每次启动都按当前池子 + 语言重填一遍——
        # 池子换过（补了中文、加了新关卡）重启就能生效。
        if old_day == today and (wk.get("source") or "") == "game":
            return
        if self.worker and self.worker.isRunning():
            return                      # 正在刷本，别打扰（也先别清界面）
        # 本次运行只重填一次：daytimer 每 30 分钟会再调进来，别反复盖掉用户改过的勾选
        if getattr(self, "_weekday_refilled", False):
            return
        self._weekday_refilled = True

        # 1.9.8：不再弹窗问「去读吗」。assets/weekday_pool.json 里就有每天该有的关卡
        # （从游戏主数据表抽的），直接拿来把列表和勾选填好，一关一次全勾上。
        # 池子可能比游戏旧，所以开刷前还会拿游戏里的实际名单核一遍，不会点错关。
        pool = weekdaylog.pool_stages(lang=self.cfg.get("lang_mode", "auto"))
        if pool:
            if old_day and old_day != today:
                self.append_log(f">>> 游戏日变了（{old_day} → {today}），按曜日池子重填")
            prev_stages = list(wk.get("stages") or [])
            wk["stages"] = pool
            # 勾选按「用户挑的」走，别每次都全选一遍。
            # 以前这里一律全选，重启一次就把手上挑好的关卡盖掉了。
            if old_day and old_day != today:
                wk["picked"] = False          # 新的一天，池子重新填
            keys = {(s.get("title", ""), s.get("sub", "")) for s in pool}
            keep = [s for s in (wk.get("selected") or [])
                    if isinstance(s, dict)
                    and (s.get("title", ""), s.get("sub", "")) in keys]
            old_sel = [s for s in (wk.get("selected") or []) if isinstance(s, dict)]
            if keep:
                wk["selected"] = keep         # 今天挑过的照旧，次数也保留
            elif old_sel and wk.get("picked"):
                # 名字一个都对不上（换了语言、池子更新）：勾选先留着，
                # 记住旧名单的顺序，稍后拿游戏里的真名单按顺序对回去
                wk["stages_prev"] = prev_stages
                wk["selected"] = old_sel
                self._stage_sync = True
            elif wk.get("picked"):
                wk["selected"] = []           # 用户主动全取消过，别自动又勾上
            else:
                wk["selected"] = [{"title": s["title"], "sub": s["sub"], "times": 1}
                                  for s in pool]
            wk["day"] = today
            wk["source"] = "pool"
            self.cfg["weekday_remind_day"] = today
            config.save(self.cfg)
            self.append_log(
                f">>> 已按曜日池子填好今天的 {len(pool)} 关（{weekdaylog.day_name()}），"
                f"勾选保留 {len(wk['selected'])} 关；开刷前会再和游戏里的实际名单核一次")
            if getattr(self, "_stage_sync", False):
                self.append_log(">>> 勾选的名字和今天的名单对不上，稍后自动从游戏读一次对回去")
                QTimer.singleShot(1500, self._sync_stages_silent)
            if self._entry_key() == "weekday":
                self._show_chapter_row()      # 顺带把「金曜日（周五）」刷成今天
                self._fill_stages()
                self._fill_plan()
            return

        # 池子里没有今天的数据（游戏加了新关卡？）→ 退回原来的提醒
        if old_day and old_day != today:
            had = len(wk.get("stages") or []), len(wk.get("selected") or [])
            wk["stages"] = []
            wk["selected"] = []
            wk["day"] = ""              # 空 = 今天还没读
            config.save(self.cfg)
            self.append_log(f">>> 游戏日变了（{old_day} → {today}），"
                            f"曜日任務列表和勾选已清空（旧：{had[0]} 关 / 勾了 {had[1]} 个）")
            if self._entry_key() == "weekday":
                self._fill_stages()
                self._fill_plan()

        # 记下"今天提醒过"，避免每次启动都弹
        self.cfg["weekday_remind_day"] = today
        config.save(self.cfg)

        go = DarkMsg.confirm(
            self, "曜日任務还没刷新",
            f"今天是新的游戏日（{today}），曜日任務的关卡列表还没读取。\n\n"
            "现在去读吗？\n\n"
            "· 读之前请先把游戏打开并进入主界面\n"
            "· 也可以稍后在【刷本】页手动点「刷新」",
            ok_text="现在读取", cancel_text="稍后再说")
        if not go:
            self.append_log(">>> 已推迟曜日任務刷新（稍后可在【刷本】页点「刷新」）")
            return

        if not cdp_alive():
            DarkMsg.info(
                self, "还没有游戏窗口",
                "读取关卡需要连上游戏：\n\n"
                "1. 到【启动游戏】点「启动」\n"
                "2. 等游戏进入主界面\n"
                "3. 回来点【刷本】页的「刷新」")
            self.append_log(">>> 想读取曜日任務，但游戏没打开")
            return

        self.append_log(">>> 按提醒刷新曜日任務…")
        self.refresh_stages()

    # ---------------- 检查更新 ----------------
    def _check_update(self):
        if not self.cfg.get("check_update", True):
            return
        if not updater.is_frozen():
            return                      # 源码版跳过，别把 pythonw 换掉
        threading.Thread(target=self._check_update_bg, daemon=True).start()

    def _check_update_bg(self):
        try:
            info = updater.fetch_latest()
        except Exception:
            info = None
        if info and info.get("have_update"):
            self.update_found.emit(info)

    def _on_update_found(self, info):
        if self.worker and self.worker.isRunning():
            return                      # 刷本中不打扰，下次启动再说
        try:
            ver = info.get("version") or ""
            notes = (info.get("notes") or "").strip()
            if len(notes) > 500:
                notes = notes[:500].rstrip() + "…"
            text = "当前版本 %s，最新版本 %s。\n\n" % (updater.current_version(), ver)
            if notes:
                text += notes + "\n\n"
            text += ("点「立即更新」自动下载并替换程序，完成后会自己重启。\n"
                     "只换主程序和说明文档，不动运行库。")
            dlg = UpdateMsg(self, "发现新版本 " + ver, text,
                            can_auto=bool(info.get("update_url")))
            dlg.exec()
            if dlg.choice == 1:
                self._start_update(info)
            elif dlg.choice == 2:
                QDesktopServices.openUrl(QUrl(updater.RELEASES_PAGE))
        except Exception as e:
            self.append_log(f">>> 检查更新出错：{e}")

    def _start_update(self, info):
        url = info.get("update_url")
        if not url:
            return
        self.append_log(f">>> 正在下载更新 {info.get('version')} …")
        self.statusBar().showMessage("下载更新…")
        threading.Thread(target=self._download_update, args=(url,), daemon=True).start()

    def _download_update(self, url):
        ok, msg = False, ""
        try:
            dst = paths.DATA_DIR / "update.zip"
            ok, msg = updater.download(url, dst)
            if ok:
                ok, msg = updater.install_update(dst)
        except Exception as e:
            ok, msg = False, str(e)
        self.update_done.emit(ok, msg)

    def _on_update_done(self, ok, msg):
        self.statusBar().showMessage("就绪")
        if ok:
            DarkMsg.info(self, "更新已就绪",
                         "新版本已经下载好，程序会自己关掉再打开。\n\n"
                         "要是没自动起来，双击一次程序就行。")
            self.close()
        else:
            DarkMsg.info(self, "更新失败",
                         "自动更新没成功：\n\n%s\n\n"
                         "接下来打开 Releases 页面，手动下 update 包换掉 exe 也行。" % msg)
            QDesktopServices.openUrl(QUrl(updater.RELEASES_PAGE))

    def _entry_key(self) -> str:
        return self.cb_type.currentData() or "junreki"


    def _preset(self):
        key = self.cb_win_launch.currentData()
        for k, name, w_, h_, m_ in WINDOW_PRESETS:
            if k == key:
                return k, w_, h_, m_
        return "small", 960, 540, False

    def _sync_window_preset(self, *_):
        src = self.sender()
        other = self.cb_win_set if src is self.cb_win_launch else self.cb_win_launch
        key = self._preset()[0] if src is self.cb_win_launch else self.cb_win_set.currentData()
        for i in range(other.count()):
            if other.itemData(i) == key:
                other.blockSignals(True)
                other.setCurrentIndex(i)
                other.blockSignals(False)
                break
        self._refresh_run_cfg()

    def _sound_effective(self) -> bool:
        """无头模式强制静音"""
        return bool(self.sw_sound.isChecked()) and not self.sw_headless.isChecked()

    def _refresh_run_cfg(self):
        if not hasattr(self, "lbl_run_cfg"):
            return
        win = self.cb_win_launch.currentText()
        sound = "声音开" if self._sound_effective() else "静音"
        head = "无头" if self.sw_headless.isChecked() else "有窗口"
        self.lbl_run_cfg.setText(f"{win} · {sound} · {head}")

    def _refresh_conn(self):
        """
        连接状态轮询：探测放到后台线程，UI 线程完全不被阻塞。
        并且只在状态变化时才改文字/样式（重设样式表很贵）。
        """
        if not hasattr(self, "lbl_conn"):
            return
        probe = getattr(self, "_probe", None)
        if probe is not None and probe.isRunning():
            return
        self._probe = ConnProbe(CDP_PORT, self)
        self._probe.sig_result.connect(self._on_conn_result)
        self._probe.start()

    def _on_conn_result(self, ok: bool):
        if ok == getattr(self, "_conn_state", None):
            return
        self._conn_state = ok
        if ok:
            self.lbl_conn.setText("● 已连接")
            self.lbl_conn.setStyleSheet("color:#5fbf7f; font-size:13.5px;")
        else:
            self.lbl_conn.setText("○ 未检测到")
            self.lbl_conn.setStyleSheet("color:#7c828d; font-size:13.5px;")

    def append_log(self, text: str):
        self.txt_log.appendPlainText(text)
        self.txt_log.moveCursor(QTextCursor.End)
        sessionlog.write(text, paths.DATA_DIR / "session.log")

    def _copy_log(self):
        QApplication.clipboard().setText(self.txt_log.toPlainText())
        self.statusBar().showMessage("日志已复制", 3000)

    def _collect_cfg(self):
        key, w_, h_, maximized = self._preset()
        entry = self._entry_key()
        chapter = {} if entry not in CHAPTERED else dict(self.cb_chapter.currentData() or {})
        picked = self._ordered_selected()
        self.cfg.update({
            "entry": entry,
            "chapter": chapter,
            "stages": picked,
            "loop_forever": bool(getattr(self, "ck_loop", None) is not None
                                 and self.ck_loop.isChecked() and len(picked) == 1),
            "runs": (0 if (getattr(self, "ck_loop", None) is not None
                           and self.ck_loop.isChecked() and len(picked) == 1)
                     else (sum(int(s.get("times", 1) or 1) for s in picked)
                           if picked else 1)),
            "interval": self.sp_interval.value(),
            "mode": self.cb_mode.currentData(), "after": self.cb_after.currentData(),
            "window_mode": key, "width": w_, "height": h_, "maximized": maximized,
            "headless": self.sw_headless.isChecked(),
            "sound": self.sw_sound.isChecked(),
            "gpu_mode": self.cb_gpu.currentData(),
            "browser": self.cb_browser.currentData() or "edge",
            "browser_path": self._browser_path,
            "bath_auto": True,        # 恒定开：负伤自动入浴不再做成开关
            "tamamori_order": self.cb_tm_order.currentData() or "count",
            "tamamori_kind_order": list(self.cb_tm_kind.currentData() or ["small", "mid"]),
            "check_update": self.sw_update.isChecked(),
            "bath_accel_after": int(self.sp_bath_accel.value()),
        })
        e = config.get_entry(self.cfg, entry)
        e["chapter"] = dict(chapter)
        config.set_entry_selected(self.cfg, entry, picked)
        name = picked[0].get("title", "") if picked else ""
        if len(picked) > 1:
            name = "%s 等 %d 关" % (name, len(picked))
        return name

    def _gpu_mode(self) -> str:
        """读显卡模式；老配置里只有 gpu 布尔值，按旧行为映射一下"""
        m = str(self.cfg.get("gpu_mode") or "")
        if m in ("auto", "force", "swiftshader"):
            return m
        return "force" if self.cfg.get("gpu", True) else "swiftshader"

    def restart_app(self):
        """保存设置后重启自己（源码版改完代码懒得手动开关时用）"""
        w = getattr(self, "worker", None)
        if w is not None and w.isRunning():
            DarkMsg.warn(self, "还在刷本", "先点「停止」，等它停了再重启。")
            return
        try:
            self._collect_cfg()
            config.save(self.cfg)
        except Exception:
            pass
        if getattr(sys, "frozen", False):
            args = [sys.executable]
        else:
            # 源码版：把「python app.py …」原样抄一遍，别自己拼
            args = list(getattr(sys, "orig_argv", None)
                        or ([sys.executable, sys.argv[0]] + sys.argv[1:]))
        try:
            subprocess.Popen(args, cwd=str(HERE), close_fds=True)
        except Exception as e:
            DarkMsg.warn(self, "重启失败", f"没能启动新进程：{e}")
            return
        self.append_log(">>> 正在重启程序…")
        QTimer.singleShot(300, QApplication.instance().quit)

    def save_account(self, quiet=False):
        """
        只存登录账号：邮箱永远存，密码留空表示「不改动已存的」。
        以前没密码就整个不存，只填邮箱的人等于什么都没保存。
        """
        email = self.ed_email.text().strip()
        pw = self.ed_pw.text()
        try:
            account.save(email, pw)
        except Exception as e:
            DarkMsg.warn(self, "保存失败", f"账号没存进去：\n{e}")
            return
        _m, _p = account.load()
        if _p:
            self.ed_pw.clear()
            self.ed_pw.setPlaceholderText("密码（已保存，留空不改）")
            self.append_log(f">>> 登录账号已保存：{_m}（Windows 加密，只有这台电脑能解开）")
            if not quiet:
                self.statusBar().showMessage("账号已保存", 3000)
        else:
            self.append_log(">>> 邮箱记住了，但还没填密码——自动登录必须要密码")
            if not quiet:
                DarkMsg.info(self, "还差密码",
                             "邮箱已经保存好了。\n\n"
                             "要自动登录，还需要在密码框里填一次密码，再点一次「保存」。")

    def save_settings(self):
        self._collect_cfg()
        config.save(self.cfg)
        # 顺手把账号也存一下（用户改了邮箱没单独点保存时兜底）
        if self.ed_email.text().strip() or self.ed_pw.text():
            self.save_account(quiet=True)
        self._refresh_run_cfg()
        self.statusBar().showMessage("设置已保存", 3000)

    def open_game(self):
        from gamebot import chrome_args, find_chrome, profile_for
        _browser = str(self.cb_browser.currentData() or "edge")
        _custom = self._browser_path
        exe = find_chrome(_browser, _custom)
        if not exe:
            DarkMsg.warn(
                self, "找不到浏览器",
                "按当前设置没找到浏览器。\n\n"
                "「自动」会用 Edge，其次 Chrome；\n"
                "「自定义」只支持 Chromium 内核（Firefox 玩不了这个协议）。")
            return
        if cdp_alive():
            self.statusBar().showMessage("游戏窗口已经在运行了", 4000)
            self._refresh_conn()
            return
        key, w_, h_, maximized = self._preset()
        profile = profile_for(_browser)
        # 启动参数只有 gamebot.chrome_args 一份，避免两边不一致
        args = chrome_args(
            gpu_mode=self.cb_gpu.currentData(),
            width=w_, height=h_, maximized=maximized,
            mute=not self._sound_effective(),
            profile=profile, port=CDP_PORT)
        args.append(GAME_URL)
        try:
            paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
            self._chrome_log = paths.DATA_DIR / "chrome_start.log"
            lf = open(self._chrome_log, "wb")
            subprocess.Popen([exe] + args,
                             creationflags=0x00000008 | 0x00000200,
                             stdout=lf, stderr=subprocess.STDOUT,
                             close_fds=True)
            lf.close()
            self.append_log(f">>> 启动命令: {exe}")
            self.append_log("    " + " ".join(args))
        except Exception as e:
            DarkMsg.warn(self, "打开失败", f"无法启动浏览器：\n{e}")
            return

        # 不能立刻说成功：等调试端口真的起来
        self.append_log(f">>> 正在启动游戏窗口（{key}"
                        f"{'，静音' if not self._sound_effective() else ''}）")
        self.btn_launch.setEnabled(False)
        self.btn_launch.setText("启动中")
        self._launch_deadline = time.time() + 45
        self._poll_launch()

    def _auto_login_bg(self):
        """启动游戏后，停在登录页就用保存的账号登一下（后台线程，不卡界面）"""
        email, pw = account.load()
        if not email or not pw or not cdp_alive():
            return
        # 正在刷本时别插一脚，两个 Playwright 抢同一个窗口容易出事
        if self.worker and self.worker.isRunning():
            return
        busy = getattr(self, "_login_probe", None)
        if busy is not None and busy.isRunning():
            return
        self._login_probe = LoginProbe(self)
        self._login_probe.sig_log.connect(self.append_log)
        self._login_probe.sig_done.connect(self._on_login_probe_done)
        self._login_probe.start()

    def _on_login_probe_done(self, ok, msg):
        if msg:
            self.append_log("!! " + msg)
            DarkMsg.warn(self, "自动登录失败", msg)

    def _poll_launch(self):
        """轮询等待浏览器调试端口就绪"""
        if cdp_alive():
            self.btn_launch.setEnabled(True)
            self.btn_launch.setText("启动")
            self.append_log(">>> 游戏窗口已就绪")
            self.statusBar().showMessage("游戏窗口已启动", 5000)
            self._refresh_conn()
            # 停一会儿再判断要不要自动登录：页面还在加载时 URL 还没跳到 /login
            QTimer.singleShot(7000, self._auto_login_bg)
            return
        if time.time() > getattr(self, "_launch_deadline", 0):
            self.btn_launch.setEnabled(True)
            self.btn_launch.setText("启动")
            self.append_log("!!! 浏览器没有起来（调试端口未就绪）")
            detail = ""
            try:
                log_p = getattr(self, "_chrome_log", None)
                if log_p and Path(log_p).exists():
                    lines = Path(log_p).read_text(
                        encoding="utf-8", errors="ignore").strip().splitlines()
                    if lines:
                        detail = "\n\n----- Chrome 输出（最后几行）-----\n" + \
                                 "\n".join(lines[-6:])
                        self.append_log("\n".join(lines[-6:]))
            except Exception:
                pass
            DarkMsg.warn(
                self, "启动失败",
                "浏览器没能启动。常见原因：\n\n"
                "1. 已经有一个游戏窗口在使用同一份配置目录\n"
                "   → 先把它关掉再试\n"
                "2. Chrome 被安全软件拦住了\n"
                f"\n日志文件：data\\chrome_start.log{detail}")
            return
        QTimer.singleShot(500, self._poll_launch)

    # ---------- 刷本进度（中途停掉也能接着刷） ----------
    def _plan_sig(self) -> str:
        """计划指纹：入口 + 话 + 关卡×次数 + 顺序模式，任一变了就不算同一次"""
        ch = self.cfg.get("chapter") or {}
        payload = {
            "entry": self.cfg.get("entry"),
            "chapter": [ch.get("title", ""), ch.get("sub", "")],
            "stages": [[s.get("title", ""), s.get("sub", ""),
                        int(s.get("times", 1) or 1)]
                       for s in (self.cfg.get("stages") or [])],
            "order": self._order_mode(),
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

    def _save_progress(self, done: int, target: int, why=None):
        if int(done) <= 0:
            # 一场都没完成，没有“上次刷到哪”可言，别留空记录
            if self.cfg.get("run_progress"):
                self.cfg["run_progress"] = {}
                config.save(self.cfg)
            return
        rp = self.cfg.get("run_progress") or {}
        if why is None:
            why = rp.get("why", "")
        self.cfg["run_progress"] = {
            "sig": getattr(self, "_run_sig", "") or rp.get("sig", ""),
            "done": int(done),
            "target": int(target),
            "saved_at": time.strftime("%Y-%m-%d %H:%M"),
            "why": str(why)[:60],
        }
        config.save(self.cfg)

    def _ask_resume(self, target: int) -> int:
        """有上次没跑完的进度就问一句，返回从第几场开始（0 = 从头）"""
        self._run_sig = self._plan_sig()
        rp = self.cfg.get("run_progress") or {}
        done = rp.get("done")
        if isinstance(done, int) and target and done >= target:
            # 上次其实已经跑满了（比如跑完没点过开始），旧记录直接扔掉
            self.append_log(">>> 上次已经跑满 %d/%d，清掉旧记录" % (done, target))
            self.cfg["run_progress"] = {}
            config.save(self.cfg)
            return 0
        if not isinstance(done, int) or not (0 < done < target):
            return 0
        if rp.get("sig") != self._run_sig:
            self.append_log(">>> 计划变了，忽略上次进度 %s/%s" % (done, rp.get("target")))
            self.cfg["run_progress"] = {}
            config.save(self.cfg)
            return 0

        why = rp.get("why") or "未知原因"
        self.append_log(">>> 上次刷到 %d/%d（停在：%s，%s）"
                        % (done, target, why, rp.get("saved_at", "")))
        go = DarkMsg.confirm(
            self, "接着上次的进度？",
            "上次刷到 %d/%d，停在「%s」。\n\n"
            "· 「继续」：从第 %d 场接着刷\n"
            "· 「从头开始」：清掉旧进度重新数\n\n"
            "如果是负伤停的，先去游戏里把伤治好，不然一开始又会被拦下。"
            % (done, target, why, done + 1),
            ok_text="继续", cancel_text="从头开始")
        if go:
            self.append_log(">>> 选择继续：从第 %d 场接着刷" % (done + 1))
            return done
        self.append_log(">>> 选择从头开始：已清空 %d/%d 的进度" % (done, target))
        self.cfg["run_progress"] = {}
        config.save(self.cfg)
        return 0

    def on_start(self):
        from worker import BotWorker

        if self.cb_mode.currentData() == "attach" and not cdp_alive():
            DarkMsg.info(
                self, "还没有游戏窗口",
                "普通模式需要先打开游戏：\n"
                "1. 到【启动游戏】点「启动」\n"
                "2. 等游戏画面出来\n"
                "3. 回来点「开始刷本」\n\n"
                "或把模式改成【一条龙】，它会自动打开。")
            return

        name = self._collect_cfg()
        config.save(self.cfg)
        if not self.cfg.get("stages"):
            DarkMsg.info(
                self, "还没选关卡",
                "先在【刷本】页选好副本和话，点「读取关卡」，"
                "再把要刷的关卡勾上（可以勾多关，按列表顺序轮着刷）。")
            return

        target = self.cfg["runs"] or 1
        self._run_target = int(self.cfg.get("runs") or 0)   # 0 = 一直刷
        start_done = self._ask_resume(target)
        self.progress.setMaximum(max(target, 1))
        self.progress.setValue(start_done)
        self.lbl_state.setText("启动中…")

        self.worker = BotWorker(self.cfg, self, start_done=start_done)
        self.worker.sig_log.connect(self.append_log)
        self.worker.sig_status.connect(
            lambda s: (self.lbl_state.setText(s), self.statusBar().showMessage(s)))
        self.worker.sig_progress.connect(self._on_progress)
        self.worker.sig_done.connect(self._on_done)
        self.worker.start()

        self.btn_start.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_pause.setText("暂停")
        self.btn_stop.setEnabled(True)
        self.append_log(f"===== 开始（{self.cb_mode.currentText()}）：{name} =====")
        # 开始刷本后自动最小化，不挡着游戏窗口
        QTimer.singleShot(300, self.showMinimized)

    def _on_progress(self, cur, total):
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(cur)
        if cur > 0:
            self._save_progress(cur, total)

    def _on_done(self, summary, done):
        self.lbl_state.setText(summary)
        self.append_log(f"===== {summary} =====")
        self.btn_start.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_pause.setText("暂停")
        self.btn_stop.setEnabled(False)
        self.progress.setValue(done)
        self._refresh_conn()

        target = getattr(self, "_run_target", None)
        if target is None:
            target = int(self.cfg.get("runs") or 0)
        if not target:
            # 一直刷：没有「跑满」这回事，清掉进度记录就完事
            if self.cfg.get("run_progress"):
                self.cfg["run_progress"] = {}
                config.save(self.cfg)
            self.append_log(">>> 一直刷结束，这轮一共刷了 %d 场" % done)
        elif done >= target:
            if self.cfg.get("run_progress"):
                self.cfg["run_progress"] = {}
                config.save(self.cfg)
                self.append_log(">>> 已跑满 %d 场，进度记录已清空" % target)
        else:
            self._save_progress(done, target, why=summary)
            self.append_log(">>> 已记下进度 %d/%d（%s），下次点「开始刷本」可以接着刷"
                            % (done, target, summary))

    def on_pause(self):
        """暂停/继续：暂停不会打断正在打的那一场，只在两轮之间生效"""
        if not (self.worker and self.worker.isRunning()):
            return
        if self.worker.is_paused():
            self.worker.request_resume()
            self.btn_pause.setText("暂停")
            self.append_log(">>> 已继续")
        else:
            self.worker.request_pause()
            self.btn_pause.setText("继续")
            self.append_log(">>> 已暂停：脚本立刻停手，这一场让游戏自己打完")
            self.lbl_state.setText("已停手（这一场会自己打完）")

    def on_stop(self):
        if self.worker and self.worker.isRunning():
            self.append_log(">>> 正在停止（战斗会立即中断）…")
            self.lbl_state.setText("正在停止…")
            self.worker.request_stop()
            self.btn_pause.setEnabled(False)
            self.btn_pause.setText("暂停")
            self.btn_stop.setEnabled(False)
            self.statusBar().showMessage("正在停止…", 5000)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            if not DarkMsg.confirm(self, "确认退出", "刷本还在运行，确定退出吗？"):
                event.ignore()
                return
            self.worker.request_stop()
            # 最多等 6 秒，超时就直接放弃（浏览器是独立进程，不会被带崩）
            if not self.worker.wait(6000):
                self.append_log(">>> 后台线程未在 6 秒内退出，强制结束")
                self.worker.terminate()
                self.worker.wait(2000)
        self._collect_cfg()
        config.save(self.cfg)
        probe = getattr(self, "_probe", None)
        if probe is not None and probe.isRunning():
            probe.wait(1500)
        event.accept()


def _win32_foreground(win):
    """
    用 Win32 强制抢前台。
    Qt 的 raise_/activateWindow 在 Windows 上经常被系统忽略（焦点还给别的程序），
    这里直接调 SetForegroundWindow 更可靠。
    """
    try:
        import ctypes
        hwnd = int(win.winId())
        u = ctypes.windll.user32
        u.AllowSetForegroundWindow(-1)      # ASFW_ANY
        u.ShowWindow(hwnd, 9)               # SW_RESTORE
        u.BringWindowToTop(hwnd)
        u.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _win32_topmost(win, on: bool):
    """
    调整窗口置顶状态。
    不用 Qt 的 setWindowFlag —— 那会销毁并重建原生窗口，界面会闪一下；
    SetWindowPos 是原地调整，不会闪。
    """
    try:
        import ctypes
        hwnd = int(win.winId())
        SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
        hwnd_insert = -1 if on else -2       # HWND_TOPMOST / HWND_NOTOPMOST
        ctypes.windll.user32.SetWindowPos(
            hwnd, hwnd_insert, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    except Exception:
        pass


def bring_to_front(win, force_top=True):
    """把窗口拉到最前面（不重建窗口，避免闪烁）"""
    try:
        if win.isMinimized():
            win.setWindowState(win.windowState() & ~Qt.WindowMinimized)
        if not win.isVisible():
            win.show()
        if force_top:
            _win32_topmost(win, True)
        win.raise_()
        win.activateWindow()
    except Exception:
        pass
    _win32_foreground(win)


def _unpin(win):
    _win32_topmost(win, False)


def install_error_handler(get_window):
    """
    全局异常捕获。
    程序用 pythonw 启动时没有控制台，异常会被静默吞掉，
    表现为「点了没反应」。这里统一写入 data/error.log 并在界面提示。
    """
    import threading
    import traceback

    def write_log(kind, text):
        try:
            paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
            p = paths.DATA_DIR / "error.log"
            with open(p, "a", encoding="utf-8") as f:
                f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} [{kind}] =====\n{text}")
        except Exception:
            pass

    def show(text, exc):
        win = get_window()
        if win is None:
            return
        try:
            win.append_log(f"!!! 程序异常：{exc}")
            win.append_log(f"    详情已写入 data/error.log")
        except Exception:
            pass
        try:
            DarkMsg.warn(win, "出错了",
                         f"{type(exc).__name__}: {exc}\n\n"
                         f"详细信息已写入 data/error.log\n"
                         f"可以把文件发给开发者排查。")
        except Exception:
            pass

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        write_log("main", text)
        show(text, exc)
        try:
            sys.__excepthook__(exc_type, exc, tb)
        except Exception:
            pass

    def thread_hook(args):
        text = "".join(traceback.format_exception(
            args.exc_type, args.exc_value, args.exc_traceback))
        write_log(f"thread:{getattr(args.thread, 'name', '?')}", text)
        show(text, args.exc_value)

    sys.excepthook = hook
    try:
        threading.excepthook = thread_hook
    except Exception:
        pass


def main():
    # 让 Windows 把本程序当成独立应用，而不是 pythonw.exe 的子进程
    # 否则任务栏会显示 Python 的图标、分组也不对
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "nijitama.toolbox.app")
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("にじたま 工具箱")
    # 全局也挂一份：右键菜单这类弹窗的 parent 可能是空，只靠窗口样式管不到
    app.setStyleSheet(QSS)
    sessionlog.write(f"=== 启动 {APP_NAME} v{VERSION} ===",
                     paths.DATA_DIR / "session.log")
    ic = app_icon()
    if not ic.isNull():
        app.setWindowIcon(ic)      # 让所有窗口/对话框都用这个图标
    win = MainWindow()
    # 装全局异常捕获：pythonw 没有控制台，异常必须写文件+弹提示
    install_error_handler(lambda: win)
    if not ic.isNull():
        win.setWindowIcon(ic)      # 标题栏 + 任务栏
    bring_to_front(win)
    # 临时置顶 2.5 秒再取消：足够让用户看到窗口弹出来
    QTimer.singleShot(2500, lambda: _unpin(win))
    QTimer.singleShot(150, lambda: bring_to_front(win, force_top=False))
    QTimer.singleShot(600, lambda: bring_to_front(win, force_top=False))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
